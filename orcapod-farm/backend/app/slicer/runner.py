"""Headless OrcaSlicer CLI runner, metadata extractor, and parallel slice-batch executor."""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, sessionmaker

from app.config import Settings
from app.db.models import (
    FilamentProfileMap,
    Printer,
    PrinterFile,
    PrinterProfile,
    SliceBatch,
    SlicedArtifact,
)
from app.slicer.matcher import MaterialRequirements, resolve_material_requirements
from app.slicer.project_3mf import extract_3mf_project_intent
from app.slicer.vendor_profiles import load_bundled_machine_profile


@dataclass(frozen=True, slots=True)
class ProcessOverrides:
    """User-selected slicing process settings applied across matched profiles."""

    layer_height: float = 0.20
    wall_loops: int = 3
    infill_percent: int = 15
    infill_pattern: str = "gyroid"
    supports_enabled: bool = False
    brim_enabled: bool = False
    preserve_3mf_settings: bool = False

    @classmethod
    def from_json(cls, raw: str | None) -> ProcessOverrides:
        if not raw:
            return cls()
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return cls()
        return cls(
            layer_height=float(data.get("layer_height", 0.20)),
            wall_loops=int(data.get("wall_loops", 3)),
            infill_percent=int(data.get("infill_percent", 15)),
            infill_pattern=str(data.get("infill_pattern", "gyroid")),
            supports_enabled=bool(data.get("supports_enabled", False)),
            brim_enabled=bool(data.get("brim_enabled", False)),
            preserve_3mf_settings=bool(data.get("preserve_3mf_settings", False)),
        )


@dataclass(frozen=True, slots=True)
class SliceExecutionResult:
    """Output produced by slicing one deduplicated hardware/nozzle target."""

    vault_path: Path
    thumbnail_path: Path | None
    estimated_seconds: int | None
    filament_grams: float | None
    file_size_bytes: int
    slice_duration_ms: int


CliRunnerFn = Callable[
    [
        Path,
        PrinterProfile,
        float,
        MaterialRequirements,
        ProcessOverrides,
        int,
        Path,
        str,
        Settings,
        str | None,
    ],
    SliceExecutionResult,
]


_GLOBAL_SEMAPHORE_LOCK = threading.Lock()
_GLOBAL_SLICE_SEMAPHORE: threading.BoundedSemaphore | None = None
_GLOBAL_SLICE_LIMIT: int = 0
_CANCEL_LOCK = threading.Lock()
_CANCELLED_BATCHES: set[int] = set()


class _BatchCancelledError(Exception):
    """Internal signal raised when a slice batch is cancelled mid-execution."""


def request_cancel_batch(batch_id: int) -> None:
    """Signal a running or queued batch to stop before slicing further artifacts."""
    with _CANCEL_LOCK:
        _CANCELLED_BATCHES.add(batch_id)


def is_batch_cancelled(batch_id: int) -> bool:
    """Return True if cancellation was requested for the given batch."""
    with _CANCEL_LOCK:
        return batch_id in _CANCELLED_BATCHES


def clear_cancel_batch(batch_id: int) -> None:
    """Remove batch ID from the active cancellation set once execution exits."""
    with _CANCEL_LOCK:
        _CANCELLED_BATCHES.discard(batch_id)


@contextmanager
def _acquire_global_slice_slot(max_workers: int) -> Iterator[None]:
    """Serialize or cap concurrent OrcaSlicer executions across ALL active batches."""
    global _GLOBAL_SLICE_SEMAPHORE, _GLOBAL_SLICE_LIMIT
    limit = max(1, int(max_workers or 1))
    with _GLOBAL_SEMAPHORE_LOCK:
        if _GLOBAL_SLICE_SEMAPHORE is None or _GLOBAL_SLICE_LIMIT != limit:
            _GLOBAL_SLICE_SEMAPHORE = threading.BoundedSemaphore(limit)
            _GLOBAL_SLICE_LIMIT = limit
        sem = _GLOBAL_SLICE_SEMAPHORE
    sem.acquire()
    try:
        yield
    finally:
        sem.release()


def recover_interrupted_batches(db: Session) -> int:
    """Mark any orphaned queued/running batches from a prior process exit as cancelled."""
    active_batches = list(
        db.scalars(
            select(SliceBatch)
            .options(joinedload(SliceBatch.artifacts))
            .where(SliceBatch.status.in_(("queued", "running")))
        )
        .unique()
        .all()
    )
    if not active_batches:
        return 0
    now = datetime.now(timezone.utc)
    for batch in active_batches:
        batch.status = "cancelled"
        if not batch.error_message:
            batch.error_message = "Interrupted when OrcaPod closed."
        batch.completed_at = now
        for art in batch.artifacts:
            if art.status in ("queued", "slicing"):
                art.status = "cancelled"
    db.commit()
    return len(active_batches)


def safe_slug(value: str) -> str:
    """Convert arbitrary display text into a safe cross-platform filename segment."""
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", value.strip())
    return cleaned.strip("._-") or "item"


def safe_display_name(value: str) -> str:
    """Sanitize display text for human-readable folder and file names while keeping spaces."""
    cleaned = value.strip()
    cleaned = re.sub(r"^orcapod_stage_(?:\d+_)?", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned or "item"


def normalize_category_path(category: str | None) -> str | None:
    """Normalize an optional category subfolder path (supports nested 'Group/Subgroup' safely)."""
    if category is None:
        return None
    raw = category.strip()
    if not raw:
        return None
    segments: list[str] = []
    for raw_seg in re.split(r"[/\\]+", raw):
        seg = raw_seg.strip()
        if not seg or seg in {".", ".."}:
            continue
        cleaned = safe_display_name(seg)
        if not cleaned or cleaned in {".", ".."}:
            continue
        segments.append(cleaned)
    if not segments:
        return None
    joined = "/".join(segments)
    if len(joined) > 160:
        joined = joined[:160].rstrip(" /.")
    return joined or None


def resolve_organized_output_dir(
    settings: Settings,
    printer_model_name: str,
    category: str | None = None,
) -> Path:
    """Return '<sliced_output_dir>/<Printer Model>[/<Category>...]' confined to model_root."""
    model_root = settings.resolved_sliced_output_dir / safe_display_name(printer_model_name)
    norm = normalize_category_path(category)
    if not norm:
        return model_root
    target = model_root
    for part in norm.split("/"):
        target = target / part
    try:
        model_res = model_root.resolve()
        target_res = target.resolve()
        if not target_res.is_relative_to(model_res):
            return model_root
    except OSError:
        return model_root
    return target


def format_relative_output_path(
    printer_model_name: str,
    category: str | None,
    filename: str,
) -> str:
    """Format human-readable forward-slash relative path under sliced_output_dir."""
    parts = [safe_display_name(printer_model_name)]
    norm = normalize_category_path(category)
    if norm:
        parts.extend(norm.split("/"))
    parts.append(filename)
    return "/".join(parts)


def move_batch_organized_files(
    settings: Settings,
    batch: SliceBatch,
    old_category: str | None,
    new_category: str | None,
) -> int:
    """Move ready organized files on disk when a batch's category changes."""
    moved = 0
    for art in batch.artifacts:
        if art.status != "ready" or not art.artifact_filename:
            continue
        model_name = art.printer_profile.name
        model_root = settings.resolved_sliced_output_dir / safe_display_name(model_name)
        old_dir = resolve_organized_output_dir(settings, model_name, old_category)
        new_dir = resolve_organized_output_dir(settings, model_name, new_category)
        if old_dir.resolve() == new_dir.resolve():
            continue

        old_file = old_dir / art.artifact_filename
        new_file = new_dir / art.artifact_filename
        if old_file.is_file():
            new_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(old_file), str(new_file))
            moved += 1

            # Prune empty category folders strictly inside model_root without deleting model_root
            model_res = model_root.resolve()
            curr = old_dir
            while True:
                try:
                    curr_res = curr.resolve()
                except OSError:
                    break
                if curr_res == model_res or not curr_res.is_relative_to(model_res):
                    break
                try:
                    curr.rmdir()
                except OSError:
                    break
                curr = curr.parent
        elif art.vault_path and Path(art.vault_path).is_file():
            new_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(art.vault_path, new_file)
            moved += 1
    return moved


def format_weight_token(filament_grams: float | None) -> str | None:
    """Format predicted filament usage as a compact weight token (e.g. '42.3g' or '18g')."""
    if filament_grams is None or filament_grams <= 0:
        return None
    rounded = round(filament_grams, 1)
    if rounded <= 0:
        return None
    return f"{rounded:g}g"


def format_sliced_filename(
    object_name: str,
    printer_model: str,
    material: str,
    output_format: str,
    filament_grams: float | None = None,
) -> str:
    """Format a sliced artifact filename as '(object name) (printer model) (material) (weight)<ext>'."""
    parts = [
        safe_display_name(object_name),
        safe_display_name(printer_model),
        safe_display_name(material),
    ]
    weight_token = format_weight_token(filament_grams)
    if weight_token:
        parts.append(weight_token)
    ext = output_format if output_format.startswith(".") else f".{output_format}"
    return " ".join(parts) + ext


def _gcode_flavor_for_profile(profile: PrinterProfile) -> str:
    if profile.default_adapter_type == "moonraker":
        return "klipper"
    if profile.default_adapter_type == "manual_sd":
        return "marlin2"
    return "marlin2"


def _printable_area_for_profile(profile: PrinterProfile) -> list[str]:
    if profile.bed_shape == "circular":
        radius = (profile.bed_diameter or min(profile.bed_x, profile.bed_y)) * 0.5
        return [
            f"{radius * math.cos(2.0 * math.pi * i / 64.0):.2f}x{radius * math.sin(2.0 * math.pi * i / 64.0):.2f}"
            for i in range(64)
        ]
    bx = f"{profile.bed_x:g}"
    by = f"{profile.bed_y:g}"
    return ["0x0", f"{bx}x0", f"{bx}x{by}", f"0x{by}"]


def _overlay_json_file(base: dict[str, Any], json_path: str | None) -> dict[str, Any]:
    """Merge an optional calibrated OrcaSlicer JSON profile while keeping CLI standalone validity."""
    if not json_path:
        return base
    p = Path(json_path)
    if not p.exists():
        return base
    try:
        loaded = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return base
    if not isinstance(loaded, dict):
        return base

    merged = dict(base)
    for key, val in loaded.items():
        if key in ("inherits", "from", "instantiation", "type"):
            continue
        merged[key] = val
    return merged


def build_standalone_orca_configs(
    profile: PrinterProfile,
    nozzle_diameter: float,
    req: MaterialRequirements,
    overrides: ProcessOverrides,
    color_count: int = 1,
    custom_filament_json_path: str | None = None,
    preserve_3mf_settings: bool = False,
    profiles_dir: Path | None = None,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Build standalone OrcaSlicer machine, process, and filament JSONs that require no external inherits."""
    nozzle_str = f"{nozzle_diameter:g}"
    init_nozzle = min(profile.max_nozzle_temp, req.min_nozzle_temp + 5)
    print_nozzle = min(profile.max_nozzle_temp, req.min_nozzle_temp)
    bed_temp = min(profile.max_bed_temp, req.min_bed_temp)

    extruder_count = max(1, color_count) if profile.default_slot_count > 1 and color_count > 1 else 1
    nozzle_list = [nozzle_str] * extruder_count

    bundled_machine = load_bundled_machine_profile(profile, nozzle_diameter, profiles_dir)
    if bundled_machine is not None:
        machine = bundled_machine
    else:
        machine = {
            "type": "machine",
            "name": f"OrcaPod {profile.name}",
            "from": "system",
            "instantiation": "true",
            "gcode_flavor": _gcode_flavor_for_profile(profile),
            "printable_area": _printable_area_for_profile(profile),
            "printable_height": f"{profile.bed_z:g}",
            "nozzle_diameter": nozzle_list,
            "curr_bed_type": "Textured PEI Plate",
            "use_relative_e_distances": "1",
            "before_layer_change_gcode": "G92 E0",
            "layer_gcode": "G92 E0",
            "machine_start_gcode": (
                "G28\n"
                "M109 S[nozzle_temperature_initial_layer]\n"
                "M190 S[bed_temperature_initial_layer_single]\n"
            ),
            "machine_end_gcode": "M104 S0\nM140 S0\nG91\nG1 Z10 F600\nG90\nM84\n",
        }

    machine = _overlay_json_file(machine, profile.orca_machine_json_path)
    machine.pop("default_print_profile", None)
    machine.pop("default_filament_profile", None)
    machine["type"] = "machine"
    machine["from"] = "system"
    machine["instantiation"] = "true"
    existing_nozzles = machine.get("nozzle_diameter")
    if not isinstance(existing_nozzles, list) or not existing_nozzles:
        machine["nozzle_diameter"] = nozzle_list
    else:
        machine["nozzle_diameter"] = [nozzle_str] * len(existing_nozzles)
    if str(machine.get("use_relative_e_distances", "")) == "1":
        if not str(machine.get("before_layer_change_gcode", "")).strip():
            machine["before_layer_change_gcode"] = "G92 E0"
        if not str(machine.get("layer_gcode", "")).strip():
            machine["layer_gcode"] = "G92 E0"

    init_layer_h = min(round(nozzle_diameter * 0.75, 2), max(0.12, overrides.layer_height))
    process: dict[str, Any] = {
        "type": "process",
        "name": "OrcaPod Farm Process",
        "from": "system",
        "instantiation": "true",
        "layer_height": f"{overrides.layer_height:g}",
        "wall_loops": str(overrides.wall_loops),
        "sparse_infill_density": f"{overrides.infill_percent}%",
        "sparse_infill_pattern": overrides.infill_pattern,
        "enable_support": "1" if overrides.supports_enabled else "0",
        "brim_type": "outer_only" if overrides.brim_enabled else "no_brim",
    }
    if not preserve_3mf_settings:
        process["initial_layer_print_height"] = f"{init_layer_h:g}"
        process["brim_width"] = "5" if overrides.brim_enabled else "0"

    filament_base: dict[str, Any] = {
        "type": "filament",
        "name": f"OrcaPod {req.material}",
        "from": "system",
        "instantiation": "true",
        "filament_type": [req.material.split("-")[0].upper() or "PLA"],
        "filament_diameter": ["1.75"],
        "filament_density": [f"{req.density_g_cm3:g}"],
        "nozzle_temperature": [str(print_nozzle)],
        "nozzle_temperature_initial_layer": [str(init_nozzle)],
        "cool_plate_temp": [str(bed_temp)],
        "cool_plate_temp_initial_layer": [str(bed_temp)],
        "eng_plate_temp": [str(bed_temp)],
        "eng_plate_temp_initial_layer": [str(bed_temp)],
        "hot_plate_temp": [str(bed_temp)],
        "hot_plate_temp_initial_layer": [str(bed_temp)],
        "textured_plate_temp": [str(bed_temp)],
        "textured_plate_temp_initial_layer": [str(bed_temp)],
    }
    filament_base = _overlay_json_file(filament_base, custom_filament_json_path)
    filament_base["type"] = "filament"
    filament_base["from"] = "system"
    filament_base["instantiation"] = "true"

    filaments = [dict(filament_base) for _ in range(extruder_count)]
    return machine, process, filaments


def _parse_slice_info_xml(xml_bytes: bytes) -> tuple[int | None, float | None]:
    """Extract estimated print seconds and filament grams from Metadata/slice_info.config."""
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return None, None

    est_seconds: int | None = None
    total_grams = 0.0
    found_weight = False

    for plate in root.findall("plate"):
        for meta in plate.findall("metadata"):
            key = meta.attrib.get("key")
            val = meta.attrib.get("value")
            if not val:
                continue
            if key == "prediction":
                try:
                    est_seconds = int(float(val))
                except ValueError:
                    pass
            elif key == "weight":
                try:
                    total_grams += float(val)
                    found_weight = True
                except ValueError:
                    pass

        if not found_weight:
            for fil in plate.findall("filament"):
                used_g = fil.attrib.get("used_g")
                if used_g:
                    try:
                        total_grams += float(used_g)
                        found_weight = True
                    except ValueError:
                        pass

    return est_seconds, round(total_grams, 2) if found_weight else None


def _clean_slicer_env() -> dict[str, str]:
    """Return a clean environment for child orca-slicer processes free of PyInstaller library paths."""
    env = os.environ.copy()
    for var in ("PYTHONHOME", "PYTHONPATH", "_MEIPASS2"):
        env.pop(var, None)

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        meipass_norm = os.path.normcase(os.path.normpath(str(meipass)))
        for path_var in ("PATH", "LD_LIBRARY_PATH"):
            raw = env.get(path_var)
            if not raw:
                continue
            kept = [
                entry
                for entry in raw.split(os.pathsep)
                if entry and os.path.normcase(os.path.normpath(entry)) != meipass_norm
            ]
            env[path_var] = os.pathsep.join(kept)
    return env


def run_orcaslicer_cli(
    source_path: Path,
    profile: PrinterProfile,
    nozzle_diameter: float,
    req: MaterialRequirements,
    overrides: ProcessOverrides,
    color_count: int,
    output_dir: Path,
    artifact_filename: str,
    settings: Settings,
    custom_filament_json_path: str | None = None,
) -> SliceExecutionResult:
    """Invoke headless OrcaSlicer CLI on a source model and extract artifact + metadata."""
    orcaslicer_bin = settings.resolved_orcaslicer_bin
    if not orcaslicer_bin:
        raise RuntimeError(
            "OrcaSlicer CLI binary was not found. Configure ORCAPOD_ORCASLICER_BIN or install OrcaSlicer."
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()

    source_has_3mf_cfg = extract_3mf_project_intent(source_path).has_project_settings
    copy_from_3mf = source_has_3mf_cfg and overrides.preserve_3mf_settings
    machine_cfg, process_cfg, filament_cfgs = build_standalone_orca_configs(
        profile=profile,
        nozzle_diameter=nozzle_diameter,
        req=req,
        overrides=overrides,
        color_count=color_count,
        custom_filament_json_path=custom_filament_json_path,
        preserve_3mf_settings=source_has_3mf_cfg,
        profiles_dir=settings.resolved_orcaslicer_profiles_dir,
    )

    with tempfile.TemporaryDirectory(prefix="orcapod_slice_") as tmp_str:
        tmp_dir = Path(tmp_str)
        datadir = tmp_dir / "datadir"
        datadir.mkdir(parents=True, exist_ok=True)

        machine_path = tmp_dir / "machine.json"
        machine_path.write_text(json.dumps(machine_cfg, indent=2), encoding="utf-8")

        if copy_from_3mf:
            settings_arg = str(machine_path)
            has_custom_fil = bool(
                custom_filament_json_path and Path(custom_filament_json_path).is_file()
            )
            if has_custom_fil:
                filament_paths = []
                for idx, fcfg in enumerate(filament_cfgs, start=1):
                    fp = tmp_dir / f"filament_{idx}.json"
                    fp.write_text(json.dumps(fcfg, indent=2), encoding="utf-8")
                    filament_paths.append(str(fp))
            else:
                filament_paths = []
        else:
            process_path = tmp_dir / "process.json"
            process_path.write_text(json.dumps(process_cfg, indent=2), encoding="utf-8")
            settings_arg = f"{machine_path};{process_path}"

            filament_paths = []
            for idx, fcfg in enumerate(filament_cfgs, start=1):
                fp = tmp_dir / f"filament_{idx}.json"
                fp.write_text(json.dumps(fcfg, indent=2), encoding="utf-8")
                filament_paths.append(str(fp))

        exported_3mf = tmp_dir / "sliced_export.gcode.3mf"
        cmd: list[str] = []
        if (
            sys.platform.startswith("linux")
            and not os.environ.get("DISPLAY")
            and shutil.which("xvfb-run")
        ):
            cmd.extend(["xvfb-run", "-a"])

        cmd.extend(
            [
                orcaslicer_bin,
                "--datadir",
                str(datadir),
                "--arrange",
                "1",
                "--load-settings",
                settings_arg,
            ]
        )
        if filament_paths:
            cmd.extend(["--load-filaments", ";".join(filament_paths)])
        cmd.extend(
            [
                "--slice",
                "0",
                "--export-3mf",
                str(exported_3mf),
                str(source_path),
            ]
        )

        work_dir = tmp_dir / "work"
        work_dir.mkdir(parents=True, exist_ok=True)
        run_kwargs: dict[str, Any] = {
            "cwd": str(work_dir),
            "env": _clean_slicer_env(),
            "capture_output": True,
            "text": True,
            "timeout": settings.slicer_timeout_seconds,
        }
        if sys.platform == "win32":
            run_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        proc = subprocess.run(cmd, **run_kwargs)
        if proc.returncode != 0 or not exported_3mf.exists():
            stderr_tail = (proc.stderr or proc.stdout or "").strip()[-600:]
            raise RuntimeError(
                f"OrcaSlicer failed (exit {proc.returncode}) for {profile.name}: {stderr_tail or 'no output'}"
            )

        vault_path = output_dir / artifact_filename
        thumbnail_path: Path | None = None
        est_seconds: int | None = None
        filament_grams: float | None = None

        with zipfile.ZipFile(exported_3mf, "r") as zf:
            names = set(zf.namelist())
            if "Metadata/slice_info.config" in names:
                est_seconds, filament_grams = _parse_slice_info_xml(
                    zf.read("Metadata/slice_info.config")
                )

            if "Metadata/plate_1.png" in names:
                thumb_file = output_dir / f"{Path(artifact_filename).stem}_thumb.png"
                thumb_file.write_bytes(zf.read("Metadata/plate_1.png"))
                thumbnail_path = thumb_file

            if profile.output_format == ".gcode.3mf":
                shutil.copy2(exported_3mf, vault_path)
            else:
                gcode_entry = next(
                    (
                        n
                        for n in sorted(names)
                        if n.startswith("Metadata/") and n.endswith(".gcode")
                    ),
                    None,
                )
                if not gcode_entry:
                    raise RuntimeError(
                        f"Sliced 3MF for {profile.name} did not contain a .gcode plate file."
                    )
                vault_path.write_bytes(zf.read(gcode_entry))

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    return SliceExecutionResult(
        vault_path=vault_path,
        thumbnail_path=thumbnail_path,
        estimated_seconds=est_seconds,
        filament_grams=filament_grams,
        file_size_bytes=vault_path.stat().st_size,
        slice_duration_ms=elapsed_ms,
    )


def _load_batch_with_relations(db: Session, batch_id: int) -> SliceBatch | None:
    return (
        db.scalars(
            select(SliceBatch)
            .options(
                joinedload(SliceBatch.project),
                joinedload(SliceBatch.filament),
                joinedload(SliceBatch.artifacts).joinedload(SlicedArtifact.printer_profile),
            )
            .where(SliceBatch.id == batch_id)
        )
        .unique()
        .one_or_none()
    )


def _persist_artifact_outcome(
    session_factory: sessionmaker[Session],
    artifact_id: int,
    outcome: SliceExecutionResult | Exception,
    matching_printer_ids: list[int],
    settings: Settings,
    app_state: Any,
) -> bool:
    """Persist one artifact's result and stage PrinterFiles immediately upon completion."""
    from app.adapters.registry import get_printer_adapter

    with session_factory() as db:
        artifact = (
            db.scalars(
                select(SlicedArtifact)
                .options(
                    joinedload(SlicedArtifact.printer_profile),
                    joinedload(SlicedArtifact.batch).joinedload(SliceBatch.project),
                )
                .where(SlicedArtifact.id == artifact_id)
            )
            .unique()
            .one_or_none()
        )
        if artifact is None:
            return False

        if isinstance(outcome, SliceExecutionResult):
            object_name = Path(artifact.batch.project.name).stem
            final_filename = format_sliced_filename(
                object_name=object_name,
                printer_model=artifact.printer_profile.name,
                material=artifact.batch.target_material,
                output_format=artifact.output_format,
                filament_grams=outcome.filament_grams,
            )

            final_vault_path = outcome.vault_path
            if final_vault_path.name != final_filename and final_vault_path.exists():
                renamed_path = final_vault_path.with_name(final_filename)
                if renamed_path != final_vault_path:
                    shutil.move(str(final_vault_path), str(renamed_path))
                    final_vault_path = renamed_path

            # Copy into organized per-printer-model (and optional category) library folder
            model_folder = resolve_organized_output_dir(
                settings,
                artifact.printer_profile.name,
                artifact.batch.category,
            )
            model_folder.mkdir(parents=True, exist_ok=True)
            organized_dest = model_folder / final_filename
            if final_vault_path.exists() and final_vault_path.resolve() != organized_dest.resolve():
                shutil.copy2(final_vault_path, organized_dest)

            artifact.status = "ready"
            artifact.artifact_filename = final_filename
            artifact.vault_path = str(final_vault_path)
            artifact.thumbnail_path = str(outcome.thumbnail_path) if outcome.thumbnail_path else None
            artifact.estimated_seconds = outcome.estimated_seconds
            artifact.filament_grams = outcome.filament_grams
            artifact.file_size_bytes = (
                final_vault_path.stat().st_size if final_vault_path.exists() else outcome.file_size_bytes
            )
            artifact.slice_duration_ms = outcome.slice_duration_ms
            artifact.error_message = None

            printers = (
                list(
                    db.scalars(
                        select(Printer)
                        .options(joinedload(Printer.profile))
                        .where(Printer.id.in_(matching_printer_ids))
                    )
                    .unique()
                    .all()
                )
                if matching_printer_ids
                else []
            )
            for printer in printers:
                adapter = get_printer_adapter(printer, settings, app_state)
                if printer.adapter_type == "manual_sd":
                    entry = adapter.upload_file(final_vault_path, final_filename)
                    db.add(
                        PrinterFile(
                            printer_id=printer.id,
                            artifact_id=artifact.id,
                            remote_path=entry.remote_path,
                            file_size_bytes=entry.size_bytes or artifact.file_size_bytes,
                            upload_status="exported_sd",
                            verified_on_printer=True,
                        )
                    )
                else:
                    remote_name = f"orcapod/{final_filename}"
                    upload_status = "staged_vault"
                    verified = False
                    stored_remote = remote_name

                    if (
                        adapter.live_supported
                        and settings.auto_upload_on_slice
                        and printer.host_ip
                    ):
                        try:
                            entry = adapter.upload_file(final_vault_path, remote_name)
                            stored_remote = entry.remote_path
                            upload_status = "uploaded"
                            verified = True
                        except Exception:  # noqa: BLE001
                            # Offline/unreachable printers fall back cleanly to vault staging
                            upload_status = "staged_vault"
                            verified = False

                    db.add(
                        PrinterFile(
                            printer_id=printer.id,
                            artifact_id=artifact.id,
                            remote_path=stored_remote,
                            file_size_bytes=artifact.file_size_bytes,
                            upload_status=upload_status,
                            verified_on_printer=verified,
                        )
                    )
            db.commit()
            return True

        artifact.status = "failed"
        artifact.error_message = str(outcome) if outcome else "Unknown slicing error"
        db.commit()
        return False


def _mark_artifact_slicing(session_factory: sessionmaker[Session], artifact_id: int) -> None:
    with session_factory() as db:
        artifact = db.get(SlicedArtifact, artifact_id)
        if artifact is not None and artifact.status == "queued":
            artifact.status = "slicing"
            db.commit()


def execute_slice_batch(
    batch_id: int,
    session_factory: sessionmaker[Session],
    settings: Settings,
    cli_runner: CliRunnerFn | None = None,
    app_state: Any = None,
) -> None:
    """Execute all deduplicated slice targets for a batch sequentially (or pooled) and stage files."""
    runner = cli_runner or run_orcaslicer_cli

    with session_factory() as db:
        batch = _load_batch_with_relations(db, batch_id)
        if batch is None:
            return
        if is_batch_cancelled(batch_id) or batch.status == "cancelled":
            for art in batch.artifacts:
                if art.status in ("queued", "slicing"):
                    art.status = "cancelled"
            batch.status = "cancelled"
            batch.completed_at = batch.completed_at or datetime.now(timezone.utc)
            db.commit()
            clear_cancel_batch(batch_id)
            return

        batch.status = "running"
        db.commit()

        project_path = Path(batch.project.source_path)
        overrides = ProcessOverrides.from_json(batch.process_overrides_json)
        color_count = batch.color_count
        intent = extract_3mf_project_intent(project_path) if overrides.preserve_3mf_settings else None
        req = resolve_material_requirements(
            db,
            batch.target_material,
            batch.filament_id,
            min_nozzle_temp_override=intent.nozzle_temperature if intent else None,
            min_bed_temp_override=intent.bed_temperature if intent else None,
            min_chamber_temp_override=intent.chamber_temperature if intent else None,
        )

        selected_ids: list[int] = json.loads(batch.selected_printer_ids_json or "[]")
        printers = (
            list(
                db.scalars(
                    select(Printer)
                    .options(joinedload(Printer.profile))
                    .where(Printer.id.in_(selected_ids))
                )
                .unique()
                .all()
            )
            if selected_ids
            else []
        )

        # Lookup optional calibrated filament profile overrides per printer profile
        custom_fil_paths: dict[int, str] = {}
        if batch.filament_id is not None:
            mappings = db.scalars(
                select(FilamentProfileMap).where(
                    FilamentProfileMap.filament_id == batch.filament_id
                )
            ).all()
            custom_fil_paths = {m.printer_profile_id: m.orca_filament_json_path for m in mappings}

        # Group selected printers by deduplicated (profile.slug, nozzle)
        artifact_jobs: list[tuple[int, PrinterProfile, float, str, str | None]] = []
        printer_ids_by_artifact_id: dict[int, list[int]] = {}
        for artifact in sorted(batch.artifacts, key=lambda a: a.id):
            matching_ids = [
                p.id
                for p in printers
                if (p.profile.slug == artifact.printer_profile.slug)
                and abs(p.nozzle_diameter - artifact.nozzle_diameter) <= 0.01
            ]
            printer_ids_by_artifact_id[artifact.id] = matching_ids
            artifact_jobs.append(
                (
                    artifact.id,
                    artifact.printer_profile,
                    artifact.nozzle_diameter,
                    artifact.artifact_filename,
                    custom_fil_paths.get(artifact.printer_profile_id),
                )
            )
        db.commit()

    batch_vault_dir = settings.vault_dir / f"batch_{batch_id}"
    batch_vault_dir.mkdir(parents=True, exist_ok=True)

    ready_count = 0
    failed_count = 0
    cancelled = False

    def _run_one(
        artifact_id: int,
        profile: PrinterProfile,
        nozzle: float,
        filename: str,
        custom_fil_path: str | None,
    ) -> SliceExecutionResult:
        if is_batch_cancelled(batch_id):
            raise _BatchCancelledError()
        with _acquire_global_slice_slot(settings.slicer_max_workers):
            if is_batch_cancelled(batch_id):
                raise _BatchCancelledError()
            _mark_artifact_slicing(session_factory, artifact_id)
            return runner(
                project_path,
                profile,
                nozzle,
                req,
                overrides,
                color_count,
                batch_vault_dir,
                filename,
                settings,
                custom_fil_path,
            )

    max_workers = max(1, min(settings.slicer_max_workers, len(artifact_jobs) or 1))
    if max_workers == 1:
        for artifact_id, profile, nozzle, filename, custom_fil_path in artifact_jobs:
            if is_batch_cancelled(batch_id):
                cancelled = True
                break
            try:
                outcome: SliceExecutionResult | Exception = _run_one(
                    artifact_id, profile, nozzle, filename, custom_fil_path
                )
            except _BatchCancelledError:
                cancelled = True
                break
            except Exception as exc:  # noqa: BLE001
                outcome = exc
            if _persist_artifact_outcome(
                session_factory,
                artifact_id,
                outcome,
                printer_ids_by_artifact_id.get(artifact_id, []),
                settings,
                app_state,
            ):
                ready_count += 1
            else:
                failed_count += 1
    else:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            future_map = {
                pool.submit(
                    _run_one,
                    artifact_id,
                    profile,
                    nozzle,
                    filename,
                    custom_fil_path,
                ): artifact_id
                for (artifact_id, profile, nozzle, filename, custom_fil_path) in artifact_jobs
            }
            for future in as_completed(future_map):
                art_id = future_map[future]
                try:
                    outcome = future.result()
                except _BatchCancelledError:
                    cancelled = True
                    continue
                except Exception as exc:  # noqa: BLE001
                    outcome = exc
                if _persist_artifact_outcome(
                    session_factory,
                    art_id,
                    outcome,
                    printer_ids_by_artifact_id.get(art_id, []),
                    settings,
                    app_state,
                ):
                    ready_count += 1
                else:
                    failed_count += 1

    with session_factory() as db:
        batch = _load_batch_with_relations(db, batch_id)
        if batch is None:
            clear_cancel_batch(batch_id)
            return

        if cancelled or is_batch_cancelled(batch_id) or batch.status == "cancelled":
            for art in batch.artifacts:
                if art.status in ("queued", "slicing"):
                    art.status = "cancelled"
            batch.status = "cancelled"
        elif failed_count == 0 and ready_count > 0:
            batch.status = "completed"
        elif ready_count > 0 and failed_count > 0:
            batch.status = "partial_failure"
        else:
            batch.status = "failed"
            first_err = next(
                (a.error_message for a in batch.artifacts if a.error_message),
                "All profile slices failed.",
            )
            batch.error_message = first_err

        batch.completed_at = datetime.now(timezone.utc)
        db.commit()
    clear_cancel_batch(batch_id)

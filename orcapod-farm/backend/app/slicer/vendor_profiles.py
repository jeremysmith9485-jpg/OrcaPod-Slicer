"""Flatten official OrcaSlicer vendor machine JSON profiles with inherits & include resolution."""

from __future__ import annotations

import json
import math
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.db.models import PrinterProfile

SLUG_TO_VENDOR_TEMPLATES: dict[str, tuple[str, list[str]]] = {
    "bambu-a1": ("BBL", ["machine/Bambu Lab A1 {nozzle} nozzle.json", "machine/Bambu Lab A1 0.4 nozzle.json"]),
    "bambu-a1-mini": (
        "BBL",
        ["machine/Bambu Lab A1 mini {nozzle} nozzle.json", "machine/Bambu Lab A1 mini 0.4 nozzle.json"],
    ),
    "bambu-h2s": (
        "BBL",
        ["machine/Bambu Lab H2S {nozzle} nozzle.json", "machine/Bambu Lab H2S 0.4 nozzle.json"],
    ),
    "elegoo-cc1": (
        "Elegoo",
        ["machine/ECC/Elegoo Centauri Carbon {nozzle} nozzle.json", "machine/ECC/Elegoo Centauri Carbon 0.4 nozzle.json"],
    ),
    "elegoo-cc2": (
        "Elegoo",
        [
            "machine/ECC2/Elegoo Centauri Carbon 2 {nozzle} nozzle.json",
            "machine/ECC2/Elegoo Centauri Carbon 2 0.4 nozzle.json",
        ],
    ),
    "snapmaker-artisan": (
        "Snapmaker",
        ["machine/Snapmaker Artisan ({nozzle} nozzle).json", "machine/Snapmaker Artisan (0.4 nozzle).json"],
    ),
    "sovol-zero": (
        "Sovol",
        ["machine/Sovol Zero {nozzle} nozzle.json", "machine/Sovol Zero 0.4 nozzle.json"],
    ),
    "qidi-plus-4": (
        "Qidi",
        ["machine/Qidi X-Plus 4 {nozzle} nozzle.json", "machine/Qidi X-Plus 4 0.4 nozzle.json"],
    ),
    "flsun-sr": ("FLSun", ["machine/FLSun SR {nozzle} nozzle.json", "machine/FLSun SR 0.4 nozzle.json"]),
    "flsun-v400-max": (
        "FLSun",
        ["machine/FLSun V400 {nozzle} nozzle.json", "machine/FLSun V400 0.4 nozzle.json"],
    ),
}

_INCLUDE_SKIP_KEYS = frozenset({"type", "name", "from", "instantiation", "inherits", "include"})


@lru_cache(maxsize=32)
def _index_vendor_machines(vendor_dir_str: str) -> dict[str, dict[str, Any]]:
    vendor_dir = Path(vendor_dir_str)
    by_name: dict[str, dict[str, Any]] = {}
    machine_root = vendor_dir / "machine"
    if not machine_root.is_dir():
        return by_name
    for json_path in machine_root.rglob("*.json"):
        try:
            loaded = json.loads(json_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(loaded, dict) and isinstance(loaded.get("name"), str):
            by_name[loaded["name"]] = loaded
    return by_name


def flatten_machine_profile(vendor_dir: Path, leaf_path: Path) -> dict[str, Any]:
    """Flatten a leaf OrcaSlicer machine profile by resolving all inherits and include references."""
    by_name = _index_vendor_machines(str(vendor_dir.resolve()))
    cur: dict[str, Any] | None = json.loads(leaf_path.read_text(encoding="utf-8"))

    chain: list[dict[str, Any]] = []
    seen: set[str] = set()
    while isinstance(cur, dict):
        chain.append(cur)
        inh = cur.get("inherits")
        if not isinstance(inh, str) or not inh or inh in seen or inh not in by_name:
            break
        seen.add(inh)
        cur = by_name[inh]

    merged: dict[str, Any] = {}
    for layer in reversed(chain):
        includes = layer.get("include")
        if isinstance(includes, list):
            for inc_name in includes:
                inc_doc = by_name.get(inc_name) if isinstance(inc_name, str) else None
                if isinstance(inc_doc, dict):
                    for key, val in inc_doc.items():
                        if key not in _INCLUDE_SKIP_KEYS:
                            merged[key] = val
        merged.update(layer)

    merged.pop("inherits", None)
    merged.pop("include", None)
    merged.pop("default_print_profile", None)
    merged.pop("default_filament_profile", None)
    merged["type"] = "machine"
    merged["from"] = "system"
    merged["instantiation"] = "true"
    return merged


def _circular_printable_area(diameter: float) -> list[str]:
    radius = diameter * 0.5
    return [
        f"{radius * math.cos(2.0 * math.pi * i / 64.0):.2f}x{radius * math.sin(2.0 * math.pi * i / 64.0):.2f}"
        for i in range(64)
    ]


def _rectangular_printable_area(bed_x: float, bed_y: float) -> list[str]:
    bx = f"{bed_x:g}"
    by = f"{bed_y:g}"
    return ["0x0", f"{bx}x0", f"{bx}x{by}", f"0x{by}"]


def _area_max_bounds(area: Any) -> tuple[float, float] | None:
    if not isinstance(area, list) or not area:
        return None
    xs: list[float] = []
    ys: list[float] = []
    for pt in area:
        if isinstance(pt, str) and "x" in pt:
            parts = pt.split("x", 1)
            try:
                xs.append(float(parts[0]))
                ys.append(float(parts[1]))
            except ValueError:
                continue
    if not xs or not ys:
        return None
    return max(xs) - min(xs), max(ys) - min(ys)


def resolved_bundled_machines_dir() -> Path | None:
    """Locate pre-flattened vendor machine JSONs bundled alongside the backend or inside PyInstaller."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "bundled_machines")
    candidates.append(Path(__file__).resolve().parent / "bundled_machines")
    for cand in candidates:
        if cand.is_dir():
            return cand
    return None


def load_bundled_machine_profile(
    profile: PrinterProfile,
    nozzle_diameter: float,
    profiles_dir: Path | None,
) -> dict[str, Any] | None:
    """Resolve and flatten a real bundled OrcaSlicer machine profile matching a farm PrinterProfile."""
    nozzle_str = f"{nozzle_diameter:g}"
    merged: dict[str, Any] | None = None

    spec = SLUG_TO_VENDOR_TEMPLATES.get(profile.slug)
    if profiles_dir is not None and profiles_dir.is_dir() and spec is not None:
        vendor, templates = spec
        vendor_dir = profiles_dir / vendor
        if (vendor_dir / "machine").is_dir():
            leaf_path: Path | None = None
            for tmpl in templates:
                candidate = vendor_dir / tmpl.format(nozzle=nozzle_str)
                if candidate.is_file():
                    leaf_path = candidate
                    break
            if leaf_path is not None:
                merged = flatten_machine_profile(vendor_dir, leaf_path)

    if merged is None:
        bundled_dir = resolved_bundled_machines_dir()
        if bundled_dir is not None:
            for candidate_name in (f"{profile.slug}_{nozzle_str}.json", f"{profile.slug}_0.4.json"):
                cand_file = bundled_dir / candidate_name
                if cand_file.is_file():
                    try:
                        loaded = json.loads(cand_file.read_text(encoding="utf-8"))
                        if isinstance(loaded, dict):
                            merged = dict(loaded)
                            break
                    except (OSError, json.JSONDecodeError):
                        pass

    if merged is None:
        return None

    merged.pop("default_print_profile", None)
    merged.pop("default_filament_profile", None)

    existing_nozzles = merged.get("nozzle_diameter")
    extruder_count = len(existing_nozzles) if isinstance(existing_nozzles, list) and existing_nozzles else 1
    merged["nozzle_diameter"] = [nozzle_str] * extruder_count

    bounds = _area_max_bounds(merged.get("printable_area"))
    if profile.bed_shape == "circular":
        target_diam = profile.bed_diameter or min(profile.bed_x, profile.bed_y)
        if profile.slug == "flsun-v400-max" or bounds is None or abs(max(bounds) - target_diam) > 10.0:
            merged["printable_area"] = _circular_printable_area(target_diam)
            merged["printable_height"] = f"{profile.bed_z:g}"
    else:
        if bounds is None or abs(bounds[0] - profile.bed_x) > 10.0 or abs(bounds[1] - profile.bed_y) > 10.0:
            merged["printable_area"] = _rectangular_printable_area(profile.bed_x, profile.bed_y)
            merged["printable_height"] = f"{profile.bed_z:g}"

    if str(merged.get("use_relative_e_distances", "")) == "1":
        if not str(merged.get("before_layer_change_gcode", "")).strip():
            merged["before_layer_change_gcode"] = "G92 E0"
        if not str(merged.get("layer_gcode", "")).strip():
            merged["layer_gcode"] = "G92 E0"

    return merged

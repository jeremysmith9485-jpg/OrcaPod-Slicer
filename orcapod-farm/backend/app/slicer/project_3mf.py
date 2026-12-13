"""Extract embedded OrcaSlicer / Bambu Studio project settings from .3mf archives."""

from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class Extracted3mfIntent:
    """Print-intent metadata recovered from a .3mf archive's embedded configs."""

    is_3mf: bool = False
    has_project_settings: bool = False
    material: str | None = None
    nozzle_diameter: float | None = None
    layer_height: float | None = None
    wall_loops: int | None = None
    infill_percent: int | None = None
    infill_pattern: str | None = None
    supports_enabled: bool | None = None
    brim_enabled: bool | None = None
    color_count: int | None = None
    filament_colors: list[str] = field(default_factory=list)
    source_printer_model: str | None = None
    nozzle_temperature: int | None = None
    bed_temperature: int | None = None
    chamber_temperature: int | None = None
    filament_profile_name: str | None = None
    process_profile_name: str | None = None
    initial_layer_height: float | None = None
    top_shell_layers: int | None = None
    bottom_shell_layers: int | None = None
    support_type: str | None = None
    brim_type: str | None = None
    brim_width: float | None = None
    outer_wall_speed: float | None = None
    inner_wall_speed: float | None = None
    sparse_infill_speed: float | None = None
    fan_min_speed: int | None = None
    fan_max_speed: int | None = None
    curr_bed_type: str | None = None
    nozzle_temperature_initial_layer: int | None = None
    bed_temperature_initial_layer: int | None = None
    retraction_length: float | None = None
    flow_ratio: float | None = None
    config_keys_found: int = 0


def _first_scalar(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, list):
        for item in value:
            text = str(item).strip()
            if text:
                return text
        return None
    text = str(value).strip()
    return text or None


def _parse_float(value: Any) -> float | None:
    raw = _first_scalar(value)
    if raw is None:
        return None
    cleaned = raw.rstrip("%").strip()
    try:
        return float(cleaned)
    except ValueError:
        return None


def _parse_int(value: Any) -> int | None:
    num = _parse_float(value)
    if num is None:
        return None
    return int(round(num))


def _max_int(value: Any) -> int | None:
    """Return the maximum positive integer found across a list or scalar config value."""
    items = value if isinstance(value, list) else [value]
    best: int | None = None
    for item in items:
        parsed = _parse_int(item)
        if parsed is not None and parsed > 0:
            best = parsed if best is None else max(best, parsed)
    return best


def _extract_max_temp_pair(
    merged: dict[str, Any], keys: tuple[str, ...], low: int, high: int
) -> int | None:
    best: int | None = None
    for key in keys:
        val = _max_int(merged.get(key))
        if val is not None and low <= val <= high:
            best = val if best is None else max(best, val)
    return best


def _parse_bool(value: Any) -> bool | None:
    raw = _first_scalar(value)
    if raw is None:
        return None
    low = raw.lower()
    if low in {"1", "true", "yes", "on"}:
        return True
    if low in {"0", "false", "no", "off"}:
        return False
    return None


def _parse_config_payload(raw_bytes: bytes) -> dict[str, Any]:
    text = raw_bytes.decode("utf-8", errors="ignore").strip()
    if not text:
        return {}
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    # Fallback for key = value .config files
    result: dict[str, Any] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith(";"):
            continue
        if "=" in stripped:
            key, val = stripped.split("=", 1)
            result[key.strip()] = val.strip().strip('"')
    return result


def extract_3mf_project_intent(path: Path) -> Extracted3mfIntent:
    """Inspect a .3mf ZIP archive and extract OrcaSlicer print-intent fields.

    Returns an empty Extracted3mfIntent(is_3mf=False) for non-3MF or unreadable files
    so callers never fail upload solely due to optional metadata extraction.
    """
    intent = Extracted3mfIntent()
    if path.suffix.lower() != ".3mf" or not path.exists():
        return intent

    try:
        with zipfile.ZipFile(path, "r") as zf:
            intent.is_3mf = True
            names = zf.namelist()
            lower_map = {name.lower(): name for name in names}

            merged: dict[str, Any] = {}
            preferred_configs = [
                "metadata/project_settings.config",
                "metadata/model_settings.config",
            ]
            for key in preferred_configs:
                actual = lower_map.get(key)
                if actual:
                    parsed = _parse_config_payload(zf.read(actual))
                    if parsed:
                        if key == "metadata/project_settings.config":
                            intent.has_project_settings = True
                        merged.update(parsed)

            if not merged:
                for low_name, actual_name in lower_map.items():
                    if low_name.startswith("metadata/") and low_name.endswith(".config"):
                        parsed = _parse_config_payload(zf.read(actual_name))
                        if parsed:
                            merged.update(parsed)

            if not merged:
                return intent

            intent.config_keys_found = len(merged)

            raw_mat = _first_scalar(merged.get("filament_type"))
            if raw_mat:
                intent.material = raw_mat.split(";")[0].strip().upper()

            nozzle = _parse_float(merged.get("nozzle_diameter"))
            if nozzle is not None and 0.1 <= nozzle <= 2.0:
                intent.nozzle_diameter = round(nozzle, 2)

            lh = _parse_float(merged.get("layer_height"))
            if lh is not None and 0.04 <= lh <= 1.2:
                intent.layer_height = round(lh, 3)

            walls = _parse_int(merged.get("wall_loops"))
            if walls is not None and 1 <= walls <= 20:
                intent.wall_loops = walls

            infill = _parse_int(merged.get("sparse_infill_density"))
            if infill is not None and 0 <= infill <= 100:
                intent.infill_percent = infill

            pattern = _first_scalar(merged.get("sparse_infill_pattern"))
            if pattern:
                intent.infill_pattern = pattern[:40]

            sup = _parse_bool(merged.get("enable_support"))
            if sup is not None:
                intent.supports_enabled = sup

            brim_raw = _first_scalar(merged.get("brim_type"))
            if brim_raw is not None:
                brim_low = brim_raw.lower()
                if brim_low in {"no_brim", "none", "0", "false"}:
                    intent.brim_enabled = False
                elif brim_low in {"outer_only", "inner_only", "outer_and_inner", "brim", "1", "true"}:
                    intent.brim_enabled = True

            colors_val = merged.get("filament_colour")
            colors: list[str] = []
            if isinstance(colors_val, list):
                colors = [str(c).strip() for c in colors_val if str(c).strip()]
            elif isinstance(colors_val, str) and colors_val.strip():
                colors = [c.strip() for c in colors_val.replace(";", ",").split(",") if c.strip()]
            if colors:
                intent.filament_colors = colors
                distinct_colors = {c.lower() for c in colors}
                intent.color_count = max(1, min(16, len(distinct_colors)))

            printer_model = _first_scalar(merged.get("printer_model"))
            if printer_model:
                intent.source_printer_model = printer_model

            intent.nozzle_temperature = _extract_max_temp_pair(
                merged,
                ("nozzle_temperature", "nozzle_temperature_initial_layer"),
                120,
                500,
            )

            curr_bed_type = (_first_scalar(merged.get("curr_bed_type")) or "").lower()
            plate_pairs: dict[str, tuple[str, str]] = {
                "textured": ("textured_plate_temp", "textured_plate_temp_initial_layer"),
                "cool": ("cool_plate_temp", "cool_plate_temp_initial_layer"),
                "engineering": ("eng_plate_temp", "eng_plate_temp_initial_layer"),
                "hot": ("hot_plate_temp", "hot_plate_temp_initial_layer"),
            }
            chosen_pair: tuple[str, str] | None = None
            if "textured" in curr_bed_type:
                chosen_pair = plate_pairs["textured"]
            elif "cool" in curr_bed_type:
                chosen_pair = plate_pairs["cool"]
            elif "engineering" in curr_bed_type:
                chosen_pair = plate_pairs["engineering"]
            elif any(tok in curr_bed_type for tok in ("high temp", "hot", "smooth")):
                chosen_pair = plate_pairs["hot"]

            bed_temp = (
                _extract_max_temp_pair(merged, chosen_pair, 1, 200)
                if chosen_pair is not None
                else None
            )
            if bed_temp is None:
                bed_temp = _extract_max_temp_pair(
                    merged,
                    (
                        "textured_plate_temp",
                        "textured_plate_temp_initial_layer",
                        "hot_plate_temp",
                        "hot_plate_temp_initial_layer",
                        "eng_plate_temp",
                        "eng_plate_temp_initial_layer",
                        "cool_plate_temp",
                        "cool_plate_temp_initial_layer",
                    ),
                    1,
                    200,
                )
            intent.bed_temperature = bed_temp

            activate_chamber = _parse_bool(merged.get("activate_chamber_temp"))
            ch_temp = _max_int(merged.get("chamber_temperature"))
            if ch_temp is not None and 1 <= ch_temp <= 150 and activate_chamber is not False:
                intent.chamber_temperature = ch_temp

            fil_profile = _first_scalar(merged.get("filament_settings_id"))
            if fil_profile:
                intent.filament_profile_name = fil_profile
            proc_profile = _first_scalar(merged.get("print_settings_id"))
            if proc_profile:
                intent.process_profile_name = proc_profile

            raw_bed_type = _first_scalar(merged.get("curr_bed_type"))
            if raw_bed_type:
                intent.curr_bed_type = raw_bed_type

            init_lh = _parse_float(
                merged.get("initial_layer_print_height") or merged.get("first_layer_height")
            )
            if init_lh is not None and 0.04 <= init_lh <= 1.2:
                intent.initial_layer_height = round(init_lh, 3)

            top_shells = _parse_int(merged.get("top_shell_layers"))
            if top_shells is not None and 0 <= top_shells <= 50:
                intent.top_shell_layers = top_shells

            bottom_shells = _parse_int(merged.get("bottom_shell_layers"))
            if bottom_shells is not None and 0 <= bottom_shells <= 50:
                intent.bottom_shell_layers = bottom_shells

            sup_type = _first_scalar(merged.get("support_type"))
            if sup_type:
                intent.support_type = sup_type[:60]

            if brim_raw:
                intent.brim_type = brim_raw[:40]
            bw = _parse_float(merged.get("brim_width"))
            if bw is not None and 0.0 <= bw <= 100.0:
                intent.brim_width = round(bw, 2)

            ows = _parse_float(merged.get("outer_wall_speed"))
            if ows is not None and ows > 0:
                intent.outer_wall_speed = round(ows, 1)
            iws = _parse_float(merged.get("inner_wall_speed"))
            if iws is not None and iws > 0:
                intent.inner_wall_speed = round(iws, 1)
            sis = _parse_float(merged.get("sparse_infill_speed"))
            if sis is not None and sis > 0:
                intent.sparse_infill_speed = round(sis, 1)

            fmin = _max_int(merged.get("fan_min_speed"))
            if fmin is not None and 0 <= fmin <= 100:
                intent.fan_min_speed = fmin
            fmax = _max_int(merged.get("fan_max_speed"))
            if fmax is not None and 0 <= fmax <= 100:
                intent.fan_max_speed = fmax

            nozzle_init = _extract_max_temp_pair(
                merged, ("nozzle_temperature_initial_layer",), 120, 500
            )
            intent.nozzle_temperature_initial_layer = nozzle_init

            init_bed_key = chosen_pair[1] if chosen_pair is not None else None
            bed_init = (
                _extract_max_temp_pair(merged, (init_bed_key,), 1, 200)
                if init_bed_key
                else None
            )
            if bed_init is None:
                bed_init = _extract_max_temp_pair(
                    merged,
                    (
                        "textured_plate_temp_initial_layer",
                        "hot_plate_temp_initial_layer",
                        "eng_plate_temp_initial_layer",
                        "cool_plate_temp_initial_layer",
                    ),
                    1,
                    200,
                )
            intent.bed_temperature_initial_layer = bed_init

            ret_len = _parse_float(merged.get("retraction_length"))
            if ret_len is not None and 0.0 <= ret_len <= 30.0:
                intent.retraction_length = round(ret_len, 2)

            flow = _parse_float(merged.get("filament_flow_ratio"))
            if flow is not None and 0.1 <= flow <= 3.0:
                intent.flow_ratio = round(flow, 3)

    except (zipfile.BadZipFile, OSError):
        return intent

    return intent


def extract_raw_settings_from_3mf(path: Path) -> dict[str, Any]:
    """Read raw OrcaSlicer settings dictionary from a .3mf or .gcode.3mf archive."""
    if not path.is_file():
        return {}
    merged: dict[str, Any] = {}
    try:
        with zipfile.ZipFile(path, "r") as zf:
            lower_map = {name.lower(): name for name in zf.namelist()}
            for key in ("metadata/model_settings.config", "metadata/project_settings.config"):
                actual = lower_map.get(key)
                if actual:
                    parsed = _parse_config_payload(zf.read(actual))
                    if parsed:
                        merged.update(parsed)
            if not merged:
                for low_name, actual_name in sorted(lower_map.items()):
                    if low_name.startswith("metadata/") and low_name.endswith(".config"):
                        parsed = _parse_config_payload(zf.read(actual_name))
                        if parsed:
                            merged.update(parsed)
    except (zipfile.BadZipFile, OSError):
        return {}
    return merged


def extract_raw_settings_from_gcode(path: Path) -> dict[str, Any]:
    """Parse OrcaSlicer CONFIG_BLOCK_START..CONFIG_BLOCK_END key/value metadata from a .gcode file."""
    if not path.is_file():
        return {}
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return {}

    start_idx = text.find("CONFIG_BLOCK_START")
    block = text[start_idx:] if start_idx != -1 else text[-120000:]
    end_idx = block.find("CONFIG_BLOCK_END")
    if end_idx != -1:
        block = block[:end_idx]

    parsed: dict[str, Any] = {}
    for line in block.splitlines():
        s = line.strip()
        if s.startswith(";"):
            s = s[1:].strip()
        if not s or "=" not in s:
            continue
        key, val = s.split("=", 1)
        k = key.strip()
        if not k or " " in k:
            continue
        v = val.strip()
        if len(v) >= 2 and v.startswith('"') and v.endswith('"'):
            v = v[1:-1]
        parsed[k] = v
    return parsed


def extract_raw_settings_from_file(path: Path) -> dict[str, Any]:
    """Extract raw slicer settings dictionary from either a .3mf/.gcode.3mf or .gcode file."""
    name_low = path.name.lower()
    if name_low.endswith(".3mf"):
        return extract_raw_settings_from_3mf(path)
    if name_low.endswith(".gcode") or name_low.endswith(".gco") or name_low.endswith(".g"):
        return extract_raw_settings_from_gcode(path)
    return {}


def format_setting_value(value: Any, max_len: int = 200) -> str:
    """Format a scalar or list slicer setting cleanly for API responses and UI display."""
    if value is None:
        return ""
    if isinstance(value, list):
        parts = [str(item).strip() for item in value if str(item).strip() != ""]
        text = ", ".join(parts)
    else:
        text = str(value).strip()
        if len(text) >= 2 and text.startswith('"') and text.endswith('"'):
            text = text[1:-1]
    if len(text) > max_len:
        return text[: max_len - 3] + "..."
    return text


def _normalize_compare_token(raw: str | None) -> str:
    if raw is None:
        return ""
    text = raw.strip().strip('"')
    if not text:
        return ""
    # Take first extruder slot if comma/semicolon list
    if "," in text:
        text = text.split(",", 1)[0].strip()
    if ";" in text:
        text = text.split(";", 1)[0].strip()
    text = text.strip('"').strip()
    low = text.lower()
    if low in {"true", "yes", "on"}:
        return "1"
    if low in {"false", "no", "off"}:
        return "0"
    if low.endswith("%"):
        try:
            num = float(low[:-1].strip())
            return f"{num:g}%"
        except ValueError:
            return low
    try:
        num = float(low)
        return f"{round(num, 4):g}"
    except ValueError:
        return low


def _pick_setting_value(
    mapping: dict[str, Any], keys: tuple[str, ...]
) -> str | None:
    for key in keys:
        if key in mapping:
            formatted = format_setting_value(mapping[key])
            if formatted != "":
                return formatted
    return None


def _active_bed_keys(src: dict[str, Any], art: dict[str, Any]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    bed_type = (_first_scalar(src.get("curr_bed_type") or art.get("curr_bed_type")) or "").lower()
    if "textured" in bed_type:
        return ("textured_plate_temp",), ("textured_plate_temp_initial_layer",)
    if "cool" in bed_type:
        return ("cool_plate_temp",), ("cool_plate_temp_initial_layer",)
    if "engineering" in bed_type:
        return ("eng_plate_temp",), ("eng_plate_temp_initial_layer",)
    return (
        ("hot_plate_temp", "textured_plate_temp", "eng_plate_temp", "cool_plate_temp"),
        (
            "hot_plate_temp_initial_layer",
            "textured_plate_temp_initial_layer",
            "eng_plate_temp_initial_layer",
            "cool_plate_temp_initial_layer",
        ),
    )


def compare_source_and_artifact_settings(
    source_path: Path, artifact_path: Path
) -> dict[str, Any]:
    """Compare original .3mf slicer settings against an actual sliced artifact on disk."""
    src = extract_raw_settings_from_file(source_path)
    art = extract_raw_settings_from_file(artifact_path)

    bed_keys, bed_init_keys = _active_bed_keys(src, art)

    specs: list[tuple[str, tuple[str, ...], str, str]] = [
        ("filament_type", ("filament_type",), "Filament Type", "Thermal & Filament"),
        ("nozzle_temperature", ("nozzle_temperature",), "Nozzle Temp (°C)", "Thermal & Filament"),
        (
            "nozzle_temperature_initial_layer",
            ("nozzle_temperature_initial_layer",),
            "First Layer Nozzle Temp (°C)",
            "Thermal & Filament",
        ),
        (bed_keys[0], bed_keys, "Bed Temp (°C)", "Thermal & Filament"),
        (bed_init_keys[0], bed_init_keys, "First Layer Bed Temp (°C)", "Thermal & Filament"),
        ("chamber_temperature", ("chamber_temperature",), "Chamber Temp (°C)", "Thermal & Filament"),
        ("filament_flow_ratio", ("filament_flow_ratio",), "Flow Ratio", "Thermal & Filament"),
        ("retraction_length", ("retraction_length",), "Retraction Length (mm)", "Thermal & Filament"),
        ("layer_height", ("layer_height",), "Layer Height (mm)", "Quality & Strength"),
        (
            "initial_layer_print_height",
            ("initial_layer_print_height", "first_layer_height"),
            "First Layer Height (mm)",
            "Quality & Strength",
        ),
        ("wall_loops", ("wall_loops",), "Wall Loops", "Quality & Strength"),
        ("top_shell_layers", ("top_shell_layers",), "Top Shell Layers", "Quality & Strength"),
        ("bottom_shell_layers", ("bottom_shell_layers",), "Bottom Shell Layers", "Quality & Strength"),
        ("sparse_infill_density", ("sparse_infill_density",), "Infill Density", "Quality & Strength"),
        ("sparse_infill_pattern", ("sparse_infill_pattern",), "Infill Pattern", "Quality & Strength"),
        ("outer_wall_speed", ("outer_wall_speed",), "Outer Wall Speed (mm/s)", "Speed & Cooling"),
        ("inner_wall_speed", ("inner_wall_speed",), "Inner Wall Speed (mm/s)", "Speed & Cooling"),
        ("sparse_infill_speed", ("sparse_infill_speed",), "Sparse Infill Speed (mm/s)", "Speed & Cooling"),
        ("fan_min_speed", ("fan_min_speed",), "Min Cooling Fan (%)", "Speed & Cooling"),
        ("fan_max_speed", ("fan_max_speed",), "Max Cooling Fan (%)", "Speed & Cooling"),
        ("enable_support", ("enable_support",), "Supports Enabled", "Supports & Adhesion"),
        ("support_type", ("support_type",), "Support Type", "Supports & Adhesion"),
        ("brim_type", ("brim_type",), "Brim Type", "Supports & Adhesion"),
        ("brim_width", ("brim_width",), "Brim Width (mm)", "Supports & Adhesion"),
    ]

    comparisons: list[dict[str, Any]] = []
    matched_count = 0

    for primary_key, aliases, label, category in specs:
        src_val = _pick_setting_value(src, aliases)
        art_val = _pick_setting_value(art, aliases)

        if primary_key == "chamber_temperature":
            src_num = _parse_int(src.get("chamber_temperature"))
            if not src_num or src_num <= 0:
                continue

        if src_val is None and art_val is None:
            continue

        matched = bool(
            src_val is not None
            and art_val is not None
            and _normalize_compare_token(src_val) == _normalize_compare_token(art_val)
        )
        if matched:
            matched_count += 1

        comparisons.append(
            {
                "key": primary_key,
                "label": label,
                "category": category,
                "source_value": src_val,
                "artifact_value": art_val,
                "matched": matched,
            }
        )

    raw_artifact_settings = {
        k: format_setting_value(v)
        for k, v in sorted(art.items())
        if format_setting_value(v) != ""
    }

    return {
        "source_printer_model": _first_scalar(src.get("printer_model")),
        "target_printer_model": _first_scalar(art.get("printer_model")),
        "target_gcode_flavor": _first_scalar(art.get("gcode_flavor")),
        "target_nozzle_diameter": _first_scalar(art.get("nozzle_diameter")),
        "source_keys_count": len(src),
        "artifact_keys_count": len(art),
        "matched_count": matched_count,
        "compared_count": len(comparisons),
        "comparisons": comparisons,
        "raw_artifact_settings": raw_artifact_settings,
    }

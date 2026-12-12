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

    except (zipfile.BadZipFile, OSError):
        return intent

    return intent

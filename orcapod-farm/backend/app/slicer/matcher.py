"""Fleet capability matching and slicing profile deduplication."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.db.models import Filament, Printer, PrinterSlot, Project, Spool


@dataclass(frozen=True, slots=True)
class MaterialRequirements:
    """Resolved thermal and hardware requirements for a target material or filament."""

    material: str
    filament_id: int | None
    filament_name: str | None
    requires_enclosure: bool
    requires_heated_chamber: bool
    requires_hardened_nozzle: bool
    min_nozzle_temp: int
    min_bed_temp: int
    density_g_cm3: float
    min_chamber_temp: int = 0


_MATERIAL_PRESETS: dict[str, dict[str, int | float | bool]] = {
    "PLA": {"enclosure": False, "chamber": False, "hardened": False, "nozzle": 200, "bed": 55, "density": 1.24},
    "PETG": {"enclosure": False, "chamber": False, "hardened": False, "nozzle": 235, "bed": 75, "density": 1.27},
    "TPU": {"enclosure": False, "chamber": False, "hardened": False, "nozzle": 225, "bed": 50, "density": 1.21},
    "ABS": {"enclosure": True, "chamber": False, "hardened": False, "nozzle": 255, "bed": 95, "density": 1.04},
    "ASA": {"enclosure": True, "chamber": False, "hardened": False, "nozzle": 260, "bed": 95, "density": 1.07},
    "PC": {"enclosure": True, "chamber": True, "hardened": False, "nozzle": 275, "bed": 105, "density": 1.20},
    "PA": {"enclosure": True, "chamber": True, "hardened": False, "nozzle": 275, "bed": 95, "density": 1.14},
    "NYLON": {"enclosure": True, "chamber": True, "hardened": False, "nozzle": 275, "bed": 95, "density": 1.14},
    "PA-CF": {"enclosure": True, "chamber": True, "hardened": True, "nozzle": 285, "bed": 95, "density": 1.18},
}


def resolve_material_requirements(
    db: Session,
    material: str,
    filament_id: int | None = None,
    min_nozzle_temp_override: int | None = None,
    min_bed_temp_override: int | None = None,
    min_chamber_temp_override: int | None = None,
) -> MaterialRequirements:
    """Resolve thermal and enclosure constraints from catalog filament, material presets, and .3mf overrides."""
    base: MaterialRequirements | None = None
    if filament_id is not None:
        fil = db.get(Filament, filament_id)
        if fil is not None:
            base = MaterialRequirements(
                material=fil.material,
                filament_id=fil.id,
                filament_name=f"{fil.material} • {fil.color_name} ({fil.brand})",
                requires_enclosure=fil.requires_enclosure,
                requires_heated_chamber=fil.requires_heated_chamber,
                requires_hardened_nozzle=fil.requires_hardened_nozzle,
                min_nozzle_temp=fil.min_nozzle_temp,
                min_bed_temp=fil.min_bed_temp,
                density_g_cm3=fil.density_g_cm3,
            )

    if base is None:
        norm = material.strip()
        upper = norm.upper()
        matches = list(
            db.scalars(select(Filament).where(Filament.material.ilike(norm))).all()
        )
        if matches:
            base = MaterialRequirements(
                material=matches[0].material,
                filament_id=None,
                filament_name=None,
                requires_enclosure=any(m.requires_enclosure for m in matches),
                requires_heated_chamber=any(m.requires_heated_chamber for m in matches),
                requires_hardened_nozzle=any(m.requires_hardened_nozzle for m in matches),
                min_nozzle_temp=max(m.min_nozzle_temp for m in matches),
                min_bed_temp=max(m.min_bed_temp for m in matches),
                density_g_cm3=matches[0].density_g_cm3,
            )
        else:
            preset = _MATERIAL_PRESETS.get(upper)
            if preset is None:
                for key, val in _MATERIAL_PRESETS.items():
                    if upper.startswith(key):
                        preset = val
                        break

            cfg = preset or {
                "enclosure": False,
                "chamber": False,
                "hardened": False,
                "nozzle": 215,
                "bed": 60,
                "density": 1.24,
            }
            abrasive = "-CF" in upper or "-GF" in upper or "CARBON" in upper or "GLASS" in upper
            base = MaterialRequirements(
                material=norm,
                filament_id=None,
                filament_name=None,
                requires_enclosure=bool(cfg["enclosure"]),
                requires_heated_chamber=bool(cfg["chamber"]),
                requires_hardened_nozzle=bool(cfg["hardened"]) or abrasive,
                min_nozzle_temp=int(cfg["nozzle"]),
                min_bed_temp=int(cfg["bed"]),
                density_g_cm3=float(cfg["density"]),
            )

    eff_nozzle = (
        max(base.min_nozzle_temp, min_nozzle_temp_override)
        if min_nozzle_temp_override
        else base.min_nozzle_temp
    )
    eff_bed = (
        max(base.min_bed_temp, min_bed_temp_override)
        if min_bed_temp_override
        else base.min_bed_temp
    )
    eff_chamber = (
        min_chamber_temp_override
        if (min_chamber_temp_override and min_chamber_temp_override > 0)
        else base.min_chamber_temp
    )
    eff_heated_chamber = base.requires_heated_chamber or eff_chamber > 0
    eff_enclosure = base.requires_enclosure or eff_chamber > 0

    return MaterialRequirements(
        material=base.material,
        filament_id=base.filament_id,
        filament_name=base.filament_name,
        requires_enclosure=eff_enclosure,
        requires_heated_chamber=eff_heated_chamber,
        requires_hardened_nozzle=base.requires_hardened_nozzle,
        min_nozzle_temp=eff_nozzle,
        min_bed_temp=eff_bed,
        density_g_cm3=base.density_g_cm3,
        min_chamber_temp=eff_chamber,
    )


@dataclass(slots=True)
class PrinterCapabilityResult:
    """Capability evaluation outcome for a single physical printer."""

    printer: Printer
    capable: bool
    reasons: list[str]
    needs_rotation: bool
    filament_loaded: bool
    dedup_group_key: str


@dataclass(slots=True)
class FleetCapabilityPreview:
    """Aggregated capability evaluation across the entire configured fleet."""

    project: Project
    material_requirements: MaterialRequirements
    results: list[PrinterCapabilityResult]
    matched_count: int
    skipped_count: int
    unique_profiles_count: int


def evaluate_printer_capability(
    printer: Printer,
    project: Project,
    req: MaterialRequirements,
    nozzle_diameter: float,
    color_count: int = 1,
    require_loaded_filament: bool = False,
) -> PrinterCapabilityResult:
    """Evaluate whether a physical printer can print a project under the given constraints."""
    profile = printer.profile
    reasons: list[str] = []
    needs_rotation = False

    if not printer.enabled:
        reasons.append("Printer is disabled")

    bbox_x = project.bbox_x or 0.0
    bbox_y = project.bbox_y or 0.0
    bbox_z = project.bbox_z or 0.0
    circle_diam = project.bounding_circle_diameter or 0.0

    if bbox_z > profile.bed_z + 0.01:
        reasons.append(f"Height {bbox_z:.1f}mm exceeds max Z {profile.bed_z:.0f}mm")

    if profile.bed_shape == "circular":
        bed_diam = profile.bed_diameter or min(profile.bed_x, profile.bed_y)
        if circle_diam > bed_diam + 0.01:
            reasons.append(
                f"Footprint Ø{circle_diam:.1f}mm exceeds circular bed Ø{bed_diam:.0f}mm"
            )
    else:
        normal_fit = bbox_x <= profile.bed_x + 0.01 and bbox_y <= profile.bed_y + 0.01
        rotated_fit = bbox_y <= profile.bed_x + 0.01 and bbox_x <= profile.bed_y + 0.01
        if not normal_fit and not rotated_fit:
            reasons.append(
                f"Footprint {bbox_x:.1f}×{bbox_y:.1f}mm exceeds bed {profile.bed_x:.0f}×{profile.bed_y:.0f}mm"
            )
        elif not normal_fit and rotated_fit:
            needs_rotation = True

    if abs(printer.nozzle_diameter - nozzle_diameter) > 0.01:
        reasons.append(
            f"Installed {printer.nozzle_diameter:g}mm nozzle != required {nozzle_diameter:g}mm"
        )

    if profile.max_nozzle_temp < req.min_nozzle_temp:
        reasons.append(
            f"Max nozzle temp {profile.max_nozzle_temp}°C < {req.min_nozzle_temp}°C"
        )

    if profile.max_bed_temp < req.min_bed_temp:
        reasons.append(
            f"Max bed temp {profile.max_bed_temp}°C < {req.min_bed_temp}°C"
        )

    if req.requires_enclosure and not profile.enclosed:
        reasons.append(f"{req.material} requires an enclosed printer")

    if req.requires_heated_chamber and not profile.heated_chamber:
        reasons.append(f"{req.material} requires an active heated chamber")

    if req.min_chamber_temp > 0 and profile.max_chamber_temp < req.min_chamber_temp:
        reasons.append(
            f"Max chamber temp {profile.max_chamber_temp}°C < {req.min_chamber_temp}°C"
        )

    if req.requires_hardened_nozzle and not printer.hardened_nozzle:
        reasons.append(f"{req.material} requires a hardened nozzle")

    if color_count > 1 and printer.slot_count < color_count:
        reasons.append(
            f"Requires {color_count} filament slots (printer has {printer.slot_count})"
        )

    # Check Matrix slot state
    target_mat_lower = req.material.strip().lower()
    filament_loaded = any(
        slot.spool is not None
        and (
            (req.filament_id is not None and slot.spool.filament_id == req.filament_id)
            or (
                req.filament_id is None
                and slot.spool.filament.material.strip().lower() == target_mat_lower
            )
        )
        for slot in printer.slots
    )
    if require_loaded_filament and not filament_loaded:
        reasons.append(f"No {req.material} spool loaded in Filament Matrix")

    dedup_key = f"{profile.slug}::nozzle-{printer.nozzle_diameter:.2f}"
    return PrinterCapabilityResult(
        printer=printer,
        capable=len(reasons) == 0,
        reasons=reasons,
        needs_rotation=needs_rotation,
        filament_loaded=filament_loaded,
        dedup_group_key=dedup_key,
    )


def evaluate_fleet_capabilities(
    db: Session,
    project: Project,
    material: str,
    nozzle_diameter: float = 0.4,
    filament_id: int | None = None,
    color_count: int = 1,
    require_loaded_filament: bool = False,
    min_nozzle_temp_override: int | None = None,
    min_bed_temp_override: int | None = None,
    min_chamber_temp_override: int | None = None,
) -> FleetCapabilityPreview:
    """Evaluate all registered printers against a project and return deduplicated group counts."""
    req = resolve_material_requirements(
        db,
        material,
        filament_id=filament_id,
        min_nozzle_temp_override=min_nozzle_temp_override,
        min_bed_temp_override=min_bed_temp_override,
        min_chamber_temp_override=min_chamber_temp_override,
    )
    printers = list(
        db.scalars(
            select(Printer)
            .options(
                joinedload(Printer.profile),
                joinedload(Printer.slots).joinedload(PrinterSlot.spool).joinedload(Spool.filament),
            )
            .order_by(Printer.id)
        )
        .unique()
        .all()
    )

    results = [
        evaluate_printer_capability(
            printer=printer,
            project=project,
            req=req,
            nozzle_diameter=nozzle_diameter,
            color_count=color_count,
            require_loaded_filament=require_loaded_filament,
        )
        for printer in printers
    ]

    capable_results = [r for r in results if r.capable]
    unique_groups = {r.dedup_group_key for r in capable_results}

    return FleetCapabilityPreview(
        project=project,
        material_requirements=req,
        results=results,
        matched_count=len(capable_results),
        skipped_count=len(results) - len(capable_results),
        unique_profiles_count=len(unique_groups),
    )

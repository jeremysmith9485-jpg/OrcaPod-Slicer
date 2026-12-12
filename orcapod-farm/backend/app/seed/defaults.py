"""Default hardware templates, starter filaments, and opt-in 14-printer farm seed."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Filament, Printer, PrinterProfile, PrinterSlot, Spool

DEFAULT_PRINTER_PROFILES: list[dict[str, Any]] = [
    {
        "slug": "bambu-a1-mini",
        "name": "Bambu Lab A1 mini",
        "manufacturer": "Bambu Lab",
        "default_adapter_type": "bambu_lan",
        "bed_shape": "rectangular",
        "bed_x": 180.0,
        "bed_y": 180.0,
        "bed_z": 180.0,
        "bed_diameter": None,
        "enclosed": False,
        "heated_chamber": False,
        "max_nozzle_temp": 300,
        "max_bed_temp": 80,
        "max_chamber_temp": 0,
        "default_nozzle_diameter": 0.4,
        "default_slot_count": 1,
        "default_port": 8883,
        "output_format": ".gcode.3mf",
        "notes": "Requires LAN-Only + Developer Mode for local MQTT/FTPS staging.",
    },
    {
        "slug": "bambu-a1",
        "name": "Bambu Lab A1",
        "manufacturer": "Bambu Lab",
        "default_adapter_type": "bambu_lan",
        "bed_shape": "rectangular",
        "bed_x": 256.0,
        "bed_y": 256.0,
        "bed_z": 256.0,
        "bed_diameter": None,
        "enclosed": False,
        "heated_chamber": False,
        "max_nozzle_temp": 300,
        "max_bed_temp": 100,
        "max_chamber_temp": 0,
        "default_nozzle_diameter": 0.4,
        "default_slot_count": 4,
        "default_port": 8883,
        "output_format": ".gcode.3mf",
        "notes": "Open-frame bedslinger; defaults to 4 AMS Lite slots.",
    },
    {
        "slug": "bambu-h2s",
        "name": "Bambu Lab H2S",
        "manufacturer": "Bambu Lab",
        "default_adapter_type": "bambu_lan",
        "bed_shape": "rectangular",
        "bed_x": 340.0,
        "bed_y": 320.0,
        "bed_z": 340.0,
        "bed_diameter": None,
        "enclosed": True,
        "heated_chamber": True,
        "max_nozzle_temp": 350,
        "max_bed_temp": 120,
        "max_chamber_temp": 65,
        "default_nozzle_diameter": 0.4,
        "default_slot_count": 4,
        "default_port": 8883,
        "output_format": ".gcode.3mf",
        "notes": "Active 65C heated chamber; suitable for ABS/ASA/PA engineering parts.",
    },
    {
        "slug": "elegoo-cc1",
        "name": "Elegoo Centauri Carbon",
        "manufacturer": "Elegoo",
        "default_adapter_type": "elegoo_sdcp",
        "bed_shape": "rectangular",
        "bed_x": 256.0,
        "bed_y": 256.0,
        "bed_z": 256.0,
        "bed_diameter": None,
        "enclosed": True,
        "heated_chamber": False,
        "max_nozzle_temp": 320,
        "max_bed_temp": 110,
        "max_chamber_temp": 0,
        "default_nozzle_diameter": 0.4,
        "default_slot_count": 1,
        "default_port": 3030,
        "output_format": ".gcode",
        "notes": "Communicates over local SDCP v3 WebSocket on port 3030 + HTTP upload.",
    },
    {
        "slug": "elegoo-cc2",
        "name": "Elegoo Centauri Carbon 2",
        "manufacturer": "Elegoo",
        "default_adapter_type": "elegoo_link",
        "bed_shape": "rectangular",
        "bed_x": 256.0,
        "bed_y": 256.0,
        "bed_z": 256.0,
        "bed_diameter": None,
        "enclosed": True,
        "heated_chamber": False,
        "max_nozzle_temp": 320,
        "max_bed_temp": 110,
        "max_chamber_temp": 0,
        "default_nozzle_diameter": 0.4,
        "default_slot_count": 4,
        "default_port": 1883,
        "output_format": ".gcode",
        "notes": "Uses Elegoo Link local MQTT + 8-digit LAN Access Code; supports 4-slot CANVAS.",
    },
    {
        "slug": "snapmaker-artisan",
        "name": "Snapmaker Artisan",
        "manufacturer": "Snapmaker",
        "default_adapter_type": "snapmaker",
        "bed_shape": "rectangular",
        "bed_x": 400.0,
        "bed_y": 400.0,
        "bed_z": 400.0,
        "bed_diameter": None,
        "enclosed": True,
        "heated_chamber": False,
        "max_nozzle_temp": 300,
        "max_bed_temp": 110,
        "max_chamber_temp": 0,
        "default_nozzle_diameter": 0.4,
        "default_slot_count": 2,
        "default_port": 8080,
        "output_format": ".gcode",
        "notes": "Dual extruder (Left/Right) with local REST API on port 8080.",
    },
    {
        "slug": "sovol-zero",
        "name": "Sovol Zero",
        "manufacturer": "Sovol",
        "default_adapter_type": "moonraker",
        "bed_shape": "rectangular",
        "bed_x": 152.0,
        "bed_y": 152.0,
        "bed_z": 152.0,
        "bed_diameter": None,
        "enclosed": True,
        "heated_chamber": False,
        "max_nozzle_temp": 350,
        "max_bed_temp": 120,
        "max_chamber_temp": 0,
        "default_nozzle_diameter": 0.4,
        "default_slot_count": 1,
        "default_port": 7125,
        "output_format": ".gcode",
        "notes": "High-speed enclosed Klipper CoreXY with 152 mm compact bed.",
    },
    {
        "slug": "qidi-plus-4",
        "name": "Qidi Plus 4",
        "manufacturer": "Qidi",
        "default_adapter_type": "moonraker",
        "bed_shape": "rectangular",
        "bed_x": 305.0,
        "bed_y": 305.0,
        "bed_z": 280.0,
        "bed_diameter": None,
        "enclosed": True,
        "heated_chamber": True,
        "max_nozzle_temp": 370,
        "max_bed_temp": 120,
        "max_chamber_temp": 65,
        "default_nozzle_diameter": 0.4,
        "default_slot_count": 1,
        "default_port": 7125,
        "output_format": ".gcode",
        "notes": "Active 65C heated chamber + 370C hotend via Moonraker.",
    },
    {
        "slug": "flsun-v400-max",
        "name": "FLSUN V400 Max",
        "manufacturer": "FLSUN",
        "default_adapter_type": "moonraker",
        "bed_shape": "circular",
        "bed_x": 500.0,
        "bed_y": 500.0,
        "bed_z": 480.0,
        "bed_diameter": 500.0,
        "enclosed": False,
        "heated_chamber": False,
        "max_nozzle_temp": 350,
        "max_bed_temp": 100,
        "max_chamber_temp": 0,
        "default_nozzle_diameter": 0.4,
        "default_slot_count": 1,
        "default_port": 7125,
        "output_format": ".gcode",
        "notes": "Large-format Klipper Delta with circular Ø500 × 480 mm build volume.",
    },
    {
        "slug": "flsun-sr",
        "name": "FLSUN SR",
        "manufacturer": "FLSUN",
        "default_adapter_type": "manual_sd",
        "bed_shape": "circular",
        "bed_x": 260.0,
        "bed_y": 260.0,
        "bed_z": 330.0,
        "bed_diameter": 260.0,
        "enclosed": False,
        "heated_chamber": False,
        "max_nozzle_temp": 260,
        "max_bed_temp": 100,
        "max_chamber_temp": 0,
        "default_nozzle_diameter": 0.4,
        "default_slot_count": 1,
        "default_port": None,
        "output_format": ".gcode",
        "notes": "Stock Marlin Delta; exports .gcode into /data/sd_export/flsun_sr/.",
    },
]

DEFAULT_FILAMENTS: list[dict[str, Any]] = [
    {
        "material": "PLA",
        "brand": "Bambu / Generic",
        "color_name": "Matte Black",
        "color_hex": "#1E293B",
        "requires_enclosure": False,
        "requires_heated_chamber": False,
        "requires_hardened_nozzle": False,
        "min_nozzle_temp": 200,
        "min_bed_temp": 55,
        "density_g_cm3": 1.24,
    },
    {
        "material": "PLA",
        "brand": "Bambu / Generic",
        "color_name": "Jade White",
        "color_hex": "#F1F5F9",
        "requires_enclosure": False,
        "requires_heated_chamber": False,
        "requires_hardened_nozzle": False,
        "min_nozzle_temp": 200,
        "min_bed_temp": 55,
        "density_g_cm3": 1.24,
    },
    {
        "material": "PLA",
        "brand": "Polymaker",
        "color_name": "Slate Gray",
        "color_hex": "#64748B",
        "requires_enclosure": False,
        "requires_heated_chamber": False,
        "requires_hardened_nozzle": False,
        "min_nozzle_temp": 205,
        "min_bed_temp": 55,
        "density_g_cm3": 1.24,
    },
    {
        "material": "PLA",
        "brand": "eSUN",
        "color_name": "Signal Red",
        "color_hex": "#EF4444",
        "requires_enclosure": False,
        "requires_heated_chamber": False,
        "requires_hardened_nozzle": False,
        "min_nozzle_temp": 205,
        "min_bed_temp": 55,
        "density_g_cm3": 1.24,
    },
    {
        "material": "PLA",
        "brand": "Bambu",
        "color_name": "Cobalt Blue",
        "color_hex": "#3B82F6",
        "requires_enclosure": False,
        "requires_heated_chamber": False,
        "requires_hardened_nozzle": False,
        "min_nozzle_temp": 205,
        "min_bed_temp": 55,
        "density_g_cm3": 1.24,
    },
    {
        "material": "PETG",
        "brand": "Polymaker",
        "color_name": "Jet Black",
        "color_hex": "#0F172A",
        "requires_enclosure": False,
        "requires_heated_chamber": False,
        "requires_hardened_nozzle": False,
        "min_nozzle_temp": 235,
        "min_bed_temp": 75,
        "density_g_cm3": 1.27,
    },
    {
        "material": "PETG",
        "brand": "Overture",
        "color_name": "Translucent Clear",
        "color_hex": "#BAE6FD",
        "requires_enclosure": False,
        "requires_heated_chamber": False,
        "requires_hardened_nozzle": False,
        "min_nozzle_temp": 235,
        "min_bed_temp": 75,
        "density_g_cm3": 1.27,
    },
    {
        "material": "ABS",
        "brand": "Polymaker",
        "color_name": "Stealth Black",
        "color_hex": "#18181B",
        "requires_enclosure": True,
        "requires_heated_chamber": False,
        "requires_hardened_nozzle": False,
        "min_nozzle_temp": 255,
        "min_bed_temp": 95,
        "density_g_cm3": 1.04,
    },
    {
        "material": "ASA",
        "brand": "Polymaker",
        "color_name": "Ash Gray",
        "color_hex": "#94A3B8",
        "requires_enclosure": True,
        "requires_heated_chamber": False,
        "requires_hardened_nozzle": False,
        "min_nozzle_temp": 260,
        "min_bed_temp": 95,
        "density_g_cm3": 1.07,
    },
    {
        "material": "TPU 95A",
        "brand": "Sainsmart",
        "color_name": "Safety Orange",
        "color_hex": "#F97316",
        "requires_enclosure": False,
        "requires_heated_chamber": False,
        "requires_hardened_nozzle": False,
        "min_nozzle_temp": 225,
        "min_bed_temp": 50,
        "density_g_cm3": 1.21,
    },
    {
        "material": "PA-CF",
        "brand": "Bambu / Qidi",
        "color_name": "Carbon Black",
        "color_hex": "#334155",
        "requires_enclosure": True,
        "requires_heated_chamber": True,
        "requires_hardened_nozzle": True,
        "min_nozzle_temp": 285,
        "min_bed_temp": 95,
        "density_g_cm3": 1.18,
    },
]


def build_slot_labels(adapter_type: str, profile_slug: str, slot_count: int) -> list[str]:
    """Generate sensible default labels for each filament feed slot on a printer."""
    if slot_count <= 1:
        return ["Primary Spool"]
    if adapter_type == "snapmaker" or "artisan" in profile_slug:
        if slot_count == 2:
            return ["Left Extruder", "Right Extruder"]
        return [f"Extruder {i}" for i in range(1, slot_count + 1)]
    if adapter_type == "bambu_lan" or profile_slug.startswith("bambu-"):
        return [f"AMS {i}" for i in range(1, slot_count + 1)]
    if adapter_type == "elegoo_link" or profile_slug == "elegoo-cc2":
        return [f"CANVAS {i}" for i in range(1, slot_count + 1)]
    return [f"Slot {i}" for i in range(1, slot_count + 1)]


def seed_defaults(db: Session) -> None:
    """Idempotently ensure the 10 printer hardware templates and starter filaments exist."""
    existing_slugs = set(db.scalars(select(PrinterProfile.slug)).all())
    for item in DEFAULT_PRINTER_PROFILES:
        if item["slug"] not in existing_slugs:
            db.add(PrinterProfile(**item))

    has_filaments = db.scalar(select(Filament.id).limit(1)) is not None
    if not has_filaments:
        for item in DEFAULT_FILAMENTS:
            db.add(Filament(**item))

    db.commit()


def seed_demo_farm(db: Session) -> dict[str, int]:
    """Populate a starter 14-printer farm across all 10 hardware templates if none exist."""
    seed_defaults(db)

    existing_printers = db.scalars(select(Printer)).all()
    if existing_printers:
        existing_spools = db.scalars(select(Spool)).all()
        return {
            "created_printers": 0,
            "total_printers": len(existing_printers),
            "created_spools": 0,
            "total_spools": len(existing_spools),
        }

    profiles_by_slug = {
        profile.slug: profile for profile in db.scalars(select(PrinterProfile)).all()
    }
    filaments = db.scalars(select(Filament).order_by(Filament.id)).all()
    filaments_by_key = {
        (f.material, f.color_name): f for f in filaments
    }

    def pick_filament(material: str, color_name: str) -> Filament:
        return filaments_by_key.get((material, color_name), filaments[0])

    demo_printers: list[dict[str, Any]] = [
        {"name": "Bambu A1-01", "slug": "bambu-a1", "ip": "192.168.1.101", "hardened": False, "slots": [("PLA", "Matte Black", 860), ("PLA", "Jade White", 720), ("PETG", "Jet Black", 640), ("PLA", "Cobalt Blue", 910)]},
        {"name": "Bambu A1-02", "slug": "bambu-a1", "ip": "192.168.1.102", "hardened": False, "slots": [("PLA", "Signal Red", 430), ("PLA", "Slate Gray", 880), ("PETG", "Translucent Clear", 170), None]},
        {"name": "Bambu A1 Mini-01", "slug": "bambu-a1-mini", "ip": "192.168.1.103", "hardened": False, "slots": [("PLA", "Matte Black", 520)]},
        {"name": "Bambu A1 Mini-02", "slug": "bambu-a1-mini", "ip": "192.168.1.104", "hardened": False, "slots": [("PLA", "Jade White", 145)]},
        {"name": "Bambu H2S-01", "slug": "bambu-h2s", "ip": "192.168.1.105", "hardened": True, "slots": [("ABS", "Stealth Black", 920), ("ASA", "Ash Gray", 780), ("PA-CF", "Carbon Black", 610), ("PETG", "Jet Black", 950)]},
        {"name": "Elegoo CC1-01", "slug": "elegoo-cc1", "ip": "192.168.1.106", "hardened": True, "slots": [("PETG", "Jet Black", 740)]},
        {"name": "Elegoo CC1-02", "slug": "elegoo-cc1", "ip": "192.168.1.107", "hardened": True, "slots": [("ABS", "Stealth Black", 480)]},
        {"name": "Elegoo CC2-01", "slug": "elegoo-cc2", "ip": "192.168.1.108", "hardened": True, "slots": [("PLA", "Matte Black", 900), ("PLA", "Signal Red", 850), ("PETG", "Jet Black", 310), ("PLA", "Jade White", 190)]},
        {"name": "Snapmaker Artisan", "slug": "snapmaker-artisan", "ip": "192.168.1.109", "hardened": True, "slots": [("PLA", "Matte Black", 810), ("PETG", "Translucent Clear", 620)]},
        {"name": "Sovol Zero-01", "slug": "sovol-zero", "ip": "192.168.1.110", "hardened": True, "slots": [("ASA", "Ash Gray", 540)]},
        {"name": "Qidi Plus 4-01", "slug": "qidi-plus-4", "ip": "192.168.1.111", "hardened": True, "slots": [("PA-CF", "Carbon Black", 830)]},
        {"name": "Qidi Plus 4-02", "slug": "qidi-plus-4", "ip": "192.168.1.112", "hardened": True, "slots": [("ABS", "Stealth Black", 165)]},
        {"name": "FLSUN V400 Max", "slug": "flsun-v400-max", "ip": "192.168.1.113", "hardened": False, "slots": [("PLA", "Slate Gray", 940)]},
        {"name": "FLSUN SR", "slug": "flsun-sr", "ip": None, "hardened": False, "slots": [("TPU 95A", "Safety Orange", 690)]},
    ]

    created_spools = 0
    for idx, spec in enumerate(demo_printers, start=1):
        profile = profiles_by_slug[spec["slug"]]
        slot_count = profile.default_slot_count
        printer = Printer(
            name=spec["name"],
            profile_id=profile.id,
            nozzle_diameter=profile.default_nozzle_diameter,
            hardened_nozzle=spec["hardened"],
            adapter_type=profile.default_adapter_type,
            host_ip=spec["ip"],
            port=profile.default_port,
            slot_count=slot_count,
            bed_clear=(idx % 5 != 0),
            status="needs_clearing" if (idx % 5 == 0) else "idle",
            enabled=True,
        )
        db.add(printer)
        db.flush()

        labels = build_slot_labels(printer.adapter_type, profile.slug, slot_count)
        for slot_idx, label in enumerate(labels, start=1):
            slot_spec = spec["slots"][slot_idx - 1] if slot_idx - 1 < len(spec["slots"]) else None
            spool_id: int | None = None
            if slot_spec is not None:
                mat, color_name, grams = slot_spec
                fil = pick_filament(mat, color_name)
                spool = Spool(
                    filament_id=fil.id,
                    label=f"SP-{created_spools + 1:03d}",
                    initial_grams=1000.0,
                    remaining_grams=float(grams),
                    status="loaded",
                )
                db.add(spool)
                db.flush()
                spool_id = spool.id
                created_spools += 1

            sync_source = (
                "ams_auto"
                if printer.adapter_type == "bambu_lan" and slot_count > 1
                else "canvas_auto"
                if printer.adapter_type == "elegoo_link" and slot_count > 1
                else "manual"
            )
            db.add(
                PrinterSlot(
                    printer_id=printer.id,
                    slot_index=slot_idx,
                    slot_label=label,
                    spool_id=spool_id,
                    sync_source=sync_source,
                )
            )

    shelf_specs = [
        ("PLA", "Matte Black", 1000, "Rack A1"),
        ("PETG", "Jet Black", 1000, "Rack A2"),
        ("ABS", "Stealth Black", 950, "Drybox B1"),
        ("PA-CF", "Carbon Black", 890, "Drybox B2"),
        ("PLA", "Cobalt Blue", 760, "Rack A3"),
    ]
    for mat, color_name, grams, loc in shelf_specs:
        fil = pick_filament(mat, color_name)
        db.add(
            Spool(
                filament_id=fil.id,
                label=f"SP-{created_spools + 1:03d}",
                initial_grams=1000.0,
                remaining_grams=float(grams),
                status="shelf",
                location_note=loc,
            )
        )
        created_spools += 1

    db.commit()
    return {
        "created_printers": len(demo_printers),
        "total_printers": len(demo_printers),
        "created_spools": created_spools,
        "total_spools": created_spools,
    }

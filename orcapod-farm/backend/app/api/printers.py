"""Printer fleet CRUD and bed-clear safety endpoints."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.db.database import get_db
from app.db.models import Printer, PrinterProfile, PrinterSlot, Spool
from app.schemas import BedClearRequest, PrinterCreate, PrinterRead, PrinterUpdate
from app.seed.defaults import build_slot_labels

router = APIRouter(prefix="/printers", tags=["printers"])


def _load_printer_query():
    return select(Printer).options(
        joinedload(Printer.profile),
        joinedload(Printer.slots).joinedload(PrinterSlot.spool).joinedload(Spool.filament),
    )


def _get_printer_or_404(db: Session, printer_id: int) -> Printer:
    printer = db.scalars(_load_printer_query().where(Printer.id == printer_id)).unique().one_or_none()
    if not printer:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Printer not found.")
    return printer


def _serialize_credentials(credentials: dict | None) -> str | None:
    if credentials is None:
        return None
    cleaned = {k: v for k, v in credentials.items() if v not in (None, "")}
    return json.dumps(cleaned) if cleaned else None


@router.get("", response_model=list[PrinterRead])
def list_printers(db: Session = Depends(get_db)) -> list[Printer]:
    """List all physical printers with their profile capabilities and filament slots."""
    return list(db.scalars(_load_printer_query().order_by(Printer.id)).unique().all())


@router.post("", response_model=PrinterRead, status_code=status.HTTP_201_CREATED)
def create_printer(payload: PrinterCreate, db: Session = Depends(get_db)) -> Printer:
    """Register a new printer and auto-provision its filament feed slots."""
    profile = db.get(PrinterProfile, payload.profile_id)
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Printer profile not found.")

    dup = db.scalar(select(Printer).where(Printer.name == payload.name))
    if dup:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Printer named '{payload.name}' already exists.",
        )

    adapter_type = payload.adapter_type or profile.default_adapter_type
    slot_count = payload.slot_count or profile.default_slot_count
    nozzle_diameter = payload.nozzle_diameter or profile.default_nozzle_diameter
    port = payload.port if payload.port is not None else profile.default_port

    printer = Printer(
        name=payload.name,
        profile_id=profile.id,
        nozzle_diameter=nozzle_diameter,
        hardened_nozzle=payload.hardened_nozzle,
        adapter_type=adapter_type,
        host_ip=payload.host_ip,
        port=port,
        credentials_json=_serialize_credentials(payload.credentials),
        camera_url=payload.camera_url,
        slot_count=slot_count,
        bed_clear=payload.bed_clear,
        status="idle" if payload.bed_clear else "needs_clearing",
        enabled=payload.enabled,
        notes=payload.notes,
    )
    db.add(printer)
    db.flush()

    labels = build_slot_labels(adapter_type, profile.slug, slot_count)
    for idx, label in enumerate(labels, start=1):
        db.add(
            PrinterSlot(
                printer_id=printer.id,
                slot_index=idx,
                slot_label=label,
                sync_source="manual",
            )
        )

    db.commit()
    db.expire_all()
    return _get_printer_or_404(db, printer.id)


@router.get("/{printer_id}", response_model=PrinterRead)
def get_printer(printer_id: int, db: Session = Depends(get_db)) -> Printer:
    """Get one printer with its profile and filament slots."""
    return _get_printer_or_404(db, printer_id)


@router.patch("/{printer_id}", response_model=PrinterRead)
def update_printer(
    printer_id: int, payload: PrinterUpdate, db: Session = Depends(get_db)
) -> Printer:
    """Update printer metadata, credentials, or resize its filament slots cleanly."""
    printer = _get_printer_or_404(db, printer_id)
    data = payload.model_dump(exclude_unset=True)

    if "name" in data and data["name"] != printer.name:
        dup = db.scalar(select(Printer).where(Printer.name == data["name"], Printer.id != printer_id))
        if dup:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Printer named '{data['name']}' already exists.",
            )

    profile = printer.profile
    if "profile_id" in data and data["profile_id"] != printer.profile_id:
        new_profile = db.get(PrinterProfile, data["profile_id"])
        if not new_profile:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Printer profile not found.")
        profile = new_profile

    if "credentials" in data:
        creds = data.pop("credentials")
        printer.credentials_json = _serialize_credentials(creds)

    new_slot_count = data.pop("slot_count", None)

    for key, value in data.items():
        setattr(printer, key, value)

    if "bed_clear" in data and "status" not in data:
        if printer.bed_clear and printer.status == "needs_clearing":
            printer.status = "idle"
        elif not printer.bed_clear and printer.status == "idle":
            printer.status = "needs_clearing"

    if new_slot_count is not None and new_slot_count != printer.slot_count:
        current_slots = sorted(printer.slots, key=lambda s: s.slot_index)
        labels = build_slot_labels(printer.adapter_type, profile.slug, new_slot_count)

        if new_slot_count > len(current_slots):
            for idx in range(len(current_slots) + 1, new_slot_count + 1):
                db.add(
                    PrinterSlot(
                        printer_id=printer.id,
                        slot_index=idx,
                        slot_label=labels[idx - 1],
                        sync_source="manual",
                    )
                )
        else:
            for slot in current_slots:
                if slot.slot_index > new_slot_count:
                    if slot.spool is not None:
                        slot.spool.status = "shelf"
                        slot.spool_id = None
                    db.delete(slot)

        printer.slot_count = new_slot_count

    db.commit()
    db.expire_all()
    return _get_printer_or_404(db, printer.id)


@router.delete("/{printer_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_printer(printer_id: int, db: Session = Depends(get_db)) -> Response:
    """Delete a printer and return any loaded spools back to shelf inventory."""
    printer = _get_printer_or_404(db, printer_id)
    for slot in printer.slots:
        if slot.spool is not None:
            slot.spool.status = "shelf"
            slot.spool_id = None
    db.flush()
    db.delete(printer)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{printer_id}/bed-clear", response_model=PrinterRead)
def set_bed_clear(
    printer_id: int, payload: BedClearRequest, db: Session = Depends(get_db)
) -> Printer:
    """Toggle bed-clear safety interlock on a printer."""
    printer = _get_printer_or_404(db, printer_id)
    printer.bed_clear = payload.bed_clear
    if payload.bed_clear and printer.status == "needs_clearing":
        printer.status = "idle"
    elif not payload.bed_clear and printer.status == "idle":
        printer.status = "needs_clearing"
    db.commit()
    db.expire_all()
    return _get_printer_or_404(db, printer.id)

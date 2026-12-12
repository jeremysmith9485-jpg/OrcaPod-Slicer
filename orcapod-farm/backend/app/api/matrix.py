"""Printer x Filament Matrix endpoints for live slot lookup and atomic spool swaps."""

from __future__ import annotations

from collections import Counter

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.db.database import get_db
from app.db.models import Filament, Printer, PrinterSlot, Spool
from app.schemas import (
    MatrixResponse,
    MatrixSummary,
    PrinterSlotRead,
    SlotAssignRequest,
    SlotQuickLoadRequest,
)

router = APIRouter(prefix="/matrix", tags=["matrix"])


def _load_slot_or_404(db: Session, slot_id: int) -> PrinterSlot:
    slot = db.scalars(
        select(PrinterSlot)
        .options(joinedload(PrinterSlot.spool).joinedload(Spool.filament))
        .where(PrinterSlot.id == slot_id)
    ).one_or_none()
    if not slot:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Printer slot not found.")
    return slot


def _assign_spool_to_slot(db: Session, slot: PrinterSlot, spool_id: int | None) -> None:
    """Enforce 1-to-1 physical spool assignment invariants in a single transaction."""
    if slot.spool is not None and slot.spool.id != spool_id:
        slot.spool.status = "shelf"
        slot.spool_id = None
        db.flush()

    if spool_id is None:
        return

    target_spool = db.get(Spool, spool_id)
    if not target_spool:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Spool not found.")
    if target_spool.status == "archived":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Archived spools cannot be loaded into a printer slot.",
        )

    other_slot = db.scalar(
        select(PrinterSlot).where(PrinterSlot.spool_id == spool_id, PrinterSlot.id != slot.id)
    )
    if other_slot is not None:
        other_slot.spool_id = None
        db.flush()

    slot.spool_id = target_spool.id
    slot.sync_source = "manual"
    target_spool.status = "loaded"


@router.get("", response_model=MatrixResponse)
def get_matrix(
    material: str | None = Query(default=None),
    search: str | None = Query(default=None),
    low_stock_only: bool = Query(default=False),
    low_stock_threshold: float = Query(default=200.0, ge=0),
    only_ready: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> MatrixResponse:
    """Return the full Printer x Filament Matrix, shelf spools, and summary stats."""
    all_printers = list(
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

    material_counts: Counter[str] = Counter()
    total_slots = 0
    loaded_slots = 0
    low_stock_slots = 0
    ready_printers = 0

    for printer in all_printers:
        if printer.enabled and printer.bed_clear and printer.status == "idle":
            ready_printers += 1
        for slot in printer.slots:
            total_slots += 1
            if slot.spool is not None:
                loaded_slots += 1
                material_counts[slot.spool.filament.material] += 1
                if slot.spool.remaining_grams <= low_stock_threshold:
                    low_stock_slots += 1

    material_filter = material.strip().lower() if material else None
    search_filter = search.strip().lower() if search else None

    filtered_printers: list[Printer] = []
    for printer in all_printers:
        if only_ready and not (printer.enabled and printer.bed_clear and printer.status == "idle"):
            continue

        if material_filter:
            has_material = any(
                slot.spool is not None
                and slot.spool.filament.material.lower() == material_filter
                for slot in printer.slots
            )
            if not has_material:
                continue

        if low_stock_only:
            has_low = any(
                slot.spool is not None and slot.spool.remaining_grams <= low_stock_threshold
                for slot in printer.slots
            )
            if not has_low:
                continue

        if search_filter:
            printer_match = (
                search_filter in printer.name.lower()
                or search_filter in printer.profile.name.lower()
                or search_filter in printer.adapter_type.lower()
            )
            slot_match = any(
                slot.spool is not None
                and (
                    search_filter in slot.spool.filament.material.lower()
                    or search_filter in slot.spool.filament.color_name.lower()
                    or search_filter in slot.spool.filament.brand.lower()
                    or (slot.spool.label and search_filter in slot.spool.label.lower())
                )
                for slot in printer.slots
            )
            if not (printer_match or slot_match):
                continue

        filtered_printers.append(printer)

    shelf_spools = list(
        db.scalars(
            select(Spool)
            .join(Spool.filament)
            .options(joinedload(Spool.filament))
            .where(Spool.status == "shelf")
            .order_by(Filament.material, Filament.color_name, Spool.id)
        )
        .unique()
        .all()
    )

    return MatrixResponse(
        printers=filtered_printers,  # type: ignore[arg-type]
        shelf_spools=shelf_spools,  # type: ignore[arg-type]
        summary=MatrixSummary(
            total_printers=len(all_printers),
            ready_printers=ready_printers,
            total_slots=total_slots,
            loaded_slots=loaded_slots,
            low_stock_slots=low_stock_slots,
            materials_loaded=dict(sorted(material_counts.items())),
        ),
        low_stock_threshold=low_stock_threshold,
    )


@router.put("/slots/{slot_id}", response_model=PrinterSlotRead)
def assign_slot_spool(
    slot_id: int, payload: SlotAssignRequest, db: Session = Depends(get_db)
) -> PrinterSlot:
    """Assign an existing spool to a printer slot, or unload the slot when spool_id is null."""
    slot = _load_slot_or_404(db, slot_id)
    _assign_spool_to_slot(db, slot, payload.spool_id)
    db.commit()
    db.expire_all()
    return _load_slot_or_404(db, slot_id)


@router.post("/slots/{slot_id}/quick-load", response_model=PrinterSlotRead)
def quick_load_slot(
    slot_id: int, payload: SlotQuickLoadRequest, db: Session = Depends(get_db)
) -> PrinterSlot:
    """Create a new spool (and optional new filament) and load it directly into a slot."""
    slot = _load_slot_or_404(db, slot_id)

    if payload.filament_id is not None:
        filament = db.get(Filament, payload.filament_id)
        if not filament:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Filament not found.")
    else:
        assert payload.new_filament is not None
        filament = Filament(**payload.new_filament.model_dump())
        db.add(filament)
        db.flush()

    spool = Spool(
        filament_id=filament.id,
        label=payload.label,
        initial_grams=payload.initial_grams,
        remaining_grams=min(payload.remaining_grams, payload.initial_grams),
        status="shelf",
    )
    db.add(spool)
    db.flush()

    _assign_spool_to_slot(db, slot, spool.id)
    db.commit()
    db.expire_all()
    return _load_slot_or_404(db, slot_id)

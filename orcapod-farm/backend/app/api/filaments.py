"""Filament catalog and physical spool inventory endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload

from app.db.database import get_db
from app.db.models import Filament, PrinterSlot, Spool
from app.schemas import (
    FilamentCreate,
    FilamentRead,
    FilamentUpdate,
    SpoolCreate,
    SpoolRead,
    SpoolUpdate,
)

router = APIRouter(tags=["filaments"])


@router.get("/filaments", response_model=list[FilamentRead])
def list_filaments(
    material: str | None = Query(default=None),
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[Filament]:
    """List filament definitions filtered optionally by material or text query."""
    stmt = select(Filament).order_by(Filament.material, Filament.brand, Filament.color_name)
    if material:
        stmt = stmt.where(Filament.material.ilike(material.strip()))
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Filament.material.ilike(term),
                Filament.brand.ilike(term),
                Filament.color_name.ilike(term),
            )
        )
    return list(db.scalars(stmt).all())


@router.post("/filaments", response_model=FilamentRead, status_code=status.HTTP_201_CREATED)
def create_filament(payload: FilamentCreate, db: Session = Depends(get_db)) -> Filament:
    """Add a new filament catalog entry."""
    filament = Filament(**payload.model_dump())
    db.add(filament)
    db.commit()
    db.refresh(filament)
    return filament


@router.patch("/filaments/{filament_id}", response_model=FilamentRead)
def update_filament(
    filament_id: int, payload: FilamentUpdate, db: Session = Depends(get_db)
) -> Filament:
    """Update an existing filament catalog entry."""
    filament = db.get(Filament, filament_id)
    if not filament:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Filament not found.")

    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(filament, key, value)

    db.commit()
    db.refresh(filament)
    return filament


@router.delete("/filaments/{filament_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_filament(filament_id: int, db: Session = Depends(get_db)) -> Response:
    """Delete a filament definition if no spools reference it."""
    filament = db.get(Filament, filament_id)
    if not filament:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Filament not found.")

    in_use = db.scalar(select(Spool.id).where(Spool.filament_id == filament_id).limit(1))
    if in_use is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete filament referenced by existing spools.",
        )

    db.delete(filament)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/spools", response_model=list[SpoolRead])
def list_spools(
    material: str | None = Query(default=None),
    spool_status: str | None = Query(default=None, alias="status"),
    min_grams: float | None = Query(default=None, ge=0),
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[Spool]:
    """List physical spools with optional material, status, remaining weight, and search filters."""
    stmt = (
        select(Spool)
        .join(Spool.filament)
        .options(joinedload(Spool.filament))
        .order_by(Spool.status, Filament.material, Spool.id)
    )
    if material:
        stmt = stmt.where(Filament.material.ilike(material.strip()))
    if spool_status:
        stmt = stmt.where(Spool.status == spool_status.strip())
    if min_grams is not None:
        stmt = stmt.where(Spool.remaining_grams >= min_grams)
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Spool.label.ilike(term),
                Spool.location_note.ilike(term),
                Filament.material.ilike(term),
                Filament.brand.ilike(term),
                Filament.color_name.ilike(term),
            )
        )
    return list(db.scalars(stmt).unique().all())


@router.post("/spools", response_model=SpoolRead, status_code=status.HTTP_201_CREATED)
def create_spool(payload: SpoolCreate, db: Session = Depends(get_db)) -> Spool:
    """Create a physical spool in inventory."""
    filament = db.get(Filament, payload.filament_id)
    if not filament:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Filament not found.")

    spool = Spool(**payload.model_dump())
    db.add(spool)
    db.commit()
    db.expire_all()
    return db.scalars(
        select(Spool).options(joinedload(Spool.filament)).where(Spool.id == spool.id)
    ).one()


@router.patch("/spools/{spool_id}", response_model=SpoolRead)
def update_spool(
    spool_id: int, payload: SpoolUpdate, db: Session = Depends(get_db)
) -> Spool:
    """Update spool weight, label, location, or filament link."""
    spool = db.scalars(
        select(Spool).options(joinedload(Spool.filament)).where(Spool.id == spool_id)
    ).one_or_none()
    if not spool:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Spool not found.")

    data = payload.model_dump(exclude_unset=True)
    if "filament_id" in data:
        filament = db.get(Filament, data["filament_id"])
        if not filament:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Filament not found.")

    for key, value in data.items():
        setattr(spool, key, value)

    if spool.status in ("shelf", "empty", "archived"):
        assigned_slot = db.scalar(select(PrinterSlot).where(PrinterSlot.spool_id == spool.id))
        if assigned_slot is not None:
            assigned_slot.spool_id = None

    db.commit()
    db.expire_all()
    return db.scalars(
        select(Spool).options(joinedload(Spool.filament)).where(Spool.id == spool.id)
    ).one()


@router.delete("/spools/{spool_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_spool(spool_id: int, db: Session = Depends(get_db)) -> Response:
    """Delete a spool, clearing any printer slot pointing to it first."""
    spool = db.get(Spool, spool_id)
    if not spool:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Spool not found.")

    slot = db.scalar(select(PrinterSlot).where(PrinterSlot.spool_id == spool_id))
    if slot is not None:
        slot.spool_id = None

    db.delete(spool)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)

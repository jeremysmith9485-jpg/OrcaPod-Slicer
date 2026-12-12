"""Hardware printer profile template endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.db.models import Printer, PrinterProfile
from app.schemas import PrinterProfileCreate, PrinterProfileRead, PrinterProfileUpdate

router = APIRouter(prefix="/profiles", tags=["profiles"])


@router.get("", response_model=list[PrinterProfileRead])
def list_profiles(db: Session = Depends(get_db)) -> list[PrinterProfile]:
    """List all printer hardware templates ordered by name."""
    return list(db.scalars(select(PrinterProfile).order_by(PrinterProfile.name)).all())


@router.post("", response_model=PrinterProfileRead, status_code=status.HTTP_201_CREATED)
def create_profile(payload: PrinterProfileCreate, db: Session = Depends(get_db)) -> PrinterProfile:
    """Create a custom printer hardware template."""
    existing = db.scalar(select(PrinterProfile).where(PrinterProfile.slug == payload.slug))
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Profile slug '{payload.slug}' already exists.",
        )
    profile = PrinterProfile(**payload.model_dump())
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return profile


@router.get("/{profile_id}", response_model=PrinterProfileRead)
def get_profile(profile_id: int, db: Session = Depends(get_db)) -> PrinterProfile:
    """Fetch a single printer profile by ID."""
    profile = db.get(PrinterProfile, profile_id)
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Printer profile not found.")
    return profile


@router.patch("/{profile_id}", response_model=PrinterProfileRead)
def update_profile(
    profile_id: int, payload: PrinterProfileUpdate, db: Session = Depends(get_db)
) -> PrinterProfile:
    """Update fields on an existing printer profile."""
    profile = db.get(PrinterProfile, profile_id)
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Printer profile not found.")

    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(profile, key, value)

    db.commit()
    db.refresh(profile)
    return profile


@router.delete("/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_profile(profile_id: int, db: Session = Depends(get_db)) -> Response:
    """Delete a printer profile if no printers reference it."""
    profile = db.get(PrinterProfile, profile_id)
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Printer profile not found.")

    in_use = db.scalar(select(Printer.id).where(Printer.profile_id == profile_id).limit(1))
    if in_use is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete a hardware profile that is assigned to existing printers.",
        )

    db.delete(profile)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)

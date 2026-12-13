"""System health and starter farm seeding endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import __version__
from app.config import Settings
from app.db.database import get_db
from app.db.models import Filament, Printer, PrinterProfile, Spool
from app.schemas import DemoFarmSeedResponse, HealthResponse
from app.seed.defaults import seed_demo_farm

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse)
def health_check(request: Request, db: Session = Depends(get_db)) -> HealthResponse:
    """Report service status, OrcaSlicer CLI detection, and fleet counts."""
    settings: Settings = request.app.state.settings
    orcaslicer_bin = settings.resolved_orcaslicer_bin

    return HealthResponse(
        status="ok",
        version=__version__,
        orcaslicer_detected=orcaslicer_bin is not None,
        orcaslicer_bin=orcaslicer_bin,
        sliced_output_dir=str(settings.resolved_sliced_output_dir),
        profiles_count=db.scalar(select(func.count(PrinterProfile.id))) or 0,
        printers_count=db.scalar(select(func.count(Printer.id))) or 0,
        filaments_count=db.scalar(select(func.count(Filament.id))) or 0,
        spools_count=db.scalar(select(func.count(Spool.id))) or 0,
    )


@router.post("/seed/demo-farm", response_model=DemoFarmSeedResponse)
def trigger_demo_farm_seed(db: Session = Depends(get_db)) -> DemoFarmSeedResponse:
    """Populate a starter 14-printer farm across all 10 hardware templates when empty."""
    result = seed_demo_farm(db)
    return DemoFarmSeedResponse(**result)

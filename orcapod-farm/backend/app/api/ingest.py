"""OrcaSlicer thin-fork & CLI project ingest endpoints (Milestone 5)."""

from __future__ import annotations

import json
import shutil
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.api.slicer import _get_settings, _load_batch_or_404, _serialize_batch, intent_to_schema
from app.config import detect_orcaslicer_bin
from app.db.database import get_db
from app.db.models import PrinterProfile, Project, SliceBatch, SlicedArtifact
from app.schemas import (
    Extracted3mfIntentRead,
    OrcaSlicerBridgeConfigRead,
    OrcaSlicerIngestResponse,
    ProcessOverridesSchema,
    ProjectRead,
    SliceBatchRead,
)
from app.slicer.categories import ensure_category_saved, get_active_category
from app.slicer.inbox import create_project_from_file
from app.slicer.matcher import evaluate_fleet_capabilities
from app.slicer.project_3mf import extract_3mf_project_intent
from app.slicer.runner import (
    execute_slice_batch,
    format_sliced_filename,
    normalize_category_path,
    request_cancel_batch,
)

router = APIRouter(tags=["ingest"])


@router.get("/ingest/orcaslicer-config", response_model=OrcaSlicerBridgeConfigRead)
def get_orcaslicer_bridge_config(request: Request) -> OrcaSlicerBridgeConfigRead:
    """Return copy-paste configuration for the OrcaPod Thin Fork, CLI sender, and Web UI host."""
    base = str(request.base_url).rstrip("/")
    ingest_url = f"{base}/api/ingest/orcaslicer"
    web_ui_url = base
    if base.endswith(":8000"):
        web_ui_url = f"{base[:-5]}:5173"

    orcaslicer_bin = detect_orcaslicer_bin()
    return OrcaSlicerBridgeConfigRead(
        ingest_url=ingest_url,
        web_ui_url=web_ui_url,
        orcaslicer_detected=orcaslicer_bin is not None,
        orcaslicer_bin=orcaslicer_bin,
        suggested_orcapod_json={
            "orcapod_url": base,
            "auto_slice": True,
            "require_loaded_filament": False,
            "default_material": "PLA",
            "default_nozzle_diameter": 0.4,
        },
        cli_command_example=(
            f"python3 scripts/send_to_orcapod.py --url {base} --auto-slice path/to/model.3mf"
        ),
        print_host_webui_hint=(
            "In stock OrcaSlicer: Printer Settings -> Basic Information -> Host Type: OctoPrint/Mainsail, "
            f"Device UI URL: {web_ui_url} (opens OrcaPod directly inside OrcaSlicer's Device tab)."
        ),
    )


@router.post(
    "/ingest/orcaslicer",
    response_model=OrcaSlicerIngestResponse,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_from_orcaslicer(
    request: Request,
    file: UploadFile = File(...),
    name: str | None = Form(default=None),
    material: str | None = Form(default=None),
    nozzle_diameter: float | None = Form(default=None),
    color_count: int | None = Form(default=None),
    layer_height: float | None = Form(default=None),
    wall_loops: int | None = Form(default=None),
    infill_percent: int | None = Form(default=None),
    infill_pattern: str | None = Form(default=None),
    supports_enabled: bool | None = Form(default=None),
    brim_enabled: bool | None = Form(default=None),
    preserve_all_settings: bool | None = Form(default=None),
    category: str | None = Form(default=None),
    require_loaded_filament: bool = Form(default=False),
    auto_slice: bool = Form(default=True),
    wait: bool = Form(default=False),
    db: Session = Depends(get_db),
) -> OrcaSlicerIngestResponse:
    """Ingest a .3mf or .stl directly from OrcaSlicer (thin fork or CLI) and optionally trigger fleet slicing."""
    settings = _get_settings(request)
    filename = file.filename or "orcaslicer_project.3mf"
    suffix = Path(filename).suffix.lower()
    if suffix not in {".stl", ".3mf"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file format '{suffix}'. Send a .3mf or .stl project.",
        )

    applied_category = (
        normalize_category_path(category)
        if category is not None
        else get_active_category(db)
    )

    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        shutil.copyfileobj(file.file, tmp)
        tmp_path = Path(tmp.name)

    try:
        project = create_project_from_file(
            db=db,
            settings=settings,
            temp_or_source_path=tmp_path,
            original_filename=filename,
            project_name=name,
            origin_source="orcaslicer_fork",
            category=applied_category,
        )
        if applied_category:
            ensure_category_saved(db, applied_category)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    finally:
        tmp_path.unlink(missing_ok=True)

    intent = extract_3mf_project_intent(Path(project.source_path))
    intent_schema = intent_to_schema(intent)

    applied_material = (material or intent.material or "PLA").strip().upper()
    applied_nozzle = nozzle_diameter or intent.nozzle_diameter or 0.4
    applied_colors = color_count or intent.color_count or 1

    has_manual_override = any(
        v is not None
        for v in (
            material,
            layer_height,
            wall_loops,
            infill_percent,
            infill_pattern,
            supports_enabled,
            brim_enabled,
        )
    )
    use_verbatim_3mf = intent.has_project_settings and (
        preserve_all_settings if preserve_all_settings is not None else not has_manual_override
    )

    applied_overrides = ProcessOverridesSchema(
        layer_height=layer_height if layer_height is not None else (intent.layer_height or 0.20),
        wall_loops=wall_loops if wall_loops is not None else (intent.wall_loops or 3),
        infill_percent=infill_percent if infill_percent is not None else (intent.infill_percent if intent.infill_percent is not None else 15),
        infill_pattern=infill_pattern or intent.infill_pattern or "gyroid",
        supports_enabled=supports_enabled if supports_enabled is not None else (bool(intent.supports_enabled) if intent.supports_enabled is not None else False),
        brim_enabled=brim_enabled if brim_enabled is not None else (bool(intent.brim_enabled) if intent.brim_enabled is not None else False),
        preserve_3mf_settings=use_verbatim_3mf,
    )

    preview = evaluate_fleet_capabilities(
        db=db,
        project=project,
        material=applied_material,
        nozzle_diameter=applied_nozzle,
        color_count=applied_colors,
        require_loaded_filament=require_loaded_filament,
        min_nozzle_temp_override=intent.nozzle_temperature if use_verbatim_3mf else None,
        min_bed_temp_override=intent.bed_temperature if use_verbatim_3mf else None,
        min_chamber_temp_override=intent.chamber_temperature if use_verbatim_3mf else None,
    )
    capable_printers = [item.printer for item in preview.results if item.capable]
    capable_names = [p.name for p in capable_printers]

    batch_read: SliceBatchRead | None = None
    if auto_slice and capable_printers:
        active_same_name = list(
            db.scalars(
                select(SliceBatch)
                .join(Project, SliceBatch.project_id == Project.id)
                .options(joinedload(SliceBatch.artifacts))
                .where(
                    Project.name == project.name,
                    SliceBatch.status.in_(("queued", "running")),
                )
            )
            .unique()
            .all()
        )
        now = datetime.now(timezone.utc)
        for old_batch in active_same_name:
            request_cancel_batch(old_batch.id)
            old_batch.status = "cancelled"
            old_batch.error_message = "Superseded by newer slice"
            old_batch.completed_at = now
            for old_art in old_batch.artifacts:
                if old_art.status == "queued":
                    old_art.status = "cancelled"
        if active_same_name:
            db.flush()

        batch = SliceBatch(
            project_id=project.id,
            filament_id=None,
            target_material=applied_material,
            nozzle_diameter=applied_nozzle,
            color_count=applied_colors,
            process_overrides_json=applied_overrides.model_dump_json(),
            selected_printer_ids_json=json.dumps([p.id for p in capable_printers]),
            category=applied_category,
            status="queued",
        )
        db.add(batch)
        db.flush()

        seen_targets: dict[tuple[str, float], PrinterProfile] = {}
        for printer in capable_printers:
            key = (printer.profile.slug, round(printer.nozzle_diameter, 2))
            if key not in seen_targets:
                seen_targets[key] = printer.profile

        object_stem = Path(project.name).stem
        for (_profile_slug, nozzle), profile in seen_targets.items():
            ext = profile.output_format
            art_filename = format_sliced_filename(
                object_name=object_stem,
                printer_model=profile.name,
                material=applied_material,
                output_format=ext,
            )
            db.add(
                SlicedArtifact(
                    batch_id=batch.id,
                    printer_profile_id=profile.id,
                    nozzle_diameter=nozzle,
                    output_format=ext,
                    artifact_filename=art_filename,
                    vault_path="",
                    status="queued",
                )
            )
        db.commit()

        session_factory = request.app.state.session_factory
        cli_runner = getattr(request.app.state, "cli_runner_override", None)

        if wait:
            execute_slice_batch(
                batch.id,
                session_factory,
                settings,
                cli_runner=cli_runner,
                app_state=request.app.state,
            )
        else:
            thread = threading.Thread(
                target=execute_slice_batch,
                args=(batch.id, session_factory, settings, cli_runner, request.app.state),
                daemon=True,
                name=f"orcapod-ingest-slice-{batch.id}",
            )
            thread.start()

        db.expire_all()
        batch_loaded = _load_batch_or_404(db, batch.id)
        batch_read = _serialize_batch(db, batch_loaded)
        cat_note = f" [Category: {applied_category}]" if applied_category else ""
        message = (
            f"Ingested '{project.name}' ({applied_material}, {applied_nozzle}mm){cat_note} and queued "
            f"fleet slice batch #{batch.id} for {len(capable_printers)} capable printer(s)."
        )
    elif auto_slice:
        message = (
            f"Ingested '{project.name}' ({applied_material}, {applied_nozzle}mm), "
            "but 0 registered printers matched the capability filter."
        )
    else:
        message = f"Staged '{project.name}' ({applied_material}, {applied_nozzle}mm) in OrcaPod."

    project_read = ProjectRead.model_validate(project)
    project_read.detected_intent = intent_schema

    return OrcaSlicerIngestResponse(
        project=project_read,
        detected_intent=intent_schema,
        applied_material=applied_material,
        applied_nozzle_diameter=applied_nozzle,
        applied_color_count=applied_colors,
        applied_overrides=applied_overrides,
        capable_printer_count=len(capable_printers),
        capable_printer_names=capable_names,
        applied_category=applied_category,
        batch=batch_read,
        message=message,
    )

"""Projects, capability matching, headless slicing, artifact download, and staged files endpoints."""

from __future__ import annotations

import json
import shutil
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.config import Settings
from app.db.database import get_db
from app.db.models import (
    Printer,
    PrinterFile,
    PrinterProfile,
    PrinterSlot,
    Project,
    SliceBatch,
    SlicedArtifact,
    Spool,
)
from app.schemas import (
    ActiveCategoryRequest,
    ArtifactSettingsInspectionRead,
    BatchCategoryUpdate,
    CapabilityPreviewRequest,
    CapabilityPreviewResponse,
    CategoryCreateRequest,
    CategoryLibraryResponse,
    Extracted3mfIntentRead,
    InboxScanResponse,
    MaterialRequirementsRead,
    PrinterCapabilityItem,
    ProcessOverridesSchema,
    ProjectCategoryUpdate,
    ProjectRead,
    ProjectSettingsRead,
    SettingComparisonItem,
    SliceBatchCreateRequest,
    SliceBatchRead,
    SlicedArtifactRead,
    StagedPrinterFileRead,
)
from app.slicer.categories import (
    delete_saved_category,
    ensure_category_saved,
    get_active_category,
    list_all_categories,
    set_active_category,
)
from app.slicer.inbox import create_project_from_file, scan_inbox_directory
from app.slicer.matcher import evaluate_fleet_capabilities
from app.slicer.project_3mf import (
    Extracted3mfIntent,
    compare_source_and_artifact_settings,
    extract_3mf_project_intent,
    extract_raw_settings_from_file,
    format_setting_value,
)
from app.slicer.runner import (
    execute_slice_batch,
    format_relative_output_path,
    format_sliced_filename,
    move_batch_organized_files,
    normalize_category_path,
    request_cancel_batch,
)

router = APIRouter(tags=["slicer"])


def intent_to_schema(intent: Extracted3mfIntent) -> Extracted3mfIntentRead:
    """Convert extracted .3mf intent metadata into its API schema."""
    return Extracted3mfIntentRead(
        is_3mf=intent.is_3mf,
        has_project_settings=intent.has_project_settings,
        material=intent.material,
        nozzle_diameter=intent.nozzle_diameter,
        layer_height=intent.layer_height,
        wall_loops=intent.wall_loops,
        infill_percent=intent.infill_percent,
        infill_pattern=intent.infill_pattern,
        supports_enabled=intent.supports_enabled,
        brim_enabled=intent.brim_enabled,
        color_count=intent.color_count,
        filament_colors=list(intent.filament_colors),
        source_printer_model=intent.source_printer_model,
        nozzle_temperature=intent.nozzle_temperature,
        bed_temperature=intent.bed_temperature,
        chamber_temperature=intent.chamber_temperature,
        filament_profile_name=intent.filament_profile_name,
        process_profile_name=intent.process_profile_name,
        initial_layer_height=intent.initial_layer_height,
        top_shell_layers=intent.top_shell_layers,
        bottom_shell_layers=intent.bottom_shell_layers,
        support_type=intent.support_type,
        brim_type=intent.brim_type,
        brim_width=intent.brim_width,
        outer_wall_speed=intent.outer_wall_speed,
        inner_wall_speed=intent.inner_wall_speed,
        sparse_infill_speed=intent.sparse_infill_speed,
        fan_min_speed=intent.fan_min_speed,
        fan_max_speed=intent.fan_max_speed,
        curr_bed_type=intent.curr_bed_type,
        nozzle_temperature_initial_layer=intent.nozzle_temperature_initial_layer,
        bed_temperature_initial_layer=intent.bed_temperature_initial_layer,
        retraction_length=intent.retraction_length,
        flow_ratio=intent.flow_ratio,
        config_keys_found=intent.config_keys_found,
    )


def _get_settings(request: Request) -> Settings:
    return request.app.state.settings


def _printer_has_material(printer: Printer, target_material: str | None, filament_id: int | None) -> bool:
    if not target_material and filament_id is None:
        return True
    target_lower = (target_material or "").strip().lower()
    for slot in printer.slots:
        if slot.spool is None:
            continue
        if filament_id is not None and slot.spool.filament_id == filament_id:
            return True
        if target_lower and slot.spool.filament.material.strip().lower() == target_lower:
            return True
    return False


def _serialize_staged_file(pf: PrinterFile) -> StagedPrinterFileRead:
    artifact = pf.artifact
    batch = artifact.batch if artifact else None
    target_material = batch.target_material if batch else None
    filament_id = batch.filament_id if batch else None
    printer = pf.printer

    return StagedPrinterFileRead(
        id=pf.id,
        printer_id=pf.printer_id,
        printer_name=printer.name,
        adapter_type=printer.adapter_type,
        printer_bed_clear=printer.bed_clear,
        artifact_id=pf.artifact_id,
        artifact_filename=artifact.artifact_filename if artifact else Path(pf.remote_path).name,
        target_material=target_material,
        category=batch.category if batch else None,
        remote_path=pf.remote_path,
        file_size_bytes=pf.file_size_bytes,
        upload_status=pf.upload_status,
        verified_on_printer=pf.verified_on_printer,
        estimated_seconds=artifact.estimated_seconds if artifact else None,
        filament_grams=artifact.filament_grams if artifact else None,
        filament_matches=_printer_has_material(printer, target_material, filament_id),
        uploaded_at=pf.uploaded_at,
    )


def _serialize_batch(db: Session, batch: SliceBatch) -> SliceBatchRead:
    overrides_dict: dict = {}
    if batch.process_overrides_json:
        try:
            overrides_dict = json.loads(batch.process_overrides_json)
        except json.JSONDecodeError:
            overrides_dict = {}

    selected_printers: list[Printer] = []
    if batch.selected_printer_ids_json:
        try:
            selected_ids = json.loads(batch.selected_printer_ids_json)
        except json.JSONDecodeError:
            selected_ids = []
        if selected_ids:
            selected_printers = list(
                db.scalars(
                    select(Printer)
                    .options(joinedload(Printer.profile))
                    .where(Printer.id.in_(selected_ids))
                    .order_by(Printer.id)
                )
                .unique()
                .all()
            )

    artifacts_read = [
        SlicedArtifactRead(
            id=art.id,
            batch_id=art.batch_id,
            printer_profile_id=art.printer_profile_id,
            profile_slug=art.printer_profile.slug,
            profile_name=art.printer_profile.name,
            nozzle_diameter=art.nozzle_diameter,
            output_format=art.output_format,
            artifact_filename=art.artifact_filename,
            has_thumbnail=bool(art.thumbnail_path and Path(art.thumbnail_path).exists()),
            estimated_seconds=art.estimated_seconds,
            filament_grams=art.filament_grams,
            file_size_bytes=art.file_size_bytes,
            status=art.status,
            error_message=art.error_message,
            slice_duration_ms=art.slice_duration_ms,
            created_at=art.created_at,
            target_printer_names=[
                p.name
                for p in selected_printers
                if p.profile.slug == art.printer_profile.slug
                and abs(p.nozzle_diameter - art.nozzle_diameter) <= 0.01
            ],
            relative_output_path=(
                format_relative_output_path(
                    art.printer_profile.name,
                    batch.category,
                    art.artifact_filename,
                )
                if art.artifact_filename
                else None
            ),
        )
        for art in sorted(batch.artifacts, key=lambda a: a.id)
    ]

    artifact_ids = [a.id for a in batch.artifacts]
    staged_files: list[StagedPrinterFileRead] = []
    if artifact_ids:
        pf_rows = list(
            db.scalars(
                select(PrinterFile)
                .options(
                    joinedload(PrinterFile.printer)
                    .joinedload(Printer.slots)
                    .joinedload(PrinterSlot.spool)
                    .joinedload(Spool.filament),
                    joinedload(PrinterFile.artifact).joinedload(SlicedArtifact.batch),
                )
                .where(PrinterFile.artifact_id.in_(artifact_ids))
                .order_by(PrinterFile.id)
            )
            .unique()
            .all()
        )
        staged_files = [_serialize_staged_file(pf) for pf in pf_rows]

    source_intent_read: Extracted3mfIntentRead | None = None
    src_path = Path(batch.project.source_path)
    if src_path.suffix.lower() == ".3mf" and src_path.is_file():
        source_intent_read = intent_to_schema(extract_3mf_project_intent(src_path))

    return SliceBatchRead(
        id=batch.id,
        project_id=batch.project_id,
        project_name=batch.project.name,
        filament_id=batch.filament_id,
        target_material=batch.target_material,
        nozzle_diameter=batch.nozzle_diameter,
        color_count=batch.color_count,
        category=batch.category,
        overrides=ProcessOverridesSchema(**overrides_dict),
        status=batch.status,
        error_message=batch.error_message,
        created_at=batch.created_at,
        completed_at=batch.completed_at,
        source_intent=source_intent_read,
        artifacts=artifacts_read,
        staged_files=staged_files,
    )


def _load_batch_or_404(db: Session, batch_id: int) -> SliceBatch:
    batch = (
        db.scalars(
            select(SliceBatch)
            .options(
                joinedload(SliceBatch.project),
                joinedload(SliceBatch.artifacts).joinedload(SlicedArtifact.printer_profile),
            )
            .where(SliceBatch.id == batch_id)
        )
        .unique()
        .one_or_none()
    )
    if batch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Slice batch not found.")
    return batch


# --- Projects & Inbox ---


@router.get("/projects", response_model=list[ProjectRead])
def list_projects(db: Session = Depends(get_db)) -> list[ProjectRead]:
    """List uploaded and inbox-imported 3D model projects newest first, with .3mf intent."""
    rows = list(db.scalars(select(Project).order_by(Project.created_at.desc(), Project.id.desc())).all())
    result: list[ProjectRead] = []
    for project in rows:
        item = ProjectRead.model_validate(project)
        src_path = Path(project.source_path)
        if src_path.suffix.lower() == ".3mf" and src_path.is_file():
            item.detected_intent = intent_to_schema(extract_3mf_project_intent(src_path))
        result.append(item)
    return result


@router.get("/projects/{project_id}/settings", response_model=ProjectSettingsRead)
def get_project_settings(project_id: int, db: Session = Depends(get_db)) -> ProjectSettingsRead:
    """Return full extracted OrcaSlicer settings embedded in a stored .3mf project."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    src_path = Path(project.source_path)
    intent = extract_3mf_project_intent(src_path)
    raw = extract_raw_settings_from_file(src_path)
    formatted_raw = {
        k: format_setting_value(v)
        for k, v in sorted(raw.items())
        if format_setting_value(v) != ""
    }
    return ProjectSettingsRead(
        project_id=project.id,
        project_name=project.name,
        source_filename=project.source_filename,
        detected_intent=intent_to_schema(intent),
        raw_settings=formatted_raw,
    )


@router.post("/projects/upload", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
async def upload_project(
    request: Request,
    file: UploadFile = File(...),
    name: str | None = Form(default=None),
    category: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> ProjectRead:
    """Upload a .stl or .3mf file, inspect its geometry, and create a Project."""
    settings = _get_settings(request)
    filename = file.filename or "model.stl"
    suffix = Path(filename).suffix.lower()
    if suffix not in {".stl", ".3mf"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file format '{suffix}'. Upload a .stl or .3mf file.",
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
            origin_source="upload",
            category=category,
        )
        if project.category:
            ensure_category_saved(db, project.category)
        intent = extract_3mf_project_intent(Path(project.source_path))
        payload = ProjectRead.model_validate(project)
        payload.detected_intent = intent_to_schema(intent)
        return payload
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    finally:
        tmp_path.unlink(missing_ok=True)


@router.post("/projects/scan-inbox", response_model=InboxScanResponse)
def scan_inbox(request: Request, db: Session = Depends(get_db)) -> InboxScanResponse:
    """Scan /data/inbox for new .stl/.3mf files and import them into Projects."""
    settings = _get_settings(request)
    imported, errors = scan_inbox_directory(db, settings)
    return InboxScanResponse(
        imported_count=len(imported),
        imported_projects=imported,  # type: ignore[arg-type]
        errors=errors,
    )


@router.delete("/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: int, db: Session = Depends(get_db)) -> Response:
    """Delete a project, its stored source mesh, and associated slice batches."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")

    source_path = Path(project.source_path)
    db.delete(project)
    db.commit()
    source_path.unlink(missing_ok=True)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Capability Matching ---


@router.post("/slice/preview", response_model=CapabilityPreviewResponse)
def preview_capabilities(
    payload: CapabilityPreviewRequest, db: Session = Depends(get_db)
) -> CapabilityPreviewResponse:
    """Evaluate all printers against project geometry, material, nozzle, and multi-color intent."""
    project = db.get(Project, payload.project_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")

    preview = evaluate_fleet_capabilities(
        db=db,
        project=project,
        material=payload.material,
        nozzle_diameter=payload.nozzle_diameter,
        filament_id=payload.filament_id,
        color_count=payload.color_count,
        require_loaded_filament=payload.require_loaded_filament,
    )
    req = preview.material_requirements

    return CapabilityPreviewResponse(
        project=project,  # type: ignore[arg-type]
        material_requirements=MaterialRequirementsRead(
            material=req.material,
            filament_id=req.filament_id,
            filament_name=req.filament_name,
            requires_enclosure=req.requires_enclosure,
            requires_heated_chamber=req.requires_heated_chamber,
            requires_hardened_nozzle=req.requires_hardened_nozzle,
            min_nozzle_temp=req.min_nozzle_temp,
            min_bed_temp=req.min_bed_temp,
            min_chamber_temp=req.min_chamber_temp,
        ),
        matched_count=preview.matched_count,
        skipped_count=preview.skipped_count,
        unique_profiles_count=preview.unique_profiles_count,
        printers=[
            PrinterCapabilityItem(
                printer_id=item.printer.id,
                printer_name=item.printer.name,
                profile_id=item.printer.profile_id,
                profile_slug=item.printer.profile.slug,
                profile_name=item.printer.profile.name,
                adapter_type=item.printer.adapter_type,
                bed_shape=item.printer.profile.bed_shape,  # type: ignore[arg-type]
                bed_x=item.printer.profile.bed_x,
                bed_y=item.printer.profile.bed_y,
                bed_z=item.printer.profile.bed_z,
                bed_diameter=item.printer.profile.bed_diameter,
                nozzle_diameter=item.printer.nozzle_diameter,
                hardened_nozzle=item.printer.hardened_nozzle,
                enclosed=item.printer.profile.enclosed,
                heated_chamber=item.printer.profile.heated_chamber,
                slot_count=item.printer.slot_count,
                output_format=item.printer.profile.output_format,
                capable=item.capable,
                reasons=item.reasons,
                needs_rotation=item.needs_rotation,
                filament_loaded=item.filament_loaded,
                dedup_group_key=item.dedup_group_key,
            )
            for item in preview.results
        ],
    )


# --- Slice Batches & Artifacts ---


@router.post("/slice/batches", response_model=SliceBatchRead, status_code=status.HTTP_201_CREATED)
def create_slice_batch(
    payload: SliceBatchCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> SliceBatchRead:
    """Create a deduplicated multi-printer slice batch and execute headless OrcaSlicer workers."""
    project = db.get(Project, payload.project_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")

    preview = evaluate_fleet_capabilities(
        db=db,
        project=project,
        material=payload.material,
        nozzle_diameter=payload.nozzle_diameter,
        filament_id=payload.filament_id,
        color_count=payload.color_count,
        require_loaded_filament=payload.require_loaded_filament,
    )

    if payload.printer_ids is not None:
        wanted = set(payload.printer_ids)
        selected_printers = [r.printer for r in preview.results if r.printer.id in wanted]
        if not selected_printers:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="None of the requested printer_ids exist.",
            )
    else:
        selected_printers = [r.printer for r in preview.results if r.capable]
        if not selected_printers:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No capable printers matched this model and material intent.",
            )

    resolved_category = (
        normalize_category_path(payload.category)
        if payload.category is not None
        else normalize_category_path(project.category)
    )
    if resolved_category:
        project.category = resolved_category

    batch = SliceBatch(
        project_id=project.id,
        filament_id=payload.filament_id,
        target_material=payload.material.strip(),
        nozzle_diameter=payload.nozzle_diameter,
        color_count=payload.color_count,
        process_overrides_json=payload.overrides.model_dump_json(),
        selected_printer_ids_json=json.dumps([p.id for p in selected_printers]),
        category=resolved_category,
        status="queued",
    )
    db.add(batch)
    db.flush()

    # Deduplicate selected printers by (profile.slug, nozzle_diameter)
    seen_targets: dict[tuple[str, float], PrinterProfile] = {}
    for p in selected_printers:
        key = (p.profile.slug, round(p.nozzle_diameter, 2))
        if key not in seen_targets:
            seen_targets[key] = p.profile

    object_stem = Path(project.name).stem
    for (_profile_slug, nozzle), profile in seen_targets.items():
        ext = profile.output_format
        filename = format_sliced_filename(
            object_name=object_stem,
            printer_model=profile.name,
            material=payload.material,
            output_format=ext,
        )
        db.add(
            SlicedArtifact(
                batch_id=batch.id,
                printer_profile_id=profile.id,
                nozzle_diameter=nozzle,
                output_format=ext,
                artifact_filename=filename,
                vault_path="",
                status="queued",
            )
        )

    db.commit()
    if resolved_category:
        ensure_category_saved(db, resolved_category)

    settings: Settings = request.app.state.settings
    session_factory = request.app.state.session_factory
    cli_runner = getattr(request.app.state, "cli_runner_override", None)

    if payload.run_sync:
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
        )
        thread.start()

    db.expire_all()
    loaded = _load_batch_or_404(db, batch.id)
    return _serialize_batch(db, loaded)


@router.get("/slice/batches", response_model=list[SliceBatchRead])
def list_slice_batches(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[SliceBatchRead]:
    """List recent slice batches with deduplicated artifacts and staged printer files."""
    batches = list(
        db.scalars(
            select(SliceBatch)
            .options(
                joinedload(SliceBatch.project),
                joinedload(SliceBatch.artifacts).joinedload(SlicedArtifact.printer_profile),
            )
            .order_by(SliceBatch.created_at.desc(), SliceBatch.id.desc())
            .limit(limit)
        )
        .unique()
        .all()
    )
    return [_serialize_batch(db, b) for b in batches]


@router.get("/slice/batches/{batch_id}", response_model=SliceBatchRead)
def get_slice_batch(batch_id: int, db: Session = Depends(get_db)) -> SliceBatchRead:
    """Fetch a single slice batch and its artifact/staging progress."""
    batch = _load_batch_or_404(db, batch_id)
    return _serialize_batch(db, batch)


@router.post("/slice/batches/{batch_id}/cancel", response_model=SliceBatchRead)
def cancel_slice_batch(batch_id: int, db: Session = Depends(get_db)) -> SliceBatchRead:
    """Cancel an active or queued slice batch so remaining targets do not execute."""
    batch = _load_batch_or_404(db, batch_id)
    if batch.status in ("queued", "running"):
        request_cancel_batch(batch_id)
        batch.status = "cancelled"
        batch.error_message = batch.error_message or "Cancelled by user."
        batch.completed_at = datetime.now(timezone.utc)
        for art in batch.artifacts:
            if art.status == "queued":
                art.status = "cancelled"
        db.commit()
    db.expire_all()
    return _serialize_batch(db, _load_batch_or_404(db, batch_id))


@router.get("/slice/artifacts/{artifact_id}/download")
def download_artifact(artifact_id: int, db: Session = Depends(get_db)) -> FileResponse:
    """Download a sliced .gcode or .gcode.3mf artifact from the vault."""
    artifact = db.get(SlicedArtifact, artifact_id)
    if not artifact or artifact.status != "ready" or not artifact.vault_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sliced artifact not ready.")
    path = Path(artifact.vault_path)
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact file missing on disk.")
    return FileResponse(
        path=path,
        filename=artifact.artifact_filename or path.name,
        media_type="application/octet-stream",
    )


@router.get("/slice/artifacts/{artifact_id}/thumbnail")
def get_artifact_thumbnail(artifact_id: int, db: Session = Depends(get_db)) -> FileResponse:
    """Serve the rendered PNG plate thumbnail extracted from OrcaSlicer output."""
    artifact = db.get(SlicedArtifact, artifact_id)
    if not artifact or not artifact.thumbnail_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Thumbnail not found.")
    path = Path(artifact.thumbnail_path)
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Thumbnail file missing.")
    return FileResponse(path=path, media_type="image/png")


@router.get("/slice/artifacts/{artifact_id}/settings", response_model=ArtifactSettingsInspectionRead)
def inspect_artifact_settings(
    artifact_id: int, db: Session = Depends(get_db)
) -> ArtifactSettingsInspectionRead:
    """Compare source slicer settings (.3mf) against the actual sliced artifact output."""
    artifact = (
        db.scalars(
            select(SlicedArtifact)
            .options(
                joinedload(SlicedArtifact.printer_profile),
                joinedload(SlicedArtifact.batch).joinedload(SliceBatch.project),
            )
            .where(SlicedArtifact.id == artifact_id)
        )
        .unique()
        .one_or_none()
    )
    if not artifact or artifact.status != "ready" or not artifact.vault_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sliced artifact not ready.")
    artifact_path = Path(artifact.vault_path)
    if not artifact_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact file missing on disk.")

    batch = artifact.batch
    source_path = Path(batch.project.source_path)
    preserve_flag = False
    if batch.process_overrides_json:
        try:
            preserve_flag = bool(json.loads(batch.process_overrides_json).get("preserve_3mf_settings", False))
        except json.JSONDecodeError:
            preserve_flag = False

    diff = compare_source_and_artifact_settings(source_path, artifact_path)
    return ArtifactSettingsInspectionRead(
        artifact_id=artifact.id,
        profile_name=artifact.printer_profile.name,
        profile_slug=artifact.printer_profile.slug,
        output_format=artifact.output_format,
        artifact_filename=artifact.artifact_filename,
        preserve_3mf_settings=preserve_flag,
        source_printer_model=diff["source_printer_model"],
        target_printer_model=diff["target_printer_model"],
        target_gcode_flavor=diff["target_gcode_flavor"],
        target_nozzle_diameter=diff["target_nozzle_diameter"],
        source_keys_count=diff["source_keys_count"],
        artifact_keys_count=diff["artifact_keys_count"],
        matched_count=diff["matched_count"],
        compared_count=diff["compared_count"],
        comparisons=[SettingComparisonItem(**c) for c in diff["comparisons"]],
        raw_artifact_settings=diff["raw_artifact_settings"],
    )


# --- Output Categories & Re-categorization ---


def _build_category_library(db: Session, settings: Settings) -> CategoryLibraryResponse:
    return CategoryLibraryResponse(
        active_category=get_active_category(db),
        categories=list_all_categories(db, settings),
        sliced_output_dir=str(settings.resolved_sliced_output_dir),
    )


@router.get("/categories", response_model=CategoryLibraryResponse)
def get_categories(request: Request, db: Session = Depends(get_db)) -> CategoryLibraryResponse:
    """List saved/discovered output categories and the currently active default category."""
    return _build_category_library(db, _get_settings(request))


@router.put("/categories/active", response_model=CategoryLibraryResponse)
def update_active_category(
    payload: ActiveCategoryRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> CategoryLibraryResponse:
    """Set or clear the active default output category used for new auto-sliced plates."""
    set_active_category(db, payload.category)
    return _build_category_library(db, _get_settings(request))


@router.post(
    "/categories",
    response_model=CategoryLibraryResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_category(
    payload: CategoryCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> CategoryLibraryResponse:
    """Save a reusable category folder name (and optionally make it active)."""
    norm = normalize_category_path(payload.name)
    if not norm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Category name cannot be empty or contain only invalid path characters.",
        )
    if payload.set_active:
        set_active_category(db, norm)
    else:
        ensure_category_saved(db, norm)
    return _build_category_library(db, _get_settings(request))


@router.delete("/categories", response_model=CategoryLibraryResponse)
def remove_category(
    request: Request,
    name: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
) -> CategoryLibraryResponse:
    """Remove a category from the saved quick-pick list without deleting any sliced files."""
    delete_saved_category(db, name)
    return _build_category_library(db, _get_settings(request))


@router.patch("/projects/{project_id}/category", response_model=ProjectRead)
def update_project_category(
    project_id: int,
    payload: ProjectCategoryUpdate,
    db: Session = Depends(get_db),
) -> ProjectRead:
    """Assign or clear a project's category label."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    norm = normalize_category_path(payload.category)
    project.category = norm
    db.commit()
    if norm:
        ensure_category_saved(db, norm)
    db.refresh(project)
    res = ProjectRead.model_validate(project)
    src_path = Path(project.source_path)
    if src_path.suffix.lower() == ".3mf" and src_path.is_file():
        res.detected_intent = intent_to_schema(extract_3mf_project_intent(src_path))
    return res


@router.patch("/slice/batches/{batch_id}/category", response_model=SliceBatchRead)
def update_batch_category(
    batch_id: int,
    payload: BatchCategoryUpdate,
    request: Request,
    db: Session = Depends(get_db),
) -> SliceBatchRead:
    """Re-categorize a slice batch and move its ready organized files on disk."""
    batch = _load_batch_or_404(db, batch_id)
    settings = _get_settings(request)
    old_category = normalize_category_path(batch.category)
    new_category = normalize_category_path(payload.category)

    move_batch_organized_files(settings, batch, old_category, new_category)

    batch.category = new_category
    if batch.project is not None:
        batch.project.category = new_category
    db.commit()
    if new_category:
        ensure_category_saved(db, new_category)

    db.expire_all()
    return _serialize_batch(db, _load_batch_or_404(db, batch_id))


# --- Staged Local Printer Files ---


@router.get("/files", response_model=list[StagedPrinterFileRead])
def list_staged_files(
    printer_id: int | None = Query(default=None),
    category: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[StagedPrinterFileRead]:
    """List staged files across the farm enriched with Matrix filament-match & bed-clear flags."""
    stmt = (
        select(PrinterFile)
        .options(
            joinedload(PrinterFile.printer)
            .joinedload(Printer.slots)
            .joinedload(PrinterSlot.spool)
            .joinedload(Spool.filament),
            joinedload(PrinterFile.artifact).joinedload(SlicedArtifact.batch),
        )
        .order_by(PrinterFile.uploaded_at.desc(), PrinterFile.id.desc())
    )
    if printer_id is not None:
        stmt = stmt.where(PrinterFile.printer_id == printer_id)

    rows = list(db.scalars(stmt).unique().all())
    if category is not None:
        if category == "__uncategorized__":
            rows = [
                pf
                for pf in rows
                if pf.artifact is None
                or pf.artifact.batch is None
                or not normalize_category_path(pf.artifact.batch.category)
            ]
        else:
            target_cat = normalize_category_path(category)
            if target_cat is not None:
                rows = [
                    pf
                    for pf in rows
                    if pf.artifact is not None
                    and pf.artifact.batch is not None
                    and normalize_category_path(pf.artifact.batch.category) == target_cat
                ]
    return [_serialize_staged_file(pf) for pf in rows]

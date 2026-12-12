"""Live monitor, telemetry polling, storage sync, remote start, and print control endpoints."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.adapters.base import AdapterError, PrinterTelemetry, parse_printer_credentials
from app.adapters.cameras import fetch_camera_snapshot, resolve_camera_info
from app.adapters.manager import TelemetryManager, complete_active_print_job
from app.adapters.registry import get_printer_adapter
from app.adapters.snapmaker import SnapmakerAdapter
from app.api.slicer import _serialize_staged_file
from app.config import Settings
from app.db.database import get_db
from app.db.models import (
    Printer,
    PrinterFile,
    PrinterSlot,
    PrintJob,
    SlicedArtifact,
    Spool,
)
from app.schemas import (
    CameraInfoRead,
    MonitorSnapshotResponse,
    MonitorSummary,
    PrinterControlRequest,
    PrinterMonitorCardRead,
    PrinterTelemetryRead,
    PrintJobRead,
    RemoteStartRequest,
    SnapmakerPairResponse,
    StorageSyncResponse,
)

router = APIRouter(tags=["operations"])


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _get_settings(request: Request) -> Settings:
    return request.app.state.settings


def _get_telemetry_manager(request: Request) -> TelemetryManager:
    return request.app.state.telemetry_manager


def _load_printer_full(db: Session, printer_id: int) -> Printer:
    printer = (
        db.scalars(
            select(Printer)
            .options(
                joinedload(Printer.profile),
                joinedload(Printer.slots).joinedload(PrinterSlot.spool).joinedload(Spool.filament),
            )
            .where(Printer.id == printer_id)
        )
        .unique()
        .one_or_none()
    )
    if printer is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Printer not found.")
    return printer


def _telemetry_to_schema(t: PrinterTelemetry) -> PrinterTelemetryRead:
    return PrinterTelemetryRead(**asdict(t))


def build_monitor_snapshot(
    db: Session, telemetry_manager: TelemetryManager
) -> MonitorSnapshotResponse:
    """Assemble live Fleet Monitor cards and summary counts."""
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

    active_jobs = list(
        db.scalars(
            select(PrintJob)
            .where(PrintJob.status.in_(["printing", "paused"]))
            .order_by(PrintJob.id.desc())
        ).all()
    )
    active_by_printer: dict[int, PrintJob] = {}
    for job in active_jobs:
        if job.printer_id not in active_by_printer:
            active_by_printer[job.printer_id] = job

    cards: list[PrinterMonitorCardRead] = []
    printing = 0
    idle_ready = 0
    needs_clearing = 0
    paused_or_error = 0
    offline = 0

    for printer in printers:
        telemetry = telemetry_manager.get_cached_or_db_telemetry(printer)
        active_job = active_by_printer.get(printer.id)

        eff_state = printer.status if printer.status in ("printing", "paused", "error", "needs_clearing") else telemetry.state
        if not telemetry.online and printer.adapter_type != "manual_sd":
            offline += 1
        elif eff_state == "printing":
            printing += 1
        elif eff_state in ("paused", "error"):
            paused_or_error += 1
        elif not printer.bed_clear or eff_state == "needs_clearing":
            needs_clearing += 1
        else:
            idle_ready += 1

        cards.append(
            PrinterMonitorCardRead(
                printer=printer,  # type: ignore[arg-type]
                telemetry=_telemetry_to_schema(telemetry),
                active_job=active_job,  # type: ignore[arg-type]
            )
        )

    return MonitorSnapshotResponse(
        printers=cards,
        summary=MonitorSummary(
            total=len(printers),
            printing=printing,
            idle_ready=idle_ready,
            needs_clearing=needs_clearing,
            paused_or_error=paused_or_error,
            offline=offline,
        ),
    )


# --- Live Fleet Monitor & WebSocket ---


@router.get("/monitor", response_model=MonitorSnapshotResponse)
def get_monitor(request: Request, db: Session = Depends(get_db)) -> MonitorSnapshotResponse:
    """Return current Fleet Monitor cards, telemetry, and active print jobs."""
    tm = _get_telemetry_manager(request)
    return build_monitor_snapshot(db, tm)


@router.post("/monitor/poll", response_model=MonitorSnapshotResponse)
def poll_monitor_now(request: Request, db: Session = Depends(get_db)) -> MonitorSnapshotResponse:
    """Trigger an immediate concurrent telemetry poll across all enabled printers."""
    tm = _get_telemetry_manager(request)
    tm.poll_once()
    db.expire_all()
    return build_monitor_snapshot(db, tm)


@router.websocket("/ws/monitor")
async def monitor_websocket(websocket: WebSocket) -> None:
    """Stream live MonitorSnapshotResponse payloads to dashboard subscribers."""
    tm: TelemetryManager = websocket.app.state.telemetry_manager
    await websocket.accept()
    await tm.register_ws(websocket)
    try:
        await websocket.send_json(tm.build_snapshot_payload())
        while True:
            msg = await websocket.receive_text()
            if msg.strip().lower() == "poll":
                tm.poll_once()
                await websocket.send_json(tm.build_snapshot_payload())
    except WebSocketDisconnect:
        pass
    finally:
        await tm.unregister_ws(websocket)


# --- Printer Connection Test & Active Print Control ---


@router.post("/printers/{printer_id}/test-connection", response_model=PrinterTelemetryRead)
def test_printer_connection(printer_id: int, request: Request) -> PrinterTelemetryRead:
    """Probe a single printer adapter live, update DB status/AMS trays, and return telemetry."""
    tm = _get_telemetry_manager(request)
    telemetry = tm.poll_printer(printer_id)
    if telemetry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Printer not found.")
    return _telemetry_to_schema(telemetry)


@router.post("/printers/{printer_id}/control", response_model=PrinterMonitorCardRead)
def control_printer(
    printer_id: int,
    payload: PrinterControlRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> PrinterMonitorCardRead:
    """Send pause, resume, cancel, or complete_manual command to a printer."""
    printer = _load_printer_full(db, printer_id)
    settings = _get_settings(request)
    tm = _get_telemetry_manager(request)
    adapter = get_printer_adapter(printer, settings, request.app.state)

    active_job = db.scalar(
        select(PrintJob)
        .where(
            PrintJob.printer_id == printer.id,
            PrintJob.status.in_(["printing", "paused"]),
        )
        .order_by(PrintJob.id.desc())
        .limit(1)
    )

    try:
        if payload.action == "pause":
            adapter.pause()
            printer.status = "paused"
            if active_job is not None:
                active_job.status = "paused"
        elif payload.action == "resume":
            adapter.resume()
            printer.status = "printing"
            if active_job is not None:
                active_job.status = "printing"
        elif payload.action == "cancel":
            adapter.cancel()
            complete_active_print_job(db, printer, active_job, final_status="cancelled")
        elif payload.action == "complete_manual":
            complete_active_print_job(db, printer, active_job, final_status="completed")
    except AdapterError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    db.commit()
    db.expire_all()
    tm.schedule_broadcast()

    refreshed = _load_printer_full(db, printer_id)
    telemetry = tm.get_cached_or_db_telemetry(refreshed)
    latest_active = db.scalar(
        select(PrintJob)
        .where(
            PrintJob.printer_id == printer_id,
            PrintJob.status.in_(["printing", "paused"]),
        )
        .order_by(PrintJob.id.desc())
        .limit(1)
    )
    return PrinterMonitorCardRead(
        printer=refreshed,  # type: ignore[arg-type]
        telemetry=_telemetry_to_schema(telemetry),
        active_job=latest_active,  # type: ignore[arg-type]
    )


# --- Local Storage Staging, Sync, Delete & Remote Start ---


def _load_printer_file_full(db: Session, file_id: int) -> PrinterFile:
    pf = (
        db.scalars(
            select(PrinterFile)
            .options(
                joinedload(PrinterFile.printer).joinedload(Printer.profile),
                joinedload(PrinterFile.printer)
                .joinedload(Printer.slots)
                .joinedload(PrinterSlot.spool)
                .joinedload(Spool.filament),
                joinedload(PrinterFile.artifact).joinedload(SlicedArtifact.batch),
            )
            .where(PrinterFile.id == file_id)
        )
        .unique()
        .one_or_none()
    )
    if pf is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staged file not found.")
    return pf


@router.post("/files/{file_id}/push")
def push_staged_file(
    file_id: int, request: Request, db: Session = Depends(get_db)
):
    """Push a vault-staged artifact to the target printer's local storage without starting."""
    pf = _load_printer_file_full(db, file_id)
    if pf.artifact is None or not pf.artifact.vault_path:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No local vault artifact attached to this file record.",
        )

    vault_path = Path(pf.artifact.vault_path)
    if not vault_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vault artifact file is missing on disk.",
        )

    settings = _get_settings(request)
    adapter = get_printer_adapter(pf.printer, settings, request.app.state)
    try:
        entry = adapter.upload_file(vault_path, pf.remote_path)
    except AdapterError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    pf.remote_path = entry.remote_path
    pf.file_size_bytes = entry.size_bytes or pf.file_size_bytes
    pf.upload_status = "exported_sd" if pf.printer.adapter_type == "manual_sd" else "uploaded"
    pf.verified_on_printer = True
    pf.uploaded_at = _utcnow()
    db.commit()
    db.expire_all()
    return _serialize_staged_file(_load_printer_file_full(db, file_id))


@router.post("/printers/{printer_id}/files/sync", response_model=StorageSyncResponse)
def sync_printer_files(
    printer_id: int, request: Request, db: Session = Depends(get_db)
) -> StorageSyncResponse:
    """List files directly on the printer's storage and reconcile local PrinterFile records."""
    printer = _load_printer_full(db, printer_id)
    settings = _get_settings(request)
    adapter = get_printer_adapter(printer, settings, request.app.state)

    try:
        remote_entries = adapter.list_files()
    except AdapterError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    existing_files = list(
        db.scalars(select(PrinterFile).where(PrinterFile.printer_id == printer.id)).all()
    )
    by_remote_lower = {pf.remote_path.lstrip("/").lower(): pf for pf in existing_files}
    by_name_lower = {Path(pf.remote_path).name.lower(): pf for pf in existing_files}

    imported_count = 0
    verified_count = 0
    expected_status = "exported_sd" if printer.adapter_type == "manual_sd" else "uploaded"

    for entry in remote_entries:
        key_path = entry.remote_path.lstrip("/").lower()
        key_name = entry.filename.lower()
        match = by_remote_lower.get(key_path) or by_name_lower.get(key_name)
        if match is not None:
            match.verified_on_printer = True
            if match.upload_status == "staged_vault":
                match.upload_status = expected_status
            if entry.size_bytes is not None:
                match.file_size_bytes = entry.size_bytes
            verified_count += 1
        else:
            new_pf = PrinterFile(
                printer_id=printer.id,
                artifact_id=None,
                remote_path=entry.remote_path,
                file_size_bytes=entry.size_bytes,
                upload_status="on_printer" if printer.adapter_type != "manual_sd" else "exported_sd",
                verified_on_printer=True,
            )
            db.add(new_pf)
            imported_count += 1

    db.commit()
    db.expire_all()

    refreshed_rows = list(
        db.scalars(
            select(PrinterFile)
            .options(
                joinedload(PrinterFile.printer)
                .joinedload(Printer.slots)
                .joinedload(PrinterSlot.spool)
                .joinedload(Spool.filament),
                joinedload(PrinterFile.artifact).joinedload(SlicedArtifact.batch),
            )
            .where(PrinterFile.printer_id == printer.id)
            .order_by(PrinterFile.uploaded_at.desc(), PrinterFile.id.desc())
        )
        .unique()
        .all()
    )

    return StorageSyncResponse(
        printer_id=printer.id,
        discovered_count=len(remote_entries),
        imported_count=imported_count,
        verified_count=verified_count,
        files=[_serialize_staged_file(pf) for pf in refreshed_rows],
    )


@router.delete("/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_staged_file(
    file_id: int,
    request: Request,
    delete_from_printer: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> Response:
    """Remove a staged file record and optionally delete it from the printer's local storage."""
    pf = _load_printer_file_full(db, file_id)
    if delete_from_printer and pf.verified_on_printer:
        adapter = get_printer_adapter(pf.printer, _get_settings(request), request.app.state)
        try:
            adapter.delete_file(pf.remote_path)
        except AdapterError as exc:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    db.delete(pf)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/files/{file_id}/start", response_model=PrintJobRead)
def remote_start_file(
    file_id: int,
    payload: RemoteStartRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> PrintJob:
    """Run pre-flight safety checks, upload if vault-staged, and start a print remotely."""
    pf = _load_printer_file_full(db, file_id)
    printer = pf.printer

    if not printer.enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Printer '{printer.name}' is disabled.",
        )

    if printer.status in ("printing", "paused"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Printer '{printer.name}' is already {printer.status}.",
        )

    if not printer.bed_clear and not payload.force:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Bed on '{printer.name}' is not marked clear. Confirm bed clear before starting.",
        )

    artifact = pf.artifact
    batch = artifact.batch if artifact else None
    target_material = batch.target_material if batch else None
    target_filament_id = batch.filament_id if batch else None
    est_grams = artifact.filament_grams if artifact else None

    # Resolve target filament slot
    chosen_slot: PrinterSlot | None = None
    if payload.slot_index is not None:
        chosen_slot = next(
            (s for s in printer.slots if s.slot_index == payload.slot_index),
            None,
        )
        if chosen_slot is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Slot {payload.slot_index} does not exist on '{printer.name}'.",
            )
    else:
        if target_filament_id is not None:
            chosen_slot = next(
                (s for s in printer.slots if s.spool and s.spool.filament_id == target_filament_id),
                None,
            )
        if chosen_slot is None and target_material:
            t_low = target_material.strip().lower()
            chosen_slot = next(
                (
                    s
                    for s in printer.slots
                    if s.spool and s.spool.filament.material.strip().lower() == t_low
                ),
                None,
            )
        if chosen_slot is None and printer.slots:
            chosen_slot = printer.slots[0]

    # Check material match & remaining spool weight unless forced
    if not payload.force and target_material:
        loaded_spool = chosen_slot.spool if chosen_slot else None
        if loaded_spool is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"No filament loaded in {chosen_slot.slot_label if chosen_slot else 'printer'}. Load {target_material} or override.",
            )
        if loaded_spool.filament.material.strip().lower() != target_material.strip().lower():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Filament mismatch on {printer.name} ({chosen_slot.slot_label}): "
                    f"file needs {target_material}, loaded {loaded_spool.filament.material}."
                ),
            )
        if est_grams and loaded_spool.remaining_grams < est_grams:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Insufficient filament in {chosen_slot.slot_label}: "
                    f"{loaded_spool.remaining_grams:.1f}g left, print needs {est_grams:.1f}g."
                ),
            )

    settings = _get_settings(request)
    tm = _get_telemetry_manager(request)
    adapter = get_printer_adapter(printer, settings, request.app.state)

    # Auto-upload if file is still only in the vault
    if pf.upload_status == "staged_vault":
        if artifact is None or not artifact.vault_path or not Path(artifact.vault_path).exists():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Vault artifact missing; re-slice before starting.",
            )
        try:
            entry = adapter.upload_file(Path(artifact.vault_path), pf.remote_path)
        except AdapterError as exc:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
        pf.remote_path = entry.remote_path
        pf.upload_status = "exported_sd" if printer.adapter_type == "manual_sd" else "uploaded"
        pf.verified_on_printer = True
        pf.uploaded_at = _utcnow()

    local_vault_path = (
        Path(artifact.vault_path)
        if artifact and artifact.vault_path and Path(artifact.vault_path).exists()
        else None
    )
    try:
        adapter.start_file(
            pf.remote_path,
            slot_index=chosen_slot.slot_index if chosen_slot else None,
            local_vault_path=local_vault_path,
        )
    except AdapterError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    job = PrintJob(
        printer_id=printer.id,
        printer_file_id=pf.id,
        spool_id=chosen_slot.spool_id if chosen_slot else None,
        status="printing",
        started_at=_utcnow(),
        estimated_grams=est_grams,
    )
    printer.status = "printing"
    db.add(job)
    db.commit()
    db.refresh(job)
    tm.schedule_broadcast()
    return job


@router.get("/jobs", response_model=list[PrintJobRead])
def list_print_jobs(
    limit: int = Query(default=30, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[PrintJob]:
    """List recent print job execution records newest first."""
    return list(
        db.scalars(select(PrintJob).order_by(PrintJob.id.desc()).limit(limit)).all()
    )


@router.post("/printers/{printer_id}/snapmaker-pair", response_model=SnapmakerPairResponse)
def pair_snapmaker_printer(
    printer_id: int, request: Request, db: Session = Depends(get_db)
) -> SnapmakerPairResponse:
    """Request or verify touchscreen API token pairing on a Snapmaker Artisan printer."""
    printer = _load_printer_full(db, printer_id)
    if printer.adapter_type != "snapmaker":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Touchscreen pairing is only supported for Snapmaker printers.",
        )

    settings = _get_settings(request)
    adapter = get_printer_adapter(printer, settings, request.app.state)
    if not isinstance(adapter, SnapmakerAdapter):
        adapter = SnapmakerAdapter(printer, settings)

    try:
        token, paired, message = adapter.pair_or_verify_token()
    except AdapterError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    creds = parse_printer_credentials(printer)
    creds["token"] = token
    creds["access_code"] = token
    printer.credentials_json = json.dumps(creds)
    db.commit()

    return SnapmakerPairResponse(
        printer_id=printer.id,
        paired=paired,
        token_saved=bool(token),
        message=message,
    )


@router.get("/printers/{printer_id}/camera", response_model=CameraInfoRead)
def get_printer_camera(
    printer_id: int, request: Request, db: Session = Depends(get_db)
) -> CameraInfoRead:
    """Register camera stream in go2rtc (when online) and return credential-safe playback info."""
    printer = _load_printer_full(db, printer_id)
    settings = _get_settings(request)
    req_host = (request.url.hostname or "localhost").strip()
    go2rtc_transport = getattr(request.app.state, "go2rtc_http_transport", None)
    info = resolve_camera_info(
        printer=printer,
        settings=settings,
        request_host=req_host,
        http_transport=go2rtc_transport,
    )
    return CameraInfoRead(**info)


@router.get("/printers/{printer_id}/camera/snapshot")
def get_printer_camera_snapshot(
    printer_id: int, request: Request, db: Session = Depends(get_db)
) -> Response:
    """Proxy a live JPEG camera snapshot frame from go2rtc or direct HTTP camera URL."""
    printer = _load_printer_full(db, printer_id)
    settings = _get_settings(request)
    go2rtc_transport = getattr(request.app.state, "go2rtc_http_transport", None)
    try:
        jpg_bytes = fetch_camera_snapshot(
            printer=printer,
            settings=settings,
            http_transport=go2rtc_transport,
        )
    except AdapterError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    return Response(content=jpg_bytes, media_type="image/jpeg")

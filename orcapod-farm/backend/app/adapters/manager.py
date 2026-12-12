"""Telemetry manager, AMS slot auto-sync, print-completion lifecycle, and WebSocket hub."""

from __future__ import annotations

import asyncio
import json
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any

from fastapi import WebSocket
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, sessionmaker

from app.adapters.base import DiscoveredSlotTray, PrinterTelemetry, iso_utcnow
from app.adapters.registry import get_printer_adapter
from app.config import Settings
from app.db.models import Filament, Printer, PrinterSlot, PrintJob, Spool


def utcnow() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


def parse_cached_telemetry(printer: Printer) -> PrinterTelemetry:
    """Reconstruct PrinterTelemetry from printer.last_state_json or synthesize baseline."""
    if printer.last_state_json:
        try:
            raw = json.loads(printer.last_state_json)
            if isinstance(raw, dict):
                trays_raw = raw.get("ams_trays") or None
                trays = (
                    [DiscoveredSlotTray(**t) for t in trays_raw if isinstance(t, dict)]
                    if isinstance(trays_raw, list)
                    else None
                )
                return PrinterTelemetry(
                    online=bool(raw.get("online", False)),
                    state=str(raw.get("state", printer.status)),
                    nozzle_temp=raw.get("nozzle_temp"),
                    nozzle_target=raw.get("nozzle_target"),
                    bed_temp=raw.get("bed_temp"),
                    bed_target=raw.get("bed_target"),
                    chamber_temp=raw.get("chamber_temp"),
                    progress_pct=raw.get("progress_pct"),
                    remaining_seconds=raw.get("remaining_seconds"),
                    active_filename=raw.get("active_filename"),
                    ams_trays=trays,
                    message=raw.get("message"),
                    updated_at=str(raw.get("updated_at") or iso_utcnow()),
                )
        except (json.JSONDecodeError, TypeError):
            pass

    is_manual = printer.adapter_type == "manual_sd"
    return PrinterTelemetry(
        online=is_manual,
        state="idle" if printer.bed_clear else "needs_clearing",
        message="Stock Marlin — local SD export folder"
        if is_manual
        else "Waiting for first telemetry poll",
        updated_at=iso_utcnow(),
    )


def sync_ams_trays_to_matrix(
    db: Session, printer: Printer, trays: list[DiscoveredSlotTray]
) -> None:
    """Auto-sync discovered Bambu AMS trays into PrinterSlot, Filament, and Spool tables."""
    slots_by_index = {slot.slot_index: slot for slot in printer.slots}
    sync_source = "ams_auto" if printer.adapter_type == "bambu_lan" else "canvas_auto"

    for tray in trays:
        slot = slots_by_index.get(tray.slot_index)
        if slot is None or not tray.material:
            continue

        material = tray.material.strip()
        raw_hex = (tray.color_hex or "#38BDF8").strip()
        color_hex = raw_hex if raw_hex.startswith("#") else f"#{raw_hex}"
        color_hex = color_hex[:7].upper()

        filament = db.scalar(
            select(Filament).where(
                Filament.material.ilike(material),
                Filament.color_hex.ilike(color_hex),
            )
        )
        if filament is None:
            upper = material.upper()
            filament = Filament(
                material=material,
                brand="Bambu AMS",
                color_name=color_hex,
                color_hex=color_hex,
                requires_enclosure=upper in ("ABS", "ASA", "PC", "PA", "NYLON", "PA-CF"),
                requires_heated_chamber=upper in ("PC", "PA", "NYLON", "PA-CF"),
                requires_hardened_nozzle="-CF" in upper or "-GF" in upper,
                min_nozzle_temp=255 if upper in ("ABS", "ASA") else 235 if upper == "PETG" else 210,
                min_bed_temp=95 if upper in ("ABS", "ASA") else 75 if upper == "PETG" else 55,
            )
            db.add(filament)
            db.flush()

        est_grams = (
            round(max(0.0, min(1000.0, (tray.remain_pct / 100.0) * 1000.0)), 1)
            if tray.remain_pct is not None and tray.remain_pct >= 0
            else None
        )

        # Update existing slot spool if auto-synced or matching material, or match by RFID
        target_spool: Spool | None = None
        if slot.spool is not None and (
            slot.sync_source == sync_source
            or (
                slot.spool.filament.material.strip().lower() == material.lower()
                and (not tray.rfid_uid or slot.spool.rfid_uid in (None, tray.rfid_uid))
            )
        ):
            target_spool = slot.spool
        elif tray.rfid_uid:
            target_spool = db.scalar(select(Spool).where(Spool.rfid_uid == tray.rfid_uid))

        if target_spool is None:
            if slot.spool is not None:
                slot.spool.status = "shelf"
                slot.spool_id = None
                db.flush()
            target_spool = Spool(
                filament_id=filament.id,
                label=f"{printer.name} {slot.slot_label}",
                initial_grams=1000.0,
                remaining_grams=est_grams if est_grams is not None else 1000.0,
                rfid_uid=tray.rfid_uid,
                status="loaded",
            )
            db.add(target_spool)
            db.flush()
            slot.sync_source = sync_source
        else:
            # Clear any other slot pointing to this RFID spool
            other_slot = db.scalar(
                select(PrinterSlot).where(
                    PrinterSlot.spool_id == target_spool.id,
                    PrinterSlot.id != slot.id,
                )
            )
            if other_slot is not None:
                other_slot.spool_id = None
                db.flush()
            if slot.sync_source == sync_source:
                target_spool.filament_id = filament.id
                if est_grams is not None:
                    target_spool.remaining_grams = est_grams
            target_spool.status = "loaded"

        slot.spool_id = target_spool.id


def complete_active_print_job(
    db: Session,
    printer: Printer,
    active_job: PrintJob | None,
    final_status: str = "completed",
) -> None:
    """Finish an active PrintJob, mark bed needing clearing, and deduct filament grams."""
    if active_job is not None:
        active_job.status = final_status
        active_job.finished_at = utcnow()
        if (
            final_status == "completed"
            and active_job.spool_id is not None
            and active_job.estimated_grams
            and active_job.estimated_grams > 0
        ):
            spool = db.get(Spool, active_job.spool_id)
            if spool is not None:
                spool.remaining_grams = round(
                    max(0.0, spool.remaining_grams - float(active_job.estimated_grams)), 2
                )
                if spool.remaining_grams <= 0.0:
                    spool.status = "empty"

    if final_status == "completed":
        printer.bed_clear = False
        printer.status = "needs_clearing"
    elif final_status == "cancelled":
        printer.status = "idle" if printer.bed_clear else "needs_clearing"


def apply_telemetry_update(
    db: Session, printer: Printer, telemetry: PrinterTelemetry
) -> None:
    """Persist live telemetry onto Printer, sync AMS slots, and advance PrintJob lifecycle."""
    printer.last_state_json = json.dumps(asdict(telemetry))
    if telemetry.online:
        printer.last_seen_at = utcnow()

    if telemetry.ams_trays:
        sync_ams_trays_to_matrix(db, printer, telemetry.ams_trays)

    active_job = db.scalar(
        select(PrintJob)
        .where(
            PrintJob.printer_id == printer.id,
            PrintJob.status.in_(["printing", "paused"]),
        )
        .order_by(PrintJob.id.desc())
        .limit(1)
    )

    if telemetry.state == "complete":
        if active_job is not None or printer.status in ("printing", "paused"):
            complete_active_print_job(db, printer, active_job, final_status="completed")
        else:
            printer.status = "idle" if printer.bed_clear else "needs_clearing"
        return

    if telemetry.state == "printing":
        printer.status = "printing"
        if active_job is not None:
            active_job.status = "printing"
    elif telemetry.state == "paused":
        printer.status = "paused"
        if active_job is not None:
            active_job.status = "paused"
    elif telemetry.state == "error":
        printer.status = "error"
        if active_job is not None:
            complete_active_print_job(db, printer, active_job, final_status="failed")
    elif telemetry.state == "offline":
        if printer.adapter_type != "manual_sd":
            printer.status = "offline"
    else:
        printer.status = "idle" if printer.bed_clear else "needs_clearing"


class TelemetryManager:
    """Coordinates periodic printer polling, on-demand status refreshes, and WS broadcasts."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        settings: Settings,
        app_state: Any = None,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.app_state = app_state
        self._lock = threading.Lock()
        self._latest: dict[int, PrinterTelemetry] = {}
        self._ws_clients: set[WebSocket] = set()
        self._ws_lock = asyncio.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None

    def set_event_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def register_ws(self, websocket: WebSocket) -> None:
        async with self._ws_lock:
            self._ws_clients.add(websocket)

    async def unregister_ws(self, websocket: WebSocket) -> None:
        async with self._ws_lock:
            self._ws_clients.discard(websocket)

    def get_cached_or_db_telemetry(self, printer: Printer) -> PrinterTelemetry:
        with self._lock:
            cached = self._latest.get(printer.id)
        if cached is not None:
            return cached
        return parse_cached_telemetry(printer)

    def poll_printer(self, printer_id: int) -> PrinterTelemetry | None:
        """Poll a single printer synchronously, persist its state, and return telemetry."""
        with self.session_factory() as db:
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
                return None

            adapter = get_printer_adapter(printer, self.settings, self.app_state)
            telemetry = adapter.get_status()
            apply_telemetry_update(db, printer, telemetry)
            db.commit()

        with self._lock:
            self._latest[printer_id] = telemetry
        self.schedule_broadcast()
        return telemetry

    def poll_once(self) -> dict[int, PrinterTelemetry]:
        """Poll all enabled printers concurrently and update the database + WS subscribers."""
        with self.session_factory() as db:
            printers = list(
                db.scalars(
                    select(Printer)
                    .options(
                        joinedload(Printer.profile),
                        joinedload(Printer.slots).joinedload(PrinterSlot.spool).joinedload(Spool.filament),
                    )
                    .where(Printer.enabled.is_(True))
                    .order_by(Printer.id)
                )
                .unique()
                .all()
            )
            adapter_pairs = [
                (p.id, get_printer_adapter(p, self.settings, self.app_state)) for p in printers
            ]

        if not adapter_pairs:
            return {}

        polled: dict[int, PrinterTelemetry] = {}
        max_workers = max(1, min(6, len(adapter_pairs)))
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            future_map = {
                pool.submit(adapter.get_status): pid for pid, adapter in adapter_pairs
            }
            for future in as_completed(future_map):
                pid = future_map[future]
                try:
                    polled[pid] = future.result()
                except Exception as exc:  # noqa: BLE001
                    polled[pid] = PrinterTelemetry(
                        online=False,
                        state="offline",
                        message=str(exc),
                        updated_at=iso_utcnow(),
                    )

        with self.session_factory() as db:
            db_printers = {
                p.id: p
                for p in db.scalars(
                    select(Printer)
                    .options(
                        joinedload(Printer.profile),
                        joinedload(Printer.slots).joinedload(PrinterSlot.spool).joinedload(Spool.filament),
                    )
                    .where(Printer.id.in_(list(polled.keys())))
                )
                .unique()
                .all()
            }
            for pid, telemetry in polled.items():
                printer = db_printers.get(pid)
                if printer is not None:
                    apply_telemetry_update(db, printer, telemetry)
            db.commit()

        with self._lock:
            self._latest.update(polled)

        self.schedule_broadcast()
        return polled

    def build_snapshot_payload(self) -> dict[str, Any]:
        """Build a JSON-serializable monitor snapshot for REST and WebSocket delivery."""
        from app.api.operations import build_monitor_snapshot

        with self.session_factory() as db:
            snap = build_monitor_snapshot(db, self)
            return snap.model_dump(mode="json")

    async def broadcast_snapshot(self) -> None:
        async with self._ws_lock:
            clients = list(self._ws_clients)
        if not clients:
            return

        payload = self.build_snapshot_payload()
        stale: list[WebSocket] = []
        for ws in clients:
            try:
                await ws.send_json(payload)
            except Exception:  # noqa: BLE001
                stale.append(ws)
        if stale:
            async with self._ws_lock:
                for ws in stale:
                    self._ws_clients.discard(ws)

    def schedule_broadcast(self) -> None:
        if self._loop is None or self._loop.is_closed():
            return
        if not self._ws_clients:
            return
        try:
            running_loop = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None

        if running_loop is self._loop:
            self._loop.create_task(self.broadcast_snapshot())
        else:
            asyncio.run_coroutine_threadsafe(self.broadcast_snapshot(), self._loop)

    async def run_periodic_loop(self) -> None:
        """Background polling loop running inside FastAPI lifespan."""
        while True:
            try:
                await asyncio.to_thread(self.poll_once)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                pass
            await asyncio.sleep(self.settings.telemetry_poll_seconds)

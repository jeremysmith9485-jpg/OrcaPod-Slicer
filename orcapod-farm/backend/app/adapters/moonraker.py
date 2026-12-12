"""Moonraker (Klipper) adapter for Sovol Zero, Qidi Plus 4, and FLSUN V400 Max."""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import Any

import httpx

from app.adapters.base import (
    AdapterError,
    BasePrinterAdapter,
    PrinterTelemetry,
    RemoteFileEntry,
    iso_utcnow,
)
from app.config import Settings
from app.db.models import Printer

_MOONRAKER_STATE_MAP = {
    "standby": "idle",
    "cancelled": "idle",
    "printing": "printing",
    "paused": "paused",
    "complete": "complete",
    "error": "error",
}


class MoonrakerAdapter(BasePrinterAdapter):
    """HTTP REST adapter talking directly to Moonraker on port 7125."""

    adapter_type = "moonraker"
    live_supported = True

    def __init__(
        self,
        printer: Printer,
        settings: Settings,
        http_transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(printer, settings)
        self._transport = http_transport

    def _base_url(self) -> str:
        if not self.printer.host_ip:
            raise AdapterError(f"Printer '{self.printer.name}' has no host_ip configured.")
        port = self.printer.port or 7125
        return f"http://{self.printer.host_ip}:{port}"

    def _headers(self) -> dict[str, str]:
        api_key = self.credentials.get("api_key") or self.credentials.get("access_code")
        if api_key:
            return {"X-Api-Key": api_key}
        return {}

    def _client(self, timeout: float | httpx.Timeout | None = None) -> httpx.Client:
        resolved = timeout or httpx.Timeout(
            self.settings.adapter_connect_timeout,
            connect=self.settings.adapter_connect_timeout,
        )
        return httpx.Client(
            base_url=self._base_url(),
            headers=self._headers(),
            timeout=resolved,
            transport=self._transport,
        )

    def get_status(self) -> PrinterTelemetry:
        if not self.printer.host_ip:
            return PrinterTelemetry(
                online=False,
                state="offline",
                message="Host IP not configured",
                updated_at=iso_utcnow(),
            )
        try:
            with self._client() as client:
                resp = client.get(
                    "/printer/objects/query",
                    params={
                        "print_stats": "",
                        "virtual_sdcard": "",
                        "extruder": "",
                        "heater_bed": "",
                    },
                )
                resp.raise_for_status()
                payload = resp.json()
        except httpx.HTTPError as exc:
            return PrinterTelemetry(
                online=False,
                state="offline",
                message=str(exc),
                updated_at=iso_utcnow(),
            )

        status_obj: dict[str, Any] = payload.get("result", {}).get("status", {})
        print_stats = status_obj.get("print_stats", {}) or {}
        sdcard = status_obj.get("virtual_sdcard", {}) or {}
        extruder = status_obj.get("extruder", {}) or {}
        heater_bed = status_obj.get("heater_bed", {}) or {}

        raw_state = str(print_stats.get("state", "standby")).lower()
        state = _MOONRAKER_STATE_MAP.get(raw_state, "idle")

        raw_progress = sdcard.get("progress")
        progress_pct = (
            round(max(0.0, min(100.0, float(raw_progress) * 100.0)), 1)
            if raw_progress is not None
            else None
        )

        remaining_seconds: int | None = None
        print_duration = print_stats.get("print_duration")
        if (
            raw_progress is not None
            and float(raw_progress) > 0.02
            and print_duration is not None
            and float(print_duration) > 0
            and state in ("printing", "paused")
        ):
            prog = float(raw_progress)
            total_est = float(print_duration) / prog
            remaining_seconds = max(0, int(total_est - float(print_duration)))

        active_filename = print_stats.get("filename") or None
        if state == "idle":
            active_filename = None

        return PrinterTelemetry(
            online=True,
            state=state,
            nozzle_temp=_to_float(extruder.get("temperature")),
            nozzle_target=_to_float(extruder.get("target")),
            bed_temp=_to_float(heater_bed.get("temperature")),
            bed_target=_to_float(heater_bed.get("target")),
            chamber_temp=None,
            progress_pct=progress_pct,
            remaining_seconds=remaining_seconds,
            active_filename=active_filename,
            message=print_stats.get("message") or None,
            updated_at=iso_utcnow(),
        )

    def upload_file(self, local_path: Path, remote_path: str) -> RemoteFileEntry:
        clean = PurePosixPath(remote_path.lstrip("/"))
        filename = clean.name
        parent = "" if str(clean.parent) in ("", ".") else str(clean.parent)

        data: dict[str, str] = {"root": "gcodes"}
        if parent:
            data["path"] = parent

        try:
            upload_timeout = httpx.Timeout(
                self.settings.adapter_upload_timeout,
                connect=self.settings.adapter_connect_timeout,
            )
            with self._client(timeout=upload_timeout) as client:
                with local_path.open("rb") as fp:
                    resp = client.post(
                        "/server/files/upload",
                        data=data,
                        files={"file": (filename, fp, "application/octet-stream")},
                    )
                    resp.raise_for_status()
                    body = resp.json()
        except httpx.HTTPError as exc:
            raise AdapterError(f"Moonraker upload failed for '{self.printer.name}': {exc}") from exc

        item = body.get("item") or {}
        stored_path = str(item.get("path") or clean)
        return RemoteFileEntry(
            remote_path=stored_path,
            filename=Path(stored_path).name,
            size_bytes=item.get("size") or local_path.stat().st_size,
            modified_ts=_to_float(item.get("modified")),
        )

    def list_files(self) -> list[RemoteFileEntry]:
        try:
            with self._client() as client:
                resp = client.get("/server/files/list", params={"root": "gcodes"})
                resp.raise_for_status()
                body = resp.json()
        except httpx.HTTPError as exc:
            raise AdapterError(f"Moonraker file list failed for '{self.printer.name}': {exc}") from exc

        entries: list[RemoteFileEntry] = []
        for item in body.get("result", []):
            path_str = str(item.get("path", "")).lstrip("/")
            if not path_str:
                continue
            entries.append(
                RemoteFileEntry(
                    remote_path=path_str,
                    filename=PurePosixPath(path_str).name,
                    size_bytes=item.get("size"),
                    modified_ts=_to_float(item.get("modified")),
                )
            )
        return entries

    def delete_file(self, remote_path: str) -> None:
        clean = remote_path.lstrip("/")
        try:
            with self._client() as client:
                resp = client.delete(f"/server/files/gcodes/{clean}")
                resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise AdapterError(f"Moonraker delete failed for '{self.printer.name}': {exc}") from exc

    def start_file(
        self,
        remote_path: str,
        slot_index: int | None = None,
        local_vault_path: Path | None = None,
    ) -> None:
        _ = (slot_index, local_vault_path)
        clean = remote_path.lstrip("/")
        try:
            with self._client() as client:
                resp = client.post("/printer/print/start", json={"filename": clean})
                resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise AdapterError(f"Moonraker start failed for '{self.printer.name}': {exc}") from exc

    def pause(self) -> None:
        self._post_action("/printer/print/pause", "pause")

    def resume(self) -> None:
        self._post_action("/printer/print/resume", "resume")

    def cancel(self) -> None:
        self._post_action("/printer/print/cancel", "cancel")

    def _post_action(self, endpoint: str, label: str) -> None:
        try:
            with self._client() as client:
                resp = client.post(endpoint)
                resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise AdapterError(f"Moonraker {label} failed for '{self.printer.name}': {exc}") from exc


def _to_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        return round(float(val), 2)
    except (TypeError, ValueError):
        return None

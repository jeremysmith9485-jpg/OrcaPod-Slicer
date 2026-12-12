"""Snapmaker Artisan local HTTP API adapter (port 8080) with touchscreen pairing & push-and-start fallback."""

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

_SNAPMAKER_STATE_MAP = {
    "IDLE": "idle",
    "STOPPED": "idle",
    "RUNNING": "printing",
    "PRINTING": "printing",
    "PAUSED": "paused",
    "ERROR": "error",
}


class SnapmakerAdapter(BasePrinterAdapter):
    """HTTP REST adapter for Snapmaker Artisan / Snapmaker 2.0 on port 8080."""

    adapter_type = "snapmaker"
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
        port = self.printer.port or 8080
        return f"http://{self.printer.host_ip}:{port}"

    def _token(self) -> str:
        return (self.credentials.get("token") or self.credentials.get("access_code") or "").strip()

    def _client(self, timeout: float | httpx.Timeout | None = None) -> httpx.Client:
        resolved = timeout or httpx.Timeout(
            self.settings.adapter_connect_timeout,
            connect=self.settings.adapter_connect_timeout,
        )
        return httpx.Client(
            base_url=self._base_url(),
            timeout=resolved,
            transport=self._transport,
        )

    def pair_or_verify_token(self) -> tuple[str, bool, str]:
        """Request or verify a Snapmaker touchscreen-authorized API token."""
        existing_token = self._token()
        try:
            with self._client() as client:
                connect_params = {"token": existing_token} if existing_token else {}
                conn_resp = client.post("/api/v1/connect", params=connect_params)
                if conn_resp.status_code not in (200, 204):
                    conn_resp.raise_for_status()
                conn_body = conn_resp.json() if conn_resp.content else {}
                token = str(conn_body.get("token") or existing_token).strip()
                if not token:
                    raise AdapterError("Snapmaker did not return an API token.")

                status_resp = client.get("/api/v1/status", params={"token": token})
                if status_resp.status_code == 200:
                    return token, True, "Connected and authorized on Snapmaker Artisan."
                if status_resp.status_code in (204, 401):
                    return (
                        token,
                        False,
                        "Token requested — tap Yes/Authorize on the Snapmaker touchscreen, then click Pair again.",
                    )
                status_resp.raise_for_status()
                return token, True, "Connected to Snapmaker Artisan."
        except httpx.HTTPError as exc:
            raise AdapterError(f"Snapmaker pairing failed for '{self.printer.name}': {exc}") from exc

    def _ensure_session(self, client: httpx.Client, token: str) -> None:
        resp = client.post("/api/v1/connect", params={"token": token})
        if resp.status_code not in (200, 204):
            resp.raise_for_status()

    def get_status(self) -> PrinterTelemetry:
        if not self.printer.host_ip:
            return PrinterTelemetry(
                online=False,
                state="offline",
                message="Host IP not configured",
                updated_at=iso_utcnow(),
            )
        token = self._token()
        if not token:
            return PrinterTelemetry(
                online=False,
                state="offline",
                message="Click Pair Touchscreen in Farm Setup to authorize Snapmaker token",
                updated_at=iso_utcnow(),
            )

        try:
            with self._client() as client:
                self._ensure_session(client, token)
                resp = client.get("/api/v1/status", params={"token": token})
                if resp.status_code == 204:
                    return PrinterTelemetry(
                        online=True,
                        state="idle",
                        message="Awaiting touchscreen token approval",
                        updated_at=iso_utcnow(),
                    )
                resp.raise_for_status()
                data: dict[str, Any] = resp.json() if resp.content else {}
        except httpx.HTTPError as exc:
            return PrinterTelemetry(
                online=False,
                state="offline",
                message=str(exc),
                updated_at=iso_utcnow(),
            )

        raw_status = str(data.get("status") or data.get("printStatus") or "IDLE").upper()
        state = _SNAPMAKER_STATE_MAP.get(raw_status, "idle")

        raw_prog = data.get("progress")
        progress_pct: float | None = None
        if raw_prog is not None:
            val = float(raw_prog)
            progress_pct = round(max(0.0, min(100.0, val * 100.0 if val <= 1.0 else val)), 1)

        rem_sec = data.get("remainingTime")
        remaining_seconds = max(0, int(rem_sec)) if rem_sec is not None else None

        warnings: list[str] = []
        if data.get("isEnclosureDoorOpen"):
            warnings.append("Enclosure door is open")
        if data.get("isFilamentOut"):
            warnings.append("Filament runout sensor triggered")

        active_filename = data.get("fileName") or None
        if state == "idle":
            active_filename = None

        return PrinterTelemetry(
            online=True,
            state=state,
            nozzle_temp=_to_float(data.get("nozzleTemperature") or data.get("nozzleTemperature1")),
            nozzle_target=_to_float(data.get("nozzleTargetTemperature") or data.get("nozzleTargetTemperature1")),
            bed_temp=_to_float(data.get("heatedBedTemperature")),
            bed_target=_to_float(data.get("heatedBedTargetTemperature")),
            chamber_temp=None,
            progress_pct=progress_pct,
            remaining_seconds=remaining_seconds,
            active_filename=active_filename,
            message=" • ".join(warnings) if warnings else None,
            updated_at=iso_utcnow(),
        )

    def upload_file(self, local_path: Path, remote_path: str) -> RemoteFileEntry:
        token = self._token()
        if not token:
            raise AdapterError(f"Printer '{self.printer.name}' has no paired Snapmaker API token.")
        filename = PurePosixPath(remote_path.lstrip("/")).name
        timeout = httpx.Timeout(
            self.settings.adapter_upload_timeout,
            connect=self.settings.adapter_connect_timeout,
        )
        try:
            with self._client(timeout=timeout) as client:
                self._ensure_session(client, token)
                with local_path.open("rb") as fp:
                    resp = client.post(
                        "/api/v1/upload",
                        params={"token": token},
                        files={"file": (filename, fp, "application/octet-stream")},
                    )
                    resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise AdapterError(f"Snapmaker upload failed for '{self.printer.name}': {exc}") from exc

        return RemoteFileEntry(
            remote_path=filename,
            filename=filename,
            size_bytes=local_path.stat().st_size,
        )

    def list_files(self) -> list[RemoteFileEntry]:
        token = self._token()
        if not token:
            return []
        try:
            with self._client() as client:
                self._ensure_session(client, token)
                resp = client.get("/api/v1/files", params={"token": token})
                if resp.status_code in (404, 405):
                    return []
                resp.raise_for_status()
                data = resp.json() if resp.content else []
        except httpx.HTTPError:
            return []

        items = data if isinstance(data, list) else data.get("files", [])
        entries: list[RemoteFileEntry] = []
        for item in items:
            if isinstance(item, str):
                entries.append(RemoteFileEntry(remote_path=item, filename=PurePosixPath(item).name))
            elif isinstance(item, dict):
                name = str(item.get("name") or item.get("filename") or "").strip()
                if name:
                    entries.append(
                        RemoteFileEntry(
                            remote_path=name,
                            filename=PurePosixPath(name).name,
                            size_bytes=item.get("size"),
                        )
                    )
        return entries

    def delete_file(self, remote_path: str) -> None:
        token = self._token()
        if not token:
            return
        name = PurePosixPath(remote_path.lstrip("/")).name
        try:
            with self._client() as client:
                self._ensure_session(client, token)
                resp = client.delete("/api/v1/files", params={"token": token, "filename": name})
                if resp.status_code in (404, 405):
                    return
                resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise AdapterError(f"Snapmaker delete failed for '{self.printer.name}': {exc}") from exc

    def start_file(
        self,
        remote_path: str,
        slot_index: int | None = None,
        local_vault_path: Path | None = None,
    ) -> None:
        _ = slot_index
        token = self._token()
        if not token:
            raise AdapterError(f"Printer '{self.printer.name}' has no paired Snapmaker API token.")
        filename = PurePosixPath(remote_path.lstrip("/")).name

        try:
            with self._client(
                timeout=httpx.Timeout(
                    self.settings.adapter_upload_timeout,
                    connect=self.settings.adapter_connect_timeout,
                )
            ) as client:
                self._ensure_session(client, token)
                resp = client.post(
                    "/api/v1/start_print",
                    params={"token": token},
                    data={"filename": filename},
                )
                body = resp.json() if resp.content and "application/json" in resp.headers.get("content-type", "") else {}
                failed = resp.status_code >= 400 or (
                    isinstance(body, dict) and body.get("code") not in (None, 0)
                )

                if failed and local_vault_path is not None and local_vault_path.exists():
                    # Firmware fallback: push the vault artifact directly, then trigger start_print
                    with local_vault_path.open("rb") as fp:
                        up_resp = client.post(
                            "/api/v1/upload",
                            params={"token": token},
                            files={"file": (filename, fp, "application/octet-stream")},
                        )
                        up_resp.raise_for_status()
                    retry = client.post("/api/v1/start_print", params={"token": token})
                    retry.raise_for_status()
                    return

                if failed:
                    resp.raise_for_status()
                    raise AdapterError(f"Snapmaker start_print failed: {body}")
        except httpx.HTTPError as exc:
            raise AdapterError(f"Snapmaker start failed for '{self.printer.name}': {exc}") from exc

    def _post_with_fallback(self, paths: list[str], label: str) -> None:
        token = self._token()
        if not token:
            raise AdapterError(f"Printer '{self.printer.name}' has no paired Snapmaker API token.")
        try:
            with self._client() as client:
                self._ensure_session(client, token)
                last_resp: httpx.Response | None = None
                for endpoint in paths:
                    resp = client.post(endpoint, params={"token": token})
                    last_resp = resp
                    if resp.status_code != 404:
                        resp.raise_for_status()
                        return
                if last_resp is not None:
                    last_resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise AdapterError(f"Snapmaker {label} failed for '{self.printer.name}': {exc}") from exc

    def pause(self) -> None:
        self._post_with_fallback(["/api/v1/pause"], "pause")

    def resume(self) -> None:
        self._post_with_fallback(["/api/v1/resume_print", "/api/v1/resume"], "resume")

    def cancel(self) -> None:
        self._post_with_fallback(["/api/v1/stop_print", "/api/v1/stop"], "cancel")


def _to_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        return round(float(val), 2)
    except (TypeError, ValueError):
        return None

"""Elegoo Centauri Carbon (CC1) SDCP v3 WebSocket + HTTP chunked-upload adapter."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import Any

import httpx
from websockets.sync.client import connect as ws_sync_connect

from app.adapters.base import (
    AdapterError,
    BasePrinterAdapter,
    PrinterTelemetry,
    RemoteFileEntry,
    iso_utcnow,
)
from app.config import Settings
from app.db.models import Printer

_SDCP_STATE_MAP = {
    0: "idle",
    1: "printing",
    2: "idle",
    5: "paused",
    6: "paused",
    7: "printing",
    8: "idle",
    9: "complete",
    13: "printing",
    14: "error",
    16: "printing",
}


def build_sdcp_command(
    cmd: int,
    data: dict[str, Any],
    mainboard_id: str = "",
    request_id: str | None = None,
) -> dict[str, Any]:
    """Build a standard SDCP v3 JSON command envelope."""
    req_id = request_id or uuid.uuid4().hex
    return {
        "Id": uuid.uuid4().hex,
        "Data": {
            "Cmd": cmd,
            "Data": data,
            "RequestID": req_id,
            "MainboardID": mainboard_id,
            "TimeStamp": int(time.time()),
            "From": 1,
        },
    }


def parse_sdcp_status(payload: dict[str, Any]) -> tuple[PrinterTelemetry | None, str | None]:
    """Parse an SDCP v3 status JSON packet into (PrinterTelemetry, MainboardID)."""
    data_obj = payload.get("Data") if isinstance(payload.get("Data"), dict) else {}
    mainboard_id = (
        str(
            payload.get("MainboardID")
            or data_obj.get("MainboardID")
            or ""
        ).strip()
        or None
    )

    status_block = payload.get("Status") or data_obj.get("Status")
    if not isinstance(status_block, dict):
        return None, mainboard_id

    print_info = status_block.get("PrintInfo") if isinstance(status_block.get("PrintInfo"), dict) else {}
    raw_code = print_info.get("Status")
    if raw_code is None:
        cur = status_block.get("CurrentStatus")
        if isinstance(cur, list) and cur:
            raw_code = cur[0]
        else:
            raw_code = cur

    try:
        code_int = int(raw_code) if raw_code is not None else 0
    except (TypeError, ValueError):
        code_int = 0

    state = _SDCP_STATE_MAP.get(code_int, "idle")

    progress_pct: float | None = None
    remaining_seconds: int | None = None

    raw_progress = print_info.get("Progress")
    cur_ticks = _to_float(print_info.get("CurrentTicks"))
    tot_ticks = _to_float(print_info.get("TotalTicks"))
    cur_layer = _to_float(print_info.get("CurrentLayer"))
    tot_layer = _to_float(print_info.get("TotalLayer"))

    if raw_progress is not None:
        progress_pct = round(max(0.0, min(100.0, float(raw_progress))), 1)
    elif cur_ticks is not None and tot_ticks and tot_ticks > 0:
        progress_pct = round(max(0.0, min(100.0, (cur_ticks / tot_ticks) * 100.0)), 1)
    elif cur_layer is not None and tot_layer and tot_layer > 0:
        progress_pct = round(max(0.0, min(100.0, (cur_layer / tot_layer) * 100.0)), 1)

    if cur_ticks is not None and tot_ticks and tot_ticks > cur_ticks and state in ("printing", "paused"):
        remaining_seconds = max(0, int(tot_ticks - cur_ticks))

    active_filename = print_info.get("Filename") or None
    if state == "idle":
        active_filename = None

    return (
        PrinterTelemetry(
            online=True,
            state=state,
            nozzle_temp=_to_float(status_block.get("TempOfNozzle")),
            nozzle_target=_to_float(status_block.get("TempTargetNozzle")),
            bed_temp=_to_float(status_block.get("TempOfHotbed")),
            bed_target=_to_float(status_block.get("TempTargetHotbed")),
            chamber_temp=_to_float(status_block.get("TempOfBox")),
            progress_pct=progress_pct,
            remaining_seconds=remaining_seconds,
            active_filename=active_filename,
            updated_at=iso_utcnow(),
        ),
        mainboard_id,
    )


class ElegooSdcpAdapter(BasePrinterAdapter):
    """SDCP v3 WebSocket (:3030/websocket) + chunked HTTP upload adapter for Elegoo CC1."""

    adapter_type = "elegoo_sdcp"
    live_supported = True

    def __init__(
        self,
        printer: Printer,
        settings: Settings,
        http_transport: httpx.BaseTransport | None = None,
        ws_connect_fn: Callable[..., Any] | None = None,
    ) -> None:
        super().__init__(printer, settings)
        self._transport = http_transport
        self._ws_connect = ws_connect_fn or ws_sync_connect

    def _port(self) -> int:
        return self.printer.port or 3030

    def _ws_url(self) -> str:
        if not self.printer.host_ip:
            raise AdapterError(f"Printer '{self.printer.name}' has no host_ip configured.")
        return f"ws://{self.printer.host_ip}:{self._port()}/websocket"

    def _http_base_url(self) -> str:
        if not self.printer.host_ip:
            raise AdapterError(f"Printer '{self.printer.name}' has no host_ip configured.")
        return f"http://{self.printer.host_ip}:{self._port()}"

    def _mainboard_id(self) -> str:
        return (
            self.credentials.get("serial")
            or self.credentials.get("mainboard_id")
            or ""
        ).strip()

    def _ws_command(
        self,
        cmd: int,
        data: dict[str, Any],
        expect_cmd: int | None = None,
    ) -> dict[str, Any]:
        req_env = build_sdcp_command(cmd, data, mainboard_id=self._mainboard_id())
        req_id = req_env["Data"]["RequestID"]
        try:
            with self._ws_connect(
                self._ws_url(),
                open_timeout=self.settings.adapter_connect_timeout,
            ) as ws:
                ws.send(json.dumps(req_env))
                deadline = time.monotonic() + self.settings.adapter_connect_timeout
                while time.monotonic() < deadline:
                    remaining = max(0.1, deadline - time.monotonic())
                    try:
                        raw_msg = ws.recv(timeout=remaining)
                    except TimeoutError:
                        break
                    try:
                        parsed = json.loads(raw_msg)
                    except (TypeError, json.JSONDecodeError):
                        continue
                    if not isinstance(parsed, dict):
                        continue
                    d = parsed.get("Data") if isinstance(parsed.get("Data"), dict) else {}
                    if expect_cmd is None:
                        if parsed.get("Status") or d.get("Status") or d.get("Cmd") == cmd:
                            return parsed
                    else:
                        if d.get("Cmd") == expect_cmd or d.get("RequestID") == req_id:
                            return parsed
        except Exception as exc:  # noqa: BLE001
            raise AdapterError(f"Elegoo SDCP WebSocket failed for '{self.printer.name}': {exc}") from exc

        raise AdapterError(f"Elegoo SDCP command {cmd} timed out on '{self.printer.name}'.")

    def get_status(self) -> PrinterTelemetry:
        if not self.printer.host_ip:
            return PrinterTelemetry(
                online=False,
                state="offline",
                message="Host IP not configured",
                updated_at=iso_utcnow(),
            )
        try:
            with self._ws_connect(
                self._ws_url(),
                open_timeout=self.settings.adapter_connect_timeout,
            ) as ws:
                ws.send(json.dumps(build_sdcp_command(0, {}, mainboard_id=self._mainboard_id())))
                deadline = time.monotonic() + self.settings.adapter_connect_timeout
                while time.monotonic() < deadline:
                    remaining = max(0.1, deadline - time.monotonic())
                    try:
                        raw_msg = ws.recv(timeout=remaining)
                    except TimeoutError:
                        break
                    try:
                        parsed = json.loads(raw_msg)
                    except (TypeError, json.JSONDecodeError):
                        continue
                    if isinstance(parsed, dict):
                        telemetry, _mb = parse_sdcp_status(parsed)
                        if telemetry is not None:
                            return telemetry
            return PrinterTelemetry(
                online=False,
                state="offline",
                message="Timed out waiting for Elegoo SDCP status frame",
                updated_at=iso_utcnow(),
            )
        except Exception as exc:  # noqa: BLE001
            return PrinterTelemetry(
                online=False,
                state="offline",
                message=str(exc),
                updated_at=iso_utcnow(),
            )

    def upload_file(self, local_path: Path, remote_path: str) -> RemoteFileEntry:
        filename = PurePosixPath(remote_path.lstrip("/")).name
        data_bytes = local_path.read_bytes()
        total_size = len(data_bytes)
        md5_hex = hashlib.md5(data_bytes).hexdigest()
        file_uuid = uuid.uuid4().hex
        chunk_size = 1024 * 1024

        timeout = httpx.Timeout(
            self.settings.adapter_upload_timeout,
            connect=self.settings.adapter_connect_timeout,
        )
        try:
            with httpx.Client(
                base_url=self._http_base_url(),
                timeout=timeout,
                transport=self._transport,
            ) as client:
                offset = 0
                while offset < total_size or total_size == 0:
                    chunk = data_bytes[offset : offset + chunk_size]
                    resp = client.post(
                        "/uploadFile/upload",
                        data={
                            "S-File-MD5": md5_hex,
                            "Check": "1",
                            "Offset": str(offset),
                            "Uuid": file_uuid,
                            "TotalSize": str(total_size),
                        },
                        files={"File": (filename, chunk, "application/octet-stream")},
                    )
                    resp.raise_for_status()
                    body = resp.json() if resp.content else {}
                    code = str(body.get("code", "000000"))
                    if code not in ("000000", "0", "200", ""):
                        raise AdapterError(f"SDCP upload rejected with code {code}: {body}")
                    if total_size == 0:
                        break
                    offset += len(chunk)
        except httpx.HTTPError as exc:
            raise AdapterError(f"Elegoo SDCP HTTP upload failed for '{self.printer.name}': {exc}") from exc

        return RemoteFileEntry(
            remote_path=f"/local/{filename}",
            filename=filename,
            size_bytes=total_size,
        )

    def list_files(self) -> list[RemoteFileEntry]:
        resp = self._ws_command(258, {"Url": "/local"}, expect_cmd=258)
        data_obj = resp.get("Data") if isinstance(resp.get("Data"), dict) else {}
        inner = data_obj.get("Data") if isinstance(data_obj.get("Data"), dict) else {}
        file_list = inner.get("FileList") or data_obj.get("FileList") or []

        entries: list[RemoteFileEntry] = []
        for item in file_list:
            if not isinstance(item, dict):
                continue
            item_type = item.get("type", 0)
            raw_name = str(item.get("name") or "").strip()
            if not raw_name:
                continue
            if item_type == 0 or raw_name.lower().endswith((".gcode", ".3mf", ".gcode.3mf")):
                remote = raw_name if raw_name.startswith("/") else f"/local/{raw_name}"
                entries.append(
                    RemoteFileEntry(
                        remote_path=remote,
                        filename=PurePosixPath(remote).name,
                        size_bytes=item.get("size"),
                    )
                )
        return entries

    def delete_file(self, remote_path: str) -> None:
        norm = _normalize_sdcp_path(remote_path)
        self._ws_command(259, {"Url": "/local", "FileList": [norm], "FolderList": []}, expect_cmd=259)

    def start_file(
        self,
        remote_path: str,
        slot_index: int | None = None,
        local_vault_path: Path | None = None,
    ) -> None:
        _ = (slot_index, local_vault_path)
        norm = _normalize_sdcp_path(remote_path)
        self._ws_command(128, {"Filename": norm, "StartLayer": 0}, expect_cmd=128)

    def pause(self) -> None:
        self._ws_command(129, {}, expect_cmd=129)

    def cancel(self) -> None:
        self._ws_command(130, {}, expect_cmd=130)

    def resume(self) -> None:
        self._ws_command(131, {}, expect_cmd=131)


def _normalize_sdcp_path(remote_path: str) -> str:
    clean = remote_path.strip().replace("\\", "/")
    if clean.startswith("/local/") or clean.startswith("/usb/"):
        return clean
    name = PurePosixPath(clean.lstrip("/")).name
    return f"/local/{name}"


def _to_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        return round(float(val), 2)
    except (TypeError, ValueError):
        return None

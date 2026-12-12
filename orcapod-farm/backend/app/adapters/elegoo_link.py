"""Elegoo Centauri Carbon 2 (CC2) Elegoo Link MQTT + CANVAS + optional port-8081 Moonraker bridge adapter."""

from __future__ import annotations

import hashlib
import json
import ssl
import threading
import uuid
from pathlib import Path, PurePosixPath
from typing import Any

import httpx
import paho.mqtt.client as mqtt

from app.adapters.base import (
    AdapterError,
    BasePrinterAdapter,
    DiscoveredSlotTray,
    PrinterTelemetry,
    RemoteFileEntry,
    iso_utcnow,
)
from app.adapters.elegoo_sdcp import build_sdcp_command, parse_sdcp_status
from app.adapters.moonraker import MoonrakerAdapter
from app.config import Settings
from app.db.models import Printer


def _extract_canvas_trays(payload: dict[str, Any]) -> list[DiscoveredSlotTray] | None:
    """Extract 4-slot CANVAS multi-material tray state from Elegoo Link payloads."""
    data_obj = payload.get("Data") if isinstance(payload.get("Data"), dict) else {}
    status_obj = payload.get("Status") or data_obj.get("Status") or payload.get("result") or payload
    if not isinstance(status_obj, dict):
        return None

    trays_raw: list[Any] = []
    canvas = status_obj.get("Canvas") or status_obj.get("canvas")
    if isinstance(canvas, dict):
        trays_raw = canvas.get("trays") or canvas.get("Trays") or canvas.get("slots") or []
    elif isinstance(canvas, list):
        trays_raw = canvas
    elif isinstance(status_obj.get("ams"), dict):
        for unit in status_obj["ams"].get("ams", []) or []:
            if isinstance(unit, dict):
                trays_raw.extend(unit.get("tray", []) or [])

    parsed: list[DiscoveredSlotTray] = []
    for idx, item in enumerate(trays_raw, start=1):
        if not isinstance(item, dict):
            continue
        raw_slot = item.get("slot_index") or item.get("slot") or item.get("id")
        try:
            slot_index = int(raw_slot) + (0 if "slot_index" in item else 1) if raw_slot is not None else idx
        except (TypeError, ValueError):
            slot_index = idx

        mat = str(item.get("material") or item.get("type") or item.get("tray_type") or "").strip() or None
        raw_color = str(item.get("color") or item.get("color_hex") or item.get("tray_color") or "").strip()
        color_hex: str | None = None
        if raw_color:
            stripped = raw_color.lstrip("#")
            if len(stripped) >= 6:
                color_hex = f"#{stripped[:6].upper()}"

        remain = item.get("remain") if "remain" in item else item.get("remain_pct")
        try:
            remain_pct = int(remain) if remain is not None and int(remain) >= 0 else None
        except (TypeError, ValueError):
            remain_pct = None

        rfid_uid = str(item.get("rfid") or item.get("tray_uid") or "").strip() or None
        parsed.append(
            DiscoveredSlotTray(
                slot_index=slot_index,
                material=mat,
                color_hex=color_hex,
                remain_pct=remain_pct,
                rfid_uid=rfid_uid,
            )
        )

    return parsed or None


def parse_elegoo_link_payload(payload: dict[str, Any]) -> PrinterTelemetry | None:
    """Parse an Elegoo Link JSON-RPC or SDCP-over-MQTT telemetry packet."""
    telemetry, _mb = parse_sdcp_status(payload)
    trays = _extract_canvas_trays(payload)
    if telemetry is not None:
        if trays:
            telemetry.ams_trays = trays
        return telemetry

    # Handle JSON-RPC style result envelope
    result = payload.get("result")
    if isinstance(result, dict):
        raw_state = str(result.get("state") or result.get("status") or "idle").lower()
        state = (
            "printing"
            if raw_state in ("printing", "running")
            else "paused"
            if raw_state == "paused"
            else "complete"
            if raw_state in ("complete", "finished")
            else "error"
            if raw_state in ("error", "failed")
            else "idle"
        )
        return PrinterTelemetry(
            online=True,
            state=state,
            nozzle_temp=_to_float(result.get("nozzle_temp") or result.get("temp_nozzle")),
            nozzle_target=_to_float(result.get("nozzle_target")),
            bed_temp=_to_float(result.get("bed_temp") or result.get("temp_bed")),
            bed_target=_to_float(result.get("bed_target")),
            chamber_temp=_to_float(result.get("chamber_temp") or result.get("temp_box")),
            progress_pct=_to_float(result.get("progress") or result.get("progress_pct")),
            remaining_seconds=_to_int(result.get("remaining_seconds")),
            active_filename=result.get("filename") if state != "idle" else None,
            ams_trays=trays,
            updated_at=iso_utcnow(),
        )
    return None


class ElegooLinkAdapter(BasePrinterAdapter):
    """Elegoo Centauri Carbon 2 adapter supporting Elegoo Link MQTT and port-8081 Moonraker bridge."""

    adapter_type = "elegoo_link"
    live_supported = True

    def __init__(
        self,
        printer: Printer,
        settings: Settings,
        http_transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(printer, settings)
        self._transport = http_transport
        self._bridge: MoonrakerAdapter | None = None
        if printer.port == 8081 or self.credentials.get("mode") == "moonraker_bridge":
            self._bridge = MoonrakerAdapter(printer, settings, http_transport=http_transport)

    def _require_ip_and_code(self) -> tuple[str, str]:
        if not self.printer.host_ip:
            raise AdapterError(f"Printer '{self.printer.name}' has no host_ip configured.")
        code = (self.credentials.get("access_code") or self.credentials.get("api_key") or "").strip()
        if not code:
            raise AdapterError(f"Printer '{self.printer.name}' requires its 8-digit LAN Access Code.")
        return self.printer.host_ip, code

    def _mqtt_client(self, access_code: str, port: int) -> mqtt.Client:
        client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
        if port == 8883:
            client.tls_set(cert_reqs=ssl.CERT_NONE)
            client.tls_insecure_set(True)
        client.username_pw_set("elegoo", access_code)
        return client

    def _request_topics(self) -> list[str]:
        serial = (self.credentials.get("serial") or "").strip()
        if serial:
            return [f"sdcp/request/{serial}", f"elegoo/{serial}/request"]
        return ["sdcp/request/default", "elegoo/default/request"]

    def _subscribe_topics(self) -> list[str]:
        serial = (self.credentials.get("serial") or "").strip()
        if serial:
            return [
                f"sdcp/status/{serial}",
                f"sdcp/response/{serial}",
                f"elegoo/{serial}/status",
                f"elegoo/{serial}/response",
            ]
        return ["sdcp/status/+", "sdcp/response/+", "elegoo/+/status", "elegoo/+/response"]

    def get_status(self) -> PrinterTelemetry:
        if self._bridge is not None:
            return self._bridge.get_status()

        if not self.printer.host_ip:
            return PrinterTelemetry(
                online=False,
                state="offline",
                message="Host IP not configured",
                updated_at=iso_utcnow(),
            )
        access_code = (self.credentials.get("access_code") or "").strip()
        if not access_code:
            return PrinterTelemetry(
                online=False,
                state="offline",
                message="LAN Access Code missing",
                updated_at=iso_utcnow(),
            )

        port = self.printer.port or 1883
        event = threading.Event()
        holder: dict[str, PrinterTelemetry] = {}

        def _on_connect(client: mqtt.Client, _ud: Any, _flags: Any, reason: Any, _props: Any = None) -> None:
            if getattr(reason, "is_failure", False):
                return
            for topic in self._subscribe_topics():
                client.subscribe(topic)
            serial = (self.credentials.get("serial") or "").strip()
            if serial:
                client.publish(f"elegoo/{serial}/_register", json.dumps({"access_code": access_code}), qos=0)
            req_payload = json.dumps(build_sdcp_command(0, {}, mainboard_id=serial))
            for rtopic in self._request_topics():
                client.publish(rtopic, req_payload, qos=0)

        def _on_message(_client: mqtt.Client, _ud: Any, msg: mqtt.MQTTMessage) -> None:
            try:
                data = json.loads(msg.payload.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                return
            if isinstance(data, dict):
                parsed = parse_elegoo_link_payload(data)
                if parsed is not None:
                    holder["telemetry"] = parsed
                    event.set()

        client = self._mqtt_client(access_code, port)
        client.on_connect = _on_connect
        client.on_message = _on_message
        try:
            client.connect(self.printer.host_ip, port, keepalive=15)
            client.loop_start()
            got = event.wait(timeout=self.settings.adapter_connect_timeout)
        except Exception as exc:  # noqa: BLE001
            return PrinterTelemetry(
                online=False,
                state="offline",
                message=f"Elegoo Link MQTT failed: {exc}",
                updated_at=iso_utcnow(),
            )
        finally:
            try:
                client.loop_stop()
                client.disconnect()
            except Exception:  # noqa: BLE001
                pass

        if not got or "telemetry" not in holder:
            return PrinterTelemetry(
                online=False,
                state="offline",
                message="Timed out waiting for Elegoo Link status packet",
                updated_at=iso_utcnow(),
            )
        return holder["telemetry"]

    def upload_file(self, local_path: Path, remote_path: str) -> RemoteFileEntry:
        if self._bridge is not None:
            return self._bridge.upload_file(local_path, remote_path)

        host, access_code = self._require_ip_and_code()
        filename = PurePosixPath(remote_path.lstrip("/")).name
        data_bytes = local_path.read_bytes()
        md5_hex = hashlib.md5(data_bytes).hexdigest()
        file_uuid = uuid.uuid4().hex
        headers = {
            "X-Access-Code": access_code,
            "Authorization": f"Bearer {access_code}",
        }
        timeout = httpx.Timeout(
            self.settings.adapter_upload_timeout,
            connect=self.settings.adapter_connect_timeout,
        )

        last_exc: Exception | None = None
        for http_port, endpoint in ((3030, "/uploadFile/upload"), (80, "/api/files/upload")):
            try:
                with httpx.Client(
                    base_url=f"http://{host}:{http_port}",
                    headers=headers,
                    timeout=timeout,
                    transport=self._transport,
                ) as client:
                    resp = client.post(
                        endpoint,
                        data={
                            "S-File-MD5": md5_hex,
                            "Check": "1",
                            "Offset": "0",
                            "Uuid": file_uuid,
                            "TotalSize": str(len(data_bytes)),
                        },
                        files={"File": (filename, data_bytes, "application/octet-stream")},
                    )
                    resp.raise_for_status()
                    return RemoteFileEntry(
                        remote_path=f"/local/{filename}",
                        filename=filename,
                        size_bytes=len(data_bytes),
                    )
            except Exception as exc:  # noqa: BLE001
                last_exc = exc

        raise AdapterError(f"Elegoo Link upload failed for '{self.printer.name}': {last_exc}")

    def _publish_cmd(self, cmd: int, data: dict[str, Any], wait_cmd: int | None = None) -> dict[str, Any] | None:
        host, access_code = self._require_ip_and_code()
        port = self.printer.port or 1883
        serial = (self.credentials.get("serial") or "").strip()
        payload = build_sdcp_command(cmd, data, mainboard_id=serial)
        req_id = payload["Data"]["RequestID"]
        reply_event = threading.Event()
        reply_holder: dict[str, Any] = {}

        def _on_connect(client: mqtt.Client, _ud: Any, _flags: Any, reason: Any, _props: Any = None) -> None:
            if getattr(reason, "is_failure", False):
                return
            if wait_cmd is not None:
                for topic in self._subscribe_topics():
                    client.subscribe(topic)
            for rtopic in self._request_topics():
                client.publish(rtopic, json.dumps(payload), qos=1)

        def _on_message(_client: mqtt.Client, _ud: Any, msg: mqtt.MQTTMessage) -> None:
            try:
                parsed = json.loads(msg.payload.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                return
            if isinstance(parsed, dict):
                d = parsed.get("Data") if isinstance(parsed.get("Data"), dict) else {}
                if d.get("Cmd") == wait_cmd or d.get("RequestID") == req_id:
                    reply_holder["msg"] = parsed
                    reply_event.set()

        client = self._mqtt_client(access_code, port)
        client.on_connect = _on_connect
        client.on_message = _on_message
        try:
            client.connect(host, port, keepalive=15)
            client.loop_start()
            if wait_cmd is not None:
                reply_event.wait(timeout=self.settings.adapter_connect_timeout)
            else:
                reply_event.wait(timeout=0.3)
        except Exception as exc:  # noqa: BLE001
            raise AdapterError(f"Elegoo Link MQTT command {cmd} failed: {exc}") from exc
        finally:
            try:
                client.loop_stop()
                client.disconnect()
            except Exception:  # noqa: BLE001
                pass

        return reply_holder.get("msg")

    def list_files(self) -> list[RemoteFileEntry]:
        if self._bridge is not None:
            return self._bridge.list_files()
        msg = self._publish_cmd(258, {"Url": "/local"}, wait_cmd=258)
        if not msg:
            return []
        data_obj = msg.get("Data") if isinstance(msg.get("Data"), dict) else {}
        inner = data_obj.get("Data") if isinstance(data_obj.get("Data"), dict) else {}
        file_list = inner.get("FileList") or data_obj.get("FileList") or []
        entries: list[RemoteFileEntry] = []
        for item in file_list:
            if not isinstance(item, dict):
                continue
            raw_name = str(item.get("name") or "").strip()
            if raw_name and raw_name.lower().endswith((".gcode", ".3mf", ".gcode.3mf")):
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
        if self._bridge is not None:
            self._bridge.delete_file(remote_path)
            return
        name = PurePosixPath(remote_path.lstrip("/")).name
        norm = remote_path if remote_path.startswith("/") else f"/local/{name}"
        self._publish_cmd(259, {"Url": "/local", "FileList": [norm], "FolderList": []})

    def start_file(
        self,
        remote_path: str,
        slot_index: int | None = None,
        local_vault_path: Path | None = None,
    ) -> None:
        if self._bridge is not None:
            self._bridge.start_file(remote_path, slot_index=slot_index, local_vault_path=local_vault_path)
            return
        name = PurePosixPath(remote_path.lstrip("/")).name
        norm = remote_path if remote_path.startswith("/") else f"/local/{name}"
        cmd_data: dict[str, Any] = {"Filename": norm, "StartLayer": 0}
        if slot_index is not None:
            cmd_data["Slot"] = max(0, slot_index - 1)
        self._publish_cmd(128, cmd_data)

    def pause(self) -> None:
        if self._bridge is not None:
            self._bridge.pause()
            return
        self._publish_cmd(129, {})

    def cancel(self) -> None:
        if self._bridge is not None:
            self._bridge.cancel()
            return
        self._publish_cmd(130, {})

    def resume(self) -> None:
        if self._bridge is not None:
            self._bridge.resume()
            return
        self._publish_cmd(131, {})


def _to_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        return round(float(val), 2)
    except (TypeError, ValueError):
        return None


def _to_int(val: Any) -> int | None:
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None

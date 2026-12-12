"""Bambu Lab LAN adapter (Implicit FTPS port 990 + TLS MQTT port 8883 + AMS sync)."""

from __future__ import annotations

import ftplib
import json
import ssl
import threading
import time
from pathlib import Path, PurePosixPath
from typing import Any

import paho.mqtt.client as mqtt

from app.adapters.base import (
    AdapterError,
    BasePrinterAdapter,
    DiscoveredSlotTray,
    PrinterTelemetry,
    RemoteFileEntry,
    iso_utcnow,
)

_BAMBU_STATE_MAP = {
    "RUNNING": "printing",
    "PREPARE": "printing",
    "PAUSE": "paused",
    "FINISH": "complete",
    "FAILED": "error",
    "IDLE": "idle",
}


class BambuImplicitFTPS(ftplib.FTP_TLS):
    """FTP_TLS subclass supporting Implicit FTPS (port 990) and TLS session reuse on data channels."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._sock: Any = None

    @property
    def sock(self) -> Any:
        return self._sock

    @sock.setter
    def sock(self, value: Any) -> None:
        if value is not None and not isinstance(value, ssl.SSLSocket):
            value = self.context.wrap_socket(value, server_hostname=self.host)
        self._sock = value

    def ntransfercmd(self, cmd: str, rest: int | None = None) -> tuple[Any, int | None]:
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if getattr(self, "_prot_p", False) and hasattr(self.sock, "session"):
            conn = self.context.wrap_socket(
                conn,
                server_hostname=self.host,
                session=self.sock.session,
            )
        return conn, size


def _make_bambu_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def parse_bambu_report(payload: dict[str, Any]) -> PrinterTelemetry | None:
    """Parse a Bambu Lab MQTT report JSON packet into normalized PrinterTelemetry."""
    print_data = payload.get("print")
    if not isinstance(print_data, dict):
        return None

    raw_state = str(print_data.get("gcode_state", "IDLE")).upper()
    state = _BAMBU_STATE_MAP.get(raw_state, "idle")

    mc_percent = print_data.get("mc_percent")
    progress_pct = (
        round(max(0.0, min(100.0, float(mc_percent))), 1)
        if mc_percent is not None
        else None
    )

    rem_min = print_data.get("mc_remaining_time")
    remaining_seconds = max(0, int(float(rem_min) * 60)) if rem_min is not None else None

    active_filename = (
        print_data.get("subtask_name") or print_data.get("gcode_file") or None
    )
    if state == "idle":
        active_filename = None

    trays: list[DiscoveredSlotTray] = []
    ams_root = print_data.get("ams")
    if isinstance(ams_root, dict):
        for ams_unit in ams_root.get("ams", []) or []:
            if not isinstance(ams_unit, dict):
                continue
            try:
                ams_id = int(ams_unit.get("id", 0))
            except (TypeError, ValueError):
                ams_id = 0
            for tray in ams_unit.get("tray", []) or []:
                if not isinstance(tray, dict):
                    continue
                try:
                    tray_id = int(tray.get("id", 0))
                except (TypeError, ValueError):
                    continue
                mat = str(tray.get("tray_type") or "").strip() or None
                raw_color = str(tray.get("tray_color") or "").strip()
                color_hex = f"#{raw_color[:6].upper()}" if len(raw_color) >= 6 else None
                remain = tray.get("remain")
                try:
                    remain_pct = int(remain) if remain is not None and int(remain) >= 0 else None
                except (TypeError, ValueError):
                    remain_pct = None
                rfid_uid = str(tray.get("tray_uid") or "").strip() or None
                trays.append(
                    DiscoveredSlotTray(
                        slot_index=ams_id * 4 + tray_id + 1,
                        material=mat,
                        color_hex=color_hex,
                        remain_pct=remain_pct,
                        rfid_uid=rfid_uid,
                    )
                )

    return PrinterTelemetry(
        online=True,
        state=state,
        nozzle_temp=_opt_float(print_data.get("nozzle_temper")),
        nozzle_target=_opt_float(print_data.get("nozzle_target_temper")),
        bed_temp=_opt_float(print_data.get("bed_temper")),
        bed_target=_opt_float(print_data.get("bed_target_temper")),
        chamber_temp=_opt_float(print_data.get("chamber_temper")),
        progress_pct=progress_pct,
        remaining_seconds=remaining_seconds,
        active_filename=active_filename,
        ams_trays=trays or None,
        updated_at=iso_utcnow(),
    )


def build_bambu_project_file_payload(
    remote_path: str,
    slot_count: int,
    slot_index: int | None = None,
    sequence_id: str | None = None,
) -> dict[str, Any]:
    """Construct an MQTT project_file start command payload with 5-element ams_mapping."""
    clean = remote_path.lstrip("/")
    use_ams = slot_count > 1
    tray_idx = max(0, (slot_index or 1) - 1)
    ams_mapping = [tray_idx, -1, -1, -1, -1] if use_ams else [-1, -1, -1, -1, 0]
    seq = sequence_id or str(int(time.time()))

    return {
        "print": {
            "sequence_id": seq,
            "command": "project_file",
            "url": f"file:///sdcard/{clean}",
            "param": "Metadata/plate_1.gcode",
            "subtask_name": PurePosixPath(clean).name,
            "use_ams": use_ams,
            "ams_mapping": ams_mapping,
            "bed_type": "auto",
            "bed_leveling": True,
            "flow_cali": False,
            "vibration_cali": False,
            "layer_inspect": False,
            "timelapse": False,
            "project_id": "0",
            "profile_id": "0",
            "task_id": "0",
            "subtask_id": "0",
        }
    }


class BambuLanAdapter(BasePrinterAdapter):
    """LAN-Only + Developer Mode adapter for Bambu Lab A1, A1 mini, and H2S."""

    adapter_type = "bambu_lan"
    live_supported = True

    def _require_ip_and_code(self) -> tuple[str, str]:
        if not self.printer.host_ip:
            raise AdapterError(f"Printer '{self.printer.name}' has no host_ip configured.")
        access_code = self.credentials.get("access_code", "")
        if not access_code:
            raise AdapterError(f"Printer '{self.printer.name}' requires a LAN Access Code.")
        return self.printer.host_ip, access_code

    def _open_ftps(self, transfer_timeout: float | None = None) -> BambuImplicitFTPS:
        host, access_code = self._require_ip_and_code()
        ftps_port = int(self.credentials.get("ftps_port", 990))
        ftps = BambuImplicitFTPS(context=_make_bambu_ssl_context())
        ftps.connect(host=host, port=ftps_port, timeout=self.settings.adapter_connect_timeout)
        ftps.login(user="bblp", passwd=access_code)
        ftps.prot_p()
        ftps.set_pasv(True)
        if transfer_timeout is not None and ftps.sock is not None:
            ftps.sock.settimeout(transfer_timeout)
        return ftps

    def get_status(self) -> PrinterTelemetry:
        if not self.printer.host_ip:
            return PrinterTelemetry(
                online=False,
                state="offline",
                message="Host IP not configured",
                updated_at=iso_utcnow(),
            )
        access_code = self.credentials.get("access_code", "")
        if not access_code:
            return PrinterTelemetry(
                online=False,
                state="offline",
                message="LAN Access Code missing",
                updated_at=iso_utcnow(),
            )

        serial = self.credentials.get("serial", "").strip()
        if not serial:
            # Verify FTPS reachability even when Serial Number hasn't been entered yet
            try:
                ftps = self._open_ftps()
                try:
                    ftps.quit()
                except Exception:  # noqa: BLE001
                    ftps.close()
                return PrinterTelemetry(
                    online=True,
                    state="idle",
                    message="FTPS reachable; add Serial Number in Farm Setup for live MQTT telemetry",
                    updated_at=iso_utcnow(),
                )
            except Exception as exc:  # noqa: BLE001
                return PrinterTelemetry(
                    online=False,
                    state="offline",
                    message=str(exc),
                    updated_at=iso_utcnow(),
                )

        return self._poll_mqtt_status(self.printer.host_ip, access_code, serial)

    def _poll_mqtt_status(self, host: str, access_code: str, serial: str) -> PrinterTelemetry:
        port = self.printer.port or 8883
        report_topic = f"device/{serial}/report"
        request_topic = f"device/{serial}/request"
        received_event = threading.Event()
        result_holder: dict[str, PrinterTelemetry] = {}

        def _on_connect(client: mqtt.Client, _userdata: Any, _flags: Any, reason_code: Any, _props: Any = None) -> None:
            if getattr(reason_code, "is_failure", False):
                return
            client.subscribe(report_topic)
            client.publish(
                request_topic,
                json.dumps({"pushing": {"sequence_id": "1", "command": "pushall"}}),
                qos=0,
            )

        def _on_message(_client: mqtt.Client, _userdata: Any, msg: mqtt.MQTTMessage) -> None:
            try:
                data = json.loads(msg.payload.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                return
            parsed = parse_bambu_report(data)
            if parsed is not None:
                result_holder["telemetry"] = parsed
                received_event.set()

        client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
        client.tls_set(cert_reqs=ssl.CERT_NONE)
        client.tls_insecure_set(True)
        client.username_pw_set("bblp", access_code)
        client.on_connect = _on_connect
        client.on_message = _on_message

        try:
            client.connect(host, port, keepalive=15)
            client.loop_start()
            got_report = received_event.wait(timeout=self.settings.adapter_connect_timeout)
        except Exception as exc:  # noqa: BLE001
            return PrinterTelemetry(
                online=False,
                state="offline",
                message=f"MQTT connect failed: {exc}",
                updated_at=iso_utcnow(),
            )
        finally:
            try:
                client.loop_stop()
                client.disconnect()
            except Exception:  # noqa: BLE001
                pass

        if not got_report or "telemetry" not in result_holder:
            return PrinterTelemetry(
                online=False,
                state="offline",
                message="Timed out waiting for Bambu MQTT report packet",
                updated_at=iso_utcnow(),
            )
        return result_holder["telemetry"]

    def upload_file(self, local_path: Path, remote_path: str) -> RemoteFileEntry:
        clean = PurePosixPath(remote_path.lstrip("/"))
        parent = "" if str(clean.parent) in ("", ".") else str(clean.parent)

        try:
            ftps = self._open_ftps(transfer_timeout=self.settings.adapter_upload_timeout)
        except Exception as exc:  # noqa: BLE001
            raise AdapterError(f"Bambu FTPS connect failed for '{self.printer.name}': {exc}") from exc

        try:
            if parent:
                try:
                    ftps.mkd(parent)
                except ftplib.error_perm:
                    pass
            with local_path.open("rb") as fp:
                ftps.storbinary(f"STOR {clean.as_posix()}", fp)
        except Exception as exc:  # noqa: BLE001
            raise AdapterError(f"Bambu FTPS upload failed for '{self.printer.name}': {exc}") from exc
        finally:
            try:
                ftps.quit()
            except Exception:  # noqa: BLE001
                ftps.close()

        return RemoteFileEntry(
            remote_path=clean.as_posix(),
            filename=clean.name,
            size_bytes=local_path.stat().st_size,
        )

    def list_files(self) -> list[RemoteFileEntry]:
        try:
            ftps = self._open_ftps()
        except Exception as exc:  # noqa: BLE001
            raise AdapterError(f"Bambu FTPS list failed for '{self.printer.name}': {exc}") from exc

        found: dict[str, RemoteFileEntry] = {}
        try:
            for directory in ("", "orcapod"):
                try:
                    names = ftps.nlst(directory) if directory else ftps.nlst()
                except ftplib.all_errors:
                    continue
                for raw in names:
                    clean = str(raw).lstrip("/")
                    if directory and not clean.startswith(f"{directory}/"):
                        clean = f"{directory}/{clean}"
                    lower = clean.lower()
                    if lower.endswith((".gcode.3mf", ".3mf", ".gcode")):
                        found[clean] = RemoteFileEntry(
                            remote_path=clean,
                            filename=PurePosixPath(clean).name,
                        )
        finally:
            try:
                ftps.quit()
            except Exception:  # noqa: BLE001
                ftps.close()

        return list(found.values())

    def delete_file(self, remote_path: str) -> None:
        clean = remote_path.lstrip("/")
        try:
            ftps = self._open_ftps()
        except Exception as exc:  # noqa: BLE001
            raise AdapterError(f"Bambu FTPS delete connect failed: {exc}") from exc

        try:
            ftps.delete(clean)
        except Exception as exc:  # noqa: BLE001
            raise AdapterError(f"Bambu FTPS delete failed for '{clean}': {exc}") from exc
        finally:
            try:
                ftps.quit()
            except Exception:  # noqa: BLE001
                ftps.close()

    def _publish_mqtt(self, payload: dict[str, Any]) -> None:
        host, access_code = self._require_ip_and_code()
        serial = self.credentials.get("serial", "").strip()
        if not serial:
            raise AdapterError(
                f"Printer '{self.printer.name}' requires its Bambu Serial Number for MQTT commands."
            )

        port = self.printer.port or 8883
        topic = f"device/{serial}/request"
        client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
        client.tls_set(cert_reqs=ssl.CERT_NONE)
        client.tls_insecure_set(True)
        client.username_pw_set("bblp", access_code)

        try:
            client.connect(host, port, keepalive=15)
            client.loop_start()
            info = client.publish(topic, json.dumps(payload), qos=1)
            info.wait_for_publish(timeout=self.settings.adapter_connect_timeout)
        except Exception as exc:  # noqa: BLE001
            raise AdapterError(f"Bambu MQTT command failed for '{self.printer.name}': {exc}") from exc
        finally:
            try:
                client.loop_stop()
                client.disconnect()
            except Exception:  # noqa: BLE001
                pass

    def start_file(
        self,
        remote_path: str,
        slot_index: int | None = None,
        local_vault_path: Path | None = None,
    ) -> None:
        _ = local_vault_path
        payload = build_bambu_project_file_payload(
            remote_path=remote_path,
            slot_count=self.printer.slot_count,
            slot_index=slot_index,
        )
        self._publish_mqtt(payload)

    def pause(self) -> None:
        self._publish_mqtt({"print": {"sequence_id": str(int(time.time())), "command": "pause"}})

    def resume(self) -> None:
        self._publish_mqtt({"print": {"sequence_id": str(int(time.time())), "command": "resume"}})

    def cancel(self) -> None:
        self._publish_mqtt({"print": {"sequence_id": str(int(time.time())), "command": "stop"}})


def _opt_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        return round(float(val), 2)
    except (TypeError, ValueError):
        return None

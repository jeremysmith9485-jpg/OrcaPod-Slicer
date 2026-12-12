"""Camera source resolution, go2rtc dynamic stream registration, and JPEG snapshot proxy."""

from __future__ import annotations

from urllib.parse import urlparse

import httpx

from app.adapters.base import AdapterError, parse_printer_credentials
from app.config import Settings
from app.db.models import Printer
from app.slicer.runner import safe_slug


def resolve_raw_camera_source(printer: Printer) -> tuple[str | None, str | None]:
    """Return (stream_url, optional_snapshot_url) for a printer's camera."""
    if printer.camera_url:
        custom = printer.camera_url.strip()
        if custom:
            snap = custom.replace("action=stream", "action=snapshot") if "action=stream" in custom else None
            return custom, snap

    if not printer.host_ip:
        return None, None

    ip = printer.host_ip.strip()
    creds = parse_printer_credentials(printer)

    if printer.adapter_type == "moonraker":
        return (
            f"http://{ip}/webcam/?action=stream",
            f"http://{ip}/webcam/?action=snapshot",
        )
    if printer.adapter_type == "bambu_lan":
        code = creds.get("access_code", "").strip()
        if not code:
            return None, None
        return f"rtsps://bblp:{code}@{ip}:322/streaming/live/1", None
    if printer.adapter_type in ("elegoo_sdcp", "elegoo_link"):
        return f"http://{ip}:3031/video", None

    return None, None


def has_embedded_credentials_or_rtsp(url: str) -> bool:
    """Return True if exposing this URL directly to a browser would leak credentials or fail playback."""
    parsed = urlparse(url)
    if parsed.scheme.lower() in ("rtsp", "rtsps"):
        return True
    return bool(parsed.username or parsed.password)


def stream_name_for_printer(printer: Printer) -> str:
    return f"orcapod_{printer.id}_{safe_slug(printer.name)}"


def resolve_camera_info(
    printer: Printer,
    settings: Settings,
    request_host: str = "localhost",
    http_transport: httpx.BaseTransport | None = None,
) -> dict:
    """Register camera in go2rtc when reachable, otherwise return safe direct MJPEG or offline status."""
    raw_stream, _raw_snap = resolve_raw_camera_source(printer)
    if not raw_stream:
        return {
            "printer_id": printer.id,
            "has_camera": False,
            "mode": "none",
            "stream_name": None,
            "stream_url": None,
            "snapshot_url": None,
            "go2rtc_online": False,
            "note": "No camera URL configured for this printer.",
        }

    stream_name = stream_name_for_printer(printer)
    try:
        with httpx.Client(
            base_url=settings.go2rtc_api_url.rstrip("/"),
            timeout=1.5,
            transport=http_transport,
        ) as client:
            resp = client.put(
                "/api/streams",
                params={"name": stream_name, "src": raw_stream},
            )
            resp.raise_for_status()

        public_base = (settings.go2rtc_public_url or f"http://{request_host}:1984").rstrip("/")
        return {
            "printer_id": printer.id,
            "has_camera": True,
            "mode": "go2rtc",
            "stream_name": stream_name,
            "stream_url": f"{public_base}/stream.html?src={stream_name}&mode=webrtc,mse,mjpeg",
            "snapshot_url": f"/api/printers/{printer.id}/camera/snapshot",
            "go2rtc_online": True,
            "note": None,
        }
    except httpx.HTTPError:
        if raw_stream.lower().startswith(("http://", "https://")) and not has_embedded_credentials_or_rtsp(raw_stream):
            return {
                "printer_id": printer.id,
                "has_camera": True,
                "mode": "mjpeg",
                "stream_name": stream_name,
                "stream_url": raw_stream,
                "snapshot_url": f"/api/printers/{printer.id}/camera/snapshot" if _raw_snap else None,
                "go2rtc_online": False,
                "note": "Streaming directly via MJPEG (go2rtc service offline).",
            }

        return {
            "printer_id": printer.id,
            "has_camera": True,
            "mode": "go2rtc_offline",
            "stream_name": stream_name,
            "stream_url": None,
            "snapshot_url": None,
            "go2rtc_online": False,
            "note": "Start go2rtc (included in docker-compose) to transcode RTSPS/authenticated camera feeds securely.",
        }


def fetch_camera_snapshot(
    printer: Printer,
    settings: Settings,
    http_transport: httpx.BaseTransport | None = None,
) -> bytes:
    """Fetch a single JPEG frame from go2rtc or direct HTTP snapshot URL."""
    raw_stream, raw_snap = resolve_raw_camera_source(printer)
    if not raw_stream:
        raise AdapterError("No camera configured for this printer.")

    stream_name = stream_name_for_printer(printer)
    try:
        with httpx.Client(
            base_url=settings.go2rtc_api_url.rstrip("/"),
            timeout=2.5,
            transport=http_transport,
        ) as client:
            client.put("/api/streams", params={"name": stream_name, "src": raw_stream})
            snap_resp = client.get("/api/frame.jpeg", params={"src": stream_name})
            snap_resp.raise_for_status()
            if snap_resp.content:
                return snap_resp.content
    except httpx.HTTPError:
        pass

    if raw_snap and raw_snap.lower().startswith(("http://", "https://")):
        try:
            with httpx.Client(timeout=2.5, transport=http_transport) as direct:
                resp = direct.get(raw_snap)
                resp.raise_for_status()
                return resp.content
        except httpx.HTTPError as exc:
            raise AdapterError(f"Camera snapshot failed: {exc}") from exc

    raise AdapterError("Camera snapshot unavailable (go2rtc offline or stream unreachable).")

"""Base printer adapter interface, telemetry dataclasses, and credential helpers."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from app.config import Settings
from app.db.models import Printer


def iso_utcnow() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class AdapterError(RuntimeError):
    """Raised when a printer protocol adapter fails to communicate or execute a command."""


@dataclass(frozen=True, slots=True)
class DiscoveredSlotTray:
    """Filament slot metadata discovered automatically from a printer (e.g. Bambu AMS)."""

    slot_index: int
    material: str | None
    color_hex: str | None
    remain_pct: int | None = None
    rfid_uid: str | None = None


@dataclass(slots=True)
class PrinterTelemetry:
    """Normalized live status snapshot for any printer protocol."""

    online: bool
    state: str
    nozzle_temp: float | None = None
    nozzle_target: float | None = None
    bed_temp: float | None = None
    bed_target: float | None = None
    chamber_temp: float | None = None
    progress_pct: float | None = None
    remaining_seconds: int | None = None
    active_filename: str | None = None
    ams_trays: list[DiscoveredSlotTray] | None = None
    message: str | None = None
    updated_at: str = field(default_factory=iso_utcnow)


@dataclass(frozen=True, slots=True)
class RemoteFileEntry:
    """File stored locally on a printer (or SD export directory)."""

    remote_path: str
    filename: str
    size_bytes: int | None = None
    modified_ts: float | None = None


def parse_printer_credentials(printer: Printer) -> dict[str, str]:
    """Safely parse credentials_json into a string-valued dictionary."""
    if not printer.credentials_json:
        return {}
    try:
        parsed = json.loads(printer.credentials_json)
    except json.JSONDecodeError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {str(k): str(v) for k, v in parsed.items() if v not in (None, "")}


class BasePrinterAdapter(ABC):
    """Unified interface implemented by every OrcaPod printer protocol driver."""

    adapter_type: str = "base"
    live_supported: bool = True

    def __init__(self, printer: Printer, settings: Settings) -> None:
        self.printer = printer
        self.settings = settings
        self.credentials = parse_printer_credentials(printer)

    @abstractmethod
    def get_status(self) -> PrinterTelemetry:
        """Query live telemetry from the printer (never raises on simple offline state)."""

    def test_connection(self) -> PrinterTelemetry:
        """Verify connectivity and return current telemetry."""
        return self.get_status()

    @abstractmethod
    def upload_file(self, local_path: Path, remote_path: str) -> RemoteFileEntry:
        """Upload a sliced file to the printer's local storage without starting a print."""

    @abstractmethod
    def list_files(self) -> list[RemoteFileEntry]:
        """List printable files currently stored on the printer."""

    @abstractmethod
    def delete_file(self, remote_path: str) -> None:
        """Delete a file from the printer's local storage."""

    @abstractmethod
    def start_file(
        self,
        remote_path: str,
        slot_index: int | None = None,
        local_vault_path: Path | None = None,
    ) -> None:
        """Start printing a file already staged on the printer."""

    @abstractmethod
    def pause(self) -> None:
        """Pause the active print job."""

    @abstractmethod
    def resume(self) -> None:
        """Resume a paused print job."""

    @abstractmethod
    def cancel(self) -> None:
        """Cancel the active print job."""

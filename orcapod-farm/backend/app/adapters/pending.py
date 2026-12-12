"""Graceful placeholder adapter for Milestone 4 protocols (Elegoo CC1/CC2, Snapmaker)."""

from __future__ import annotations

from pathlib import Path

from app.adapters.base import (
    AdapterError,
    BasePrinterAdapter,
    PrinterTelemetry,
    RemoteFileEntry,
    iso_utcnow,
)


class PendingMilestone4Adapter(BasePrinterAdapter):
    """Placeholder adapter allowing vault staging until Milestone 4 protocol drivers land."""

    live_supported = False

    def __init__(self, printer, settings) -> None:  # type: ignore[no-untyped-def]
        super().__init__(printer, settings)
        self.adapter_type = printer.adapter_type

    def get_status(self) -> PrinterTelemetry:
        return PrinterTelemetry(
            online=False,
            state="offline",
            message=f"{self.adapter_type} adapter activates in Milestone 4 — files stage in Vault",
            updated_at=iso_utcnow(),
        )

    def upload_file(self, local_path: Path, remote_path: str) -> RemoteFileEntry:
        raise AdapterError(f"Direct LAN upload for '{self.adapter_type}' activates in Milestone 4.")

    def list_files(self) -> list[RemoteFileEntry]:
        raise AdapterError(f"Remote file listing for '{self.adapter_type}' activates in Milestone 4.")

    def delete_file(self, remote_path: str) -> None:
        raise AdapterError(f"Remote file delete for '{self.adapter_type}' activates in Milestone 4.")

    def start_file(
        self,
        remote_path: str,
        slot_index: int | None = None,
        local_vault_path: Path | None = None,
    ) -> None:
        raise AdapterError(f"Remote print start for '{self.adapter_type}' activates in Milestone 4.")

    def pause(self) -> None:
        raise AdapterError(f"Remote pause for '{self.adapter_type}' activates in Milestone 4.")

    def resume(self) -> None:
        raise AdapterError(f"Remote resume for '{self.adapter_type}' activates in Milestone 4.")

    def cancel(self) -> None:
        raise AdapterError(f"Remote cancel for '{self.adapter_type}' activates in Milestone 4.")

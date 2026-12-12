"""Manual SD card staging adapter for stock Marlin printers such as FLSUN SR."""

from __future__ import annotations

import shutil
from pathlib import Path

from app.adapters.base import (
    AdapterError,
    BasePrinterAdapter,
    PrinterTelemetry,
    RemoteFileEntry,
    iso_utcnow,
)
from app.slicer.runner import safe_slug


class ManualSdAdapter(BasePrinterAdapter):
    """Exports .gcode files to /data/sd_export/<printer>/ and supports manual job tracking."""

    adapter_type = "manual_sd"
    live_supported = True

    def _sd_dir(self) -> Path:
        sd_dir = self.settings.sd_export_dir / safe_slug(self.printer.name)
        sd_dir.mkdir(parents=True, exist_ok=True)
        return sd_dir

    def get_status(self) -> PrinterTelemetry:
        state = "printing" if self.printer.status == "printing" else "idle"
        if self.printer.status == "paused":
            state = "paused"
        return PrinterTelemetry(
            online=True,
            state=state,
            message="Stock Marlin — local SD export folder",
            updated_at=iso_utcnow(),
        )

    def upload_file(self, local_path: Path, remote_path: str) -> RemoteFileEntry:
        sd_dir = self._sd_dir()
        dest = sd_dir / Path(remote_path).name
        if local_path.resolve() != dest.resolve():
            shutil.copy2(local_path, dest)
        return RemoteFileEntry(
            remote_path=str(dest),
            filename=dest.name,
            size_bytes=dest.stat().st_size,
            modified_ts=dest.stat().st_mtime,
        )

    def list_files(self) -> list[RemoteFileEntry]:
        sd_dir = self._sd_dir()
        entries: list[RemoteFileEntry] = []
        for path in sorted(sd_dir.iterdir()):
            if path.is_file() and path.name.lower().endswith((".gcode", ".3mf")):
                stat = path.stat()
                entries.append(
                    RemoteFileEntry(
                        remote_path=str(path),
                        filename=path.name,
                        size_bytes=stat.st_size,
                        modified_ts=stat.st_mtime,
                    )
                )
        return entries

    def delete_file(self, remote_path: str) -> None:
        sd_dir = self._sd_dir().resolve()
        candidate = Path(remote_path)
        if not candidate.is_absolute():
            candidate = sd_dir / candidate.name
        resolved = candidate.resolve()
        if not resolved.is_relative_to(sd_dir):
            raise AdapterError("Refused to delete file outside printer SD export directory.")
        resolved.unlink(missing_ok=True)

    def start_file(
        self,
        remote_path: str,
        slot_index: int | None = None,
        local_vault_path: Path | None = None,
    ) -> None:
        # Operator starts the exported .gcode from the printer SD card; tracked as active PrintJob.
        _ = (remote_path, slot_index, local_vault_path)

    def pause(self) -> None:
        pass

    def resume(self) -> None:
        pass

    def cancel(self) -> None:
        pass

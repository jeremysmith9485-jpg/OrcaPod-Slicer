"""Adapter factory resolving the right driver for a Printer record."""

from __future__ import annotations

from typing import Any

from app.adapters.bambu_lan import BambuLanAdapter
from app.adapters.base import BasePrinterAdapter
from app.adapters.elegoo_link import ElegooLinkAdapter
from app.adapters.elegoo_sdcp import ElegooSdcpAdapter
from app.adapters.manual_sd import ManualSdAdapter
from app.adapters.moonraker import MoonrakerAdapter
from app.adapters.pending import PendingMilestone4Adapter
from app.adapters.snapmaker import SnapmakerAdapter
from app.config import Settings
from app.db.models import Printer


def get_printer_adapter(
    printer: Printer,
    settings: Settings,
    app_state: Any = None,
) -> BasePrinterAdapter:
    """Instantiate the protocol adapter for a printer, honoring test overrides."""
    if app_state is not None:
        override = getattr(app_state, "adapter_factory_override", None)
        if override is not None:
            return override(printer, settings)

    if printer.adapter_type == "moonraker":
        return MoonrakerAdapter(printer, settings)
    if printer.adapter_type == "bambu_lan":
        return BambuLanAdapter(printer, settings)
    if printer.adapter_type == "elegoo_sdcp":
        return ElegooSdcpAdapter(printer, settings)
    if printer.adapter_type == "elegoo_link":
        return ElegooLinkAdapter(printer, settings)
    if printer.adapter_type == "snapmaker":
        return SnapmakerAdapter(printer, settings)
    if printer.adapter_type == "manual_sd":
        return ManualSdAdapter(printer, settings)
    return PendingMilestone4Adapter(printer, settings)

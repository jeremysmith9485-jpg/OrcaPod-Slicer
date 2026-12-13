"""Pydantic v2 request and response schemas for OrcaPod API."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator

BedShape = Literal["rectangular", "circular"]
AdapterType = Literal[
    "moonraker",
    "bambu_lan",
    "elegoo_sdcp",
    "elegoo_link",
    "snapmaker",
    "manual_sd",
]
SpoolStatus = Literal["shelf", "loaded", "empty", "archived"]
SyncSource = Literal["manual", "ams_auto", "canvas_auto"]


# --- Printer Profiles ---


class PrinterProfileBase(BaseModel):
    slug: str = Field(min_length=2, max_length=80)
    name: str = Field(min_length=2, max_length=120)
    manufacturer: str = Field(min_length=1, max_length=80)
    default_adapter_type: AdapterType
    bed_shape: BedShape = "rectangular"
    bed_x: float = Field(gt=0)
    bed_y: float = Field(gt=0)
    bed_z: float = Field(gt=0)
    bed_diameter: float | None = Field(default=None, gt=0)
    enclosed: bool = False
    heated_chamber: bool = False
    max_nozzle_temp: int = Field(default=300, ge=150, le=500)
    max_bed_temp: int = Field(default=100, ge=0, le=200)
    max_chamber_temp: int = Field(default=0, ge=0, le=150)
    default_nozzle_diameter: float = Field(default=0.4, gt=0, le=2.0)
    default_slot_count: int = Field(default=1, ge=1, le=32)
    default_port: int | None = Field(default=None, ge=1, le=65535)
    output_format: Literal[".gcode", ".gcode.3mf"] = ".gcode"
    orca_machine_json_path: str | None = None
    notes: str | None = None


class PrinterProfileCreate(PrinterProfileBase):
    pass


class PrinterProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    manufacturer: str | None = Field(default=None, min_length=1, max_length=80)
    default_adapter_type: AdapterType | None = None
    bed_shape: BedShape | None = None
    bed_x: float | None = Field(default=None, gt=0)
    bed_y: float | None = Field(default=None, gt=0)
    bed_z: float | None = Field(default=None, gt=0)
    bed_diameter: float | None = Field(default=None, gt=0)
    enclosed: bool | None = None
    heated_chamber: bool | None = None
    max_nozzle_temp: int | None = Field(default=None, ge=150, le=500)
    max_bed_temp: int | None = Field(default=None, ge=0, le=200)
    max_chamber_temp: int | None = Field(default=None, ge=0, le=150)
    default_nozzle_diameter: float | None = Field(default=None, gt=0, le=2.0)
    default_slot_count: int | None = Field(default=None, ge=1, le=32)
    default_port: int | None = Field(default=None, ge=1, le=65535)
    output_format: Literal[".gcode", ".gcode.3mf"] | None = None
    orca_machine_json_path: str | None = None
    notes: str | None = None


class PrinterProfileRead(PrinterProfileBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime


# --- Filaments & Spools ---


class FilamentBase(BaseModel):
    material: str = Field(min_length=1, max_length=40)
    brand: str = Field(min_length=1, max_length=80)
    color_name: str = Field(min_length=1, max_length=80)
    color_hex: str = Field(default="#38BDF8", min_length=4, max_length=16)
    diameter_mm: float = Field(default=1.75, gt=0, le=3.5)
    requires_enclosure: bool = False
    requires_heated_chamber: bool = False
    requires_hardened_nozzle: bool = False
    min_nozzle_temp: int = Field(default=200, ge=150, le=450)
    min_bed_temp: int = Field(default=55, ge=0, le=180)
    density_g_cm3: float = Field(default=1.24, gt=0.1, le=5.0)


class FilamentCreate(FilamentBase):
    pass


class FilamentUpdate(BaseModel):
    material: str | None = Field(default=None, min_length=1, max_length=40)
    brand: str | None = Field(default=None, min_length=1, max_length=80)
    color_name: str | None = Field(default=None, min_length=1, max_length=80)
    color_hex: str | None = Field(default=None, min_length=4, max_length=16)
    diameter_mm: float | None = Field(default=None, gt=0, le=3.5)
    requires_enclosure: bool | None = None
    requires_heated_chamber: bool | None = None
    requires_hardened_nozzle: bool | None = None
    min_nozzle_temp: int | None = Field(default=None, ge=150, le=450)
    min_bed_temp: int | None = Field(default=None, ge=0, le=180)
    density_g_cm3: float | None = Field(default=None, gt=0.1, le=5.0)


class FilamentRead(FilamentBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime


class SpoolBase(BaseModel):
    filament_id: int
    label: str | None = Field(default=None, max_length=120)
    initial_grams: float = Field(default=1000.0, gt=0, le=10000)
    remaining_grams: float = Field(default=1000.0, ge=0, le=10000)
    rfid_uid: str | None = Field(default=None, max_length=120)
    status: SpoolStatus = "shelf"
    location_note: str | None = Field(default=None, max_length=120)


class SpoolCreate(SpoolBase):
    pass


class SpoolUpdate(BaseModel):
    filament_id: int | None = None
    label: str | None = Field(default=None, max_length=120)
    initial_grams: float | None = Field(default=None, gt=0, le=10000)
    remaining_grams: float | None = Field(default=None, ge=0, le=10000)
    rfid_uid: str | None = Field(default=None, max_length=120)
    status: SpoolStatus | None = None
    location_note: str | None = Field(default=None, max_length=120)


class SpoolRead(SpoolBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    updated_at: datetime
    filament: FilamentRead


# --- Printers & Slots ---


class PrinterSlotRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    printer_id: int
    slot_index: int
    slot_label: str
    spool_id: int | None
    sync_source: SyncSource
    updated_at: datetime
    spool: SpoolRead | None = None


class PrinterCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    profile_id: int
    nozzle_diameter: float | None = Field(default=None, gt=0, le=2.0)
    hardened_nozzle: bool = False
    adapter_type: AdapterType | None = None
    host_ip: str | None = Field(default=None, max_length=120)
    port: int | None = Field(default=None, ge=1, le=65535)
    credentials: dict[str, Any] | None = None
    camera_url: str | None = Field(default=None, max_length=255)
    slot_count: int | None = Field(default=None, ge=1, le=32)
    bed_clear: bool = True
    enabled: bool = True
    notes: str | None = None


class PrinterUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    profile_id: int | None = None
    nozzle_diameter: float | None = Field(default=None, gt=0, le=2.0)
    hardened_nozzle: bool | None = None
    adapter_type: AdapterType | None = None
    host_ip: str | None = Field(default=None, max_length=120)
    port: int | None = Field(default=None, ge=1, le=65535)
    credentials: dict[str, Any] | None = None
    camera_url: str | None = Field(default=None, max_length=255)
    slot_count: int | None = Field(default=None, ge=1, le=32)
    bed_clear: bool | None = None
    status: str | None = Field(default=None, max_length=32)
    enabled: bool | None = None
    notes: str | None = None


class PrinterRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    profile_id: int
    nozzle_diameter: float
    hardened_nozzle: bool
    adapter_type: str
    host_ip: str | None
    port: int | None
    camera_url: str | None
    slot_count: int
    bed_clear: bool
    status: str
    enabled: bool
    notes: str | None
    last_seen_at: datetime | None
    created_at: datetime
    updated_at: datetime
    credentials_json: str | None = Field(default=None, exclude=True)
    profile: PrinterProfileRead
    slots: list[PrinterSlotRead] = []

    @computed_field
    @property
    def has_credentials(self) -> bool:
        if not self.credentials_json:
            return False
        try:
            parsed = json.loads(self.credentials_json)
            return isinstance(parsed, dict) and any(
                v not in (None, "") for v in parsed.values()
            )
        except json.JSONDecodeError:
            return False

    @computed_field
    @property
    def credential_keys(self) -> list[str]:
        if not self.credentials_json:
            return []
        try:
            parsed = json.loads(self.credentials_json)
            if isinstance(parsed, dict):
                return sorted(k for k, v in parsed.items() if v not in (None, ""))
        except json.JSONDecodeError:
            pass
        return []


class BedClearRequest(BaseModel):
    bed_clear: bool


# --- Matrix ---


class SlotAssignRequest(BaseModel):
    spool_id: int | None = None


class SlotQuickLoadRequest(BaseModel):
    filament_id: int | None = None
    new_filament: FilamentCreate | None = None
    label: str | None = Field(default=None, max_length=120)
    initial_grams: float = Field(default=1000.0, gt=0, le=10000)
    remaining_grams: float = Field(default=1000.0, ge=0, le=10000)

    @model_validator(mode="after")
    def validate_filament_source(self) -> SlotQuickLoadRequest:
        if self.filament_id is None and self.new_filament is None:
            raise ValueError("Provide either filament_id or new_filament.")
        if self.filament_id is not None and self.new_filament is not None:
            raise ValueError("Provide only one of filament_id or new_filament.")
        return self


class MatrixSummary(BaseModel):
    total_printers: int
    ready_printers: int
    total_slots: int
    loaded_slots: int
    low_stock_slots: int
    materials_loaded: dict[str, int]


class MatrixResponse(BaseModel):
    printers: list[PrinterRead]
    shelf_spools: list[SpoolRead]
    summary: MatrixSummary
    low_stock_threshold: float


# --- System ---


class HealthResponse(BaseModel):
    status: str
    version: str
    orcaslicer_detected: bool
    orcaslicer_bin: str | None
    sliced_output_dir: str | None = None
    profiles_count: int
    printers_count: int
    filaments_count: int
    spools_count: int


class DemoFarmSeedResponse(BaseModel):
    created_printers: int
    total_printers: int
    created_spools: int
    total_spools: int


# --- Projects, Capability Matching & Slicing (Milestone 2) ---


class Extracted3mfIntentRead(BaseModel):
    is_3mf: bool = False
    has_project_settings: bool = False
    material: str | None = None
    nozzle_diameter: float | None = None
    layer_height: float | None = None
    wall_loops: int | None = None
    infill_percent: int | None = None
    infill_pattern: str | None = None
    supports_enabled: bool | None = None
    brim_enabled: bool | None = None
    color_count: int | None = None
    filament_colors: list[str] = []
    source_printer_model: str | None = None
    nozzle_temperature: int | None = None
    bed_temperature: int | None = None
    chamber_temperature: int | None = None
    filament_profile_name: str | None = None
    process_profile_name: str | None = None
    initial_layer_height: float | None = None
    top_shell_layers: int | None = None
    bottom_shell_layers: int | None = None
    support_type: str | None = None
    brim_type: str | None = None
    brim_width: float | None = None
    outer_wall_speed: float | None = None
    inner_wall_speed: float | None = None
    sparse_infill_speed: float | None = None
    fan_min_speed: int | None = None
    fan_max_speed: int | None = None
    curr_bed_type: str | None = None
    nozzle_temperature_initial_layer: int | None = None
    bed_temperature_initial_layer: int | None = None
    retraction_length: float | None = None
    flow_ratio: float | None = None
    config_keys_found: int = 0


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    source_filename: str
    bbox_x: float | None
    bbox_y: float | None
    bbox_z: float | None
    bounding_circle_diameter: float | None
    triangle_count: int | None
    file_size_bytes: int | None
    origin_source: str
    category: str | None = None
    created_at: datetime
    detected_intent: Extracted3mfIntentRead | None = None


class InboxScanResponse(BaseModel):
    imported_count: int
    imported_projects: list[ProjectRead]
    errors: list[str]


class ProcessOverridesSchema(BaseModel):
    layer_height: float = Field(default=0.20, ge=0.04, le=1.2)
    wall_loops: int = Field(default=3, ge=1, le=20)
    infill_percent: int = Field(default=15, ge=0, le=100)
    infill_pattern: str = Field(default="gyroid", min_length=1, max_length=40)
    supports_enabled: bool = False
    brim_enabled: bool = False
    preserve_3mf_settings: bool = False


class MaterialRequirementsRead(BaseModel):
    material: str
    filament_id: int | None
    filament_name: str | None
    requires_enclosure: bool
    requires_heated_chamber: bool
    requires_hardened_nozzle: bool
    min_nozzle_temp: int
    min_bed_temp: int
    min_chamber_temp: int = 0


class CapabilityPreviewRequest(BaseModel):
    project_id: int
    material: str = Field(default="PLA", min_length=1, max_length=40)
    filament_id: int | None = None
    nozzle_diameter: float = Field(default=0.4, gt=0, le=2.0)
    color_count: int = Field(default=1, ge=1, le=16)
    require_loaded_filament: bool = False


class PrinterCapabilityItem(BaseModel):
    printer_id: int
    printer_name: str
    profile_id: int
    profile_slug: str
    profile_name: str
    adapter_type: str
    bed_shape: BedShape
    bed_x: float
    bed_y: float
    bed_z: float
    bed_diameter: float | None
    nozzle_diameter: float
    hardened_nozzle: bool
    enclosed: bool
    heated_chamber: bool
    slot_count: int
    output_format: str
    capable: bool
    reasons: list[str]
    needs_rotation: bool
    filament_loaded: bool
    dedup_group_key: str


class CapabilityPreviewResponse(BaseModel):
    project: ProjectRead
    material_requirements: MaterialRequirementsRead
    matched_count: int
    skipped_count: int
    unique_profiles_count: int
    printers: list[PrinterCapabilityItem]


class SliceBatchCreateRequest(BaseModel):
    project_id: int
    material: str = Field(default="PLA", min_length=1, max_length=40)
    filament_id: int | None = None
    nozzle_diameter: float = Field(default=0.4, gt=0, le=2.0)
    color_count: int = Field(default=1, ge=1, le=16)
    require_loaded_filament: bool = False
    printer_ids: list[int] | None = None
    category: str | None = Field(default=None, max_length=160)
    overrides: ProcessOverridesSchema = Field(default_factory=ProcessOverridesSchema)
    run_sync: bool = False


class SlicedArtifactRead(BaseModel):
    id: int
    batch_id: int
    printer_profile_id: int
    profile_slug: str
    profile_name: str
    nozzle_diameter: float
    output_format: str
    artifact_filename: str
    has_thumbnail: bool
    estimated_seconds: int | None
    filament_grams: float | None
    file_size_bytes: int | None
    status: str
    error_message: str | None
    slice_duration_ms: int | None
    created_at: datetime
    target_printer_names: list[str] = []
    relative_output_path: str | None = None


class StagedPrinterFileRead(BaseModel):
    id: int
    printer_id: int
    printer_name: str
    adapter_type: str
    printer_bed_clear: bool
    artifact_id: int | None
    artifact_filename: str | None
    target_material: str | None
    category: str | None = None
    remote_path: str
    file_size_bytes: int | None
    upload_status: str
    verified_on_printer: bool
    estimated_seconds: int | None
    filament_grams: float | None
    filament_matches: bool
    uploaded_at: datetime


class SliceBatchRead(BaseModel):
    id: int
    project_id: int
    project_name: str
    filament_id: int | None
    target_material: str
    nozzle_diameter: float
    color_count: int
    category: str | None = None
    overrides: ProcessOverridesSchema
    status: str
    error_message: str | None
    created_at: datetime
    completed_at: datetime | None
    source_intent: Extracted3mfIntentRead | None = None
    artifacts: list[SlicedArtifactRead]
    staged_files: list[StagedPrinterFileRead]


class SettingComparisonItem(BaseModel):
    key: str
    label: str
    category: str
    source_value: str | None = None
    artifact_value: str | None = None
    matched: bool


class ProjectSettingsRead(BaseModel):
    project_id: int
    project_name: str
    source_filename: str
    detected_intent: Extracted3mfIntentRead
    raw_settings: dict[str, str]


class ArtifactSettingsInspectionRead(BaseModel):
    artifact_id: int
    profile_name: str
    profile_slug: str
    output_format: str
    artifact_filename: str
    preserve_3mf_settings: bool
    source_printer_model: str | None = None
    target_printer_model: str | None = None
    target_gcode_flavor: str | None = None
    target_nozzle_diameter: str | None = None
    source_keys_count: int
    artifact_keys_count: int
    matched_count: int
    compared_count: int
    comparisons: list[SettingComparisonItem]
    raw_artifact_settings: dict[str, str]


# --- Telemetry, Storage Sync, Remote Start & Control (Milestone 3) ---


class DiscoveredSlotTrayRead(BaseModel):
    slot_index: int
    material: str | None
    color_hex: str | None
    remain_pct: int | None = None
    rfid_uid: str | None = None


class PrinterTelemetryRead(BaseModel):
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
    ams_trays: list[DiscoveredSlotTrayRead] | None = None
    message: str | None = None
    updated_at: str


class PrintJobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    printer_id: int
    printer_file_id: int | None
    spool_id: int | None
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    estimated_grams: float | None
    created_at: datetime


class PrinterMonitorCardRead(BaseModel):
    printer: PrinterRead
    telemetry: PrinterTelemetryRead
    active_job: PrintJobRead | None = None


class MonitorSummary(BaseModel):
    total: int
    printing: int
    idle_ready: int
    needs_clearing: int
    paused_or_error: int
    offline: int


class MonitorSnapshotResponse(BaseModel):
    printers: list[PrinterMonitorCardRead]
    summary: MonitorSummary


class PrinterControlRequest(BaseModel):
    action: Literal["pause", "resume", "cancel", "complete_manual"]


class RemoteStartRequest(BaseModel):
    slot_index: int | None = Field(default=None, ge=1, le=32)
    force: bool = False


class StorageSyncResponse(BaseModel):
    printer_id: int
    discovered_count: int
    imported_count: int
    verified_count: int
    files: list[StagedPrinterFileRead]


class SnapmakerPairResponse(BaseModel):
    printer_id: int
    paired: bool
    token_saved: bool
    message: str


class CameraInfoRead(BaseModel):
    printer_id: int
    has_camera: bool
    mode: str
    stream_name: str | None = None
    stream_url: str | None = None
    snapshot_url: str | None = None
    go2rtc_online: bool
    note: str | None = None


# --- Milestone 5: OrcaSlicer Ingest & Thin Fork Bridge ---


class OrcaSlicerIngestResponse(BaseModel):
    project: ProjectRead
    detected_intent: Extracted3mfIntentRead
    applied_material: str
    applied_nozzle_diameter: float
    applied_color_count: int
    applied_overrides: ProcessOverridesSchema
    capable_printer_count: int
    capable_printer_names: list[str]
    applied_category: str | None = None
    batch: SliceBatchRead | None = None
    message: str


class OrcaSlicerBridgeConfigRead(BaseModel):
    ingest_url: str
    web_ui_url: str
    orcaslicer_detected: bool
    orcaslicer_bin: str | None = None
    suggested_orcapod_json: dict[str, Any]
    cli_command_example: str
    print_host_webui_hint: str


# --- Output Category Library ---


class CategoryLibraryResponse(BaseModel):
    active_category: str | None = None
    categories: list[str] = []
    sliced_output_dir: str | None = None


class CategoryCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    set_active: bool = False


class ActiveCategoryRequest(BaseModel):
    category: str | None = Field(default=None, max_length=160)


class ProjectCategoryUpdate(BaseModel):
    category: str | None = Field(default=None, max_length=160)


class BatchCategoryUpdate(BaseModel):
    category: str | None = Field(default=None, max_length=160)

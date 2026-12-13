export type BedShape = "rectangular" | "circular";

export type AdapterType =
  | "moonraker"
  | "bambu_lan"
  | "elegoo_sdcp"
  | "elegoo_link"
  | "snapmaker"
  | "manual_sd";

export type SpoolStatus = "shelf" | "loaded" | "empty" | "archived";

export interface PrinterProfile {
  id: number;
  slug: string;
  name: string;
  manufacturer: string;
  default_adapter_type: AdapterType;
  bed_shape: BedShape;
  bed_x: number;
  bed_y: number;
  bed_z: number;
  bed_diameter: number | null;
  enclosed: boolean;
  heated_chamber: boolean;
  max_nozzle_temp: number;
  max_bed_temp: number;
  max_chamber_temp: number;
  default_nozzle_diameter: number;
  default_slot_count: number;
  default_port: number | null;
  output_format: ".gcode" | ".gcode.3mf";
  orca_machine_json_path: string | null;
  notes: string | null;
  created_at: string;
}

export interface Filament {
  id: number;
  material: string;
  brand: string;
  color_name: string;
  color_hex: string;
  diameter_mm: number;
  requires_enclosure: boolean;
  requires_heated_chamber: boolean;
  requires_hardened_nozzle: boolean;
  min_nozzle_temp: number;
  min_bed_temp: number;
  density_g_cm3: number;
  created_at: string;
}

export interface FilamentCreate {
  material: string;
  brand: string;
  color_name: string;
  color_hex: string;
  diameter_mm?: number;
  requires_enclosure?: boolean;
  requires_heated_chamber?: boolean;
  requires_hardened_nozzle?: boolean;
  min_nozzle_temp?: number;
  min_bed_temp?: number;
  density_g_cm3?: number;
}

export interface Spool {
  id: number;
  filament_id: number;
  label: string | null;
  initial_grams: number;
  remaining_grams: number;
  rfid_uid: string | null;
  status: SpoolStatus;
  location_note: string | null;
  created_at: string;
  updated_at: string;
  filament: Filament;
}

export interface PrinterSlot {
  id: number;
  printer_id: number;
  slot_index: number;
  slot_label: string;
  spool_id: number | null;
  sync_source: "manual" | "ams_auto" | "canvas_auto";
  updated_at: string;
  spool: Spool | null;
}

export interface Printer {
  id: number;
  name: string;
  profile_id: number;
  nozzle_diameter: number;
  hardened_nozzle: boolean;
  adapter_type: AdapterType;
  host_ip: string | null;
  port: number | null;
  camera_url: string | null;
  slot_count: number;
  bed_clear: boolean;
  status: string;
  enabled: boolean;
  notes: string | null;
  last_seen_at: string | null;
  created_at: string;
  updated_at: string;
  has_credentials: boolean;
  credential_keys: string[];
  profile: PrinterProfile;
  slots: PrinterSlot[];
}

export interface PrinterCreatePayload {
  name: string;
  profile_id: number;
  nozzle_diameter?: number;
  hardened_nozzle?: boolean;
  adapter_type?: AdapterType;
  host_ip?: string | null;
  port?: number | null;
  credentials?: Record<string, string> | null;
  camera_url?: string | null;
  slot_count?: number;
  bed_clear?: boolean;
  enabled?: boolean;
  notes?: string | null;
}

export interface MatrixSummary {
  total_printers: number;
  ready_printers: number;
  total_slots: number;
  loaded_slots: number;
  low_stock_slots: number;
  materials_loaded: Record<string, number>;
}

export interface MatrixResponse {
  printers: Printer[];
  shelf_spools: Spool[];
  summary: MatrixSummary;
  low_stock_threshold: number;
}

export interface HealthResponse {
  status: string;
  version: string;
  orcaslicer_detected: boolean;
  orcaslicer_bin: string | null;
  sliced_output_dir?: string | null;
  profiles_count: number;
  printers_count: number;
  filaments_count: number;
  spools_count: number;
}

export interface DemoFarmSeedResponse {
  created_printers: number;
  total_printers: number;
  created_spools: number;
  total_spools: number;
}

// --- Projects, Capability Matching & Slicing (Milestone 2) ---

export interface Extracted3mfIntent {
  is_3mf: boolean;
  has_project_settings: boolean;
  material: string | null;
  nozzle_diameter: number | null;
  layer_height: number | null;
  wall_loops: number | null;
  infill_percent: number | null;
  infill_pattern: string | null;
  supports_enabled: boolean | null;
  brim_enabled: boolean | null;
  color_count: number | null;
  filament_colors: string[];
  source_printer_model: string | null;
  nozzle_temperature?: number | null;
  bed_temperature?: number | null;
  chamber_temperature?: number | null;
  filament_profile_name?: string | null;
  process_profile_name?: string | null;
  initial_layer_height?: number | null;
  top_shell_layers?: number | null;
  bottom_shell_layers?: number | null;
  support_type?: string | null;
  brim_type?: string | null;
  brim_width?: number | null;
  outer_wall_speed?: number | null;
  inner_wall_speed?: number | null;
  sparse_infill_speed?: number | null;
  fan_min_speed?: number | null;
  fan_max_speed?: number | null;
  curr_bed_type?: string | null;
  nozzle_temperature_initial_layer?: number | null;
  bed_temperature_initial_layer?: number | null;
  retraction_length?: number | null;
  flow_ratio?: number | null;
  config_keys_found: number;
}

export interface SettingComparisonItem {
  key: string;
  label: string;
  category: string;
  source_value: string | null;
  artifact_value: string | null;
  matched: boolean;
}

export interface ProjectSettingsResponse {
  project_id: number;
  project_name: string;
  source_filename: string;
  detected_intent: Extracted3mfIntent;
  raw_settings: Record<string, string>;
}

export interface ArtifactSettingsInspection {
  artifact_id: number;
  profile_name: string;
  profile_slug: string;
  output_format: string;
  artifact_filename: string;
  preserve_3mf_settings: boolean;
  source_printer_model: string | null;
  target_printer_model: string | null;
  target_gcode_flavor: string | null;
  target_nozzle_diameter: string | null;
  source_keys_count: number;
  artifact_keys_count: number;
  matched_count: number;
  compared_count: number;
  comparisons: SettingComparisonItem[];
  raw_artifact_settings: Record<string, string>;
}

export interface Project {
  id: number;
  name: string;
  source_filename: string;
  bbox_x: number | null;
  bbox_y: number | null;
  bbox_z: number | null;
  bounding_circle_diameter: number | null;
  triangle_count: number | null;
  file_size_bytes: number | null;
  origin_source: string;
  category?: string | null;
  created_at: string;
  detected_intent?: Extracted3mfIntent | null;
}

export interface InboxScanResponse {
  imported_count: number;
  imported_projects: Project[];
  errors: string[];
}

export interface ProcessOverrides {
  layer_height: number;
  wall_loops: number;
  infill_percent: number;
  infill_pattern: string;
  supports_enabled: boolean;
  brim_enabled: boolean;
  preserve_3mf_settings?: boolean;
}

export interface MaterialRequirements {
  material: string;
  filament_id: number | null;
  filament_name: string | null;
  requires_enclosure: boolean;
  requires_heated_chamber: boolean;
  requires_hardened_nozzle: boolean;
  min_nozzle_temp: number;
  min_bed_temp: number;
  min_chamber_temp?: number;
}

export interface PrinterCapabilityItem {
  printer_id: number;
  printer_name: string;
  profile_id: number;
  profile_slug: string;
  profile_name: string;
  adapter_type: string;
  bed_shape: BedShape;
  bed_x: number;
  bed_y: number;
  bed_z: number;
  bed_diameter: number | null;
  nozzle_diameter: number;
  hardened_nozzle: boolean;
  enclosed: boolean;
  heated_chamber: boolean;
  slot_count: number;
  output_format: string;
  capable: boolean;
  reasons: string[];
  needs_rotation: boolean;
  filament_loaded: boolean;
  dedup_group_key: string;
}

export interface CapabilityPreviewResponse {
  project: Project;
  material_requirements: MaterialRequirements;
  matched_count: number;
  skipped_count: number;
  unique_profiles_count: number;
  printers: PrinterCapabilityItem[];
}

export interface SlicedArtifact {
  id: number;
  batch_id: number;
  printer_profile_id: number;
  profile_slug: string;
  profile_name: string;
  nozzle_diameter: number;
  output_format: string;
  artifact_filename: string;
  has_thumbnail: boolean;
  estimated_seconds: number | null;
  filament_grams: number | null;
  file_size_bytes: number | null;
  status: string;
  error_message: string | null;
  slice_duration_ms: number | null;
  created_at: string;
  target_printer_names?: string[];
  relative_output_path?: string | null;
}

export interface StagedPrinterFile {
  id: number;
  printer_id: number;
  printer_name: string;
  adapter_type: string;
  printer_bed_clear: boolean;
  artifact_id: number | null;
  artifact_filename: string | null;
  target_material: string | null;
  category?: string | null;
  remote_path: string;
  file_size_bytes: number | null;
  upload_status: string;
  verified_on_printer: boolean;
  estimated_seconds: number | null;
  filament_grams: number | null;
  filament_matches: boolean;
  uploaded_at: string;
}

export interface SliceBatch {
  id: number;
  project_id: number;
  project_name: string;
  filament_id: number | null;
  target_material: string;
  nozzle_diameter: number;
  color_count: number;
  category?: string | null;
  overrides: ProcessOverrides;
  status: string;
  error_message: string | null;
  created_at: string;
  completed_at: string | null;
  source_intent?: Extracted3mfIntent | null;
  artifacts: SlicedArtifact[];
  staged_files: StagedPrinterFile[];
}

// --- Telemetry, Storage Sync, Remote Start & Control (Milestone 3) ---

export interface DiscoveredSlotTray {
  slot_index: number;
  material: string | null;
  color_hex: string | null;
  remain_pct: number | null;
  rfid_uid: string | null;
}

export interface PrinterTelemetry {
  online: boolean;
  state: string;
  nozzle_temp: number | null;
  nozzle_target: number | null;
  bed_temp: number | null;
  bed_target: number | null;
  chamber_temp: number | null;
  progress_pct: number | null;
  remaining_seconds: number | null;
  active_filename: string | null;
  ams_trays: DiscoveredSlotTray[] | null;
  message: string | null;
  updated_at: string;
}

export interface PrintJob {
  id: number;
  printer_id: number;
  printer_file_id: number | null;
  spool_id: number | null;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  estimated_grams: number | null;
  created_at: string;
}

export interface PrinterMonitorCard {
  printer: Printer;
  telemetry: PrinterTelemetry;
  active_job: PrintJob | null;
}

export interface MonitorSummary {
  total: number;
  printing: number;
  idle_ready: number;
  needs_clearing: number;
  paused_or_error: number;
  offline: number;
}

export interface MonitorSnapshot {
  printers: PrinterMonitorCard[];
  summary: MonitorSummary;
}

export interface StorageSyncResponse {
  printer_id: number;
  discovered_count: number;
  imported_count: number;
  verified_count: number;
  files: StagedPrinterFile[];
}

export interface SnapmakerPairResponse {
  printer_id: number;
  paired: boolean;
  token_saved: boolean;
  message: string;
}

export interface CameraInfo {
  printer_id: number;
  has_camera: boolean;
  mode: "go2rtc" | "mjpeg" | "go2rtc_offline" | "none" | string;
  stream_name: string | null;
  stream_url: string | null;
  snapshot_url: string | null;
  go2rtc_online: boolean;
  note: string | null;
}

// --- OrcaSlicer Thin Fork & CLI Ingest (Milestone 5) ---

export interface OrcaSlicerIngestResponse {
  project: Project;
  detected_intent: Extracted3mfIntent;
  applied_material: string;
  applied_nozzle_diameter: number;
  applied_color_count: number;
  applied_overrides: ProcessOverrides;
  capable_printer_count: number;
  capable_printer_names: string[];
  applied_category?: string | null;
  batch: SliceBatch | null;
  message: string;
}

export interface CategoryLibraryResponse {
  active_category: string | null;
  categories: string[];
  sliced_output_dir?: string | null;
}

export interface OrcaSlicerBridgeConfig {
  ingest_url: string;
  web_ui_url: string;
  orcaslicer_detected: boolean;
  orcaslicer_bin: string | null;
  suggested_orcapod_json: {
    orcapod_url: string;
    auto_slice: boolean;
    require_loaded_filament: boolean;
    default_material: string;
    default_nozzle_diameter: number;
  };
  cli_command_example: string;
  print_host_webui_hint: string;
}

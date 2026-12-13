import type {
  ArtifactSettingsInspection,
  CameraInfo,
  CapabilityPreviewResponse,
  CategoryLibraryResponse,
  DemoFarmSeedResponse,
  Filament,
  FilamentCreate,
  HealthResponse,
  InboxScanResponse,
  MatrixResponse,
  MonitorSnapshot,
  OrcaSlicerBridgeConfig,
  OrcaSlicerIngestResponse,
  Printer,
  PrinterCreatePayload,
  PrinterMonitorCard,
  PrinterProfile,
  PrinterSlot,
  PrinterTelemetry,
  PrintJob,
  ProcessOverrides,
  Project,
  ProjectSettingsResponse,
  SliceBatch,
  SnapmakerPairResponse,
  Spool,
  StagedPrinterFile,
  StorageSyncResponse,
} from "./types";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const isFormData = typeof FormData !== "undefined" && init?.body instanceof FormData;
  const headers: Record<string, string> = {};
  if (!isFormData) {
    headers["Content-Type"] = "application/json";
  }

  const response = await fetch(`/api${path}`, {
    ...init,
    headers: {
      ...headers,
      ...(init?.headers as Record<string, string> | undefined),
    },
  });

  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") {
        message = body.detail;
      } else if (Array.isArray(body?.detail)) {
        message = body.detail.map((item: { msg?: string }) => item.msg ?? "").join(", ");
      }
    } catch {
      // Fallback to status message
    }
    throw new Error(message);
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export const api = {
  getHealth: () => request<HealthResponse>("/health"),
  seedDemoFarm: () => request<DemoFarmSeedResponse>("/seed/demo-farm", { method: "POST" }),

  listProfiles: () => request<PrinterProfile[]>("/profiles"),

  listPrinters: () => request<Printer[]>("/printers"),
  createPrinter: (payload: PrinterCreatePayload) =>
    request<Printer>("/printers", { method: "POST", body: JSON.stringify(payload) }),
  updatePrinter: (id: number, payload: Partial<PrinterCreatePayload>) =>
    request<Printer>(`/printers/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deletePrinter: (id: number) =>
    request<void>(`/printers/${id}`, { method: "DELETE" }),
  setBedClear: (id: number, bed_clear: boolean) =>
    request<Printer>(`/printers/${id}/bed-clear`, {
      method: "POST",
      body: JSON.stringify({ bed_clear }),
    }),

  listFilaments: () => request<Filament[]>("/filaments"),
  createFilament: (payload: FilamentCreate) =>
    request<Filament>("/filaments", { method: "POST", body: JSON.stringify(payload) }),
  deleteFilament: (id: number) =>
    request<void>(`/filaments/${id}`, { method: "DELETE" }),

  listSpools: (params?: { status?: string; material?: string; search?: string }) => {
    const qs = new URLSearchParams();
    if (params?.status) qs.set("status", params.status);
    if (params?.material) qs.set("material", params.material);
    if (params?.search) qs.set("search", params.search);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<Spool[]>(`/spools${suffix}`);
  },
  createSpool: (payload: {
    filament_id: number;
    label?: string | null;
    initial_grams?: number;
    remaining_grams?: number;
    status?: string;
    location_note?: string | null;
  }) => request<Spool>("/spools", { method: "POST", body: JSON.stringify(payload) }),
  updateSpool: (
    id: number,
    payload: Partial<{
      filament_id: number;
      label: string | null;
      initial_grams: number;
      remaining_grams: number;
      status: string;
      location_note: string | null;
    }>
  ) => request<Spool>(`/spools/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteSpool: (id: number) => request<void>(`/spools/${id}`, { method: "DELETE" }),

  getMatrix: (params?: {
    material?: string;
    search?: string;
    low_stock_only?: boolean;
    only_ready?: boolean;
  }) => {
    const qs = new URLSearchParams();
    if (params?.material) qs.set("material", params.material);
    if (params?.search) qs.set("search", params.search);
    if (params?.low_stock_only) qs.set("low_stock_only", "true");
    if (params?.only_ready) qs.set("only_ready", "true");
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<MatrixResponse>(`/matrix${suffix}`);
  },
  assignSlotSpool: (slotId: number, spoolId: number | null) =>
    request<PrinterSlot>(`/matrix/slots/${slotId}`, {
      method: "PUT",
      body: JSON.stringify({ spool_id: spoolId }),
    }),
  quickLoadSlot: (
    slotId: number,
    payload: {
      filament_id?: number;
      new_filament?: FilamentCreate;
      label?: string | null;
      initial_grams?: number;
      remaining_grams?: number;
    }
  ) =>
    request<PrinterSlot>(`/matrix/slots/${slotId}/quick-load`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // --- Projects, Capability Matching & Slicing ---
  listProjects: () => request<Project[]>("/projects"),
  uploadProject: (file: File, name?: string, category?: string | null) => {
    const form = new FormData();
    form.append("file", file);
    if (name && name.trim()) {
      form.append("name", name.trim());
    }
    if (category && category.trim()) {
      form.append("category", category.trim());
    }
    return request<Project>("/projects/upload", { method: "POST", body: form });
  },
  scanInbox: () => request<InboxScanResponse>("/projects/scan-inbox", { method: "POST" }),
  deleteProject: (id: number) =>
    request<void>(`/projects/${id}`, { method: "DELETE" }),

  getCategories: () => request<CategoryLibraryResponse>("/categories"),
  setActiveCategory: (category: string | null) =>
    request<CategoryLibraryResponse>("/categories/active", {
      method: "PUT",
      body: JSON.stringify({ category }),
    }),
  createCategory: (name: string, setActive = true) =>
    request<CategoryLibraryResponse>("/categories", {
      method: "POST",
      body: JSON.stringify({ name, set_active: setActive }),
    }),
  deleteCategory: (name: string) =>
    request<CategoryLibraryResponse>(`/categories?name=${encodeURIComponent(name)}`, {
      method: "DELETE",
    }),
  updateProjectCategory: (projectId: number, category: string | null) =>
    request<Project>(`/projects/${projectId}/category`, {
      method: "PATCH",
      body: JSON.stringify({ category }),
    }),
  updateBatchCategory: (batchId: number, category: string | null) =>
    request<SliceBatch>(`/slice/batches/${batchId}/category`, {
      method: "PATCH",
      body: JSON.stringify({ category }),
    }),

  previewCapabilities: (payload: {
    project_id: number;
    material: string;
    filament_id?: number | null;
    nozzle_diameter: number;
    color_count: number;
    require_loaded_filament: boolean;
  }) =>
    request<CapabilityPreviewResponse>("/slice/preview", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  createSliceBatch: (payload: {
    project_id: number;
    material: string;
    filament_id?: number | null;
    nozzle_diameter: number;
    color_count: number;
    require_loaded_filament: boolean;
    printer_ids: number[];
    category?: string | null;
    overrides: ProcessOverrides;
  }) =>
    request<SliceBatch>("/slice/batches", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listSliceBatches: () => request<SliceBatch[]>("/slice/batches"),
  getSliceBatch: (id: number) => request<SliceBatch>(`/slice/batches/${id}`),
  cancelSliceBatch: (id: number) =>
    request<SliceBatch>(`/slice/batches/${id}/cancel`, { method: "POST" }),
  getProjectSettings: (projectId: number) =>
    request<ProjectSettingsResponse>(`/projects/${projectId}/settings`),
  getArtifactSettings: (artifactId: number) =>
    request<ArtifactSettingsInspection>(`/slice/artifacts/${artifactId}/settings`),
  artifactDownloadUrl: (artifactId: number) => `/api/slice/artifacts/${artifactId}/download`,
  artifactThumbnailUrl: (artifactId: number) => `/api/slice/artifacts/${artifactId}/thumbnail`,

  listStagedFiles: (printerId?: number, category?: string) => {
    const qs = new URLSearchParams();
    if (printerId !== undefined) qs.set("printer_id", String(printerId));
    if (category) qs.set("category", category);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<StagedPrinterFile[]>(`/files${suffix}`);
  },

  // --- Live Telemetry, Storage Sync, Remote Start & Print Control ---
  getMonitor: () => request<MonitorSnapshot>("/monitor"),
  pollMonitor: () => request<MonitorSnapshot>("/monitor/poll", { method: "POST" }),
  testPrinterConnection: (printerId: number) =>
    request<PrinterTelemetry>(`/printers/${printerId}/test-connection`, { method: "POST" }),
  controlPrinter: (
    printerId: number,
    action: "pause" | "resume" | "cancel" | "complete_manual"
  ) =>
    request<PrinterMonitorCard>(`/printers/${printerId}/control`, {
      method: "POST",
      body: JSON.stringify({ action }),
    }),
  pushStagedFile: (fileId: number) =>
    request<StagedPrinterFile>(`/files/${fileId}/push`, { method: "POST" }),
  syncPrinterFiles: (printerId: number) =>
    request<StorageSyncResponse>(`/printers/${printerId}/files/sync`, { method: "POST" }),
  deleteStagedFile: (fileId: number, deleteFromPrinter = true) =>
    request<void>(`/files/${fileId}?delete_from_printer=${deleteFromPrinter}`, {
      method: "DELETE",
    }),
  startStagedFile: (
    fileId: number,
    payload: { slot_index?: number | null; force?: boolean } = {}
  ) =>
    request<PrintJob>(`/files/${fileId}/start`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listJobs: () => request<PrintJob[]>("/jobs"),

  // --- Snapmaker Pairing & go2rtc Cameras ---
  pairSnapmaker: (printerId: number) =>
    request<SnapmakerPairResponse>(`/printers/${printerId}/snapmaker-pair`, { method: "POST" }),
  getPrinterCamera: (printerId: number) =>
    request<CameraInfo>(`/printers/${printerId}/camera`),

  // --- OrcaSlicer Ingest & Bridge Config ---
  getOrcaSlicerBridgeConfig: () =>
    request<OrcaSlicerBridgeConfig>("/ingest/orcaslicer-config"),
  ingestOrcaSlicerProject: (file: File, autoSlice = true) => {
    const form = new FormData();
    form.append("file", file);
    form.append("auto_slice", autoSlice ? "true" : "false");
    return request<OrcaSlicerIngestResponse>("/ingest/orcaslicer", {
      method: "POST",
      body: form,
    });
  },
};

export const ADAPTER_LABELS: Record<string, string> = {
  moonraker: "Moonraker / Klipper",
  bambu_lan: "Bambu LAN (MQTT + FTPS)",
  elegoo_sdcp: "Elegoo SDCP (CC1)",
  elegoo_link: "Elegoo Link (CC2)",
  snapmaker: "Snapmaker HTTP",
  manual_sd: "Manual SD Export",
};

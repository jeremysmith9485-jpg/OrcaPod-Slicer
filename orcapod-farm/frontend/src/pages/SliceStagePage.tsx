import { useEffect, useMemo, useRef, useState, type DragEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Box,
  CheckCircle2,
  Clock,
  Cpu,
  Download,
  FileBox,
  Folder,
  FolderPlus,
  FolderSync,
  Layers,
  Loader2,
  RotateCcw,
  RotateCw,
  SlidersHorizontal,
  Trash2,
  UploadCloud,
  X,
  XCircle,
} from "lucide-react";
import { ADAPTER_LABELS, api } from "../api/client";
import type { Extracted3mfIntent, ProcessOverrides } from "../api/types";
import {
  SettingsInspectorModal,
  type SettingsInspectorTarget,
} from "../components/SettingsInspectorModal";

const COMMON_MATERIALS = ["PLA", "PETG", "ABS", "ASA", "TPU 95A", "PA-CF", "PC"];

function formatDuration(seconds: number | null): string {
  if (!seconds || seconds <= 0) return "—";
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m ${s}s`;
  return `${s}s`;
}

function formatBytes(bytes: number | null): string {
  if (!bytes) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function SliceStagePage() {
  const queryClient = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const lastSeenTopProjectIdRef = useRef<number | null>(null);
  const lastAppliedIntentKeyRef = useRef<string | null>(null);

  const [dragActive, setDragActive] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [inboxMessage, setInboxMessage] = useState<string | null>(null);
  const [intentBanner, setIntentBanner] = useState<string | null>(null);
  const [inspectorTarget, setInspectorTarget] = useState<SettingsInspectorTarget | null>(null);
  const [newCategoryInput, setNewCategoryInput] = useState("");
  const [batchCategoryFilter, setBatchCategoryFilter] = useState<string>("__all__");

  const [selectedProjectId, setSelectedProjectId] = useState<number | null>(null);
  const [material, setMaterial] = useState("PLA");
  const [nozzleDiameter, setNozzleDiameter] = useState(0.4);
  const [colorCount, setColorCount] = useState(1);
  const [requireLoadedFilament, setRequireLoadedFilament] = useState(false);
  const [manualOverrideDirty, setManualOverrideDirty] = useState(false);
  const [overrides, setOverrides] = useState<ProcessOverrides>({
    layer_height: 0.2,
    wall_loops: 3,
    infill_percent: 15,
    infill_pattern: "gyroid",
    supports_enabled: false,
    brim_enabled: false,
    preserve_3mf_settings: false,
  });

  const [selectedPrinterIds, setSelectedPrinterIds] = useState<number[]>([]);

  const healthQuery = useQuery({ queryKey: ["health"], queryFn: api.getHealth });
  const projectsQuery = useQuery({
    queryKey: ["projects"],
    queryFn: api.listProjects,
    refetchInterval: 4000,
  });
  const filamentsQuery = useQuery({ queryKey: ["filaments"], queryFn: api.listFilaments });
  const categoriesQuery = useQuery({
    queryKey: ["categories"],
    queryFn: api.getCategories,
    refetchInterval: 8000,
  });

  const batchesQuery = useQuery({
    queryKey: ["slice-batches"],
    queryFn: api.listSliceBatches,
    refetchInterval: (query) => {
      const list = query.state.data ?? [];
      const active = list.some((b) => b.status === "queued" || b.status === "running");
      return active ? 1500 : 4000;
    },
  });

  const projects = projectsQuery.data ?? [];
  const selectedProject = useMemo(
    () => projects.find((p) => p.id === selectedProjectId) ?? null,
    [projects, selectedProjectId]
  );

  // Default to newest project and auto-focus new plates coming from the main slicer
  useEffect(() => {
    if (projects.length === 0) {
      lastSeenTopProjectIdRef.current = null;
      if (selectedProjectId !== null) setSelectedProjectId(null);
      return;
    }
    const top = projects[0];
    const prevTop = lastSeenTopProjectIdRef.current;
    if (prevTop !== null && top.id > prevTop && top.origin_source === "orcaslicer_fork") {
      lastSeenTopProjectIdRef.current = top.id;
      setSelectedProjectId(top.id);
      return;
    }
    lastSeenTopProjectIdRef.current = top.id;
    if (!projects.some((p) => p.id === selectedProjectId)) {
      setSelectedProjectId(top.id);
    }
  }, [projects, selectedProjectId]);

  const applyIntentToForm = (projectId: number, intent: Extracted3mfIntent) => {
    if (intent.material) setMaterial(intent.material);
    if (intent.nozzle_diameter) setNozzleDiameter(intent.nozzle_diameter);
    if (intent.color_count) setColorCount(intent.color_count);
    setOverrides((prev) => ({
      layer_height: intent.layer_height ?? prev.layer_height,
      wall_loops: intent.wall_loops ?? prev.wall_loops,
      infill_percent: intent.infill_percent ?? prev.infill_percent,
      infill_pattern: intent.infill_pattern ?? prev.infill_pattern,
      supports_enabled:
        intent.supports_enabled !== null && intent.supports_enabled !== undefined
          ? intent.supports_enabled
          : prev.supports_enabled,
      brim_enabled:
        intent.brim_enabled !== null && intent.brim_enabled !== undefined
          ? intent.brim_enabled
          : prev.brim_enabled,
      preserve_3mf_settings: intent.has_project_settings,
    }));
    setManualOverrideDirty(false);
    lastAppliedIntentKeyRef.current = `${projectId}:${intent.config_keys_found}`;
  };

  // Sync form & carried-over settings summary whenever the selected .3mf project changes
  useEffect(() => {
    if (!selectedProject) {
      setIntentBanner(null);
      return;
    }
    const intent = selectedProject.detected_intent;
    if (!intent || intent.config_keys_found === 0) {
      setIntentBanner(null);
      setOverrides((prev) => ({ ...prev, preserve_3mf_settings: false }));
      return;
    }
    const intentKey = `${selectedProject.id}:${intent.config_keys_found}`;
    if (lastAppliedIntentKeyRef.current !== intentKey) {
      applyIntentToForm(selectedProject.id, intent);
    }
    const parts: string[] = [];
    if (intent.source_printer_model) parts.push(intent.source_printer_model);
    if (intent.material) parts.push(intent.material);
    if (intent.nozzle_diameter) parts.push(`${intent.nozzle_diameter}mm`);
    if (intent.layer_height) parts.push(`${intent.layer_height}mm layers`);
    if (intent.infill_percent !== null) parts.push(`${intent.infill_percent}% infill`);
    if (intent.nozzle_temperature) parts.push(`${intent.nozzle_temperature}°C nozzle`);
    if (intent.bed_temperature) parts.push(`${intent.bed_temperature}°C bed`);
    if (intent.chamber_temperature) parts.push(`${intent.chamber_temperature}°C chamber`);
    setIntentBanner(
      `Carried over from slicer${parts.length ? `: ${parts.join(" • ")}` : ""} (${intent.config_keys_found} settings captured)`
    );
  }, [selectedProject]);

  const materialOptions = useMemo(() => {
    const set = new Set(COMMON_MATERIALS);
    for (const f of filamentsQuery.data ?? []) {
      set.add(f.material);
    }
    return Array.from(set);
  }, [filamentsQuery.data]);

  const previewQuery = useQuery({
    queryKey: [
      "slice-preview",
      selectedProjectId,
      material,
      nozzleDiameter,
      colorCount,
      requireLoadedFilament,
    ],
    enabled: selectedProjectId !== null,
    queryFn: () =>
      api.previewCapabilities({
        project_id: selectedProjectId!,
        material,
        nozzle_diameter: nozzleDiameter,
        color_count: colorCount,
        require_loaded_filament: requireLoadedFilament,
      }),
  });

  // Sync printer selection whenever preview results change
  useEffect(() => {
    if (previewQuery.data) {
      setSelectedPrinterIds(
        previewQuery.data.printers.filter((p) => p.capable).map((p) => p.printer_id)
      );
    }
  }, [previewQuery.data]);

  const activeCategory = categoriesQuery.data?.active_category ?? null;
  const savedCategories = categoriesQuery.data?.categories ?? [];

  const invalidateCategoryViews = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["categories"] }),
      queryClient.invalidateQueries({ queryKey: ["slice-batches"] }),
      queryClient.invalidateQueries({ queryKey: ["projects"] }),
      queryClient.invalidateQueries({ queryKey: ["staged-files"] }),
    ]);
  };

  const setActiveCategoryMutation = useMutation({
    mutationFn: (category: string | null) => api.setActiveCategory(category),
    onSuccess: invalidateCategoryViews,
  });

  const createCategoryMutation = useMutation({
    mutationFn: (name: string) => api.createCategory(name, true),
    onSuccess: async () => {
      setNewCategoryInput("");
      await invalidateCategoryViews();
    },
  });

  const deleteCategoryMutation = useMutation({
    mutationFn: (name: string) => api.deleteCategory(name),
    onSuccess: invalidateCategoryViews,
  });

  const updateBatchCategoryMutation = useMutation({
    mutationFn: ({ batchId, category }: { batchId: number; category: string | null }) =>
      api.updateBatchCategory(batchId, category),
    onSuccess: invalidateCategoryViews,
  });

  const uploadMutation = useMutation({
    mutationFn: (file: File) => api.uploadProject(file, undefined, activeCategory ?? undefined),
    onSuccess: async (project) => {
      setUploadError(null);
      setSelectedProjectId(project.id);
      if (project.detected_intent && project.detected_intent.config_keys_found > 0) {
        applyIntentToForm(project.id, project.detected_intent);
      }
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["projects"] }),
        queryClient.invalidateQueries({ queryKey: ["categories"] }),
      ]);
    },
    onError: (err: Error) => setUploadError(err.message),
  });

  const scanInboxMutation = useMutation({
    mutationFn: api.scanInbox,
    onSuccess: async (res) => {
      setInboxMessage(
        res.imported_count > 0
          ? `Imported ${res.imported_count} model(s) from inbox.`
          : res.errors.length > 0
          ? `Inbox errors: ${res.errors.join("; ")}`
          : "Inbox folder is empty."
      );
      if (res.imported_projects.length > 0) {
        setSelectedProjectId(res.imported_projects[0].id);
      }
      await queryClient.invalidateQueries({ queryKey: ["projects"] });
    },
  });

  const deleteProjectMutation = useMutation({
    mutationFn: (id: number) => api.deleteProject(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["projects"] }),
  });

  const sliceMutation = useMutation({
    mutationFn: () => {
      if (!selectedProjectId) throw new Error("Select or upload a model first.");
      return api.createSliceBatch({
        project_id: selectedProjectId,
        material,
        nozzle_diameter: nozzleDiameter,
        color_count: colorCount,
        require_loaded_filament: requireLoadedFilament,
        printer_ids: selectedPrinterIds,
        category: activeCategory ?? "",
        overrides,
      });
    },
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["slice-batches"] }),
        queryClient.invalidateQueries({ queryKey: ["staged-files"] }),
        queryClient.invalidateQueries({ queryKey: ["categories"] }),
      ]);
    },
  });

  const cancelBatchMutation = useMutation({
    mutationFn: (batchId: number) => api.cancelSliceBatch(batchId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["slice-batches"] });
    },
  });

  const handleFiles = (files: FileList | null) => {
    if (!files || files.length === 0) return;
    uploadMutation.mutate(files[0]);
  };

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragActive(false);
    handleFiles(e.dataTransfer.files);
  };

  const togglePrinter = (printerId: number) => {
    setSelectedPrinterIds((curr) =>
      curr.includes(printerId) ? curr.filter((id) => id !== printerId) : [...curr, printerId]
    );
  };

  const selectedDedupCount = useMemo(() => {
    if (!previewQuery.data) return 0;
    const selectedSet = new Set(selectedPrinterIds);
    const groups = new Set(
      previewQuery.data.printers
        .filter((p) => selectedSet.has(p.printer_id))
        .map((p) => p.dedup_group_key)
    );
    return groups.size;
  }, [previewQuery.data, selectedPrinterIds]);

  const health = healthQuery.data;
  const preview = previewQuery.data;
  const batches = batchesQuery.data ?? [];

  const allCategoryChoices = useMemo(() => {
    const set = new Set<string>(savedCategories);
    for (const b of batches) {
      if (b.category) set.add(b.category);
    }
    if (activeCategory) set.add(activeCategory);
    return Array.from(set).sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase()));
  }, [savedCategories, batches, activeCategory]);

  const filteredBatches = useMemo(() => {
    if (batchCategoryFilter === "__all__") return batches;
    if (batchCategoryFilter === "__uncategorized__") {
      return batches.filter((b) => !b.category);
    }
    return batches.filter((b) => b.category === batchCategoryFilter);
  }, [batches, batchCategoryFilter]);

  const handleAddCategorySubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = newCategoryInput.trim();
    if (!trimmed) return;
    createCategoryMutation.mutate(trimmed);
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-white">Slice &amp; Stage</h2>
          <p className="text-sm text-slate-400 mt-0.5">
            Slicing in the normal <strong>Prepare</strong> tab automatically copies every active setting and stages files across all matching farm printers.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium border ${
              health?.orcaslicer_detected
                ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                : "border-amber-500/30 bg-amber-500/10 text-amber-300"
            }`}
          >
            <Cpu className="w-3.5 h-3.5" />
            {health?.orcaslicer_detected ? "OrcaSlicer CLI Ready" : "OrcaSlicer Binary Missing"}
          </span>
        </div>
      </div>

      {/* Output Category Folder Selector */}
      <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-white flex items-center gap-2">
              <Folder className="w-4 h-4 text-cyan-400" />
              Output Category Folder
            </h3>
            <p className="text-xs text-slate-400 mt-0.5">
              Active category is applied automatically when slicing from <strong>Prepare</strong> (Slice plate) or <strong>Slice &amp; Stage</strong>. Nested paths like <code className="text-slate-300">Orders/Brackets</code> are supported.
            </p>
          </div>
          <p className="text-[11px] font-mono text-slate-300 bg-slate-950 border border-slate-800 rounded-lg px-2.5 py-1.5 truncate max-w-full">
            {(health?.sliced_output_dir || categoriesQuery.data?.sliced_output_dir || "sliced_files")}{" "}
            / &lt;Printer Model&gt; /{" "}
            <span className="text-cyan-300 font-semibold">
              {activeCategory ? `${activeCategory}/` : "(root)"}
            </span>
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={setActiveCategoryMutation.isPending}
            onClick={() => setActiveCategoryMutation.mutate(null)}
            className={`px-3 py-1.5 rounded-full text-xs font-medium border cursor-pointer transition-colors ${
              activeCategory === null
                ? "border-cyan-500 bg-cyan-500/20 text-cyan-200"
                : "border-slate-700 bg-slate-950 text-slate-300 hover:border-slate-600"
            }`}
          >
            None (Printer Root)
          </button>

          {allCategoryChoices.map((cat) => {
            const isActive = activeCategory === cat;
            return (
              <div
                key={cat}
                className={`inline-flex items-center rounded-full border text-xs font-medium transition-colors ${
                  isActive
                    ? "border-cyan-500 bg-cyan-500/20 text-cyan-200"
                    : "border-slate-700 bg-slate-950 text-slate-300 hover:border-slate-600"
                }`}
              >
                <button
                  type="button"
                  disabled={setActiveCategoryMutation.isPending}
                  onClick={() => setActiveCategoryMutation.mutate(cat)}
                  className="inline-flex items-center gap-1.5 pl-3 pr-2 py-1.5 cursor-pointer"
                >
                  <Folder className="w-3 h-3 text-cyan-400" />
                  <span>{cat}</span>
                </button>
                <button
                  type="button"
                  title={`Remove '${cat}' from quick-pick list (keeps files on disk)`}
                  onClick={(e) => {
                    e.stopPropagation();
                    deleteCategoryMutation.mutate(cat);
                  }}
                  className="pr-2.5 pl-1 py-1.5 text-slate-400 hover:text-rose-300 cursor-pointer"
                >
                  <X className="w-3 h-3" />
                </button>
              </div>
            );
          })}

          <form onSubmit={handleAddCategorySubmit} className="flex items-center gap-1.5 ml-auto">
            <input
              type="text"
              value={newCategoryInput}
              onChange={(e) => setNewCategoryInput(e.target.value)}
              placeholder="New category (e.g. Brackets)..."
              maxLength={160}
              className="rounded-xl bg-slate-950 border border-slate-700 px-3 py-1.5 text-xs text-white placeholder-slate-500 w-52 focus:outline-none focus:border-cyan-500"
            />
            <button
              type="submit"
              disabled={!newCategoryInput.trim() || createCategoryMutation.isPending}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-cyan-500/15 hover:bg-cyan-500/25 border border-cyan-500/40 text-xs font-medium text-cyan-200 cursor-pointer disabled:opacity-50"
            >
              <FolderPlus className="w-3.5 h-3.5" />
              Add / Set
            </button>
          </form>
        </div>
      </div>

      {/* Top Grid: Upload/Projects + Intent/Settings */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Left: Model Upload & Recent Projects */}
        <div className="lg:col-span-5 rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white flex items-center gap-2">
              <FileBox className="w-4 h-4 text-cyan-400" />
              1. Model Source (.stl / .3mf)
            </h3>
            <button
              type="button"
              disabled={scanInboxMutation.isPending}
              onClick={() => scanInboxMutation.mutate()}
              className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-slate-700 bg-slate-950 hover:bg-slate-800 text-xs text-slate-300 cursor-pointer"
            >
              <FolderSync className="w-3.5 h-3.5 text-cyan-400" />
              Scan Inbox
            </button>
          </div>

          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragActive(true);
            }}
            onDragLeave={() => setDragActive(false)}
            onDrop={onDrop}
            onClick={() => fileInputRef.current?.click()}
            className={`rounded-xl border-2 border-dashed p-5 text-center cursor-pointer transition-colors ${
              dragActive
                ? "border-cyan-400 bg-cyan-500/10"
                : "border-slate-700 bg-slate-950/60 hover:border-cyan-500/60"
            }`}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".stl,.3mf"
              className="hidden"
              onChange={(e) => handleFiles(e.target.files)}
            />
            <UploadCloud className="w-7 h-7 mx-auto text-cyan-400 mb-2" />
            <p className="text-sm font-medium text-white">
              {uploadMutation.isPending ? "Inspecting mesh..." : "Drop .3mf or .stl here, or click to browse"}
            </p>
            <p className="text-xs text-slate-400 mt-1">
              Computes bounding box &amp; exact Delta circle footprint automatically
            </p>
          </div>

          {uploadError && (
            <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
              {uploadError}
            </div>
          )}
          {inboxMessage && (
            <div className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-300">
              {inboxMessage}
            </div>
          )}
          {intentBanner && (
            <div className="rounded-xl border border-cyan-500/40 bg-cyan-500/10 px-3 py-2 text-xs text-cyan-200">
              {intentBanner}
            </div>
          )}

          {/* Uploaded projects list */}
          <div className="space-y-2 max-h-60 overflow-y-auto pr-1">
            {projects.length === 0 ? (
              <p className="text-xs text-slate-500 text-center py-4">
                No models uploaded yet.
              </p>
            ) : (
              projects.map((p) => {
                const active = p.id === selectedProjectId;
                return (
                  <div
                    key={p.id}
                    onClick={() => setSelectedProjectId(p.id)}
                    className={`flex items-center justify-between gap-2 rounded-xl border p-3 cursor-pointer transition-colors ${
                      active
                        ? "border-cyan-500/60 bg-cyan-500/10"
                        : "border-slate-800 bg-slate-950/80 hover:border-slate-700"
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <p className="text-sm font-medium text-white truncate">{p.name}</p>
                        {p.category && (
                          <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-cyan-500/15 text-cyan-300 border border-cyan-500/30 text-[10px] shrink-0">
                            <Folder className="w-2.5 h-2.5" />
                            {p.category}
                          </span>
                        )}
                      </div>
                      <p className="text-[11px] text-slate-400 mt-0.5">
                        {p.bbox_x?.toFixed(1)} × {p.bbox_y?.toFixed(1)} × {p.bbox_z?.toFixed(1)} mm •
                        Ø{p.bounding_circle_diameter?.toFixed(1)} mm
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        deleteProjectMutation.mutate(p.id);
                      }}
                      className="p-1.5 rounded-lg text-slate-500 hover:text-rose-400 hover:bg-slate-800 cursor-pointer"
                      title="Delete project"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                );
              })
            )}
          </div>
        </div>

        {/* Right: Print Intent & Process Overrides */}
        <div className="lg:col-span-7 rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-white flex items-center gap-2">
              <Layers className="w-4 h-4 text-cyan-400" />
              2. Print Intent &amp; Process Settings
            </h3>
            {selectedProject?.detected_intent?.has_project_settings && manualOverrideDirty && (
              <button
                type="button"
                onClick={() =>
                  applyIntentToForm(selectedProject.id, selectedProject.detected_intent!)
                }
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-indigo-500/40 bg-indigo-500/10 hover:bg-indigo-500/20 text-[11px] text-indigo-300 cursor-pointer"
              >
                <RotateCcw className="w-3 h-3" /> Reset to Slicer Settings
              </button>
            )}
          </div>

          {selectedProject?.detected_intent?.has_project_settings && (
            <div className="rounded-xl border border-indigo-500/30 bg-indigo-950/25 p-3 space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="px-2 py-0.5 rounded-full text-[11px] font-medium bg-indigo-500/20 text-indigo-200 border border-indigo-500/40">
                    {manualOverrideDirty
                      ? "Custom Web Overrides Active"
                      : "Verbatim from Main Slicer"}
                  </span>
                  <span className="text-xs text-slate-300">
                    {selectedProject.detected_intent.config_keys_found} settings captured
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() =>
                    setInspectorTarget({
                      mode: "project",
                      projectId: selectedProject.id,
                      title: `Captured Main-Slicer Settings — ${selectedProject.name}`,
                    })
                  }
                  className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border border-slate-700 bg-slate-950 hover:bg-slate-800 text-xs text-cyan-300 cursor-pointer"
                >
                  <SlidersHorizontal className="w-3.5 h-3.5" />
                  Inspect All Settings
                </button>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-3 gap-x-4 gap-y-1.5 text-[11px]">
                {selectedProject.detected_intent.source_printer_model && (
                  <div>
                    <span className="text-slate-400">Source Printer: </span>
                    <span className="text-white font-medium">
                      {selectedProject.detected_intent.source_printer_model}
                    </span>
                  </div>
                )}
                {selectedProject.detected_intent.filament_profile_name && (
                  <div className="truncate" title={selectedProject.detected_intent.filament_profile_name}>
                    <span className="text-slate-400">Filament Preset: </span>
                    <span className="text-white font-medium">
                      {selectedProject.detected_intent.filament_profile_name}
                    </span>
                  </div>
                )}
                {selectedProject.detected_intent.process_profile_name && (
                  <div className="truncate" title={selectedProject.detected_intent.process_profile_name}>
                    <span className="text-slate-400">Process Preset: </span>
                    <span className="text-white font-medium">
                      {selectedProject.detected_intent.process_profile_name}
                    </span>
                  </div>
                )}
                {(selectedProject.detected_intent.nozzle_temperature ||
                  selectedProject.detected_intent.bed_temperature) && (
                  <div>
                    <span className="text-slate-400">Temps: </span>
                    <span className="text-cyan-200 font-mono">
                      {selectedProject.detected_intent.nozzle_temperature ?? "—"}°C /{" "}
                      {selectedProject.detected_intent.bed_temperature ?? "—"}°C
                      {selectedProject.detected_intent.chamber_temperature
                        ? ` / ${selectedProject.detected_intent.chamber_temperature}°C ch`
                        : ""}
                    </span>
                  </div>
                )}
                {selectedProject.detected_intent.outer_wall_speed && (
                  <div>
                    <span className="text-slate-400">Speeds (Out/Infill): </span>
                    <span className="text-slate-200 font-mono">
                      {selectedProject.detected_intent.outer_wall_speed} /{" "}
                      {selectedProject.detected_intent.sparse_infill_speed ?? "—"} mm/s
                    </span>
                  </div>
                )}
                {(selectedProject.detected_intent.fan_min_speed !== null &&
                  selectedProject.detected_intent.fan_min_speed !== undefined) ||
                (selectedProject.detected_intent.fan_max_speed !== null &&
                  selectedProject.detected_intent.fan_max_speed !== undefined) ? (
                  <div>
                    <span className="text-slate-400">Cooling Fan: </span>
                    <span className="text-slate-200 font-mono">
                      {selectedProject.detected_intent.fan_min_speed ?? "—"}–
                      {selectedProject.detected_intent.fan_max_speed ?? "—"}%
                    </span>
                  </div>
                ) : null}
                {(selectedProject.detected_intent.top_shell_layers !== null &&
                  selectedProject.detected_intent.top_shell_layers !== undefined) && (
                  <div>
                    <span className="text-slate-400">Shells (T/B): </span>
                    <span className="text-slate-200 font-mono">
                      {selectedProject.detected_intent.top_shell_layers} /{" "}
                      {selectedProject.detected_intent.bottom_shell_layers ?? "—"}
                    </span>
                  </div>
                )}
                {selectedProject.detected_intent.support_type && (
                  <div>
                    <span className="text-slate-400">Supports: </span>
                    <span className="text-slate-200">
                      {selectedProject.detected_intent.supports_enabled ? "On" : "Off"} (
                      {selectedProject.detected_intent.support_type})
                    </span>
                  </div>
                )}
                {selectedProject.detected_intent.brim_type && (
                  <div>
                    <span className="text-slate-400">Brim: </span>
                    <span className="text-slate-200">
                      {selectedProject.detected_intent.brim_type}
                      {selectedProject.detected_intent.brim_width
                        ? ` (${selectedProject.detected_intent.brim_width}mm)`
                        : ""}
                    </span>
                  </div>
                )}
              </div>
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <label className="block text-xs text-slate-400 mb-1">Target Material</label>
              <select
                value={material}
                onChange={(e) => {
                  setMaterial(e.target.value);
                  setManualOverrideDirty(true);
                  setOverrides((o) => ({ ...o, preserve_3mf_settings: false }));
                }}
                className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
              >
                {materialOptions.map((mat) => (
                  <option key={mat} value={mat}>
                    {mat}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs text-slate-400 mb-1">Nozzle Size</label>
              <select
                value={nozzleDiameter}
                onChange={(e) => {
                  setNozzleDiameter(Number(e.target.value));
                  setManualOverrideDirty(true);
                  setOverrides((o) => ({ ...o, preserve_3mf_settings: false }));
                }}
                className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
              >
                {[0.2, 0.4, 0.6, 0.8].map((n) => (
                  <option key={n} value={n}>
                    {n} mm
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs text-slate-400 mb-1">Extruders / Colors</label>
              <select
                value={colorCount}
                onChange={(e) => {
                  setColorCount(Number(e.target.value));
                  setManualOverrideDirty(true);
                  setOverrides((o) => ({ ...o, preserve_3mf_settings: false }));
                }}
                className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
              >
                {[1, 2, 3, 4].map((c) => (
                  <option key={c} value={c}>
                    {c} {c === 1 ? "Color / Single" : "Colors / Multi-Slot"}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <div>
              <label className="block text-xs text-slate-400 mb-1">Layer Height (mm)</label>
              <input
                type="number"
                step="0.04"
                min="0.08"
                max="0.6"
                value={overrides.layer_height}
                onChange={(e) => {
                  setManualOverrideDirty(true);
                  setOverrides((o) => ({
                    ...o,
                    layer_height: Number(e.target.value) || 0.2,
                    preserve_3mf_settings: false,
                  }));
                }}
                className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400 mb-1">Wall Loops</label>
              <input
                type="number"
                min="1"
                max="15"
                value={overrides.wall_loops}
                onChange={(e) => {
                  setManualOverrideDirty(true);
                  setOverrides((o) => ({
                    ...o,
                    wall_loops: Number(e.target.value) || 3,
                    preserve_3mf_settings: false,
                  }));
                }}
                className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400 mb-1">Infill (%)</label>
              <input
                type="number"
                min="0"
                max="100"
                value={overrides.infill_percent}
                onChange={(e) => {
                  setManualOverrideDirty(true);
                  setOverrides((o) => ({
                    ...o,
                    infill_percent: Number(e.target.value) || 15,
                    preserve_3mf_settings: false,
                  }));
                }}
                className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400 mb-1">Pattern</label>
              <select
                value={overrides.infill_pattern}
                onChange={(e) => {
                  setManualOverrideDirty(true);
                  setOverrides((o) => ({
                    ...o,
                    infill_pattern: e.target.value,
                    preserve_3mf_settings: false,
                  }));
                }}
                className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
              >
                <option value="gyroid">Gyroid</option>
                <option value="grid">Grid</option>
                <option value="rectilinear">Rectilinear</option>
                <option value="cubic">Cubic</option>
              </select>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-5 pt-1 text-xs text-slate-200">
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={overrides.supports_enabled}
                onChange={(e) => {
                  setManualOverrideDirty(true);
                  setOverrides((o) => ({
                    ...o,
                    supports_enabled: e.target.checked,
                    preserve_3mf_settings: false,
                  }));
                }}
              />
              Enable Supports
            </label>
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={overrides.brim_enabled}
                onChange={(e) => {
                  setManualOverrideDirty(true);
                  setOverrides((o) => ({
                    ...o,
                    brim_enabled: e.target.checked,
                    preserve_3mf_settings: false,
                  }));
                }}
              />
              Add Outer Brim
            </label>
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={requireLoadedFilament}
                onChange={(e) => setRequireLoadedFilament(e.target.checked)}
              />
              Only Printers With {material} Loaded in Matrix
            </label>
          </div>

          {preview && (
            <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="px-2.5 py-1 rounded-lg bg-emerald-500/15 text-emerald-300 font-semibold">
                  {preview.matched_count} Capable
                </span>
                <span className="px-2.5 py-1 rounded-lg bg-slate-800 text-slate-300">
                  {preview.skipped_count} Skipped
                </span>
                <span className="px-2.5 py-1 rounded-lg bg-cyan-500/15 text-cyan-300 font-medium">
                  {selectedPrinterIds.length} selected → {selectedDedupCount} deduplicated slices
                </span>
              </div>

              <button
                type="button"
                disabled={
                  selectedPrinterIds.length === 0 ||
                  sliceMutation.isPending ||
                  !health?.orcaslicer_detected
                }
                onClick={() => sliceMutation.mutate()}
                className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-semibold text-sm cursor-pointer disabled:opacity-50"
              >
                {sliceMutation.isPending ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : (
                  <Layers className="w-4 h-4" />
                )}
                Slice &amp; Stage ({selectedPrinterIds.length})
              </button>
            </div>
          )}

          {sliceMutation.isError && (
            <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
              {(sliceMutation.error as Error).message}
            </div>
          )}
        </div>
      </div>

      {/* Capability Matrix Table */}
      {preview && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">
              3. Fleet Capability Match ({preview.printers.length} printers)
            </h3>
            <div className="flex gap-2 text-xs">
              <button
                type="button"
                onClick={() =>
                  setSelectedPrinterIds(
                    preview.printers.filter((p) => p.capable).map((p) => p.printer_id)
                  )
                }
                className="text-cyan-400 hover:underline cursor-pointer"
              >
                Select All Capable
              </button>
              <span className="text-slate-600">•</span>
              <button
                type="button"
                onClick={() => setSelectedPrinterIds([])}
                className="text-slate-400 hover:underline cursor-pointer"
              >
                Clear
              </button>
            </div>
          </div>

          {preview.printers.length === 0 ? (
            <p className="text-xs text-slate-400 py-4 text-center">
              No printers registered yet. Load the 14-printer farm in Filament Matrix or add printers in Farm Setup.
            </p>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-2.5">
              {preview.printers.map((item) => {
                const checked = selectedPrinterIds.includes(item.printer_id);
                return (
                  <label
                    key={item.printer_id}
                    className={`flex items-start gap-3 rounded-xl border p-3 cursor-pointer transition-colors ${
                      checked
                        ? "border-cyan-500/50 bg-cyan-500/5"
                        : item.capable
                        ? "border-slate-800 bg-slate-950/70 hover:border-slate-700"
                        : "border-slate-800/60 bg-slate-950/40 opacity-75"
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => togglePrinter(item.printer_id)}
                      className="mt-1"
                    />
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-sm font-semibold text-white truncate">
                          {item.printer_name}
                        </span>
                        {item.capable ? (
                          <span className="inline-flex items-center gap-1 text-[11px] text-emerald-400 shrink-0">
                            <CheckCircle2 className="w-3.5 h-3.5" /> Capable
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 text-[11px] text-amber-400 shrink-0">
                            <AlertTriangle className="w-3.5 h-3.5" /> Skipped
                          </span>
                        )}
                      </div>

                      <p className="text-[11px] text-slate-400">
                        {item.profile_name} •{" "}
                        {item.bed_shape === "circular"
                          ? `Ø${item.bed_diameter}mm`
                          : `${item.bed_x}×${item.bed_y}mm`}{" "}
                        • <span className="font-mono text-slate-300">{item.output_format}</span>
                      </p>

                      <div className="flex flex-wrap gap-1.5 text-[10px]">
                        {item.needs_rotation && (
                          <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-sky-500/15 text-sky-300">
                            <RotateCw className="w-2.5 h-2.5" /> 90° Rotated Fit
                          </span>
                        )}
                        {item.filament_loaded && (
                          <span className="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-300">
                            {material} Loaded
                          </span>
                        )}
                      </div>

                      {!item.capable && item.reasons.length > 0 && (
                        <p className="text-[11px] text-amber-300/90 leading-snug">
                          {item.reasons.join(" • ")}
                        </p>
                      )}
                    </div>
                  </label>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Slice Batches & Artifacts */}
      <div className="space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-white">
            4. Recent Slice Batches ({filteredBatches.length}
            {filteredBatches.length !== batches.length ? ` of ${batches.length}` : ""})
          </h3>
          {health?.sliced_output_dir && (
            <p
              className="text-[11px] text-slate-400 font-mono truncate max-w-full"
              title={`${health.sliced_output_dir} (subfolders per printer model and category)`}
            >
              Output folder: <span className="text-slate-200">{health.sliced_output_dir}</span>
              {activeCategory ? ` / <Printer Model> / ${activeCategory}/` : " / <Printer Model>/"}
            </p>
          )}
        </div>

        {(allCategoryChoices.length > 0 || batches.some((b) => b.category)) && (
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => setBatchCategoryFilter("__all__")}
              className={`px-2.5 py-1 rounded-full text-xs font-medium border cursor-pointer ${
                batchCategoryFilter === "__all__"
                  ? "border-cyan-500 bg-cyan-500/20 text-cyan-200"
                  : "border-slate-800 bg-slate-950 text-slate-400 hover:text-slate-200"
              }`}
            >
              All Categories
            </button>
            <button
              type="button"
              onClick={() => setBatchCategoryFilter("__uncategorized__")}
              className={`px-2.5 py-1 rounded-full text-xs font-medium border cursor-pointer ${
                batchCategoryFilter === "__uncategorized__"
                  ? "border-cyan-500 bg-cyan-500/20 text-cyan-200"
                  : "border-slate-800 bg-slate-950 text-slate-400 hover:text-slate-200"
              }`}
            >
              Uncategorized
            </button>
            {allCategoryChoices.map((cat) => (
              <button
                key={cat}
                type="button"
                onClick={() => setBatchCategoryFilter(cat)}
                className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-medium border cursor-pointer ${
                  batchCategoryFilter === cat
                    ? "border-cyan-500 bg-cyan-500/20 text-cyan-200"
                    : "border-slate-800 bg-slate-950 text-slate-400 hover:text-slate-200"
                }`}
              >
                <Folder className="w-3 h-3 text-cyan-400" />
                {cat}
              </button>
            ))}
          </div>
        )}

        {filteredBatches.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-800 p-8 text-center text-sm text-slate-400">
            {batches.length === 0
              ? "Select a model above and click Slice & Stage to run OrcaSlicer across your farm."
              : "No slice batches in this category filter."}
          </div>
        ) : (
          filteredBatches.map((batch) => (
            <div
              key={batch.id}
              className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-4"
            >
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-slate-800 pb-3">
                <div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <h4 className="font-semibold text-white">
                      Batch #{batch.id} — {batch.project_name}
                    </h4>
                    {batch.overrides.preserve_3mf_settings && (
                      <span className="px-2 py-0.5 rounded-full text-[11px] font-medium bg-indigo-500/15 text-indigo-300 border border-indigo-500/30">
                        Verbatim Slicer Settings
                      </span>
                    )}
                    <span
                      className={`px-2 py-0.5 rounded-full text-[11px] font-medium ${
                        batch.status === "completed"
                          ? "bg-emerald-500/15 text-emerald-300"
                          : batch.status === "failed"
                          ? "bg-rose-500/15 text-rose-300"
                          : batch.status === "partial_failure"
                          ? "bg-amber-500/15 text-amber-300"
                          : batch.status === "cancelled"
                          ? "bg-slate-700/70 text-slate-300"
                          : "bg-cyan-500/15 text-cyan-300"
                      }`}
                    >
                      {batch.status}
                    </span>
                    {batch.category && (
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-cyan-500/15 text-cyan-300 border border-cyan-500/30">
                        <Folder className="w-3 h-3" />
                        {batch.category}
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-slate-400 mt-0.5">
                    {batch.target_material} • {batch.nozzle_diameter}mm nozzle •{" "}
                    {batch.overrides.layer_height}mm layers • {batch.overrides.wall_loops} walls •{" "}
                    {batch.overrides.infill_percent}% {batch.overrides.infill_pattern} •{" "}
                    {(() => {
                      const totalTargetPrinters = batch.artifacts.reduce(
                        (sum, a) => sum + (a.target_printer_names?.length ?? 0),
                        0
                      );
                      if (totalTargetPrinters > batch.artifacts.length) {
                        return `${batch.artifacts.length} unique slices shared across ${totalTargetPrinters} printers (${totalTargetPrinters - batch.artifacts.length} duplicates avoided)`;
                      }
                      return `${batch.artifacts.length} unique slices → ${batch.staged_files.length} staged printer files`;
                    })()}
                  </p>
                </div>

                <div className="flex items-center gap-2 shrink-0">
                  <select
                    aria-label={`Category folder for batch ${batch.id}`}
                    value={batch.category ?? ""}
                    disabled={updateBatchCategoryMutation.isPending}
                    onChange={(e) => {
                      const val = e.target.value;
                      if (val === "__new__") {
                        const entered = window.prompt(
                          "New category folder name (e.g. Brackets or Customer Orders/Brackets):"
                        );
                        if (entered && entered.trim()) {
                          updateBatchCategoryMutation.mutate({
                            batchId: batch.id,
                            category: entered.trim(),
                          });
                        }
                        return;
                      }
                      updateBatchCategoryMutation.mutate({
                        batchId: batch.id,
                        category: val || null,
                      });
                    }}
                    title="Move batch output files into a category subfolder under each printer model"
                    className="rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs text-slate-200 cursor-pointer"
                  >
                    <option value="">Category: None (Root)</option>
                    {allCategoryChoices.map((cat) => (
                      <option key={cat} value={cat}>
                        Category: {cat}
                      </option>
                    ))}
                    <option value="__new__">+ New category...</option>
                  </select>

                  {(batch.status === "queued" || batch.status === "running") && (
                    <button
                      type="button"
                      disabled={cancelBatchMutation.isPending}
                      onClick={() => cancelBatchMutation.mutate(batch.id)}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-rose-500/40 bg-rose-500/10 hover:bg-rose-500/20 text-xs font-medium text-rose-300 cursor-pointer shrink-0 disabled:opacity-50"
                    >
                      <XCircle className="w-3.5 h-3.5" />
                      Cancel
                    </button>
                  )}
                </div>
              </div>

              {/* Carried-Over Settings Strip from Main Slicer */}
              {batch.source_intent?.has_project_settings && (
                <div className="rounded-xl border border-slate-800 bg-slate-950/70 px-3.5 py-2.5 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[11px] text-slate-300">
                  <span className="font-semibold text-indigo-300">
                    Carried Over ({batch.source_intent.config_keys_found} keys):
                  </span>
                  {batch.source_intent.source_printer_model && (
                    <span>
                      From <strong className="text-white">{batch.source_intent.source_printer_model}</strong>
                    </span>
                  )}
                  {(batch.source_intent.nozzle_temperature || batch.source_intent.bed_temperature) && (
                    <span>
                      Temps:{" "}
                      <strong className="text-cyan-200 font-mono">
                        {batch.source_intent.nozzle_temperature ?? "—"}°C /{" "}
                        {batch.source_intent.bed_temperature ?? "—"}°C
                      </strong>
                    </span>
                  )}
                  {batch.source_intent.outer_wall_speed && (
                    <span>
                      Outer Wall:{" "}
                      <strong className="text-white font-mono">
                        {batch.source_intent.outer_wall_speed} mm/s
                      </strong>
                    </span>
                  )}
                  {(batch.source_intent.fan_min_speed !== null &&
                    batch.source_intent.fan_min_speed !== undefined) && (
                    <span>
                      Fan:{" "}
                      <strong className="text-white font-mono">
                        {batch.source_intent.fan_min_speed}–
                        {batch.source_intent.fan_max_speed ?? "—"}%
                      </strong>
                    </span>
                  )}
                  <span>
                    Supports:{" "}
                    <strong className="text-white">
                      {batch.overrides.supports_enabled
                        ? batch.source_intent.support_type || "On"
                        : "Off"}
                    </strong>
                  </span>
                  <span>
                    Brim:{" "}
                    <strong className="text-white">
                      {batch.overrides.brim_enabled
                        ? `${batch.source_intent.brim_type || "On"}${
                            batch.source_intent.brim_width
                              ? ` ${batch.source_intent.brim_width}mm`
                              : ""
                          }`
                        : "Off"}
                    </strong>
                  </span>
                </div>
              )}

              {/* Deduplicated Artifacts Grid */}
              <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
                {batch.artifacts.map((art) => (
                  <div
                    key={art.id}
                    className="rounded-xl border border-slate-800 bg-slate-950/90 p-3 flex gap-3"
                  >
                    <div className="w-16 h-16 rounded-lg bg-slate-900 border border-slate-800 flex items-center justify-center overflow-hidden shrink-0">
                      {art.has_thumbnail ? (
                        <img
                          src={api.artifactThumbnailUrl(art.id)}
                          alt={art.profile_name}
                          className="w-full h-full object-cover"
                        />
                      ) : art.status === "slicing" || art.status === "queued" ? (
                        <Loader2 className="w-5 h-5 text-cyan-400 animate-spin" />
                      ) : art.status === "failed" ? (
                        <XCircle className="w-5 h-5 text-rose-400" />
                      ) : (
                        <Box className="w-5 h-5 text-slate-500" />
                      )}
                    </div>

                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex items-start justify-between gap-2">
                        <p className="text-xs font-semibold text-white truncate">
                          {art.profile_name}
                        </p>
                        <span className="text-[10px] font-mono text-cyan-300 shrink-0">
                          {art.output_format}
                        </span>
                      </div>
                      {art.artifact_filename && (
                        <>
                          <p
                            className="text-[11px] text-slate-300 font-mono truncate"
                            title={art.relative_output_path ?? art.artifact_filename}
                          >
                            {art.artifact_filename}
                          </p>
                          {art.relative_output_path && (
                            <p
                              className="text-[10px] text-slate-500 font-mono truncate"
                              title={art.relative_output_path}
                            >
                              {art.relative_output_path}
                            </p>
                          )}
                        </>
                      )}
                      {art.target_printer_names && art.target_printer_names.length > 0 && (
                        <p
                          className={`text-[10px] truncate ${
                            art.target_printer_names.length > 1
                              ? "text-emerald-300 font-medium"
                              : "text-slate-400"
                          }`}
                          title={art.target_printer_names.join(", ")}
                        >
                          {art.target_printer_names.length > 1
                            ? `Shared by ${art.target_printer_names.length} printers: ${art.target_printer_names.join(", ")}`
                            : `For: ${art.target_printer_names[0]}`}
                        </p>
                      )}

                      {art.status === "ready" ? (
                        <>
                          <p className="text-[11px] text-slate-400 flex items-center gap-2">
                            <span className="inline-flex items-center gap-1">
                              <Clock className="w-3 h-3" />
                              {formatDuration(art.estimated_seconds)}
                            </span>
                            <span>•</span>
                            <span>
                              {art.filament_grams !== null ? `${art.filament_grams}g` : "—"}
                            </span>
                            <span>•</span>
                            <span>{formatBytes(art.file_size_bytes)}</span>
                          </p>
                          <div className="flex flex-wrap items-center gap-3 pt-0.5">
                            <button
                              type="button"
                              onClick={() =>
                                setInspectorTarget({
                                  mode: "artifact",
                                  artifactId: art.id,
                                  title: `Settings Verification — ${art.profile_name}`,
                                })
                              }
                              className="inline-flex items-center gap-1 text-[11px] font-medium text-indigo-300 hover:text-indigo-200 cursor-pointer"
                            >
                              <SlidersHorizontal className="w-3 h-3" /> Inspect Settings
                            </button>
                            <a
                              href={api.artifactDownloadUrl(art.id)}
                              className="inline-flex items-center gap-1 text-[11px] font-medium text-cyan-400 hover:text-cyan-300"
                            >
                              <Download className="w-3 h-3" /> Download
                            </a>
                          </div>
                        </>
                      ) : art.status === "failed" ? (
                        <p className="text-[11px] text-rose-300 line-clamp-2">
                          {art.error_message || "Slice failed"}
                        </p>
                      ) : art.status === "cancelled" ? (
                        <p className="text-[11px] text-slate-400">Cancelled</p>
                      ) : (
                        <p className="text-[11px] text-cyan-300 capitalize">{art.status}...</p>
                      )}
                    </div>
                  </div>
                ))}
              </div>

              {/* Per-Printer Staged Summary */}
              {batch.staged_files.length > 0 && (
                <div className="flex flex-wrap gap-2 pt-1">
                  {batch.staged_files.map((sf) => (
                    <span
                      key={sf.id}
                      title={`${ADAPTER_LABELS[sf.adapter_type] ?? sf.adapter_type}: ${sf.remote_path}`}
                      className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border text-[11px] ${
                        sf.upload_status === "exported_sd"
                          ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                          : "border-slate-700 bg-slate-950 text-slate-300"
                      }`}
                    >
                      <span className="font-medium text-white">{sf.printer_name}</span>
                      <span className="text-slate-400">
                        {sf.upload_status === "exported_sd" ? "SD Exported" : "Vault Staged"}
                      </span>
                    </span>
                  ))}
                </div>
              )}
            </div>
          ))
        )}
      </div>

      {inspectorTarget && (
        <SettingsInspectorModal
          target={inspectorTarget}
          onClose={() => setInspectorTarget(null)}
        />
      )}
    </div>
  );
}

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
  FolderSync,
  Layers,
  Loader2,
  RotateCw,
  Trash2,
  UploadCloud,
  XCircle,
} from "lucide-react";
import { ADAPTER_LABELS, api } from "../api/client";
import type { ProcessOverrides } from "../api/types";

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
  const [dragActive, setDragActive] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [inboxMessage, setInboxMessage] = useState<string | null>(null);
  const [intentBanner, setIntentBanner] = useState<string | null>(null);

  const [selectedProjectId, setSelectedProjectId] = useState<number | null>(null);
  const [material, setMaterial] = useState("PLA");
  const [nozzleDiameter, setNozzleDiameter] = useState(0.4);
  const [colorCount, setColorCount] = useState(1);
  const [requireLoadedFilament, setRequireLoadedFilament] = useState(false);
  const [overrides, setOverrides] = useState<ProcessOverrides>({
    layer_height: 0.2,
    wall_loops: 3,
    infill_percent: 15,
    infill_pattern: "gyroid",
    supports_enabled: false,
    brim_enabled: false,
  });

  const [selectedPrinterIds, setSelectedPrinterIds] = useState<number[]>([]);

  const healthQuery = useQuery({ queryKey: ["health"], queryFn: api.getHealth });
  const projectsQuery = useQuery({ queryKey: ["projects"], queryFn: api.listProjects });
  const filamentsQuery = useQuery({ queryKey: ["filaments"], queryFn: api.listFilaments });

  const batchesQuery = useQuery({
    queryKey: ["slice-batches"],
    queryFn: api.listSliceBatches,
    refetchInterval: (query) => {
      const list = query.state.data ?? [];
      const active = list.some((b) => b.status === "queued" || b.status === "running");
      return active ? 1500 : false;
    },
  });

  const projects = projectsQuery.data ?? [];

  // Default to newest uploaded project
  useEffect(() => {
    if (projects.length > 0 && !projects.some((p) => p.id === selectedProjectId)) {
      setSelectedProjectId(projects[0].id);
    } else if (projects.length === 0 && selectedProjectId !== null) {
      setSelectedProjectId(null);
    }
  }, [projects, selectedProjectId]);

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

  const uploadMutation = useMutation({
    mutationFn: (file: File) => api.uploadProject(file),
    onSuccess: async (project) => {
      setUploadError(null);
      setSelectedProjectId(project.id);
      const intent = project.detected_intent;
      if (intent && intent.config_keys_found > 0) {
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
        }));
        const parts: string[] = [];
        if (intent.material) parts.push(intent.material);
        if (intent.nozzle_diameter) parts.push(`${intent.nozzle_diameter}mm nozzle`);
        if (intent.layer_height) parts.push(`${intent.layer_height}mm layers`);
        if (intent.infill_percent !== null) parts.push(`${intent.infill_percent}% infill`);
        if (intent.nozzle_temperature) parts.push(`${intent.nozzle_temperature}°C nozzle`);
        if (intent.bed_temperature) parts.push(`${intent.bed_temperature}°C bed`);
        if (intent.chamber_temperature) parts.push(`${intent.chamber_temperature}°C chamber`);
        setIntentBanner(
          `Auto-applied .3mf OrcaSlicer settings${parts.length ? `: ${parts.join(" • ")}` : ""}`
        );
      } else {
        setIntentBanner(null);
      }
      await queryClient.invalidateQueries({ queryKey: ["projects"] });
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
        overrides,
      });
    },
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["slice-batches"] }),
        queryClient.invalidateQueries({ queryKey: ["staged-files"] }),
      ]);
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
                      <p className="text-sm font-medium text-white truncate">{p.name}</p>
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
          <h3 className="text-sm font-semibold text-white flex items-center gap-2">
            <Layers className="w-4 h-4 text-cyan-400" />
            2. Print Intent &amp; Process Settings
          </h3>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <label className="block text-xs text-slate-400 mb-1">Target Material</label>
              <select
                value={material}
                onChange={(e) => setMaterial(e.target.value)}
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
                onChange={(e) => setNozzleDiameter(Number(e.target.value))}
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
                onChange={(e) => setColorCount(Number(e.target.value))}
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
                onChange={(e) =>
                  setOverrides((o) => ({ ...o, layer_height: Number(e.target.value) || 0.2 }))
                }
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
                onChange={(e) =>
                  setOverrides((o) => ({ ...o, wall_loops: Number(e.target.value) || 3 }))
                }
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
                onChange={(e) =>
                  setOverrides((o) => ({ ...o, infill_percent: Number(e.target.value) || 15 }))
                }
                className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400 mb-1">Pattern</label>
              <select
                value={overrides.infill_pattern}
                onChange={(e) =>
                  setOverrides((o) => ({ ...o, infill_pattern: e.target.value }))
                }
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
                onChange={(e) =>
                  setOverrides((o) => ({ ...o, supports_enabled: e.target.checked }))
                }
              />
              Enable Supports
            </label>
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={overrides.brim_enabled}
                onChange={(e) =>
                  setOverrides((o) => ({ ...o, brim_enabled: e.target.checked }))
                }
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
        <h3 className="text-sm font-semibold text-white">
          4. Recent Slice Batches ({batches.length})
        </h3>

        {batches.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-800 p-8 text-center text-sm text-slate-400">
            Select a model above and click <strong>Slice &amp; Stage</strong> to run OrcaSlicer across your farm.
          </div>
        ) : (
          batches.map((batch) => (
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
                          : "bg-cyan-500/15 text-cyan-300"
                      }`}
                    >
                      {batch.status}
                    </span>
                  </div>
                  <p className="text-xs text-slate-400 mt-0.5">
                    {batch.target_material} • {batch.nozzle_diameter}mm nozzle •{" "}
                    {batch.overrides.layer_height}mm layers • {batch.overrides.infill_percent}% infill •{" "}
                    {batch.artifacts.length} unique slices → {batch.staged_files.length} staged printer files
                  </p>
                </div>
              </div>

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
                          <a
                            href={api.artifactDownloadUrl(art.id)}
                            className="inline-flex items-center gap-1 text-[11px] font-medium text-cyan-400 hover:text-cyan-300"
                          >
                            <Download className="w-3 h-3" /> Download
                          </a>
                        </>
                      ) : art.status === "failed" ? (
                        <p className="text-[11px] text-rose-300 line-clamp-2">
                          {art.error_message || "Slice failed"}
                        </p>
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
    </div>
  );
}

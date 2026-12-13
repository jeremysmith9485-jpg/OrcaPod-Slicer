import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Download,
  Folder,
  FolderOpen,
  HardDrive,
  Play,
  RefreshCw,
  SlidersHorizontal,
  Trash2,
  Upload,
} from "lucide-react";
import { ADAPTER_LABELS, api } from "../api/client";
import type { Printer, StagedPrinterFile } from "../api/types";
import {
  SettingsInspectorModal,
  type SettingsInspectorTarget,
} from "../components/SettingsInspectorModal";

function formatDuration(seconds: number | null): string {
  if (!seconds || seconds <= 0) return "—";
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  return h > 0 ? `${h}h ${m}m` : `${m}m`;
}

type StatusFilter = "all" | "on_printer" | "vault" | "ready";

export function LocalFilesPage() {
  const queryClient = useQueryClient();
  const [selectedPrinterId, setSelectedPrinterId] = useState<number | undefined>(undefined);
  const [selectedCategory, setSelectedCategory] = useState<string>("");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [slotChoiceByFile, setSlotChoiceByFile] = useState<Record<number, number>>({});
  const [feedbackMsg, setFeedbackMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [inspectorTarget, setInspectorTarget] = useState<SettingsInspectorTarget | null>(null);

  const printersQuery = useQuery({ queryKey: ["printers"], queryFn: api.listPrinters });
  const categoriesQuery = useQuery({ queryKey: ["categories"], queryFn: api.getCategories });
  const filesQuery = useQuery({
    queryKey: ["staged-files", selectedPrinterId, selectedCategory],
    queryFn: () => api.listStagedFiles(selectedPrinterId, selectedCategory || undefined),
  });

  const printers = printersQuery.data ?? [];
  const printersById = useMemo(() => {
    const map = new Map<number, Printer>();
    for (const p of printers) map.set(p.id, p);
    return map;
  }, [printers]);

  const invalidateFilesAndMonitor = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["staged-files"] }),
      queryClient.invalidateQueries({ queryKey: ["monitor"] }),
      queryClient.invalidateQueries({ queryKey: ["printers"] }),
      queryClient.invalidateQueries({ queryKey: ["slice-batches"] }),
    ]);
  };

  const pushMutation = useMutation({
    mutationFn: (fileId: number) => api.pushStagedFile(fileId),
    onSuccess: async (updated) => {
      setErrorMsg(null);
      setFeedbackMsg(`Uploaded '${updated.artifact_filename}' to ${updated.printer_name}.`);
      await invalidateFilesAndMonitor();
    },
    onError: (err: Error) => {
      setFeedbackMsg(null);
      setErrorMsg(err.message);
    },
  });

  const syncMutation = useMutation({
    mutationFn: async () => {
      if (selectedPrinterId !== undefined) {
        const res = await api.syncPrinterFiles(selectedPrinterId);
        return `Synced ${res.discovered_count} files (${res.imported_count} newly discovered, ${res.verified_count} verified).`;
      }
      const targets = printers.filter((p) => p.enabled);
      let discovered = 0;
      let imported = 0;
      for (const p of targets) {
        try {
          const res = await api.syncPrinterFiles(p.id);
          discovered += res.discovered_count;
          imported += res.imported_count;
        } catch {
          // continue syncing remaining reachable printers
        }
      }
      return `Synced ${targets.length} printers: ${discovered} files found (${imported} newly imported).`;
    },
    onSuccess: async (msg) => {
      setErrorMsg(null);
      setFeedbackMsg(msg);
      await invalidateFilesAndMonitor();
    },
    onError: (err: Error) => {
      setFeedbackMsg(null);
      setErrorMsg(err.message);
    },
  });

  const startMutation = useMutation({
    mutationFn: ({
      fileId,
      slotIndex,
      force,
    }: {
      fileId: number;
      slotIndex?: number;
      force?: boolean;
    }) => api.startStagedFile(fileId, { slot_index: slotIndex, force }),
    onSuccess: async (job) => {
      setErrorMsg(null);
      setFeedbackMsg(`Started Print Job #${job.id}. Monitor live progress in Fleet Monitor.`);
      await invalidateFilesAndMonitor();
    },
    onError: (err: Error) => {
      setFeedbackMsg(null);
      setErrorMsg(err.message);
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (fileId: number) => api.deleteStagedFile(fileId, true),
    onSuccess: async () => {
      setErrorMsg(null);
      await invalidateFilesAndMonitor();
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const handleStartClick = (file: StagedPrinterFile) => {
    const printer = printersById.get(file.printer_id);
    const chosenSlot = slotChoiceByFile[file.id];
    const ready = file.printer_bed_clear && file.filament_matches;

    if (!file.printer_bed_clear) {
      setErrorMsg(
        `Bed on ${file.printer_name} is NOT clear. Confirm bed clear in Fleet Monitor or Matrix first.`
      );
      return;
    }

    if (!ready) {
      const ok = window.confirm(
        `Filament mismatch on ${file.printer_name} (file wants ${file.target_material ?? "unknown"}). Force start anyway?`
      );
      if (!ok) return;
      startMutation.mutate({ fileId: file.id, slotIndex: chosenSlot, force: true });
      return;
    }

    const defaultSlot =
      chosenSlot ??
      printer?.slots.find(
        (s) =>
          s.spool &&
          file.target_material &&
          s.spool.filament.material.toLowerCase() === file.target_material.toLowerCase()
      )?.slot_index;

    startMutation.mutate({ fileId: file.id, slotIndex: defaultSlot, force: false });
  };

  const files = (filesQuery.data ?? []).filter((f) => {
    if (statusFilter === "on_printer") {
      return ["uploaded", "on_printer", "exported_sd"].includes(f.upload_status);
    }
    if (statusFilter === "vault") {
      return f.upload_status === "staged_vault";
    }
    if (statusFilter === "ready") {
      return f.printer_bed_clear && f.filament_matches;
    }
    return true;
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-white">
            Local Files &amp; Remote Start
          </h2>
          <p className="text-sm text-slate-400 mt-0.5">
            Stage files onto printer storage, sync existing files from printers, and launch prints with Matrix &amp; bed-clear guards.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            value={selectedCategory}
            onChange={(e) => setSelectedCategory(e.target.value)}
            className="rounded-xl bg-slate-900 border border-slate-700 px-3.5 py-2 text-sm text-white"
          >
            <option value="">All Categories</option>
            <option value="__uncategorized__">Uncategorized</option>
            {(categoriesQuery.data?.categories ?? []).map((cat) => (
              <option key={cat} value={cat}>
                {cat}
              </option>
            ))}
          </select>

          <select
            value={selectedPrinterId ?? ""}
            onChange={(e) =>
              setSelectedPrinterId(e.target.value ? Number(e.target.value) : undefined)
            }
            className="rounded-xl bg-slate-900 border border-slate-700 px-3.5 py-2 text-sm text-white"
          >
            <option value="">All Printers ({printers.length})</option>
            {printers.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>

          <button
            type="button"
            disabled={syncMutation.isPending || printers.length === 0}
            onClick={() => syncMutation.mutate()}
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl border border-slate-700 bg-slate-900 hover:bg-slate-800 text-sm font-medium text-slate-200 cursor-pointer disabled:opacity-50"
          >
            <RefreshCw className={`w-4 h-4 text-cyan-400 ${syncMutation.isPending ? "animate-spin" : ""}`} />
            Sync Printer Storage
          </button>
        </div>
      </div>

      {/* Filter Pills */}
      <div className="flex flex-wrap gap-2">
        {(
          [
            ["all", "All Files"],
            ["on_printer", "On Printer / SD"],
            ["vault", "Vault Staged"],
            ["ready", "Ready to Start"],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            onClick={() => setStatusFilter(id)}
            className={`px-3 py-1.5 rounded-full text-xs font-medium border cursor-pointer ${
              statusFilter === id
                ? "border-cyan-500 bg-cyan-500/20 text-cyan-300"
                : "border-slate-700 bg-slate-950 text-slate-300 hover:border-slate-600"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {feedbackMsg && (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-4 py-2.5 text-sm text-emerald-300">
          {feedbackMsg}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-sm text-rose-300">
          {errorMsg}
        </div>
      )}

      {filesQuery.isLoading ? (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/50 p-10 text-center text-sm text-slate-400">
          Loading staged files...
        </div>
      ) : files.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-800 p-10 text-center text-sm text-slate-400 space-y-2">
          <FolderOpen className="w-7 h-7 mx-auto text-slate-500" />
          <p>
            No matching files found. Slice a model on <strong>Slice &amp; Stage</strong> or click{" "}
            <strong>Sync Printer Storage</strong> to discover files already on your printers.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
          {files.map((file) => {
            const printer = printersById.get(file.printer_id);
            const ready = file.printer_bed_clear && file.filament_matches;
            const isVaultOnly = file.upload_status === "staged_vault";
            const multiSlot = (printer?.slots.length ?? 0) > 1;
            const defaultSlot =
              slotChoiceByFile[file.id] ??
              printer?.slots.find(
                (s) =>
                  s.spool &&
                  file.target_material &&
                  s.spool.filament.material.toLowerCase() === file.target_material.toLowerCase()
              )?.slot_index ??
              printer?.slots[0]?.slot_index ??
              1;

            return (
              <div
                key={file.id}
                className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 flex flex-col justify-between gap-3"
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <HardDrive className="w-4 h-4 text-cyan-400 shrink-0" />
                      <h3 className="font-semibold text-white text-sm truncate">
                        {file.printer_name}
                      </h3>
                    </div>
                    <p className="text-xs text-slate-200 font-mono truncate mt-1">
                      {file.artifact_filename}
                    </p>
                    <p className="text-[11px] text-slate-400 mt-0.5 truncate">
                      {ADAPTER_LABELS[file.adapter_type] ?? file.adapter_type} • {file.remote_path}
                    </p>
                  </div>

                  <span
                    className={`shrink-0 px-2.5 py-1 rounded-full text-[11px] font-medium border ${
                      file.upload_status === "exported_sd" ||
                      file.upload_status === "uploaded" ||
                      file.upload_status === "on_printer"
                        ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/30"
                        : "bg-cyan-500/15 text-cyan-300 border-cyan-500/30"
                    }`}
                  >
                    {file.upload_status === "exported_sd"
                      ? "SD Exported"
                      : file.upload_status === "uploaded"
                      ? "On Printer"
                      : file.upload_status === "on_printer"
                      ? "Discovered"
                      : "Vault Staged"}
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="inline-flex items-center gap-1 text-slate-300">
                    <Clock className="w-3.5 h-3.5 text-slate-400" />
                    {formatDuration(file.estimated_seconds)}
                  </span>
                  {file.filament_grams !== null && (
                    <span className="text-slate-400">• {file.filament_grams}g</span>
                  )}
                  {file.target_material && (
                    <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-200">
                      {file.target_material}
                    </span>
                  )}
                  {file.category && (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-cyan-500/15 text-cyan-300 border border-cyan-500/30">
                      <Folder className="w-3 h-3" />
                      {file.category}
                    </span>
                  )}
                  {ready ? (
                    <span className="inline-flex items-center gap-1 text-emerald-400">
                      <CheckCircle2 className="w-3.5 h-3.5" /> Ready
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 text-amber-300">
                      <AlertTriangle className="w-3.5 h-3.5" />
                      {!file.printer_bed_clear
                        ? "Bed needs clear"
                        : `Load ${file.target_material ?? "material"}`}
                    </span>
                  )}
                </div>

                {/* Actions Footer */}
                <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-slate-800/80">
                  <div className="flex flex-wrap items-center gap-2">
                    {multiSlot && printer && (
                      <select
                        value={defaultSlot}
                        onChange={(e) =>
                          setSlotChoiceByFile((prev) => ({
                            ...prev,
                            [file.id]: Number(e.target.value),
                          }))
                        }
                        className="rounded-lg bg-slate-950 border border-slate-700 px-2 py-1 text-xs text-white"
                      >
                        {printer.slots.map((s) => (
                          <option key={s.id} value={s.slot_index}>
                            {s.slot_label}
                            {s.spool ? ` (${s.spool.filament.material})` : " (Empty)"}
                          </option>
                        ))}
                      </select>
                    )}

                    {isVaultOnly && (
                      <button
                        type="button"
                        disabled={pushMutation.isPending}
                        onClick={() => pushMutation.mutate(file.id)}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/10 hover:bg-cyan-500/20 text-cyan-300 text-xs font-medium cursor-pointer"
                      >
                        <Upload className="w-3.5 h-3.5" /> Push to Printer
                      </button>
                    )}

                    <button
                      type="button"
                      disabled={startMutation.isPending}
                      onClick={() => handleStartClick(file)}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 text-xs font-semibold cursor-pointer disabled:opacity-50"
                    >
                      <Play className="w-3.5 h-3.5" />
                      {file.adapter_type === "manual_sd" ? "Start Manual Run" : "Start Print"}
                    </button>
                  </div>

                  <div className="flex items-center gap-2 ml-auto">
                    {file.artifact_id && (
                      <>
                        <button
                          type="button"
                          onClick={() =>
                            setInspectorTarget({
                              mode: "artifact",
                              artifactId: file.artifact_id!,
                              title: `Settings Verification — ${file.printer_name}`,
                            })
                          }
                          className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-slate-700 bg-slate-950 hover:bg-slate-800 text-[11px] text-indigo-300 cursor-pointer"
                          title="Inspect sliced settings carried over from OrcaSlicer"
                        >
                          <SlidersHorizontal className="w-3 h-3" /> Settings
                        </button>
                        <a
                          href={api.artifactDownloadUrl(file.artifact_id)}
                          className="p-1.5 rounded-lg text-slate-400 hover:text-cyan-300 hover:bg-slate-800"
                          title="Download file"
                        >
                          <Download className="w-4 h-4" />
                        </a>
                      </>
                    )}
                    <button
                      type="button"
                      disabled={deleteMutation.isPending}
                      onClick={() => {
                        if (window.confirm(`Delete '${file.artifact_filename}'?`)) {
                          deleteMutation.mutate(file.id);
                        }
                      }}
                      className="p-1.5 rounded-lg text-slate-400 hover:text-rose-400 hover:bg-slate-800 cursor-pointer"
                      title="Delete file"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {inspectorTarget && (
        <SettingsInspectorModal
          target={inspectorTarget}
          onClose={() => setInspectorTarget(null)}
        />
      )}
    </div>
  );
}

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  FileCode2,
  Loader2,
  Search,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { api } from "../api/client";
import type { SettingComparisonItem } from "../api/types";

export type SettingsInspectorTarget =
  | { mode: "artifact"; artifactId: number; title: string }
  | { mode: "project"; projectId: number; title: string };

interface SettingsInspectorModalProps {
  target: SettingsInspectorTarget;
  onClose: () => void;
}

const CATEGORIES = [
  "Thermal & Filament",
  "Quality & Strength",
  "Speed & Cooling",
  "Supports & Adhesion",
];

export function SettingsInspectorModal({ target, onClose }: SettingsInspectorModalProps) {
  const [search, setSearch] = useState("");
  const [showRaw, setShowRaw] = useState(target.mode === "project");

  const artifactQuery = useQuery({
    queryKey: ["artifact-settings", target.mode === "artifact" ? target.artifactId : null],
    enabled: target.mode === "artifact",
    queryFn: () =>
      api.getArtifactSettings(target.mode === "artifact" ? target.artifactId : 0),
  });

  const projectQuery = useQuery({
    queryKey: ["project-settings", target.mode === "project" ? target.projectId : null],
    enabled: target.mode === "project",
    queryFn: () =>
      api.getProjectSettings(target.mode === "project" ? target.projectId : 0),
  });

  const isLoading =
    target.mode === "artifact" ? artifactQuery.isLoading : projectQuery.isLoading;
  const error =
    target.mode === "artifact" ? artifactQuery.error : projectQuery.error;

  const rawMap = useMemo<Record<string, string>>(() => {
    if (target.mode === "artifact") {
      return artifactQuery.data?.raw_artifact_settings ?? {};
    }
    return projectQuery.data?.raw_settings ?? {};
  }, [target.mode, artifactQuery.data, projectQuery.data]);

  const filteredRawEntries = useMemo(() => {
    const q = search.trim().toLowerCase();
    return Object.entries(rawMap).filter(
      ([k, v]) => !q || k.toLowerCase().includes(q) || v.toLowerCase().includes(q)
    );
  }, [rawMap, search]);

  const groupedComparisons = useMemo(() => {
    const list = artifactQuery.data?.comparisons ?? [];
    const groups: Record<string, SettingComparisonItem[]> = {};
    for (const item of list) {
      if (!groups[item.category]) groups[item.category] = [];
      groups[item.category].push(item);
    }
    return groups;
  }, [artifactQuery.data]);

  return (
    <div
      className="fixed inset-0 z-50 bg-slate-950/80 backdrop-blur-sm flex items-center justify-center p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-4xl max-h-[88vh] rounded-2xl border border-slate-700 bg-slate-900 shadow-2xl flex flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-3 px-5 py-4 border-b border-slate-800 bg-slate-950/60">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <SlidersHorizontal className="w-4 h-4 text-cyan-400 shrink-0" />
              <h3 className="text-base font-semibold text-white truncate">
                {target.title}
              </h3>
            </div>
            {target.mode === "artifact" && artifactQuery.data && (
              <p className="text-xs text-slate-400 mt-1 flex flex-wrap items-center gap-1.5">
                <span>
                  Main Slicer:{" "}
                  <strong className="text-slate-200">
                    {artifactQuery.data.source_printer_model ?? "Unknown"}
                  </strong>
                </span>
                <ArrowRight className="w-3.5 h-3.5 text-cyan-400" />
                <span>
                  Target Output:{" "}
                  <strong className="text-white">
                    {artifactQuery.data.target_printer_model ?? artifactQuery.data.profile_name}
                  </strong>
                  {artifactQuery.data.target_gcode_flavor
                    ? ` (${artifactQuery.data.target_gcode_flavor}`
                    : ""}
                  {artifactQuery.data.target_nozzle_diameter
                    ? `, ${artifactQuery.data.target_nozzle_diameter}mm)`
                    : artifactQuery.data.target_gcode_flavor
                    ? ")"
                    : ""}
                </span>
              </p>
            )}
            {target.mode === "project" && projectQuery.data && (
              <p className="text-xs text-slate-400 mt-1">
                Captured{" "}
                <strong className="text-slate-200">
                  {Object.keys(projectQuery.data.raw_settings).length}
                </strong>{" "}
                OrcaSlicer keys from{" "}
                <span className="font-mono text-slate-300">
                  {projectQuery.data.source_filename}
                </span>
              </p>
            )}
          </div>

          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-5">
          {isLoading ? (
            <div className="flex items-center justify-center gap-2 py-12 text-sm text-slate-400">
              <Loader2 className="w-4 h-4 animate-spin text-cyan-400" />
              Reading sliced settings from disk...
            </div>
          ) : error ? (
            <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-4 text-xs text-rose-300">
              {(error as Error).message}
            </div>
          ) : (
            <>
              {target.mode === "artifact" && artifactQuery.data && (
                <>
                  {/* Verification Banner */}
                  <div
                    className={`rounded-xl border px-4 py-3 flex flex-wrap items-center justify-between gap-3 ${
                      artifactQuery.data.matched_count === artifactQuery.data.compared_count &&
                      artifactQuery.data.compared_count > 0
                        ? "border-emerald-500/40 bg-emerald-500/10"
                        : "border-amber-500/40 bg-amber-500/10"
                    }`}
                  >
                    <div className="flex items-center gap-2.5">
                      {artifactQuery.data.matched_count === artifactQuery.data.compared_count &&
                      artifactQuery.data.compared_count > 0 ? (
                        <CheckCircle2 className="w-5 h-5 text-emerald-400 shrink-0" />
                      ) : (
                        <AlertTriangle className="w-5 h-5 text-amber-400 shrink-0" />
                      )}
                      <div>
                        <p className="text-sm font-semibold text-white">
                          Verified from {artifactQuery.data.output_format}:{" "}
                          {artifactQuery.data.matched_count} /{" "}
                          {artifactQuery.data.compared_count} settings carried over identically
                        </p>
                        <p className="text-[11px] text-slate-300 mt-0.5">
                          Inspected {artifactQuery.data.source_keys_count} source keys vs{" "}
                          {artifactQuery.data.artifact_keys_count} output keys inside{" "}
                          <span className="font-mono">{artifactQuery.data.artifact_filename}</span>
                        </p>
                      </div>
                    </div>

                    <button
                      type="button"
                      onClick={() => setShowRaw((s) => !s)}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-700 bg-slate-950 hover:bg-slate-800 text-xs text-slate-200 cursor-pointer"
                    >
                      <FileCode2 className="w-3.5 h-3.5 text-cyan-400" />
                      {showRaw
                        ? "Hide Raw Output Keys"
                        : `View All ${Object.keys(rawMap).length} Output Keys`}
                    </button>
                  </div>

                  {/* Categorized Side-by-Side Comparison */}
                  <div className="space-y-4">
                    {CATEGORIES.filter((cat) => (groupedComparisons[cat] ?? []).length > 0).map(
                      (cat) => (
                        <div
                          key={cat}
                          className="rounded-xl border border-slate-800 bg-slate-950/60 overflow-hidden"
                        >
                          <div className="px-4 py-2 bg-slate-950 border-b border-slate-800 text-xs font-semibold text-cyan-300">
                            {cat}
                          </div>
                          <div className="divide-y divide-slate-800/70">
                            {groupedComparisons[cat].map((row) => (
                              <div
                                key={row.key}
                                className="grid grid-cols-12 items-center gap-2 px-4 py-2 text-xs"
                              >
                                <div className="col-span-5 text-slate-300 font-medium">
                                  {row.label}
                                  <span className="ml-1.5 text-[10px] font-mono text-slate-500">
                                    ({row.key})
                                  </span>
                                </div>
                                <div className="col-span-3 font-mono text-slate-200 truncate" title={row.source_value ?? ""}>
                                  {row.source_value ?? "—"}
                                </div>
                                <div className="col-span-3 font-mono text-white truncate" title={row.artifact_value ?? ""}>
                                  {row.artifact_value ?? "—"}
                                </div>
                                <div className="col-span-1 flex justify-end">
                                  {row.matched ? (
                                    <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-300 text-[10px] font-semibold">
                                      Match
                                    </span>
                                  ) : (
                                    <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-300 text-[10px] font-semibold">
                                      Diff
                                    </span>
                                  )}
                                </div>
                              </div>
                            ))}
                          </div>
                        </div>
                      )
                    )}
                  </div>
                </>
              )}

              {/* Searchable Raw Settings Table */}
              {(showRaw || target.mode === "project") && (
                <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-4 space-y-3">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                    <h4 className="text-xs font-semibold text-white">
                      {target.mode === "artifact"
                        ? `All Parsed Output Settings (${filteredRawEntries.length} / ${Object.keys(rawMap).length})`
                        : `All Captured Main-Slicer Settings (${filteredRawEntries.length} / ${Object.keys(rawMap).length})`}
                    </h4>
                    <div className="relative w-full sm:w-72">
                      <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                      <input
                        type="text"
                        value={search}
                        onChange={(e) => setSearch(e.target.value)}
                        placeholder="Filter keys (e.g. speed, fan, support)..."
                        className="w-full rounded-lg bg-slate-900 border border-slate-700 pl-8 pr-3 py-1.5 text-xs text-white placeholder:text-slate-500"
                      />
                    </div>
                  </div>

                  <div className="max-h-72 overflow-y-auto rounded-lg border border-slate-800 divide-y divide-slate-800/70">
                    {filteredRawEntries.map(([key, val]) => (
                      <div
                        key={key}
                        className="grid grid-cols-12 gap-2 px-3 py-1.5 text-[11px] hover:bg-slate-900/60"
                      >
                        <span className="col-span-5 font-mono text-cyan-300 break-all">
                          {key}
                        </span>
                        <span className="col-span-7 font-mono text-slate-200 break-all">
                          {val}
                        </span>
                      </div>
                    ))}
                    {filteredRawEntries.length === 0 && (
                      <p className="p-4 text-center text-xs text-slate-500">
                        No settings matched &ldquo;{search}&rdquo;.
                      </p>
                    )}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}

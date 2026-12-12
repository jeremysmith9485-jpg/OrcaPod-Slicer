import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  CircleDot,
  Flame,
  Package,
  Plus,
  Search,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { ADAPTER_LABELS, api } from "../api/client";
import type { Printer, PrinterSlot } from "../api/types";
import { SlotSwapModal } from "../components/SlotSwapModal";
import type { NavTab } from "../components/Layout";

interface MatrixPageProps {
  onNavigate: (tab: NavTab) => void;
}

export function MatrixPage({ onNavigate }: MatrixPageProps) {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [selectedMaterial, setSelectedMaterial] = useState<string>("");
  const [lowStockOnly, setLowStockOnly] = useState(false);
  const [onlyReady, setOnlyReady] = useState(false);
  const [showShelfDrawer, setShowShelfDrawer] = useState(false);
  const [activeSwap, setActiveSwap] = useState<{
    printer: Printer;
    slot: PrinterSlot;
  } | null>(null);

  const matrixQuery = useQuery({
    queryKey: ["matrix", selectedMaterial, search, lowStockOnly, onlyReady],
    queryFn: () =>
      api.getMatrix({
        material: selectedMaterial || undefined,
        search: search || undefined,
        low_stock_only: lowStockOnly,
        only_ready: onlyReady,
      }),
  });

  const filamentsQuery = useQuery({
    queryKey: ["filaments"],
    queryFn: api.listFilaments,
  });

  const seedMutation = useMutation({
    mutationFn: api.seedDemoFarm,
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["matrix"] }),
        queryClient.invalidateQueries({ queryKey: ["printers"] }),
        queryClient.invalidateQueries({ queryKey: ["health"] }),
        queryClient.invalidateQueries({ queryKey: ["spools"] }),
      ]);
    },
  });

  const bedClearMutation = useMutation({
    mutationFn: ({ id, bed_clear }: { id: number; bed_clear: boolean }) =>
      api.setBedClear(id, bed_clear),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["matrix"] }),
        queryClient.invalidateQueries({ queryKey: ["printers"] }),
      ]);
    },
  });

  const data = matrixQuery.data;
  const summary = data?.summary;
  const threshold = data?.low_stock_threshold ?? 200;

  const materialPills = useMemo(() => {
    if (!summary) return [];
    return Object.entries(summary.materials_loaded);
  }, [summary]);

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-white">
            Printer × Filament Matrix
          </h2>
          <p className="text-sm text-slate-400 mt-0.5">
            Track loaded spools across every printer, AMS, CANVAS, and dual extruder. Tap any slot to swap.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setShowShelfDrawer((v) => !v)}
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl border border-slate-700 bg-slate-900 hover:bg-slate-800 text-sm font-medium text-slate-200 cursor-pointer"
          >
            <Package className="w-4 h-4 text-cyan-400" />
            Shelf Spools ({data?.shelf_spools.length ?? 0})
          </button>
          <button
            type="button"
            onClick={() => onNavigate("settings")}
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-semibold text-sm cursor-pointer"
          >
            <Plus className="w-4 h-4" /> Add Printer
          </button>
        </div>
      </div>

      {/* KPI Strip */}
      {summary && (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
            <p className="text-xs text-slate-400">Fleet Printers</p>
            <p className="text-2xl font-bold text-white mt-1">
              {summary.total_printers}
              <span className="text-xs font-normal text-emerald-400 ml-2">
                {summary.ready_printers} bed-clear
              </span>
            </p>
          </div>
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
            <p className="text-xs text-slate-400">Loaded Feed Slots</p>
            <p className="text-2xl font-bold text-white mt-1">
              {summary.loaded_slots}
              <span className="text-xs font-normal text-slate-400 ml-1">
                / {summary.total_slots}
              </span>
            </p>
          </div>
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
            <p className="text-xs text-slate-400">Distinct Materials Ready</p>
            <p className="text-2xl font-bold text-white mt-1">{materialPills.length}</p>
          </div>
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
            <p className="text-xs text-slate-400">Low Spool Alerts (&lt;{threshold}g)</p>
            <p
              className={`text-2xl font-bold mt-1 ${
                summary.low_stock_slots > 0 ? "text-amber-400" : "text-emerald-400"
              }`}
            >
              {summary.low_stock_slots}
            </p>
          </div>
        </div>
      )}

      {/* Empty State Banner */}
      {summary && summary.total_printers === 0 && (
        <div className="rounded-2xl border border-cyan-500/30 bg-gradient-to-br from-cyan-500/10 via-slate-900 to-slate-900 p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h3 className="text-lg font-semibold text-white flex items-center gap-2">
              <Sparkles className="w-5 h-5 text-cyan-400" />
              No printers registered yet
            </h3>
            <p className="text-sm text-slate-300 mt-1 max-w-2xl">
              Load the pre-configured <strong>14-printer mixed farm</strong> (Bambu A1, A1 mini, H2S,
              Elegoo CC1 &amp; CC2, Snapmaker Artisan, Sovol Zero, Qidi Plus 4, FLSUN V400 Max &amp; SR)
              to test the matrix immediately, or add your machines manually in Farm Setup.
            </p>
          </div>
          <div className="flex flex-wrap gap-2.5 shrink-0">
            <button
              type="button"
              disabled={seedMutation.isPending}
              onClick={() => seedMutation.mutate()}
              className="px-4 py-2.5 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-semibold text-sm cursor-pointer disabled:opacity-50"
            >
              {seedMutation.isPending ? "Seeding..." : "Load 14-Printer Starter Farm"}
            </button>
            <button
              type="button"
              onClick={() => onNavigate("settings")}
              className="px-4 py-2.5 rounded-xl border border-slate-700 bg-slate-900 hover:bg-slate-800 text-slate-200 font-medium text-sm cursor-pointer"
            >
              Add Manually
            </button>
          </div>
        </div>
      )}

      {/* Filter Bar */}
      {summary && summary.total_printers > 0 && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 space-y-3">
          <div className="flex flex-col sm:flex-row gap-3">
            <div className="relative flex-1">
              <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search printer name, model, color, brand, spool label..."
                className="w-full rounded-xl bg-slate-950 border border-slate-700/80 pl-10 pr-4 py-2.5 text-sm text-white placeholder:text-slate-500 focus:outline-none focus:border-cyan-500"
              />
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => setLowStockOnly((v) => !v)}
                className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border text-xs font-medium cursor-pointer transition-colors ${
                  lowStockOnly
                    ? "border-amber-500/60 bg-amber-500/15 text-amber-300"
                    : "border-slate-700 bg-slate-950 text-slate-300 hover:border-slate-600"
                }`}
              >
                <AlertTriangle className="w-3.5 h-3.5" />
                Low Spool (&lt;{threshold}g)
              </button>
              <button
                type="button"
                onClick={() => setOnlyReady((v) => !v)}
                className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border text-xs font-medium cursor-pointer transition-colors ${
                  onlyReady
                    ? "border-emerald-500/60 bg-emerald-500/15 text-emerald-300"
                    : "border-slate-700 bg-slate-950 text-slate-300 hover:border-slate-600"
                }`}
              >
                <CheckCircle2 className="w-3.5 h-3.5" />
                Bed Clear &amp; Idle
              </button>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setSelectedMaterial("")}
              className={`px-3 py-1.5 rounded-full text-xs font-medium border cursor-pointer transition-colors ${
                selectedMaterial === ""
                  ? "border-cyan-500 bg-cyan-500/20 text-cyan-300"
                  : "border-slate-700 bg-slate-950 text-slate-400 hover:text-slate-200"
              }`}
            >
              All Materials
            </button>
            {materialPills.map(([mat, count]) => (
              <button
                key={mat}
                type="button"
                onClick={() =>
                  setSelectedMaterial((curr) => (curr === mat ? "" : mat))
                }
                className={`px-3 py-1.5 rounded-full text-xs font-medium border cursor-pointer transition-colors ${
                  selectedMaterial === mat
                    ? "border-cyan-500 bg-cyan-500/20 text-cyan-300"
                    : "border-slate-700 bg-slate-950 text-slate-300 hover:border-slate-600"
                }`}
              >
                {mat} <span className="text-slate-400 ml-1">({count})</span>
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Optional Shelf Inventory Drawer */}
      {showShelfDrawer && data && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/80 p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">
              Spools Available on Shelf ({data.shelf_spools.length})
            </h3>
            <span className="text-xs text-slate-400">
              Tap any printer slot below to load one of these spools
            </span>
          </div>
          {data.shelf_spools.length === 0 ? (
            <p className="text-xs text-slate-400">
              No spools currently on the shelf. Unload a slot or quick-load a new spool.
            </p>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
              {data.shelf_spools.map((spool) => (
                <div
                  key={spool.id}
                  className="flex items-center justify-between gap-2 rounded-xl border border-slate-800 bg-slate-950 px-3 py-2.5"
                >
                  <div className="flex items-center gap-2.5 min-w-0">
                    <span
                      className="w-4 h-4 rounded-full border border-white/20 shrink-0"
                      style={{ backgroundColor: spool.filament.color_hex }}
                    />
                    <div className="min-w-0">
                      <p className="text-xs font-semibold text-white truncate">
                        {spool.filament.material} • {spool.filament.color_name}
                      </p>
                      <p className="text-[11px] text-slate-400 truncate">
                        {spool.label ?? "Unlabeled"}
                        {spool.location_note ? ` • ${spool.location_note}` : ""}
                      </p>
                    </div>
                  </div>
                  <span className="text-xs font-semibold text-slate-200 shrink-0">
                    {Math.round(spool.remaining_grams)}g
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Matrix Rows */}
      {matrixQuery.isLoading ? (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/50 p-10 text-center text-sm text-slate-400">
          Loading printer matrix...
        </div>
      ) : data && data.printers.length > 0 ? (
        <div className="space-y-3">
          {data.printers.map((printer) => {
            const profile = printer.profile;
            const bedLabel =
              profile.bed_shape === "circular"
                ? `Ø${profile.bed_diameter ?? profile.bed_x} × ${profile.bed_z} mm`
                : `${profile.bed_x} × ${profile.bed_y} × ${profile.bed_z} mm`;

            return (
              <div
                key={printer.id}
                className="rounded-2xl border border-slate-800/90 bg-slate-900/70 p-4 hover:border-slate-700 transition-colors"
              >
                <div className="flex flex-col lg:flex-row lg:items-center gap-4">
                  {/* Printer Identity & Capabilities */}
                  <div className="lg:w-72 shrink-0 space-y-2">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <h3 className="font-semibold text-white text-base leading-tight">
                          {printer.name}
                        </h3>
                        <p className="text-xs text-slate-400 mt-0.5">
                          {profile.name} • {ADAPTER_LABELS[printer.adapter_type] ?? printer.adapter_type}
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={() =>
                          bedClearMutation.mutate({
                            id: printer.id,
                            bed_clear: !printer.bed_clear,
                          })
                        }
                        title="Toggle bed-clear safety status"
                        className={`shrink-0 px-2.5 py-1 rounded-full text-[11px] font-medium border cursor-pointer ${
                          printer.bed_clear
                            ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
                            : "border-amber-500/40 bg-amber-500/15 text-amber-300"
                        }`}
                      >
                        {printer.bed_clear ? "Bed Clear" : "Needs Clear"}
                      </button>
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-slate-800 text-slate-300">
                        <CircleDot className="w-3 h-3 text-cyan-400" />
                        {bedLabel}
                      </span>
                      <span className="px-2 py-0.5 rounded-md bg-slate-800 text-slate-300">
                        {printer.nozzle_diameter}mm
                      </span>
                      {profile.enclosed && (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-slate-800 text-slate-300">
                          <ShieldCheck className="w-3 h-3 text-sky-400" />
                          Enclosed
                        </span>
                      )}
                      {profile.heated_chamber && (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-orange-500/15 text-orange-300 border border-orange-500/30">
                          <Flame className="w-3 h-3" />
                          {profile.max_chamber_temp}°C
                        </span>
                      )}
                      {printer.hardened_nozzle && (
                        <span className="px-2 py-0.5 rounded-md bg-purple-500/15 text-purple-300 border border-purple-500/30">
                          Hardened
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Slots Grid */}
                  <div className="flex-1 grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-2.5">
                    {printer.slots.map((slot) => {
                      const spool = slot.spool;
                      const pct = spool
                        ? Math.min(
                            100,
                            Math.max(
                              0,
                              Math.round((spool.remaining_grams / spool.initial_grams) * 100)
                            )
                          )
                        : 0;
                      const isLow = spool ? spool.remaining_grams <= threshold : false;

                      return (
                        <button
                          key={slot.id}
                          type="button"
                          onClick={() => setActiveSwap({ printer, slot })}
                          className={`group text-left rounded-xl border p-3 transition-all cursor-pointer ${
                            spool
                              ? isLow
                                ? "border-amber-500/50 bg-amber-500/5 hover:border-amber-400"
                                : "border-slate-700/80 bg-slate-950/90 hover:border-cyan-500/60"
                              : "border-dashed border-slate-700 bg-slate-950/40 hover:border-cyan-500/50 hover:bg-slate-900"
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2 mb-2">
                            <span className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                              {slot.slot_label}
                            </span>
                            {slot.sync_source !== "manual" && (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-cyan-500/15 text-cyan-300">
                                {slot.sync_source === "ams_auto" ? "AMS" : "CANVAS"}
                              </span>
                            )}
                          </div>

                          {spool ? (
                            <div className="space-y-2">
                              <div className="flex items-center gap-2.5 min-w-0">
                                <span
                                  className="w-5 h-5 rounded-full border border-white/25 shrink-0 shadow-sm"
                                  style={{ backgroundColor: spool.filament.color_hex }}
                                />
                                <div className="min-w-0">
                                  <p className="text-sm font-semibold text-white truncate">
                                    {spool.filament.material} • {spool.filament.color_name}
                                  </p>
                                  <p className="text-[11px] text-slate-400 truncate">
                                    {spool.filament.brand}
                                  </p>
                                </div>
                              </div>

                              <div className="space-y-1">
                                <div className="flex justify-between text-[11px]">
                                  <span
                                    className={
                                      isLow ? "text-amber-300 font-semibold" : "text-slate-300"
                                    }
                                  >
                                    {Math.round(spool.remaining_grams)}g left
                                  </span>
                                  <span className="text-slate-500">{pct}%</span>
                                </div>
                                <div className="h-1.5 rounded-full bg-slate-800 overflow-hidden">
                                  <div
                                    className={`h-full rounded-full ${
                                      isLow ? "bg-amber-400" : "bg-cyan-400"
                                    }`}
                                    style={{ width: `${pct}%` }}
                                  />
                                </div>
                              </div>
                            </div>
                          ) : (
                            <div className="py-2 flex items-center justify-between text-xs text-slate-500 group-hover:text-cyan-300">
                              <span>Empty slot</span>
                              <span>+ Load</span>
                            </div>
                          )}
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        summary &&
        summary.total_printers > 0 && (
          <div className="rounded-2xl border border-slate-800 bg-slate-900/50 p-8 text-center text-sm text-slate-400">
            No printers match your active filters.
          </div>
        )
      )}

      {activeSwap && (
        <SlotSwapModal
          printer={activeSwap.printer}
          slot={activeSwap.slot}
          shelfSpools={data?.shelf_spools ?? []}
          filaments={filamentsQuery.data ?? []}
          onClose={() => setActiveSwap(null)}
        />
      )}
    </div>
  );
}

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  AlertOctagon,
  CheckCircle2,
  Clock,
  Flame,
  Pause,
  Play,
  RefreshCw,
  Square,
  Thermometer,
  Video,
  Wifi,
  WifiOff,
} from "lucide-react";
import { ADAPTER_LABELS, api } from "../api/client";
import type { MonitorSnapshot, Printer, PrinterMonitorCard } from "../api/types";
import { CameraModal } from "../components/CameraModal";
import type { NavTab } from "../components/Layout";

interface MonitorPageProps {
  onNavigate: (tab: NavTab) => void;
}

function formatEta(seconds: number | null): string {
  if (!seconds || seconds <= 0) return "—";
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  return h > 0 ? `${h}h ${m}m left` : `${m}m left`;
}

function statusBadge(card: PrinterMonitorCard) {
  const { printer, telemetry } = card;
  const isManual = printer.adapter_type === "manual_sd";

  if (!telemetry.online && !isManual) {
    return {
      label: "Offline",
      cls: "bg-slate-800 text-slate-400 border-slate-700",
      icon: WifiOff,
    };
  }
  if (printer.status === "printing" || telemetry.state === "printing") {
    return {
      label: "Printing",
      cls: "bg-cyan-500/15 text-cyan-300 border-cyan-500/35",
      icon: Activity,
    };
  }
  if (printer.status === "paused" || telemetry.state === "paused") {
    return {
      label: "Paused",
      cls: "bg-amber-500/15 text-amber-300 border-amber-500/35",
      icon: Pause,
    };
  }
  if (printer.status === "error" || telemetry.state === "error") {
    return {
      label: "Error",
      cls: "bg-rose-500/15 text-rose-300 border-rose-500/35",
      icon: AlertOctagon,
    };
  }
  if (!printer.bed_clear || printer.status === "needs_clearing") {
    return {
      label: "Needs Bed Clear",
      cls: "bg-amber-500/15 text-amber-300 border-amber-500/35",
      icon: Clock,
    };
  }
  return {
    label: "Idle & Ready",
    cls: "bg-emerald-500/15 text-emerald-300 border-emerald-500/35",
    icon: CheckCircle2,
  };
}

export function MonitorPage({ onNavigate }: MonitorPageProps) {
  const queryClient = useQueryClient();
  const [wsConnected, setWsConnected] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [cameraPrinter, setCameraPrinter] = useState<Printer | null>(null);

  const monitorQuery = useQuery({
    queryKey: ["monitor"],
    queryFn: api.getMonitor,
    refetchInterval: wsConnected ? 15000 : 5000,
  });

  useEffect(() => {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${proto}//${window.location.host}/ws/monitor`;
    let ws: WebSocket | null = null;
    let cancelled = false;

    try {
      ws = new WebSocket(wsUrl);
      ws.onopen = () => {
        if (!cancelled) setWsConnected(true);
      };
      ws.onmessage = (event) => {
        try {
          const snapshot = JSON.parse(event.data) as MonitorSnapshot;
          queryClient.setQueryData(["monitor"], snapshot);
        } catch {
          // ignore malformed messages
        }
      };
      ws.onclose = () => {
        if (!cancelled) setWsConnected(false);
      };
      ws.onerror = () => {
        if (!cancelled) setWsConnected(false);
      };
    } catch {
      setWsConnected(false);
    }

    return () => {
      cancelled = true;
      ws?.close();
    };
  }, [queryClient]);

  const pollMutation = useMutation({
    mutationFn: api.pollMonitor,
    onSuccess: (snapshot) => {
      setActionError(null);
      queryClient.setQueryData(["monitor"], snapshot);
      queryClient.invalidateQueries({ queryKey: ["matrix"] });
    },
    onError: (err: Error) => setActionError(err.message),
  });

  const bedClearMutation = useMutation({
    mutationFn: ({ id, bed_clear }: { id: number; bed_clear: boolean }) =>
      api.setBedClear(id, bed_clear),
    onSuccess: async () => {
      setActionError(null);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["monitor"] }),
        queryClient.invalidateQueries({ queryKey: ["printers"] }),
        queryClient.invalidateQueries({ queryKey: ["matrix"] }),
        queryClient.invalidateQueries({ queryKey: ["staged-files"] }),
      ]);
    },
    onError: (err: Error) => setActionError(err.message),
  });

  const controlMutation = useMutation({
    mutationFn: ({
      printerId,
      action,
    }: {
      printerId: number;
      action: "pause" | "resume" | "cancel" | "complete_manual";
    }) => api.controlPrinter(printerId, action),
    onSuccess: async () => {
      setActionError(null);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["monitor"] }),
        queryClient.invalidateQueries({ queryKey: ["printers"] }),
        queryClient.invalidateQueries({ queryKey: ["matrix"] }),
      ]);
    },
    onError: (err: Error) => setActionError(err.message),
  });

  const snapshot = monitorQuery.data;
  const cards = snapshot?.printers ?? [];
  const summary = snapshot?.summary;

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-white">Fleet Monitor</h2>
          <p className="text-sm text-slate-400 mt-0.5">
            Live Moonraker, Bambu LAN &amp; SD printer telemetry, bed-clear safety interlocks, and print controls.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium border ${
              wsConnected
                ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                : "border-slate-700 bg-slate-900 text-slate-400"
            }`}
          >
            <Wifi className="w-3.5 h-3.5" />
            {wsConnected ? "Live Stream" : "HTTP Poll"}
          </span>
          <button
            type="button"
            disabled={pollMutation.isPending}
            onClick={() => pollMutation.mutate()}
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-semibold text-sm cursor-pointer disabled:opacity-50"
          >
            <RefreshCw className={`w-4 h-4 ${pollMutation.isPending ? "animate-spin" : ""}`} />
            Refresh Telemetry
          </button>
        </div>
      </div>

      {/* KPI Strip */}
      {summary && (
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-3.5">
            <p className="text-xs text-slate-400">Printing</p>
            <p className="text-2xl font-bold text-cyan-400 mt-0.5">{summary.printing}</p>
          </div>
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-3.5">
            <p className="text-xs text-slate-400">Idle &amp; Bed Clear</p>
            <p className="text-2xl font-bold text-emerald-400 mt-0.5">{summary.idle_ready}</p>
          </div>
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-3.5">
            <p className="text-xs text-slate-400">Needs Bed Clear</p>
            <p className="text-2xl font-bold text-amber-400 mt-0.5">{summary.needs_clearing}</p>
          </div>
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-3.5">
            <p className="text-xs text-slate-400">Paused / Error</p>
            <p className="text-2xl font-bold text-rose-400 mt-0.5">{summary.paused_or_error}</p>
          </div>
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-3.5 col-span-2 sm:col-span-1">
            <p className="text-xs text-slate-400">Offline</p>
            <p className="text-2xl font-bold text-slate-300 mt-0.5">{summary.offline}</p>
          </div>
        </div>
      )}

      {actionError && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-300">
          {actionError}
        </div>
      )}

      {cards.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-800 p-10 text-center text-sm text-slate-400">
          No printers configured yet. Seed the starter farm from{" "}
          <button
            type="button"
            onClick={() => onNavigate("matrix")}
            className="text-cyan-400 underline cursor-pointer"
          >
            Filament Matrix
          </button>{" "}
          or add printers in{" "}
          <button
            type="button"
            onClick={() => onNavigate("settings")}
            className="text-cyan-400 underline cursor-pointer"
          >
            Farm Setup
          </button>
          .
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          {cards.map((card) => {
            const { printer, telemetry, active_job } = card;
            const badge = statusBadge(card);
            const BadgeIcon = badge.icon;
            const isPrinting = printer.status === "printing" || telemetry.state === "printing";
            const isPaused = printer.status === "paused" || telemetry.state === "paused";
            const isManual = printer.adapter_type === "manual_sd";
            const pct = telemetry.progress_pct ?? 0;

            return (
              <div
                key={printer.id}
                className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 flex flex-col justify-between gap-4"
              >
                <div className="space-y-3">
                  {/* Top Header */}
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <h3 className="font-semibold text-white truncate">{printer.name}</h3>
                      <p className="text-xs text-slate-400 truncate">
                        {printer.profile.name} • {printer.host_ip ?? "Local SD Export"}
                      </p>
                    </div>
                    <span
                      className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-medium border shrink-0 ${badge.cls}`}
                    >
                      <BadgeIcon className="w-3.5 h-3.5" />
                      {badge.label}
                    </span>
                  </div>

                  {/* Temperatures */}
                  <div className="grid grid-cols-3 gap-2 text-xs">
                    <div className="rounded-xl bg-slate-950/90 border border-slate-800 px-2.5 py-2">
                      <span className="text-[10px] text-slate-500 flex items-center gap-1">
                        <Thermometer className="w-3 h-3 text-rose-400" /> Nozzle
                      </span>
                      <span className="text-slate-200 font-semibold">
                        {telemetry.nozzle_temp !== null ? `${telemetry.nozzle_temp.toFixed(0)}°C` : "—"}
                      </span>
                      {telemetry.nozzle_target !== null && telemetry.nozzle_target > 0 && (
                        <span className="text-[10px] text-slate-500 ml-1">
                          /{telemetry.nozzle_target.toFixed(0)}°
                        </span>
                      )}
                    </div>
                    <div className="rounded-xl bg-slate-950/90 border border-slate-800 px-2.5 py-2">
                      <span className="text-[10px] text-slate-500 flex items-center gap-1">
                        <Flame className="w-3 h-3 text-amber-400" /> Bed
                      </span>
                      <span className="text-slate-200 font-semibold">
                        {telemetry.bed_temp !== null ? `${telemetry.bed_temp.toFixed(0)}°C` : "—"}
                      </span>
                      {telemetry.bed_target !== null && telemetry.bed_target > 0 && (
                        <span className="text-[10px] text-slate-500 ml-1">
                          /{telemetry.bed_target.toFixed(0)}°
                        </span>
                      )}
                    </div>
                    <div className="rounded-xl bg-slate-950/90 border border-slate-800 px-2.5 py-2">
                      <span className="text-[10px] text-slate-500">Chamber</span>
                      <span className="block text-slate-200 font-semibold">
                        {telemetry.chamber_temp !== null ? `${telemetry.chamber_temp.toFixed(0)}°C` : "—"}
                      </span>
                    </div>
                  </div>

                  {/* Active Print Progress */}
                  {(isPrinting || isPaused || active_job) && (
                    <div className="rounded-xl border border-cyan-500/25 bg-cyan-500/5 p-3 space-y-2">
                      <div className="flex items-center justify-between gap-2 text-xs">
                        <span className="font-medium text-white truncate">
                          {telemetry.active_filename ?? "Active Print Job"}
                        </span>
                        <span className="text-cyan-300 font-semibold shrink-0">
                          {telemetry.progress_pct !== null ? `${pct.toFixed(0)}%` : "Running"}
                        </span>
                      </div>
                      <div className="h-1.5 rounded-full bg-slate-800 overflow-hidden">
                        <div
                          className="h-full rounded-full bg-cyan-400 transition-all"
                          style={{ width: `${Math.max(4, pct)}%` }}
                        />
                      </div>
                      <div className="flex justify-between text-[11px] text-slate-400">
                        <span>{formatEta(telemetry.remaining_seconds)}</span>
                        {active_job?.estimated_grams && (
                          <span>Est. {active_job.estimated_grams}g</span>
                        )}
                      </div>
                    </div>
                  )}

                  {/* Protocol & Loaded Filaments */}
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="px-2 py-0.5 rounded bg-slate-800 text-[11px] text-slate-300">
                      {ADAPTER_LABELS[printer.adapter_type] ?? printer.adapter_type}
                    </span>
                    {printer.slots.map((slot) => (
                      <span
                        key={slot.id}
                        className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded bg-slate-950 border border-slate-800 text-[11px] text-slate-300"
                      >
                        <span
                          className="w-2.5 h-2.5 rounded-full border border-white/20"
                          style={{
                            backgroundColor: slot.spool?.filament.color_hex ?? "#334155",
                          }}
                        />
                        {slot.spool ? slot.spool.filament.material : "Empty"}
                      </span>
                    ))}
                  </div>

                  {telemetry.message && !isPrinting && (
                    <p className="text-[11px] text-slate-400 line-clamp-2">{telemetry.message}</p>
                  )}
                </div>

                {/* Controls Footer */}
                <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-slate-800/80">
                  <div className="flex items-center gap-1.5">
                    {isPrinting && !isManual && (
                      <button
                        type="button"
                        disabled={controlMutation.isPending}
                        onClick={() =>
                          controlMutation.mutate({ printerId: printer.id, action: "pause" })
                        }
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-amber-500/15 hover:bg-amber-500/25 text-amber-300 text-xs font-medium cursor-pointer"
                      >
                        <Pause className="w-3.5 h-3.5" /> Pause
                      </button>
                    )}
                    {isPaused && !isManual && (
                      <button
                        type="button"
                        disabled={controlMutation.isPending}
                        onClick={() =>
                          controlMutation.mutate({ printerId: printer.id, action: "resume" })
                        }
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 text-xs font-medium cursor-pointer"
                      >
                        <Play className="w-3.5 h-3.5" /> Resume
                      </button>
                    )}
                    {(isPrinting || isPaused) && !isManual && (
                      <button
                        type="button"
                        disabled={controlMutation.isPending}
                        onClick={() => {
                          if (window.confirm(`Cancel active print on ${printer.name}?`)) {
                            controlMutation.mutate({ printerId: printer.id, action: "cancel" });
                          }
                        }}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-rose-500/15 hover:bg-rose-500/25 text-rose-300 text-xs font-medium cursor-pointer"
                      >
                        <Square className="w-3.5 h-3.5" /> Cancel
                      </button>
                    )}
                    {!isManual && (
                      <button
                        type="button"
                        onClick={() => setCameraPrinter(printer)}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-700 bg-slate-950 hover:bg-slate-800 text-slate-300 text-xs font-medium cursor-pointer"
                        title="Open live camera feed"
                      >
                        <Video className="w-3.5 h-3.5 text-cyan-400" /> Cam
                      </button>
                    )}
                    {isManual && (isPrinting || isPaused) && (
                      <button
                        type="button"
                        disabled={controlMutation.isPending}
                        onClick={() =>
                          controlMutation.mutate({
                            printerId: printer.id,
                            action: "complete_manual",
                          })
                        }
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 text-xs font-medium cursor-pointer"
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" /> Finish Manual Print
                      </button>
                    )}
                  </div>

                  <button
                    type="button"
                    disabled={bedClearMutation.isPending}
                    onClick={() =>
                      bedClearMutation.mutate({
                        id: printer.id,
                        bed_clear: !printer.bed_clear,
                      })
                    }
                    className={`px-3 py-1.5 rounded-lg text-xs font-semibold cursor-pointer transition-colors ml-auto ${
                      printer.bed_clear
                        ? "bg-slate-800 hover:bg-slate-700 text-slate-200"
                        : "bg-emerald-500 hover:bg-emerald-400 text-slate-950"
                    }`}
                  >
                    {printer.bed_clear ? "Mark Needs Clear" : "Confirm Bed Clear"}
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {cameraPrinter && (
        <CameraModal
          printer={cameraPrinter}
          onClose={() => setCameraPrinter(null)}
        />
      )}
    </div>
  );
}

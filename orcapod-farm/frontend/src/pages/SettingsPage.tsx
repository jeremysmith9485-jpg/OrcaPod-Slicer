import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Check,
  Copy,
  Cpu,
  KeyRound,
  Link2,
  Pencil,
  PlugZap,
  Plus,
  Sparkles,
  Terminal,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { ADAPTER_LABELS, api } from "../api/client";
import type {
  AdapterType,
  OrcaSlicerIngestResponse,
  Printer,
  PrinterProfile,
  PrinterTelemetry,
  SnapmakerPairResponse,
} from "../api/types";

export function SettingsPage() {
  const queryClient = useQueryClient();
  const [subTab, setSubTab] = useState<"printers" | "profiles" | "orcaslicer">("printers");
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [ingestTestResult, setIngestTestResult] = useState<OrcaSlicerIngestResponse | null>(null);
  const [ingestTestError, setIngestTestError] = useState<string | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [editingPrinter, setEditingPrinter] = useState<Printer | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [testResults, setTestResults] = useState<Record<number, PrinterTelemetry>>({});
  const [testingPrinterId, setTestingPrinterId] = useState<number | null>(null);
  const [pairResults, setPairResults] = useState<Record<number, SnapmakerPairResponse>>({});

  const printersQuery = useQuery({ queryKey: ["printers"], queryFn: api.listPrinters });
  const profilesQuery = useQuery({ queryKey: ["profiles"], queryFn: api.listProfiles });
  const bridgeConfigQuery = useQuery({
    queryKey: ["orcaslicer-bridge-config"],
    queryFn: api.getOrcaSlicerBridgeConfig,
    enabled: subTab === "orcaslicer",
  });

  const testIngestMutation = useMutation({
    mutationFn: (file: File) => api.ingestOrcaSlicerProject(file, true),
    onSuccess: (res) => {
      setIngestTestError(null);
      setIngestTestResult(res);
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      queryClient.invalidateQueries({ queryKey: ["slice-batches"] });
    },
    onError: (err: Error) => {
      setIngestTestResult(null);
      setIngestTestError(err.message);
    },
  });

  const copySnippet = async (key: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      setTimeout(() => setCopiedKey(null), 1800);
    } catch {
      // Clipboard might require HTTPS/focus; ignore silently
    }
  };

  const profiles = profilesQuery.data ?? [];
  const printers = printersQuery.data ?? [];

  // Form state
  const [name, setName] = useState("");
  const [profileId, setProfileId] = useState<number>(0);
  const [adapterType, setAdapterType] = useState<AdapterType>("moonraker");
  const [hostIp, setHostIp] = useState("");
  const [port, setPort] = useState("");
  const [nozzleDiameter, setNozzleDiameter] = useState("0.4");
  const [slotCount, setSlotCount] = useState("1");
  const [hardenedNozzle, setHardenedNozzle] = useState(false);
  const [accessCode, setAccessCode] = useState("");
  const [serialNumber, setSerialNumber] = useState("");
  const [cameraUrl, setCameraUrl] = useState("");
  const [notes, setNotes] = useState("");

  const invalidateAll = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["printers"] }),
      queryClient.invalidateQueries({ queryKey: ["matrix"] }),
      queryClient.invalidateQueries({ queryKey: ["health"] }),
      queryClient.invalidateQueries({ queryKey: ["spools"] }),
    ]);
  };

  const openCreateModal = () => {
    const first = profiles[0];
    setEditingPrinter(null);
    setErrorMsg(null);
    setName("");
    if (first) {
      setProfileId(first.id);
      setAdapterType(first.default_adapter_type);
      setPort(first.default_port ? String(first.default_port) : "");
      setNozzleDiameter(String(first.default_nozzle_diameter));
      setSlotCount(String(first.default_slot_count));
    }
    setHostIp("");
    setHardenedNozzle(false);
    setAccessCode("");
    setSerialNumber("");
    setCameraUrl("");
    setNotes("");
    setModalOpen(true);
  };

  const openEditModal = (printer: Printer) => {
    setEditingPrinter(printer);
    setErrorMsg(null);
    setName(printer.name);
    setProfileId(printer.profile_id);
    setAdapterType(printer.adapter_type);
    setHostIp(printer.host_ip ?? "");
    setPort(printer.port ? String(printer.port) : "");
    setNozzleDiameter(String(printer.nozzle_diameter));
    setSlotCount(String(printer.slot_count));
    setHardenedNozzle(printer.hardened_nozzle);
    setAccessCode("");
    setSerialNumber("");
    setCameraUrl(printer.camera_url ?? "");
    setNotes(printer.notes ?? "");
    setModalOpen(true);
  };

  const onProfileSelect = (newProfileId: number) => {
    setProfileId(newProfileId);
    const matched = profiles.find((p) => p.id === newProfileId);
    if (matched && !editingPrinter) {
      setAdapterType(matched.default_adapter_type);
      setPort(matched.default_port ? String(matched.default_port) : "");
      setNozzleDiameter(String(matched.default_nozzle_diameter));
      setSlotCount(String(matched.default_slot_count));
    }
  };

  const saveMutation = useMutation({
    mutationFn: () => {
      const creds: Record<string, string> = {};
      if (accessCode.trim()) creds.access_code = accessCode.trim();
      if (serialNumber.trim()) creds.serial = serialNumber.trim();

      const payload = {
        name: name.trim(),
        profile_id: profileId,
        adapter_type: adapterType,
        host_ip: hostIp.trim() || null,
        port: port.trim() ? Number(port) : null,
        nozzle_diameter: Number(nozzleDiameter) || 0.4,
        slot_count: Math.max(1, Number(slotCount) || 1),
        hardened_nozzle: hardenedNozzle,
        camera_url: cameraUrl.trim() || null,
        notes: notes.trim() || null,
        ...(Object.keys(creds).length > 0 ? { credentials: creds } : {}),
      };

      if (editingPrinter) {
        return api.updatePrinter(editingPrinter.id, payload);
      }
      return api.createPrinter(payload);
    },
    onSuccess: async () => {
      await invalidateAll();
      setModalOpen(false);
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: number) => api.deletePrinter(id),
    onSuccess: invalidateAll,
  });

  const seedMutation = useMutation({
    mutationFn: api.seedDemoFarm,
    onSuccess: invalidateAll,
  });

  const testConnMutation = useMutation({
    mutationFn: (printerId: number) => {
      setTestingPrinterId(printerId);
      return api.testPrinterConnection(printerId);
    },
    onSuccess: (telemetry, printerId) => {
      setTestResults((prev) => ({ ...prev, [printerId]: telemetry }));
      setTestingPrinterId(null);
      invalidateAll();
    },
    onError: () => setTestingPrinterId(null),
  });

  const snapPairMutation = useMutation({
    mutationFn: (printerId: number) => api.pairSnapmaker(printerId),
    onSuccess: (res, printerId) => {
      setPairResults((prev) => ({ ...prev, [printerId]: res }));
      invalidateAll();
    },
    onError: (err: Error, printerId) => {
      setPairResults((prev) => ({
        ...prev,
        [printerId]: {
          printer_id: printerId,
          paired: false,
          token_saved: false,
          message: err.message,
        },
      }));
    },
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-white">Farm Setup &amp; Profiles</h2>
          <p className="text-sm text-slate-400 mt-0.5">
            Register printers, configure LAN credentials, and inspect the 10 pre-seeded hardware templates.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {printers.length === 0 && (
            <button
              type="button"
              disabled={seedMutation.isPending}
              onClick={() => seedMutation.mutate()}
              className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl border border-cyan-500/40 bg-cyan-500/10 hover:bg-cyan-500/20 text-cyan-300 font-medium text-sm cursor-pointer"
            >
              <Sparkles className="w-4 h-4" />
              Load 14-Printer Starter Farm
            </button>
          )}
          <button
            type="button"
            disabled={profiles.length === 0}
            onClick={openCreateModal}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-semibold text-sm cursor-pointer"
          >
            <Plus className="w-4 h-4" /> Add Printer
          </button>
        </div>
      </div>

      {/* Sub-tabs */}
      <div className="flex gap-2 border-b border-slate-800">
        <button
          type="button"
          onClick={() => setSubTab("printers")}
          className={`px-4 py-2.5 text-sm font-medium border-b-2 cursor-pointer ${
            subTab === "printers"
              ? "border-cyan-400 text-cyan-300"
              : "border-transparent text-slate-400 hover:text-white"
          }`}
        >
          Configured Printers ({printers.length})
        </button>
        <button
          type="button"
          onClick={() => setSubTab("profiles")}
          className={`px-4 py-2.5 text-sm font-medium border-b-2 cursor-pointer ${
            subTab === "profiles"
              ? "border-cyan-400 text-cyan-300"
              : "border-transparent text-slate-400 hover:text-white"
          }`}
        >
          Hardware Templates ({profiles.length})
        </button>
        <button
          type="button"
          onClick={() => setSubTab("orcaslicer")}
          className={`px-4 py-2.5 text-sm font-medium border-b-2 cursor-pointer ${
            subTab === "orcaslicer"
              ? "border-cyan-400 text-cyan-300"
              : "border-transparent text-slate-400 hover:text-white"
          }`}
        >
          OrcaSlicer Link &amp; Fork
        </button>
      </div>

      {subTab === "printers" ? (
        printers.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-800 p-10 text-center text-sm text-slate-400">
            No printers added yet. Click <strong>Add Printer</strong> or{" "}
            <strong>Load 14-Printer Starter Farm</strong> above.
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {printers.map((printer) => (
              <div
                key={printer.id}
                className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 flex items-start justify-between gap-4"
              >
                <div className="space-y-1.5 min-w-0">
                  <div className="flex items-center gap-2">
                    <h3 className="font-semibold text-white truncate">{printer.name}</h3>
                    {printer.has_credentials && (
                      <span
                        title="Credentials stored securely (masked)"
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 text-[11px]"
                      >
                        <KeyRound className="w-3 h-3" /> Auth Set
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-slate-400">
                    {printer.profile.name} • {ADAPTER_LABELS[printer.adapter_type] ?? printer.adapter_type}
                  </p>
                  <p className="text-xs text-slate-400">
                    {printer.host_ip
                      ? `${printer.host_ip}${printer.port ? `:${printer.port}` : ""}`
                      : "Manual SD export"}
                    {" • "}
                    {printer.slot_count} {printer.slot_count === 1 ? "slot" : "slots"}
                    {" • "}
                    {printer.nozzle_diameter}mm {printer.hardened_nozzle ? "(Hardened)" : ""}
                  </p>
                  {testResults[printer.id] && (
                    <p
                      className={`text-[11px] ${
                        testResults[printer.id].online ? "text-emerald-300" : "text-amber-300"
                      }`}
                    >
                      {testResults[printer.id].online
                        ? `Online (${testResults[printer.id].state})`
                        : "Offline"}
                      {testResults[printer.id].message
                        ? ` — ${testResults[printer.id].message}`
                        : ""}
                    </p>
                  )}
                  {pairResults[printer.id] && (
                    <p
                      className={`text-[11px] ${
                        pairResults[printer.id].paired ? "text-emerald-300" : "text-cyan-300"
                      }`}
                    >
                      {pairResults[printer.id].message}
                    </p>
                  )}
                </div>

                <div className="flex items-center gap-1.5 shrink-0">
                  {printer.adapter_type === "snapmaker" && (
                    <button
                      type="button"
                      disabled={snapPairMutation.isPending}
                      onClick={() => snapPairMutation.mutate(printer.id)}
                      className="inline-flex items-center gap-1 px-2.5 py-2 rounded-lg border border-amber-500/35 bg-amber-500/10 hover:bg-amber-500/20 text-amber-300 text-xs font-medium cursor-pointer"
                      title="Pair Snapmaker touchscreen token"
                    >
                      <Link2 className="w-3.5 h-3.5" /> Pair
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={testingPrinterId === printer.id}
                    onClick={() => testConnMutation.mutate(printer.id)}
                    className="p-2 rounded-lg border border-cyan-500/30 bg-cyan-500/10 hover:bg-cyan-500/20 text-cyan-300 cursor-pointer disabled:opacity-50"
                    title="Test connection"
                  >
                    <PlugZap className="w-4 h-4" />
                  </button>
                  <button
                    type="button"
                    onClick={() => openEditModal(printer)}
                    className="p-2 rounded-lg border border-slate-700 bg-slate-950 hover:bg-slate-800 text-slate-300 cursor-pointer"
                    title="Edit printer"
                  >
                    <Pencil className="w-4 h-4" />
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      if (window.confirm(`Delete printer "${printer.name}"? Loaded spools return to shelf.`)) {
                        deleteMutation.mutate(printer.id);
                      }
                    }}
                    className="p-2 rounded-lg border border-rose-500/30 bg-rose-500/10 hover:bg-rose-500/20 text-rose-300 cursor-pointer"
                    title="Delete printer"
                  >
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )
      ) : subTab === "profiles" ? (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {profiles.map((profile: PrinterProfile) => (
            <div
              key={profile.id}
              className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-2"
            >
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h3 className="font-semibold text-white flex items-center gap-2">
                    <Cpu className="w-4 h-4 text-cyan-400" />
                    {profile.name}
                  </h3>
                  <p className="text-xs text-slate-400">
                    {profile.manufacturer} • {ADAPTER_LABELS[profile.default_adapter_type]}
                  </p>
                </div>
                <span className="px-2 py-0.5 rounded bg-slate-800 text-[11px] text-cyan-300 font-mono">
                  {profile.output_format}
                </span>
              </div>
              <div className="flex flex-wrap gap-1.5 text-[11px] text-slate-300">
                <span className="px-2 py-0.5 rounded bg-slate-950 border border-slate-800">
                  {profile.bed_shape === "circular"
                    ? `Circular Ø${profile.bed_diameter} × ${profile.bed_z} mm`
                    : `${profile.bed_x} × ${profile.bed_y} × ${profile.bed_z} mm`}
                </span>
                <span className="px-2 py-0.5 rounded bg-slate-950 border border-slate-800">
                  Max {profile.max_nozzle_temp}°C / Bed {profile.max_bed_temp}°C
                </span>
                <span className="px-2 py-0.5 rounded bg-slate-950 border border-slate-800">
                  {profile.default_slot_count} default{" "}
                  {profile.default_slot_count === 1 ? "slot" : "slots"}
                </span>
                {profile.enclosed && (
                  <span className="px-2 py-0.5 rounded bg-slate-950 border border-slate-800">
                    Enclosed
                  </span>
                )}
                {profile.heated_chamber && (
                  <span className="px-2 py-0.5 rounded bg-orange-500/15 border border-orange-500/30 text-orange-300">
                    Chamber {profile.max_chamber_temp}°C
                  </span>
                )}
              </div>
              {profile.notes && <p className="text-xs text-slate-400">{profile.notes}</p>}
            </div>
          ))}
        </div>
      ) : (
        <div className="space-y-4">
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                  <Link2 className="w-4 h-4 text-cyan-400" />
                  1. Stock OrcaSlicer Device Tab Bridge
                </h3>
                <span
                  className={`px-2 py-0.5 rounded text-[11px] border ${
                    bridgeConfigQuery.data?.orcaslicer_detected
                      ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                      : "border-amber-500/30 bg-amber-500/10 text-amber-300"
                  }`}
                >
                  {bridgeConfigQuery.data?.orcaslicer_detected
                    ? "Server CLI Detected"
                    : "Server CLI Not Detected"}
                </span>
              </div>
              <p className="text-xs text-slate-400">
                {bridgeConfigQuery.data?.print_host_webui_hint ??
                  "Point OrcaSlicer Printer Settings -> Device UI URL to OrcaPod Web UI."}
              </p>
              <div className="rounded-xl bg-slate-950 border border-slate-800 p-3 flex items-center justify-between gap-2 text-xs font-mono text-cyan-300">
                <span className="truncate">
                  {bridgeConfigQuery.data?.web_ui_url ?? window.location.origin}
                </span>
                <button
                  type="button"
                  onClick={() =>
                    copySnippet(
                      "webui",
                      bridgeConfigQuery.data?.web_ui_url ?? window.location.origin
                    )
                  }
                  className="p-1.5 rounded-lg border border-slate-700 hover:bg-slate-800 text-slate-300 cursor-pointer shrink-0"
                  title="Copy URL"
                >
                  {copiedKey === "webui" ? (
                    <Check className="w-3.5 h-3.5 text-emerald-400" />
                  ) : (
                    <Copy className="w-3.5 h-3.5" />
                  )}
                </button>
              </div>
              <div>
                <p className="text-[11px] font-medium text-slate-300 mb-1">
                  Thin Fork <code className="text-cyan-300">orcapod.json</code> config:
                </p>
                <div className="relative">
                  <pre className="rounded-xl bg-slate-950 border border-slate-800 p-3 text-[11px] font-mono text-slate-200 overflow-x-auto">
                    {JSON.stringify(
                      bridgeConfigQuery.data?.suggested_orcapod_json ?? {
                        orcapod_url: "http://localhost:8000",
                        auto_slice: true,
                        require_loaded_filament: false,
                        default_material: "PLA",
                        default_nozzle_diameter: 0.4,
                      },
                      null,
                      2
                    )}
                  </pre>
                  <button
                    type="button"
                    onClick={() =>
                      copySnippet(
                        "json",
                        JSON.stringify(
                          bridgeConfigQuery.data?.suggested_orcapod_json ?? {},
                          null,
                          2
                        )
                      )
                    }
                    className="absolute top-2 right-2 p-1.5 rounded-lg border border-slate-700 bg-slate-900 hover:bg-slate-800 text-slate-300 cursor-pointer"
                    title="Copy JSON"
                  >
                    {copiedKey === "json" ? (
                      <Check className="w-3.5 h-3.5 text-emerald-400" />
                    ) : (
                      <Copy className="w-3.5 h-3.5" />
                    )}
                  </button>
                </div>
              </div>
            </div>

            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
              <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                <Terminal className="w-4 h-4 text-cyan-400" />
                2. Zero-Fork CLI &amp; Thin C++ AppImage Fork
              </h3>
              <div>
                <p className="text-[11px] text-slate-400 mb-1">
                  Send exported <code className="text-cyan-300">.3mf</code> /{" "}
                  <code className="text-cyan-300">.stl</code> directly from any workstation (stdlib Python):
                </p>
                <div className="rounded-xl bg-slate-950 border border-slate-800 p-2.5 flex items-center justify-between gap-2 text-[11px] font-mono text-slate-200">
                  <span className="truncate">
                    {bridgeConfigQuery.data?.cli_command_example ??
                      "python3 scripts/send_to_orcapod.py --url http://localhost:8000 --auto-slice model.3mf"}
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      copySnippet(
                        "cli",
                        bridgeConfigQuery.data?.cli_command_example ??
                          "python3 scripts/send_to_orcapod.py --auto-slice model.3mf"
                      )
                    }
                    className="p-1.5 rounded-lg border border-slate-700 hover:bg-slate-800 text-slate-300 cursor-pointer shrink-0"
                    title="Copy CLI command"
                  >
                    {copiedKey === "cli" ? (
                      <Check className="w-3.5 h-3.5 text-emerald-400" />
                    ) : (
                      <Copy className="w-3.5 h-3.5" />
                    )}
                  </button>
                </div>
              </div>

              <div>
                <p className="text-[11px] text-slate-400 mb-1">
                  Build Patched OrcaSlicer Linux AppImage (adds Plater &ldquo;Send to OrcaPod Farm&rdquo; hook):
                </p>
                <pre className="rounded-xl bg-slate-950 border border-slate-800 p-2.5 text-[11px] font-mono text-slate-300 overflow-x-auto">
{`./orcaslicer-fork/build_orcapod_appimage.sh v2.3.0`}
                </pre>
              </div>

              <div className="pt-2 border-t border-slate-800 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <p className="text-xs font-semibold text-white">
                      Test Live OrcaSlicer Ingest API
                    </p>
                    <p className="text-[11px] text-slate-400">
                      Posts a .3mf/.stl to <code className="text-cyan-300">POST /api/ingest/orcaslicer</code>{" "}
                      with auto-slice enabled.
                    </p>
                  </div>
                  <label className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-slate-950 text-xs font-semibold cursor-pointer shrink-0">
                    <Upload className="w-3.5 h-3.5" />
                    {testIngestMutation.isPending ? "Sending..." : "Upload Test .3mf"}
                    <input
                      type="file"
                      accept=".3mf,.stl"
                      className="hidden"
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        if (file) testIngestMutation.mutate(file);
                        e.target.value = "";
                      }}
                    />
                  </label>
                </div>

                {ingestTestError && (
                  <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
                    {ingestTestError}
                  </div>
                )}
                {ingestTestResult && (
                  <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-200 space-y-1">
                    <p className="font-semibold">{ingestTestResult.message}</p>
                    <p className="text-[11px] text-emerald-300/90">
                      Material: {ingestTestResult.applied_material} • Nozzle:{" "}
                      {ingestTestResult.applied_nozzle_diameter}mm • Capable:{" "}
                      {ingestTestResult.capable_printer_count} printer(s)
                    </p>
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Add / Edit Printer Modal */}
      {modalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 backdrop-blur-sm p-4">
          <div className="w-full max-w-lg rounded-2xl border border-slate-700 bg-slate-900 shadow-2xl overflow-hidden">
            <div className="flex items-center justify-between px-5 py-4 border-b border-slate-800">
              <h3 className="text-lg font-bold text-white">
                {editingPrinter ? `Edit ${editingPrinter.name}` : "Add Printer to Farm"}
              </h3>
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-5 space-y-4 max-h-[75vh] overflow-y-auto">
              {errorMsg && (
                <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-3.5 py-2.5 text-sm text-rose-300">
                  {errorMsg}
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs text-slate-400 mb-1">Printer Name</label>
                  <input
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="e.g. Bambu H2S-01"
                    className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-400 mb-1">Hardware Template</label>
                  <select
                    value={profileId}
                    onChange={(e) => onProfileSelect(Number(e.target.value))}
                    className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
                  >
                    {profiles.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div className="sm:col-span-1">
                  <label className="block text-xs text-slate-400 mb-1">Adapter</label>
                  <select
                    value={adapterType}
                    onChange={(e) => setAdapterType(e.target.value as AdapterType)}
                    className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
                  >
                    {Object.entries(ADAPTER_LABELS).map(([k, label]) => (
                      <option key={k} value={k}>
                        {label}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs text-slate-400 mb-1">Host IP</label>
                  <input
                    value={hostIp}
                    onChange={(e) => setHostIp(e.target.value)}
                    placeholder="192.168.1.105"
                    className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-400 mb-1">Port</label>
                  <input
                    type="number"
                    value={port}
                    onChange={(e) => setPort(e.target.value)}
                    placeholder="Auto"
                    className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
                  />
                </div>
              </div>

              <div className="grid grid-cols-3 gap-3 items-end">
                <div>
                  <label className="block text-xs text-slate-400 mb-1">Nozzle (mm)</label>
                  <input
                    type="number"
                    step="0.1"
                    value={nozzleDiameter}
                    onChange={(e) => setNozzleDiameter(e.target.value)}
                    className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-400 mb-1">Filament Slots</label>
                  <input
                    type="number"
                    min={1}
                    max={32}
                    value={slotCount}
                    onChange={(e) => setSlotCount(e.target.value)}
                    className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
                  />
                </div>
                <label className="inline-flex items-center gap-2 py-2 text-xs text-slate-200 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={hardenedNozzle}
                    onChange={(e) => setHardenedNozzle(e.target.checked)}
                  />
                  Hardened Nozzle
                </label>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs text-slate-400 mb-1">
                    Access Code / Token {editingPrinter?.has_credentials ? "(leave blank to keep)" : ""}
                  </label>
                  <input
                    type="password"
                    value={accessCode}
                    onChange={(e) => setAccessCode(e.target.value)}
                    placeholder="LAN Access Code / API Token"
                    className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-400 mb-1">Serial / Mainboard ID</label>
                  <input
                    value={serialNumber}
                    onChange={(e) => setSerialNumber(e.target.value)}
                    placeholder="Optional (Bambu / SDCP)"
                    className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs text-slate-400 mb-1">
                  Camera Stream URL (optional override)
                </label>
                <input
                  value={cameraUrl}
                  onChange={(e) => setCameraUrl(e.target.value)}
                  placeholder="Auto-detected for Moonraker / Bambu / Elegoo, or enter custom URL"
                  className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
                />
              </div>

              <div>
                <label className="block text-xs text-slate-400 mb-1">Notes</label>
                <input
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  placeholder="Optional bay number or hardware notes"
                  className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
                />
              </div>
            </div>

            <div className="flex justify-end gap-2 px-5 py-4 border-t border-slate-800 bg-slate-950/50">
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="px-4 py-2 rounded-xl border border-slate-700 text-sm text-slate-300 hover:bg-slate-800 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={saveMutation.isPending || !name.trim()}
                onClick={() => saveMutation.mutate()}
                className="px-4 py-2 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-semibold text-sm cursor-pointer disabled:opacity-50"
              >
                {saveMutation.isPending ? "Saving..." : editingPrinter ? "Save Changes" : "Create Printer"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

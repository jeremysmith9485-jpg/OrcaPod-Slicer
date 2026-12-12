import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, Package, Plus, Search, Trash2, X } from "lucide-react";
import { api } from "../api/client";
import type { Filament, Printer, PrinterSlot, Spool } from "../api/types";

interface SlotSwapModalProps {
  printer: Printer;
  slot: PrinterSlot;
  shelfSpools: Spool[];
  filaments: Filament[];
  onClose: () => void;
}

type ModalTab = "shelf" | "quick" | "manage";

export function SlotSwapModal({
  printer,
  slot,
  shelfSpools,
  filaments,
  onClose,
}: SlotSwapModalProps) {
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<ModalTab>(slot.spool ? "shelf" : "shelf");
  const [search, setSearch] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Quick load state
  const [useNewFilament, setUseNewFilament] = useState(false);
  const [selectedFilamentId, setSelectedFilamentId] = useState<number>(
    filaments[0]?.id ?? 0
  );
  const [spoolLabel, setSpoolLabel] = useState("");
  const [initialGrams, setInitialGrams] = useState("1000");
  const [remainingGrams, setRemainingGrams] = useState("1000");

  // New filament inline fields
  const [material, setMaterial] = useState("PLA");
  const [brand, setBrand] = useState("Polymaker");
  const [colorName, setColorName] = useState("Cobalt Blue");
  const [colorHex, setColorHex] = useState("#3B82F6");
  const [reqEnclosure, setReqEnclosure] = useState(false);
  const [reqHeatedChamber, setReqHeatedChamber] = useState(false);
  const [reqHardened, setReqHardened] = useState(false);

  // Edit current loaded spool grams
  const [editGrams, setEditGrams] = useState(
    slot.spool ? String(Math.round(slot.spool.remaining_grams)) : "1000"
  );

  const invalidateAll = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["matrix"] }),
      queryClient.invalidateQueries({ queryKey: ["printers"] }),
      queryClient.invalidateQueries({ queryKey: ["spools"] }),
      queryClient.invalidateQueries({ queryKey: ["filaments"] }),
      queryClient.invalidateQueries({ queryKey: ["health"] }),
    ]);
  };

  const assignMutation = useMutation({
    mutationFn: (spoolId: number | null) => api.assignSlotSpool(slot.id, spoolId),
    onSuccess: async () => {
      await invalidateAll();
      onClose();
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const quickLoadMutation = useMutation({
    mutationFn: () => {
      const initG = Number(initialGrams) || 1000;
      const remG = Number(remainingGrams) || initG;
      if (useNewFilament) {
        return api.quickLoadSlot(slot.id, {
          new_filament: {
            material: material.trim() || "PLA",
            brand: brand.trim() || "Generic",
            color_name: colorName.trim() || "Custom",
            color_hex: colorHex,
            requires_enclosure: reqEnclosure,
            requires_heated_chamber: reqHeatedChamber,
            requires_hardened_nozzle: reqHardened,
          },
          label: spoolLabel.trim() || null,
          initial_grams: initG,
          remaining_grams: remG,
        });
      }
      return api.quickLoadSlot(slot.id, {
        filament_id: selectedFilamentId,
        label: spoolLabel.trim() || null,
        initial_grams: initG,
        remaining_grams: remG,
      });
    },
    onSuccess: async () => {
      await invalidateAll();
      onClose();
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const updateWeightMutation = useMutation({
    mutationFn: () => {
      if (!slot.spool) throw new Error("No spool loaded.");
      return api.updateSpool(slot.spool.id, {
        remaining_grams: Math.max(0, Number(editGrams) || 0),
      });
    },
    onSuccess: async () => {
      await invalidateAll();
      onClose();
    },
    onError: (err: Error) => setErrorMsg(err.message),
  });

  const filteredShelf = shelfSpools.filter((s) => {
    const q = search.trim().toLowerCase();
    if (!q) return true;
    return (
      s.filament.material.toLowerCase().includes(q) ||
      s.filament.color_name.toLowerCase().includes(q) ||
      s.filament.brand.toLowerCase().includes(q) ||
      (s.label ?? "").toLowerCase().includes(q) ||
      (s.location_note ?? "").toLowerCase().includes(q)
    );
  });

  const busy =
    assignMutation.isPending ||
    quickLoadMutation.isPending ||
    updateWeightMutation.isPending;

  return (
    <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-slate-950/80 backdrop-blur-sm p-0 sm:p-4">
      <div className="w-full sm:max-w-lg rounded-t-2xl sm:rounded-2xl border border-slate-700/80 bg-slate-900 shadow-2xl overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-slate-800">
          <div>
            <p className="text-xs uppercase tracking-wider text-cyan-400 font-semibold">
              {printer.name} • {slot.slot_label}
            </p>
            <h2 className="text-lg font-bold text-white mt-0.5">
              {slot.spool
                ? `Loaded: ${slot.spool.filament.material} ${slot.spool.filament.color_name}`
                : "Load Filament Spool"}
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-2 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Tabs */}
        <div className="grid grid-cols-3 border-b border-slate-800 bg-slate-900/60 text-xs sm:text-sm font-medium">
          <button
            type="button"
            onClick={() => setTab("shelf")}
            className={`py-3 border-b-2 transition-colors cursor-pointer ${
              tab === "shelf"
                ? "border-cyan-400 text-cyan-300 bg-cyan-500/5"
                : "border-transparent text-slate-400 hover:text-slate-200"
            }`}
          >
            From Shelf ({shelfSpools.length})
          </button>
          <button
            type="button"
            onClick={() => setTab("quick")}
            className={`py-3 border-b-2 transition-colors cursor-pointer ${
              tab === "quick"
                ? "border-cyan-400 text-cyan-300 bg-cyan-500/5"
                : "border-transparent text-slate-400 hover:text-slate-200"
            }`}
          >
            Quick New Spool
          </button>
          <button
            type="button"
            onClick={() => setTab("manage")}
            className={`py-3 border-b-2 transition-colors cursor-pointer ${
              tab === "manage"
                ? "border-cyan-400 text-cyan-300 bg-cyan-500/5"
                : "border-transparent text-slate-400 hover:text-slate-200"
            }`}
          >
            Current / Unload
          </button>
        </div>

        <div className="p-5 max-h-[70vh] overflow-y-auto space-y-4">
          {errorMsg && (
            <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-3.5 py-2.5 text-sm text-rose-300">
              {errorMsg}
            </div>
          )}

          {tab === "shelf" && (
            <div className="space-y-3">
              <div className="relative">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Filter shelf spools by material, color, label..."
                  className="w-full rounded-xl bg-slate-950 border border-slate-700 pl-9 pr-3 py-2.5 text-sm text-white placeholder:text-slate-500 focus:outline-none focus:border-cyan-500"
                />
              </div>

              {filteredShelf.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-700 p-6 text-center text-sm text-slate-400">
                  <Package className="w-6 h-6 mx-auto mb-2 text-slate-500" />
                  No matching spools on shelf. Use{" "}
                  <button
                    type="button"
                    onClick={() => setTab("quick")}
                    className="text-cyan-400 underline cursor-pointer"
                  >
                    Quick New Spool
                  </button>{" "}
                  to create and load one immediately.
                </div>
              ) : (
                <div className="space-y-2">
                  {filteredShelf.map((spool) => (
                    <button
                      key={spool.id}
                      type="button"
                      disabled={busy}
                      onClick={() => assignMutation.mutate(spool.id)}
                      className="w-full flex items-center justify-between gap-3 p-3 rounded-xl border border-slate-800 bg-slate-950/80 hover:border-cyan-500/60 hover:bg-slate-800/60 transition-colors text-left cursor-pointer"
                    >
                      <div className="flex items-center gap-3 min-w-0">
                        <span
                          className="w-6 h-6 rounded-full border border-white/20 shrink-0"
                          style={{ backgroundColor: spool.filament.color_hex }}
                        />
                        <div className="min-w-0">
                          <p className="text-sm font-semibold text-white truncate">
                            {spool.filament.material} • {spool.filament.color_name}
                          </p>
                          <p className="text-xs text-slate-400 truncate">
                            {spool.filament.brand}
                            {spool.label ? ` • ${spool.label}` : ""}
                            {spool.location_note ? ` • ${spool.location_note}` : ""}
                          </p>
                        </div>
                      </div>
                      <div className="text-right shrink-0">
                        <span className="text-sm font-semibold text-slate-200">
                          {Math.round(spool.remaining_grams)}g
                        </span>
                        <span className="block text-[11px] text-cyan-400">Tap to load</span>
                      </div>
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}

          {tab === "quick" && (
            <div className="space-y-4">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setUseNewFilament(false)}
                  className={`flex-1 py-2 px-3 rounded-lg text-xs font-medium border cursor-pointer ${
                    !useNewFilament
                      ? "border-cyan-500 bg-cyan-500/15 text-cyan-300"
                      : "border-slate-700 text-slate-400"
                  }`}
                >
                  Existing Catalog Filament
                </button>
                <button
                  type="button"
                  onClick={() => setUseNewFilament(true)}
                  className={`flex-1 py-2 px-3 rounded-lg text-xs font-medium border cursor-pointer ${
                    useNewFilament
                      ? "border-cyan-500 bg-cyan-500/15 text-cyan-300"
                      : "border-slate-700 text-slate-400"
                  }`}
                >
                  Create New Filament
                </button>
              </div>

              {!useNewFilament ? (
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1.5">
                    Select Filament
                  </label>
                  <select
                    value={selectedFilamentId}
                    onChange={(e) => setSelectedFilamentId(Number(e.target.value))}
                    className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2.5 text-sm text-white focus:outline-none focus:border-cyan-500"
                  >
                    {filaments.map((f) => (
                      <option key={f.id} value={f.id}>
                        {f.material} — {f.color_name} ({f.brand})
                      </option>
                    ))}
                  </select>
                </div>
              ) : (
                <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-950/60 p-3.5">
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="block text-xs text-slate-400 mb-1">Material</label>
                      <input
                        value={material}
                        onChange={(e) => setMaterial(e.target.value)}
                        placeholder="PLA, PETG, ASA..."
                        className="w-full rounded-lg bg-slate-900 border border-slate-700 px-2.5 py-2 text-sm text-white"
                      />
                    </div>
                    <div>
                      <label className="block text-xs text-slate-400 mb-1">Brand</label>
                      <input
                        value={brand}
                        onChange={(e) => setBrand(e.target.value)}
                        className="w-full rounded-lg bg-slate-900 border border-slate-700 px-2.5 py-2 text-sm text-white"
                      />
                    </div>
                  </div>
                  <div className="grid grid-cols-[1fr_auto] gap-3 items-end">
                    <div>
                      <label className="block text-xs text-slate-400 mb-1">Color Name</label>
                      <input
                        value={colorName}
                        onChange={(e) => setColorName(e.target.value)}
                        className="w-full rounded-lg bg-slate-900 border border-slate-700 px-2.5 py-2 text-sm text-white"
                      />
                    </div>
                    <div>
                      <label className="block text-xs text-slate-400 mb-1">Swatch</label>
                      <input
                        type="color"
                        value={colorHex}
                        onChange={(e) => setColorHex(e.target.value)}
                        className="h-9 w-12 rounded-lg bg-slate-900 border border-slate-700 p-0.5 cursor-pointer"
                      />
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-3 text-xs text-slate-300 pt-1">
                    <label className="inline-flex items-center gap-1.5 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={reqEnclosure}
                        onChange={(e) => setReqEnclosure(e.target.checked)}
                      />
                      Enclosure
                    </label>
                    <label className="inline-flex items-center gap-1.5 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={reqHeatedChamber}
                        onChange={(e) => setReqHeatedChamber(e.target.checked)}
                      />
                      Heated Chamber
                    </label>
                    <label className="inline-flex items-center gap-1.5 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={reqHardened}
                        onChange={(e) => setReqHardened(e.target.checked)}
                      />
                      Hardened Nozzle
                    </label>
                  </div>
                </div>
              )}

              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs text-slate-400 mb-1">Spool Label</label>
                  <input
                    value={spoolLabel}
                    onChange={(e) => setSpoolLabel(e.target.value)}
                    placeholder="Optional"
                    className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-400 mb-1">Initial (g)</label>
                  <input
                    type="number"
                    value={initialGrams}
                    onChange={(e) => setInitialGrams(e.target.value)}
                    className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-400 mb-1">Remaining (g)</label>
                  <input
                    type="number"
                    value={remainingGrams}
                    onChange={(e) => setRemainingGrams(e.target.value)}
                    className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white"
                  />
                </div>
              </div>

              <button
                type="button"
                disabled={busy}
                onClick={() => quickLoadMutation.mutate()}
                className="w-full flex items-center justify-center gap-2 py-2.5 px-4 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-semibold text-sm transition-colors cursor-pointer disabled:opacity-50"
              >
                <Plus className="w-4 h-4" />
                Create & Load Into {slot.slot_label}
              </button>
            </div>
          )}

          {tab === "manage" && (
            <div className="space-y-4">
              {slot.spool ? (
                <>
                  <div className="flex items-center gap-3 p-3.5 rounded-xl border border-slate-800 bg-slate-950">
                    <span
                      className="w-8 h-8 rounded-full border border-white/20 shrink-0"
                      style={{ backgroundColor: slot.spool.filament.color_hex }}
                    />
                    <div>
                      <p className="font-semibold text-white">
                        {slot.spool.filament.material} • {slot.spool.filament.color_name}
                      </p>
                      <p className="text-xs text-slate-400">
                        {slot.spool.filament.brand}
                        {slot.spool.label ? ` • ${slot.spool.label}` : ""}
                      </p>
                    </div>
                  </div>

                  <div>
                    <label className="block text-xs font-medium text-slate-400 mb-1.5">
                      Update Remaining Filament (grams)
                    </label>
                    <div className="flex gap-2">
                      <input
                        type="number"
                        value={editGrams}
                        onChange={(e) => setEditGrams(e.target.value)}
                        className="flex-1 rounded-xl bg-slate-950 border border-slate-700 px-3 py-2.5 text-sm text-white"
                      />
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => updateWeightMutation.mutate()}
                        className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-semibold text-sm cursor-pointer disabled:opacity-50"
                      >
                        <Check className="w-4 h-4" /> Save
                      </button>
                    </div>
                  </div>

                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => assignMutation.mutate(null)}
                    className="w-full flex items-center justify-center gap-2 py-2.5 px-4 rounded-xl border border-rose-500/40 bg-rose-500/10 hover:bg-rose-500/20 text-rose-300 font-medium text-sm cursor-pointer disabled:opacity-50"
                  >
                    <Trash2 className="w-4 h-4" />
                    Unload Spool Back to Shelf
                  </button>
                </>
              ) : (
                <div className="rounded-xl border border-dashed border-slate-700 p-6 text-center text-sm text-slate-400">
                  This slot is currently empty. Switch to <strong>From Shelf</strong> or{" "}
                  <strong>Quick New Spool</strong> to load filament.
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

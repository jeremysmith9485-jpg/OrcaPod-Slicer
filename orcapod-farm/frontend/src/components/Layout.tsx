import type { ReactNode } from "react";
import {
  Activity,
  FolderOpen,
  Grid3X3,
  Layers,
  Settings,
  Wifi,
  WifiOff,
} from "lucide-react";
import type { HealthResponse } from "../api/types";

export type NavTab = "matrix" | "monitor" | "slice" | "files" | "settings";

interface LayoutProps {
  activeTab: NavTab;
  onSelectTab: (tab: NavTab) => void;
  health?: HealthResponse;
  healthError: boolean;
  children: ReactNode;
}

const NAV_ITEMS: { id: NavTab; label: string; shortLabel: string; icon: typeof Grid3X3 }[] = [
  { id: "matrix", label: "Filament Matrix", shortLabel: "Matrix", icon: Grid3X3 },
  { id: "monitor", label: "Fleet Monitor", shortLabel: "Monitor", icon: Activity },
  { id: "slice", label: "Slice & Stage", shortLabel: "Slice", icon: Layers },
  { id: "files", label: "Local Files", shortLabel: "Files", icon: FolderOpen },
  { id: "settings", label: "Farm Setup", shortLabel: "Setup", icon: Settings },
];

export function Layout({
  activeTab,
  onSelectTab,
  health,
  healthError,
  children,
}: LayoutProps) {
  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100 flex flex-col md:flex-row">
      {/* Desktop Sidebar */}
      <aside className="hidden md:flex md:w-64 md:flex-col md:fixed md:inset-y-0 border-r border-zinc-800/90 bg-zinc-900/80 backdrop-blur">
        <div className="px-5 py-5 border-b border-zinc-800/90">
          <div className="flex items-center gap-3">
            <div className="h-9 w-9 rounded-xl bg-gradient-to-br from-purple-500 via-purple-600 to-zinc-900 flex items-center justify-center font-bold text-white ring-1 ring-purple-400/40 shadow-lg shadow-purple-500/25">
              OP
            </div>
            <div>
              <h1 className="text-lg font-bold tracking-tight text-white">OrcaPod</h1>
              <p className="text-xs text-zinc-400">Print Farm Orchestrator</p>
            </div>
          </div>
        </div>

        <nav className="flex-1 px-3 py-4 space-y-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectTab(item.id)}
                className={`w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm font-medium transition-colors cursor-pointer ${
                  active
                    ? "bg-purple-500/15 text-white border border-purple-500/40"
                    : "text-zinc-300 hover:bg-zinc-800/70 hover:text-white border border-transparent"
                }`}
              >
                <Icon className={`w-4 h-4 shrink-0 ${active ? "text-purple-400" : ""}`} />
                <span>{item.label}</span>
              </button>
            );
          })}
        </nav>

        <div className="p-4 border-t border-zinc-800/90 space-y-2 text-xs">
          <div className="flex items-center justify-between">
            <span className="text-zinc-400">Backend API</span>
            {healthError ? (
              <span className="inline-flex items-center gap-1.5 text-rose-400 font-medium">
                <WifiOff className="w-3.5 h-3.5" /> Offline
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 text-emerald-400 font-medium">
                <Wifi className="w-3.5 h-3.5" /> Online
              </span>
            )}
          </div>
          {health && (
            <div className="text-zinc-400 space-y-1 pt-1">
              <div className="flex justify-between">
                <span>Printers</span>
                <span className="text-zinc-200 font-medium">{health.printers_count}</span>
              </div>
              <div className="flex justify-between">
                <span>Templates</span>
                <span className="text-zinc-200 font-medium">{health.profiles_count}</span>
              </div>
              <div className="flex justify-between">
                <span>OrcaSlicer CLI</span>
                <span
                  className={
                    health.orcaslicer_detected ? "text-emerald-400 font-medium" : "text-amber-400"
                  }
                >
                  {health.orcaslicer_detected ? "Detected" : "Not Found"}
                </span>
              </div>
            </div>
          )}
        </div>
      </aside>

      {/* Mobile Top Bar */}
      <header className="md:hidden sticky top-0 z-30 flex items-center justify-between px-4 py-3 border-b border-zinc-800 bg-zinc-900/95 backdrop-blur">
        <div className="flex items-center gap-2.5">
          <div className="h-8 w-8 rounded-lg bg-gradient-to-br from-purple-500 via-purple-600 to-zinc-900 flex items-center justify-center font-bold text-white ring-1 ring-purple-400/40 text-sm">
            OP
          </div>
          <div>
            <span className="font-bold text-white">OrcaPod</span>
            {health && (
              <span className="ml-2 text-xs text-zinc-400">{health.printers_count} printers</span>
            )}
          </div>
        </div>
        {healthError ? (
          <span className="inline-flex items-center gap-1 text-xs text-rose-400">
            <WifiOff className="w-3.5 h-3.5" /> Offline
          </span>
        ) : (
          <span className="inline-flex items-center gap-1 text-xs text-emerald-400">
            <Wifi className="w-3.5 h-3.5" /> Connected
          </span>
        )}
      </header>

      {/* Main Content */}
      <main className="flex-1 md:pl-64 pb-20 md:pb-8">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6">{children}</div>
      </main>

      {/* Mobile Bottom Nav */}
      <nav className="md:hidden fixed bottom-0 inset-x-0 z-30 border-t border-zinc-800 bg-zinc-900/95 backdrop-blur grid grid-cols-5">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const active = activeTab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => onSelectTab(item.id)}
              className={`flex flex-col items-center justify-center py-2.5 text-[11px] font-medium transition-colors ${
                active ? "text-purple-400" : "text-zinc-400"
              }`}
            >
              <Icon className="w-4 h-4 mb-1" />
              <span>{item.shortLabel}</span>
            </button>
          );
        })}
      </nav>
    </div>
  );
}

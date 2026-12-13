import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./api/client";
import { Layout, type NavTab } from "./components/Layout";
import { LocalFilesPage } from "./pages/LocalFilesPage";
import { MatrixPage } from "./pages/MatrixPage";
import { MonitorPage } from "./pages/MonitorPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SliceStagePage } from "./pages/SliceStagePage";

const VALID_TABS: readonly NavTab[] = ["matrix", "monitor", "slice", "files", "settings"];

function parseHashTab(): NavTab | null {
  if (typeof window === "undefined") return null;
  const raw = window.location.hash.replace(/^#/, "").trim() as NavTab;
  return VALID_TABS.includes(raw) ? raw : null;
}

export function App() {
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<NavTab>(() => parseHashTab() ?? "matrix");

  useEffect(() => {
    const refreshFarm = () => {
      void queryClient.invalidateQueries({ queryKey: ["projects"] });
      void queryClient.invalidateQueries({ queryKey: ["slice-batches"] });
      void queryClient.invalidateQueries({ queryKey: ["staged-files"] });
    };
    const onHashChange = () => {
      const next = parseHashTab();
      if (next) setActiveTab(next);
    };
    const onVisibilityOrFocus = () => {
      if (!document.hidden) {
        refreshFarm();
      }
    };
    window.addEventListener("hashchange", onHashChange);
    window.addEventListener("focus", onVisibilityOrFocus);
    document.addEventListener("visibilitychange", onVisibilityOrFocus);
    const win = window as unknown as Record<string, unknown>;
    win.__orcapodRefreshFarm = refreshFarm;
    win.__orcapodSelectTab = (tab: NavTab) => {
      if (VALID_TABS.includes(tab)) {
        setActiveTab(tab);
        refreshFarm();
      }
    };
    return () => {
      window.removeEventListener("hashchange", onHashChange);
      window.removeEventListener("focus", onVisibilityOrFocus);
      document.removeEventListener("visibilitychange", onVisibilityOrFocus);
    };
  }, [queryClient]);

  const healthQuery = useQuery({
    queryKey: ["health"],
    queryFn: api.getHealth,
    refetchInterval: 15000,
    retry: 1,
  });

  return (
    <Layout
      activeTab={activeTab}
      onSelectTab={setActiveTab}
      health={healthQuery.data}
      healthError={healthQuery.isError}
    >
      {activeTab === "matrix" && <MatrixPage onNavigate={setActiveTab} />}
      {activeTab === "monitor" && <MonitorPage onNavigate={setActiveTab} />}
      {activeTab === "slice" && <SliceStagePage />}
      {activeTab === "files" && <LocalFilesPage />}
      {activeTab === "settings" && <SettingsPage />}
    </Layout>
  );
}

export default App;

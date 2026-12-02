import { Suspense, lazy, useCallback, useEffect, useState, type FormEvent } from "react";
import { Lock } from "lucide-react";
import { BottomDock } from "@/components/BottomDock";
import { TopBar } from "@/components/TopBar";
import {
  AdminUnauthorizedError,
  api,
  getStoredAdminKey,
  setStoredAdminKey,
  type BlocklistResponse,
  type GatewaySettings,
  type HealthResponse,
  type MlTelemetryResponse,
  type RecentLogsResponse,
  type StatsResponse,
  type TimeRange,
  type ViewId,
} from "@/lib/api";

const HomePage = lazy(() =>
  import("@/pages/HomePage").then((m) => ({ default: m.HomePage })),
);
const LiveTrafficPage = lazy(() =>
  import("@/pages/LiveTrafficPage").then((m) => ({ default: m.LiveTrafficPage })),
);
const BlocklistPage = lazy(() =>
  import("@/pages/BlocklistPage").then((m) => ({ default: m.BlocklistPage })),
);
const MlTelemetryPage = lazy(() =>
  import("@/pages/MlTelemetryPage").then((m) => ({ default: m.MlTelemetryPage })),
);
const LogPipelinePage = lazy(() =>
  import("@/pages/LogPipelinePage").then((m) => ({ default: m.LogPipelinePage })),
);
const SettingsPage = lazy(() =>
  import("@/pages/SettingsPage").then((m) => ({ default: m.SettingsPage })),
);

const VALID_VIEWS: ViewId[] = ["home", "traffic", "blocklist", "ml", "logs", "settings"];

const VIEW_TO_PATH: Record<ViewId, string> = {
  home: "/",
  traffic: "/traffic",
  blocklist: "/blocklist",
  ml: "/ml",
  logs: "/logs",
  settings: "/settings",
};

function resolveViewFromLocation(): ViewId {
  const cleanPath = window.location.pathname.replace(/\/+$/, "") || "/";
  const pathMatch = (Object.entries(VIEW_TO_PATH) as [ViewId, string][]).find(
    ([, path]) => path === cleanPath,
  );
  if (pathMatch) return pathMatch[0];

  const hash = window.location.hash.replace("#", "") as ViewId;
  return VALID_VIEWS.includes(hash) ? hash : "home";
}

function ViewLoadingFallback() {
  return (
    <div className="mx-auto max-w-[1440px] px-6 py-10">
      <div className="h-36 animate-pulse rounded-lg border border-[#232624] bg-[#141715]" />
    </div>
  );
}

export function App() {
  const [activeView, setActiveView] = useState<ViewId>(resolveViewFromLocation);
  const [range, setRange] = useState<TimeRange>("15m");
  const [livePolling, setLivePolling] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [authRequired, setAuthRequired] = useState(false);
  const [adminKeyInput, setAdminKeyInput] = useState(getStoredAdminKey);

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [stats, setStats] = useState<StatsResponse | null>(null);
  const [blocklist, setBlocklist] = useState<BlocklistResponse | null>(null);
  const [mlTelemetry, setMlTelemetry] = useState<MlTelemetryResponse | null>(null);
  const [logsData, setLogsData] = useState<RecentLogsResponse | null>(null);
  const [logStatusFilter, setLogStatusFilter] = useState<"all" | "200" | "429" | "403">("all");
  const [settingsData, setSettingsData] = useState<GatewaySettings | null>(null);

  const navigate = useCallback((view: ViewId) => {
    setActiveView(view);
    const targetPath = VIEW_TO_PATH[view];
    if (window.location.pathname !== targetPath || window.location.hash) {
      window.history.pushState({ view }, "", targetPath);
    }
  }, []);

  useEffect(() => {
    const onPopState = () => {
      setActiveView(resolveViewFromLocation());
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const fetchSnapshot = useCallback(async () => {
    try {
      const [h, s, b] = await Promise.all([
        api.getHealth(),
        api.getStats(range),
        api.getBlocklist(),
      ]);
      setHealth(h);
      setStats(s);
      setBlocklist(b);
      setAuthRequired(false);
      setError(null);

      if (activeView === "ml") {
        setMlTelemetry(await api.getMlTelemetry());
      } else if (activeView === "logs") {
        setLogsData(await api.getRecentLogs(100, logStatusFilter));
      } else if (activeView === "settings" && settingsData === null) {
        setSettingsData(await api.getSettings());
      }
    } catch (err) {
      if (err instanceof AdminUnauthorizedError) {
        setAuthRequired(true);
        setError(err.message);
      } else {
        setError(err instanceof Error ? err.message : "Failed to reach gateway backend");
      }
    }
  }, [activeView, logStatusFilter, range, settingsData]);

  const refreshData = useCallback(async () => {
    setIsRefreshing(true);
    try {
      await fetchSnapshot();
    } finally {
      setIsRefreshing(false);
    }
  }, [fetchSnapshot]);

  // Initial fetch + refresh on view/filter/range changes
  useEffect(() => {
    let active = true;
    const run = async () => {
      if (active) await fetchSnapshot();
    };
    void run();
    return () => {
      active = false;
    };
  }, [fetchSnapshot]);

  // Load settings explicitly whenever switching to settings tab
  useEffect(() => {
    if (activeView === "settings") {
      void api
        .getSettings()
        .then((res) => {
          setSettingsData(res);
          setAuthRequired(false);
        })
        .catch((err) => {
          if (err instanceof AdminUnauthorizedError) setAuthRequired(true);
        });
    }
  }, [activeView]);

  // 2-second live polling loop (paused automatically while waiting for Admin API Key)
  useEffect(() => {
    if (!livePolling || authRequired) return;
    const timer = window.setInterval(() => {
      void fetchSnapshot();
    }, 2000);
    return () => window.clearInterval(timer);
  }, [livePolling, authRequired, fetchSnapshot]);

  const handleUnlockAdmin = async (e: FormEvent) => {
    e.preventDefault();
    setStoredAdminKey(adminKeyInput);
    setAuthRequired(false);
    await refreshData();
  };

  const handleAddBlock = async (ip: string, ttlSeconds: number, reason: string) => {
    await api.addBlock(ip, ttlSeconds, reason);
    setBlocklist(await api.getBlocklist());
    setStats(await api.getStats(range));
  };

  const handleUnblock = async (identifier: string) => {
    await api.unblockIp(identifier);
    setBlocklist(await api.getBlocklist());
    setStats(await api.getStats(range));
  };

  const handleBulkUnblock = async (identifiers: string[]) => {
    await Promise.all(identifiers.map((id) => api.unblockIp(id)));
    setBlocklist(await api.getBlocklist());
    setStats(await api.getStats(range));
  };

  const handleSaveSettings = async (patch: Partial<GatewaySettings>) => {
    const updated = await api.updateSettings(patch);
    setSettingsData(updated);
    setHealth(await api.getHealth());
  };

  const handleResetSettings = async () => {
    const defaults = await api.resetSettings();
    setSettingsData(defaults);
    setHealth(await api.getHealth());
  };

  const handleFlushBlocklist = async () => {
    const res = await api.flushBlocklist();
    setBlocklist(await api.getBlocklist());
    setStats(await api.getStats(range));
    return res.removed_count;
  };

  return (
    <div className="min-h-screen bg-[#0E100F] text-[#F2F1EC]">
      <TopBar
        activeView={activeView}
        health={health}
        range={range}
        onRangeChange={setRange}
        livePolling={livePolling}
        onTogglePolling={() => setLivePolling((p) => !p)}
        onRefresh={() => void refreshData()}
        onReturnHome={() => navigate("home")}
        isRefreshing={isRefreshing}
      />

      {authRequired && (
        <div className="border-b border-[#E07A5F]/40 bg-[#141715]">
          <form
            onSubmit={(e) => void handleUnlockAdmin(e)}
            className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3 px-6 py-3"
          >
            <div className="flex items-center gap-2 text-xs text-[#E07A5F]">
              <Lock className="h-3.5 w-3.5 shrink-0" />
              <span>
                Admin authentication is enabled on this gateway. Enter{" "}
                <code className="font-mono text-[#F2F1EC]">ADMIN_API_KEY</code> to unlock dashboard APIs.
              </span>
            </div>
            <div className="flex items-center gap-2">
              <input
                type="password"
                value={adminKeyInput}
                onChange={(e) => setAdminKeyInput(e.target.value)}
                placeholder="Paste X-Admin-Key"
                className="w-56 rounded border border-[#232624] bg-[#0E100F] px-2.5 py-1 font-mono text-xs text-[#F2F1EC] focus:border-[#8FA895] focus:outline-none"
              />
              <button
                type="submit"
                className="rounded bg-[#8FA895] px-3 py-1 text-xs font-semibold text-[#0E100F] transition-opacity hover:opacity-90"
              >
                Unlock
              </button>
            </div>
          </form>
        </div>
      )}

      <main>
        <Suspense fallback={<ViewLoadingFallback />}>
          {activeView === "home" && (
            <HomePage health={health} stats={stats} onNavigate={navigate} />
          )}
          {activeView === "traffic" && (
            <LiveTrafficPage
              stats={stats}
              blocklist={blocklist?.entries ?? []}
              onUnblock={handleUnblock}
              onSimulate={async (mode) => {
                const res = await api.simulateTraffic(mode);
                await refreshData();
                return res;
              }}
              onNavigate={navigate}
              error={error}
            />
          )}
          {activeView === "blocklist" && (
            <BlocklistPage
              data={blocklist}
              onAddBlock={handleAddBlock}
              onUnblock={handleUnblock}
              onBulkUnblock={handleBulkUnblock}
            />
          )}
          {activeView === "ml" && <MlTelemetryPage data={mlTelemetry} />}
          {activeView === "logs" && (
            <LogPipelinePage
              data={logsData}
              statusFilter={logStatusFilter}
              onStatusFilterChange={setLogStatusFilter}
            />
          )}
          {activeView === "settings" && (
            <SettingsPage
              settings={settingsData}
              onSave={handleSaveSettings}
              onReset={handleResetSettings}
              onFlushBlocklist={handleFlushBlocklist}
            />
          )}
        </Suspense>
      </main>

      <BottomDock
        activeView={activeView}
        onNavigate={navigate}
        blocklistCount={blocklist?.count ?? stats?.active_blocklist_count ?? 0}
      />
    </div>
  );
}

export default App;

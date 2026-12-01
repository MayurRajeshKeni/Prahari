import { ArrowLeft, Pause, Play, RefreshCw } from "lucide-react";
import type { HealthResponse, TimeRange, ViewId } from "@/lib/api";

interface TopBarProps {
  activeView: ViewId;
  health: HealthResponse | null;
  range: TimeRange;
  onRangeChange: (next: TimeRange) => void;
  livePolling: boolean;
  onTogglePolling: () => void;
  onRefresh: () => void;
  onReturnHome: () => void;
  isRefreshing?: boolean;
}

const VIEW_LABELS: Record<Exclude<ViewId, "home">, string> = {
  traffic: "Live Traffic Command Center",
  blocklist: "Redis Blocklist",
  ml: "ML Telemetry",
  logs: "Log Pipeline",
  settings: "Gateway Settings",
};

const RANGES: TimeRange[] = ["5m", "15m", "1h"];

export function TopBar({
  activeView,
  health,
  range,
  onRangeChange,
  livePolling,
  onTogglePolling,
  onRefresh,
  onReturnHome,
  isRefreshing = false,
}: TopBarProps) {
  if (activeView === "home") return null;

  const isHealthy = health?.status === "healthy" && health?.redis?.connected;
  const isDegraded = health !== null && !isHealthy;
  const dotClass = isHealthy
    ? "bg-[#8FA895]"
    : isDegraded
      ? "bg-[#D9A760]"
      : "bg-[#D46A6A]";

  const healthTitle = isHealthy
    ? "Gateway Healthy · Redis Connected"
    : isDegraded
      ? "Gateway Degraded · Redis Unreachable"
      : "Gateway Offline";

  return (
    <header className="sticky top-0 z-30 border-b border-[#232624] bg-[#0E100F]">
      <div className="mx-auto flex h-14 max-w-[1440px] items-center justify-between gap-4 px-6">
        {/* Left: PRAHARI / <Active View> breadcrumb + live health dot */}
        <div className="flex min-w-0 items-center gap-3">
          <span
            title={healthTitle}
            className={`inline-block h-2 w-2 shrink-0 rounded-full ${dotClass} ${
              isHealthy ? "animate-pulse" : ""
            }`}
          />
          <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-2 text-sm">
            <button
              type="button"
              onClick={onReturnHome}
              className="font-headline text-xs font-semibold tracking-[0.2em] text-[#F2F1EC] transition-colors hover:text-[#8FA895]"
            >
              PRAHARI
            </button>
            <span className="font-mono text-xs text-[#9E9E97]/60">/</span>
            <span className="truncate font-medium text-[#9E9E97]">
              {VIEW_LABELS[activeView]}
            </span>
          </nav>
        </div>

        {/* Right: Segmented range selector, Live Polling toggle, Refresh, Return Home */}
        <div className="flex shrink-0 items-center gap-2.5">
          <div
            role="group"
            aria-label="Time range"
            className="hidden items-center rounded-md border border-[#232624] bg-[#141715] p-0.5 sm:inline-flex"
          >
            {RANGES.map((r) => {
              const active = range === r;
              return (
                <button
                  key={r}
                  type="button"
                  onClick={() => onRangeChange(r)}
                  className={`rounded px-2.5 py-1 font-mono text-xs tabular-nums transition-colors ${
                    active
                      ? "bg-[#232624] text-[#F2F1EC]"
                      : "text-[#9E9E97] hover:text-[#F2F1EC]"
                  }`}
                >
                  {r}
                </button>
              );
            })}
          </div>

          <button
            type="button"
            onClick={onTogglePolling}
            aria-pressed={livePolling}
            className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 font-mono text-xs tabular-nums transition-colors ${
              livePolling
                ? "border-[#8FA895]/40 bg-[#141715] text-[#8FA895] hover:border-[#8FA895]"
                : "border-[#232624] bg-[#141715] text-[#9E9E97] hover:text-[#F2F1EC]"
            }`}
          >
            {livePolling ? (
              <>
                <span className="inline-block h-1.5 w-1.5 rounded-full bg-[#8FA895] animate-pulse" />
                <span>Live · 2s</span>
                <Pause className="h-3 w-3 opacity-70" />
              </>
            ) : (
              <>
                <Play className="h-3 w-3" />
                <span>Paused</span>
              </>
            )}
          </button>

          <button
            type="button"
            onClick={onRefresh}
            title="Refresh now"
            aria-label="Refresh telemetry"
            className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-[#232624] bg-[#141715] text-[#9E9E97] transition-colors hover:border-[#8FA895]/50 hover:text-[#F2F1EC]"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${isRefreshing ? "animate-spin" : ""}`} />
          </button>

          <button
            type="button"
            onClick={onReturnHome}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#232624] bg-[#141715] px-2.5 py-1 text-xs font-medium text-[#9E9E97] transition-colors hover:border-[#E07A5F]/50 hover:text-[#F2F1EC]"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            <span className="hidden md:inline">Return Home</span>
          </button>
        </div>
      </div>
    </header>
  );
}


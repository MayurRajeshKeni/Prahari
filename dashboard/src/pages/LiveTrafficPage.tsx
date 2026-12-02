import { useState } from "react";
import { Check, Copy, Gauge, Play, ShieldAlert } from "lucide-react";
import {
  formatTimeIst,
  formatTtl,
  type BlocklistEntry,
  type StatsResponse,
  type StatsSeriesPoint,
  type ViewId,
} from "@/lib/api";

interface SimulateResult {
  sent: number;
  ok: number;
  limited: number;
  blocked: number;
  label: string;
}

interface LiveTrafficPageProps {
  stats: StatsResponse | null;
  blocklist: BlocklistEntry[];
  onUnblock: (identifier: string) => Promise<void>;
  onSimulate: (mode: "normal" | "rate_limit" | "bot_burst") => Promise<SimulateResult>;
  onNavigate: (view: ViewId) => void;
  error: string | null;
}

export function LiveTrafficPage({
  stats,
  blocklist,
  onUnblock,
  onSimulate,
  onNavigate,
  error,
}: LiveTrafficPageProps) {
  const [filter, setFilter] = useState<"all" | "429" | "403">("all");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [simRunning, setSimRunning] = useState<"normal" | "rate_limit" | "bot_burst" | null>(null);
  const [simMessage, setSimMessage] = useState<string | null>(null);
  const [copiedCurl, setCopiedCurl] = useState(false);
  const [hoveredBucket, setHoveredBucket] = useState<StatsSeriesPoint | null>(null);

  const totals = stats?.totals ?? {
    total: 0,
    allowed: 0,
    rate_limited: 0,
    ml_blocked: 0,
    req_per_sec: 0,
  };
  const series = stats?.series ?? [];
  const maxVal = Math.max(
    1,
    ...series.map((p) => p.allowed + p.rate_limited + p.ml_blocked),
  );

  const featurePairs = Object.entries(stats?.feature_importances ?? {}).slice(0, 6);

  const filteredBlocklist = blocklist.filter((entry) => {
    if (filter === "all") return true;
    const reason = (entry.reason || "").toLowerCase();
    if (filter === "429") return reason.includes("rate");
    return !reason.includes("rate");
  });

  const handleUnblock = async (identifier: string) => {
    setBusyId(identifier);
    try {
      await onUnblock(identifier);
    } finally {
      setBusyId(null);
    }
  };

  const handleSimulate = async (mode: "normal" | "rate_limit" | "bot_burst") => {
    setSimRunning(mode);
    setSimMessage(null);
    try {
      const res = await onSimulate(mode);
      setSimMessage(
        `${res.label} → sent ${res.sent} reqs (200: ${res.ok}, 429: ${res.limited}, 403: ${res.blocked})`,
      );
    } catch (err) {
      setSimMessage(err instanceof Error ? err.message : "Simulation failed");
    } finally {
      setSimRunning(null);
    }
  };

  const handleCopyCurl = async () => {
    const cmd = 'curl -i -H "X-API-Key: test-client" http://127.0.0.1:8000/api/v1/ping';
    try {
      await navigator.clipboard.writeText(cmd);
      setCopiedCurl(true);
      window.setTimeout(() => setCopiedCurl(false), 1800);
    } catch {
      // ignore clipboard errors
    }
  };

  return (
    <div className="mx-auto max-w-[1440px] space-y-6 px-6 py-6 pb-28">
      {error && (
        <div className="rounded-md border border-[#D46A6A]/40 bg-[#D46A6A]/10 px-4 py-2.5 font-mono text-xs text-[#D46A6A]">
          Backend connection error: {error}
        </div>
      )}

      {/* Live Gateway Traffic Probe / Verification Helper */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[#232624] bg-[#141715] px-5 py-3.5">
        <div className="min-w-0">
          <div className="flex items-center gap-2 text-xs font-medium text-[#F2F1EC]">
            <span>Live Gateway Test Harness</span>
            {totals.total === 0 && (
              <span className="rounded border border-[#D9A760]/40 bg-[#D9A760]/10 px-1.5 py-0.5 font-mono text-[10px] text-[#D9A760]">
                Idle
              </span>
            )}
          </div>
          <p className="mt-0.5 font-mono text-[11px] text-[#9E9E97]">
            {simMessage ||
              "Trigger isolated requests against :8000 (uses synthetic test client IDs so localhost stays unblocked)."}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={simRunning !== null}
            onClick={() => void handleSimulate("normal")}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#8FA895]/40 bg-[#8FA895]/10 px-3 py-1.5 font-mono text-xs text-[#8FA895] transition-colors hover:bg-[#8FA895]/20 disabled:opacity-50"
          >
            <Play className="h-3 w-3" />
            <span>{simRunning === "normal" ? "Sending..." : "Send 10x Ping"}</span>
          </button>
          <button
            type="button"
            disabled={simRunning !== null}
            onClick={() => void handleSimulate("rate_limit")}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#D9A760]/40 bg-[#D9A760]/10 px-3 py-1.5 font-mono text-xs text-[#D9A760] transition-colors hover:bg-[#D9A760]/20 disabled:opacity-50"
          >
            <Gauge className="h-3 w-3" />
            <span>{simRunning === "rate_limit" ? "Bursting..." : "Trigger 429 Quota"}</span>
          </button>
          <button
            type="button"
            disabled={simRunning !== null}
            onClick={() => void handleSimulate("bot_burst")}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#E07A5F]/40 bg-[#E07A5F]/10 px-3 py-1.5 font-mono text-xs text-[#E07A5F] transition-colors hover:bg-[#E07A5F]/20 disabled:opacity-50"
          >
            <ShieldAlert className="h-3 w-3" />
            <span>{simRunning === "bot_burst" ? "Probing..." : "Simulate 404 Scan"}</span>
          </button>
          <button
            type="button"
            onClick={() => void handleCopyCurl()}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#232624] bg-[#0E100F] px-3 py-1.5 font-mono text-xs text-[#9E9E97] transition-colors hover:text-[#F2F1EC]"
          >
            {copiedCurl ? <Check className="h-3 w-3 text-[#8FA895]" /> : <Copy className="h-3 w-3" />}
            <span>{copiedCurl ? "Copied curl" : "Copy curl"}</span>
          </button>
        </div>
      </div>

      {/* KPI Row */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-lg border border-[#232624] bg-[#141715] p-4">
          <div className="flex items-center justify-between text-xs font-medium text-[#9E9E97]">
            <span>Total Requests</span>
            <span className="font-mono text-[#8FA895] tabular-nums">
              {totals.req_per_sec.toFixed(2)} req/s
            </span>
          </div>
          <div className="mt-2 font-mono text-3xl font-semibold tabular-nums text-[#F2F1EC]">
            {totals.total.toLocaleString()}
          </div>
        </div>

        <div className="rounded-lg border border-[#232624] bg-[#141715] p-4">
          <div className="flex items-center justify-between text-xs font-medium text-[#9E9E97]">
            <span>Allowed Traffic</span>
            <span className="rounded bg-[#8FA895]/15 px-1.5 py-0.5 font-mono text-[11px] text-[#8FA895]">
              200 OK
            </span>
          </div>
          <div className="mt-2 font-mono text-3xl font-semibold tabular-nums text-[#8FA895]">
            {totals.allowed.toLocaleString()}
          </div>
        </div>

        <div className="rounded-lg border border-[#232624] bg-[#141715] p-4">
          <div className="flex items-center justify-between text-xs font-medium text-[#9E9E97]">
            <span>Rate-Limited</span>
            <span className="rounded bg-[#D9A760]/15 px-1.5 py-0.5 font-mono text-[11px] text-[#D9A760]">
              429
            </span>
          </div>
          <div className="mt-2 font-mono text-3xl font-semibold tabular-nums text-[#D9A760]">
            {totals.rate_limited.toLocaleString()}
          </div>
        </div>

        <div className="rounded-lg border border-[#232624] bg-[#141715] p-4">
          <div className="flex items-center justify-between text-xs font-medium text-[#9E9E97]">
            <span>ML-Blocked Bots</span>
            <span className="rounded bg-[#D46A6A]/15 px-1.5 py-0.5 font-mono text-[11px] text-[#D46A6A]">
              403
            </span>
          </div>
          <div className="mt-2 font-mono text-3xl font-semibold tabular-nums text-[#E07A5F]">
            {totals.ml_blocked.toLocaleString()}
          </div>
        </div>
      </div>

      {/* 70 / 30 Split: Traffic Velocity Chart + Active ML Threat Signals */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <div className="rounded-lg border border-[#232624] bg-[#141715] p-5 lg:col-span-8">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="font-headline text-base font-semibold text-[#F2F1EC]">
                Traffic Velocity: Allowed vs. Throttled vs. Blocked
              </h2>
              <p className="font-mono text-xs text-[#9E9E97]">
                {hoveredBucket ? (
                  <>
                    <span className="text-[#F2F1EC]">{formatTimeIst(hoveredBucket.ts)} IST</span>
                    {" · "}
                    <span className="text-[#8FA895]">200: {hoveredBucket.allowed}</span>
                    {" · "}
                    <span className="text-[#D9A760]">429: {hoveredBucket.rate_limited}</span>
                    {" · "}
                    <span className="text-[#E07A5F]">403: {hoveredBucket.ml_blocked}</span>
                  </>
                ) : (
                  <>
                    Window: <span className="text-[#F2F1EC]">{stats?.range ?? "15m"}</span> · Hover bar to inspect bucket
                  </>
                )}
              </p>
            </div>
            <div className="flex items-center gap-4 font-mono text-xs">
              <span className="flex items-center gap-1.5 text-[#8FA895]">
                <span className="h-2 w-2 rounded-full bg-[#8FA895]" /> Allowed
              </span>
              <span className="flex items-center gap-1.5 text-[#D9A760]">
                <span className="h-2 w-2 rounded-full bg-[#D9A760]" /> 429
              </span>
              <span className="flex items-center gap-1.5 text-[#E07A5F]">
                <span className="h-2 w-2 rounded-full bg-[#E07A5F]" /> 403
              </span>
            </div>
          </div>

          {series.length === 0 ? (
            <div className="flex h-52 items-center justify-center rounded border border-dashed border-[#232624] font-mono text-xs text-[#9E9E97]">
              Waiting for Redis traffic metrics...
            </div>
          ) : (
            <div className="space-y-2">
              <div
                onMouseLeave={() => setHoveredBucket(null)}
                className="flex h-52 items-end gap-1.5 rounded border border-[#232624] bg-[#0E100F] p-3"
              >
                {series.map((pt) => {
                  const total = pt.allowed + pt.rate_limited + pt.ml_blocked;
                  const hPct = Math.max(total > 0 ? 6 : 2, (total / maxVal) * 100);
                  const allowPct = total > 0 ? (pt.allowed / total) * 100 : 100;
                  const ratePct = total > 0 ? (pt.rate_limited / total) * 100 : 0;
                  const blockPct = total > 0 ? (pt.ml_blocked / total) * 100 : 0;
                  const isHovered = hoveredBucket?.ts === pt.ts;
                  return (
                    <div
                      key={pt.ts}
                      onMouseEnter={() => setHoveredBucket(pt)}
                      className={`flex h-full flex-1 cursor-crosshair flex-col justify-end rounded-t-sm transition-colors ${
                        isHovered ? "bg-[#1A1E1B]" : ""
                      }`}
                    >
                      <div
                        className={`flex w-full flex-col overflow-hidden rounded-t-sm transition-all ${
                          isHovered ? "ring-1 ring-[#F2F1EC]/40" : "bg-[#232624]/40"
                        }`}
                        style={{ height: `${hPct}%` }}
                      >
                        {blockPct > 0 && (
                          <div className="w-full bg-[#E07A5F]" style={{ height: `${blockPct}%` }} />
                        )}
                        {ratePct > 0 && (
                          <div className="w-full bg-[#D9A760]" style={{ height: `${ratePct}%` }} />
                        )}
                        <div className="w-full flex-1 bg-[#8FA895]" style={{ height: `${allowPct}%` }} />
                      </div>
                    </div>
                  );
                })}
              </div>
              <div className="flex justify-between font-mono text-[11px] text-[#9E9E97]">
                <span>{formatTimeIst(series[0]?.ts)} IST</span>
                <span>{formatTimeIst(series[Math.floor(series.length / 2)]?.ts)} IST</span>
                <span>{formatTimeIst(series[series.length - 1]?.ts)} IST</span>
              </div>
            </div>
          )}
        </div>

        {/* Active ML Threat Signals */}
        <div className="flex flex-col justify-between rounded-lg border border-[#232624] bg-[#141715] p-5 lg:col-span-4">
          <div>
            <div className="flex items-center justify-between">
              <h2 className="font-headline text-base font-semibold text-[#F2F1EC]">
                Active ML Threat Signals
              </h2>
              <button
                type="button"
                onClick={() => onNavigate("ml")}
                className="font-mono text-xs text-[#8FA895] hover:underline"
              >
                Inspect →
              </button>
            </div>
            <p className="mt-1 text-xs text-[#9E9E97]">
              Top XGBoost gain weights from trained 14-feature classifier
            </p>

            <div className="mt-5 space-y-3">
              {featurePairs.map(([name, weight]) => {
                const pct = Math.round(weight * 1000) / 10;
                return (
                  <div key={name}>
                    <div className="mb-1 flex items-center justify-between font-mono text-xs">
                      <span className="text-[#F2F1EC]">{name}</span>
                      <span className="tabular-nums text-[#9E9E97]">{pct.toFixed(1)}%</span>
                    </div>
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#0E100F]">
                      <div
                        className="h-full rounded-full bg-[#8FA895]"
                        style={{ width: `${Math.min(100, Math.max(2, pct))}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="mt-5 flex items-center justify-between border-t border-[#232624] pt-3 font-mono text-xs text-[#9E9E97]">
            <span>Threshold: {stats?.ml_model?.threshold ?? 0.7558}</span>
            <span>Redis Mem: {stats?.redis_memory?.used_memory_human ?? "N/A"}</span>
          </div>
        </div>
      </div>

      {/* Dynamic Redis Blocklist Table */}
      <div className="rounded-lg border border-[#232624] bg-[#141715]">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#232624] px-5 py-4">
          <div>
            <h2 className="font-headline text-base font-semibold text-[#F2F1EC]">
              Dynamic Redis Blocklist & Active Mitigations
            </h2>
            <p className="text-xs text-[#9E9E97]">
              Real-time <code className="font-mono text-[#F2F1EC]">blocklist:*</code> entries enforced at Tier 1
            </p>
          </div>

          <div className="flex items-center gap-1.5">
            {(["all", "429", "403"] as const).map((f) => (
              <button
                key={f}
                type="button"
                onClick={() => setFilter(f)}
                className={`rounded-full border px-3 py-1 font-mono text-xs transition-colors ${
                  filter === f
                    ? "border-[#8FA895]/50 bg-[#0E100F] text-[#F2F1EC]"
                    : "border-[#232624] bg-transparent text-[#9E9E97] hover:text-[#F2F1EC]"
                }`}
              >
                {f === "all" ? "All" : f}
              </button>
            ))}
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-[#232624] bg-[#0E100F]/60 font-mono text-xs text-[#9E9E97]">
                <th className="px-5 py-3 font-medium">Client Identifier</th>
                <th className="px-5 py-3 font-medium">Trigger Reason</th>
                <th className="px-5 py-3 font-medium">ML Score</th>
                <th className="px-5 py-3 font-medium">TTL Remaining</th>
                <th className="px-5 py-3 text-right font-medium">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#232624] text-sm">
              {filteredBlocklist.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-5 py-8 text-center font-mono text-xs text-[#9E9E97]">
                    No active blocked identifiers in Redis.
                  </td>
                </tr>
              ) : (
                filteredBlocklist.map((entry) => (
                  <tr
                    key={entry.identifier}
                    className="transition-colors hover:bg-[#1A1E1B]"
                  >
                    <td className="px-5 py-3 font-mono text-xs text-[#F2F1EC] tabular-nums">
                      {entry.identifier}
                    </td>
                    <td className="px-5 py-3 font-mono text-xs text-[#9E9E97]">
                      {entry.reason || "ml_abuse_detected"}
                    </td>
                    <td className="px-5 py-3 font-mono text-xs tabular-nums text-[#E07A5F]">
                      {entry.score !== undefined ? entry.score.toFixed(4) : "1.0000"}
                    </td>
                    <td className="px-5 py-3 font-mono text-xs tabular-nums text-[#D9A760]">
                      {formatTtl(entry.ttl_seconds)}
                    </td>
                    <td className="px-5 py-3 text-right">
                      <button
                        type="button"
                        disabled={busyId === entry.identifier}
                        onClick={() => handleUnblock(entry.identifier)}
                        className="rounded border border-[#232624] bg-[#0E100F] px-3 py-1 text-xs font-medium text-[#F2F1EC] transition-colors hover:border-[#8FA895] hover:text-[#8FA895] disabled:opacity-50"
                      >
                        {busyId === entry.identifier ? "Releasing..." : "Unblock"}
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}


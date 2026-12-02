import { useState, type FormEvent } from "react";
import { AlertTriangle, Check, RotateCcw, Save } from "lucide-react";
import type { GatewaySettings } from "@/lib/api";

interface SettingsPageProps {
  settings: GatewaySettings | null;
  onSave: (patch: Partial<GatewaySettings>) => Promise<void>;
  onReset: () => Promise<void>;
  onFlushBlocklist: () => Promise<number>;
}

export function SettingsPage(props: SettingsPageProps) {
  const [notice, setNotice] = useState<{ type: "ok" | "err"; msg: string } | null>(null);
  const settingsKey = props.settings
    ? `${props.settings.rate_limit_window_seconds}-${props.settings.rate_limit_max_requests}-${props.settings.ml_enabled}-${props.settings.ml_threshold}-${props.settings.ml_block_ttl_seconds}-${props.settings.ml_min_requests_for_block}-${props.settings.upstream_base_url ?? ""}`
    : "loading";

  return (
    <SettingsForm
      key={settingsKey}
      {...props}
      notice={notice}
      onNotice={setNotice}
    />
  );
}

interface SettingsFormProps extends SettingsPageProps {
  notice: { type: "ok" | "err"; msg: string } | null;
  onNotice: (next: { type: "ok" | "err"; msg: string } | null) => void;
}

function SettingsForm({
  settings,
  onSave,
  onReset,
  onFlushBlocklist,
  notice,
  onNotice,
}: SettingsFormProps) {
  const [windowSec, setWindowSec] = useState(() =>
    String(settings?.rate_limit_window_seconds ?? 60),
  );
  const [maxRequests, setMaxRequests] = useState(() =>
    String(settings?.rate_limit_max_requests ?? 100),
  );
  const [mlEnabled, setMlEnabled] = useState(() => settings?.ml_enabled ?? true);
  const [mlThreshold, setMlThreshold] = useState(() =>
    String(settings?.ml_threshold ?? 0.7558),
  );
  const [mlBlockTtl, setMlBlockTtl] = useState(() =>
    String(settings?.ml_block_ttl_seconds ?? 300),
  );
  const [mlMinReqs, setMlMinReqs] = useState(() =>
    String(settings?.ml_min_requests_for_block ?? 3),
  );
  const [upstreamUrl, setUpstreamUrl] = useState(
    () => settings?.upstream_base_url ?? "",
  );

  const [saving, setSaving] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [confirmFlush, setConfirmFlush] = useState(false);
  const [flushing, setFlushing] = useState(false);

  const handleSave = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    onNotice(null);
    try {
      const parsedWin = Number.parseInt(windowSec, 10);
      const parsedMax = Number.parseInt(maxRequests, 10);
      const parsedThreshold = Number.parseFloat(mlThreshold);
      const parsedTtl = Number.parseInt(mlBlockTtl, 10);
      const parsedMinReqs = Number.parseInt(mlMinReqs, 10);

      await onSave({
        rate_limit_window_seconds: Math.max(1, Number.isNaN(parsedWin) ? 60 : parsedWin),
        rate_limit_max_requests: Math.max(1, Number.isNaN(parsedMax) ? 100 : parsedMax),
        ml_enabled: mlEnabled,
        ml_threshold: Number.isNaN(parsedThreshold)
          ? 0.7558
          : Math.min(1, Math.max(0, parsedThreshold)),
        ml_block_ttl_seconds: Math.max(1, Number.isNaN(parsedTtl) ? 300 : parsedTtl),
        ml_min_requests_for_block: Math.max(1, Number.isNaN(parsedMinReqs) ? 3 : parsedMinReqs),
        upstream_base_url: upstreamUrl.trim(),
      });
      onNotice({
        type: "ok",
        msg: "Gateway configuration updated live & persisted to Redis across workers.",
      });
    } catch (err) {
      onNotice({
        type: "err",
        msg: err instanceof Error ? err.message : "Failed to save configuration",
      });
    } finally {
      setSaving(false);
    }
  };

  const handleReset = async () => {
    setResetting(true);
    onNotice(null);
    try {
      await onReset();
      onNotice({
        type: "ok",
        msg: "Restored recommended gateway and calibrated XGBoost defaults.",
      });
    } catch (err) {
      onNotice({
        type: "err",
        msg: err instanceof Error ? err.message : "Failed to reset configuration",
      });
    } finally {
      setResetting(false);
    }
  };

  const handleFlush = async () => {
    if (!confirmFlush) {
      setConfirmFlush(true);
      return;
    }
    setFlushing(true);
    onNotice(null);
    try {
      const removed = await onFlushBlocklist();
      setConfirmFlush(false);
      onNotice({
        type: "ok",
        msg: `Flushed ${removed} active blocklist key(s) from Redis and cleared local cache.`,
      });
    } catch (err) {
      onNotice({
        type: "err",
        msg: err instanceof Error ? err.message : "Failed to flush blocklist",
      });
    } finally {
      setFlushing(false);
    }
  };

  return (
    <div className="mx-auto max-w-[960px] space-y-6 px-6 py-6 pb-28">
      <form onSubmit={handleSave} className="space-y-6">
        {/* Redis Sliding Window Rate Limiter */}
        <section className="rounded-lg border border-[#232624] bg-[#141715] p-6">
          <div className="mb-4">
            <h2 className="font-headline text-base font-semibold text-[#F2F1EC]">
              Redis Sliding Window Rate Limiter
            </h2>
            <p className="mt-1 text-xs text-[#9E9E97]">
              Controls <code className="font-mono text-[#F2F1EC]">scripts/rate_limit.lua</code> ZSET window bounds applied dynamically by <code className="font-mono text-[#F2F1EC]">RateLimitMiddleware</code>.
            </p>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label
                htmlFor="window-seconds"
                className="mb-1.5 block text-xs font-medium text-[#9E9E97]"
              >
                Sliding Window (seconds)
              </label>
              <input
                id="window-seconds"
                type="number"
                min={1}
                max={86400}
                value={windowSec}
                onChange={(e) => setWindowSec(e.target.value)}
                className="w-full rounded-md border border-[#232624] bg-[#0E100F] px-3 py-2 font-mono text-sm tabular-nums text-[#F2F1EC] focus:border-[#8FA895] focus:outline-none"
              />
            </div>

            <div>
              <label
                htmlFor="max-requests"
                className="mb-1.5 block text-xs font-medium text-[#9E9E97]"
              >
                Max Requests per Window
              </label>
              <input
                id="max-requests"
                type="number"
                min={1}
                max={100000}
                value={maxRequests}
                onChange={(e) => setMaxRequests(e.target.value)}
                className="w-full rounded-md border border-[#232624] bg-[#0E100F] px-3 py-2 font-mono text-sm tabular-nums text-[#F2F1EC] focus:border-[#8FA895] focus:outline-none"
              />
            </div>
          </div>
        </section>

        {/* XGBoost ML Abuse Engine */}
        <section className="rounded-lg border border-[#232624] bg-[#141715] p-6">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="font-headline text-base font-semibold text-[#F2F1EC]">
                XGBoost ML Abuse Engine
              </h2>
              <p className="mt-1 text-xs text-[#9E9E97]">
                Active artifact:{" "}
                <code className="font-mono text-[#8FA895]">
                  {settings?.model_path ?? "xgboost_abuse_model.json"}
                </code>{" "}
                ({settings ? (settings.model_loaded ? `${settings.num_features} features` : "model not loaded") : "loading..."})
              </p>
            </div>

            <button
              type="button"
              role="switch"
              aria-checked={mlEnabled}
              onClick={() => setMlEnabled((v) => !v)}
              className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 font-mono text-xs transition-colors ${mlEnabled
                ? "border-[#8FA895]/50 bg-[#8FA895]/15 text-[#8FA895]"
                : "border-[#232624] bg-[#0E100F] text-[#9E9E97]"
                }`}
            >
              <span
                className={`h-2 w-2 rounded-full ${mlEnabled ? "bg-[#8FA895]" : "bg-[#9E9E97]"
                  }`}
              />
              <span>{mlEnabled ? "ML Scoring: Enabled" : "ML Scoring: Disabled"}</span>
            </button>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div>
              <label
                htmlFor="ml-threshold"
                className="mb-1.5 block text-xs font-medium text-[#9E9E97]"
              >
                Block Confidence Threshold (0.0 – 1.0)
              </label>
              <input
                id="ml-threshold"
                type="number"
                step="0.0001"
                min={0}
                max={1}
                value={mlThreshold}
                onChange={(e) => setMlThreshold(e.target.value)}
                className="w-full rounded-md border border-[#232624] bg-[#0E100F] px-3 py-2 font-mono text-sm tabular-nums text-[#F2F1EC] focus:border-[#8FA895] focus:outline-none"
              />
            </div>

            <div>
              <label
                htmlFor="ml-ttl"
                className="mb-1.5 block text-xs font-medium text-[#9E9E97]"
              >
                Auto-Blacklist 403 TTL (seconds)
              </label>
              <input
                id="ml-ttl"
                type="number"
                min={1}
                max={604800}
                value={mlBlockTtl}
                onChange={(e) => setMlBlockTtl(e.target.value)}
                className="w-full rounded-md border border-[#232624] bg-[#0E100F] px-3 py-2 font-mono text-sm tabular-nums text-[#F2F1EC] focus:border-[#8FA895] focus:outline-none"
              />
            </div>

            <div>
              <label
                htmlFor="ml-min-reqs"
                className="mb-1.5 block text-xs font-medium text-[#9E9E97]"
              >
                Min Requests Before Block
              </label>
              <input
                id="ml-min-reqs"
                type="number"
                min={1}
                max={1000}
                value={mlMinReqs}
                onChange={(e) => setMlMinReqs(e.target.value)}
                className="w-full rounded-md border border-[#232624] bg-[#0E100F] px-3 py-2 font-mono text-sm tabular-nums text-[#F2F1EC] focus:border-[#8FA895] focus:outline-none"
              />
            </div>
          </div>
        </section>

        {/* Upstream Reverse Proxy & Control Plane Security */}
        <section className="rounded-lg border border-[#232624] bg-[#141715] p-6">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="font-headline text-base font-semibold text-[#F2F1EC]">
                Upstream Reverse Proxy & Persistence
              </h2>
              <p className="mt-1 text-xs text-[#9E9E97]">
                Traffic hitting <code className="font-mono text-[#F2F1EC]">/proxy/&#123;path&#125;</code> passes through Tier 1 + Tier 2 security and forwards to this origin. Settings persist in Redis <code className="font-mono text-[#F2F1EC]">gateway:config</code>.
              </p>
            </div>
            <span
              className={`rounded-full border px-3 py-1 font-mono text-xs ${
                settings?.admin_auth_required
                  ? "border-[#8FA895]/40 bg-[#8FA895]/10 text-[#8FA895]"
                  : "border-[#D9A760]/40 bg-[#D9A760]/10 text-[#D9A760]"
              }`}
            >
              {settings?.admin_auth_required
                ? "Admin Auth: X-Admin-Key"
                : "Admin Auth: Open Local Dev"}
            </span>
          </div>

          <div>
            <label
              htmlFor="upstream-base-url"
              className="mb-1.5 block text-xs font-medium text-[#9E9E97]"
            >
              Upstream Base URL (leave blank if unused)
            </label>
            <input
              id="upstream-base-url"
              type="url"
              value={upstreamUrl}
              onChange={(e) => setUpstreamUrl(e.target.value)}
              placeholder="http://127.0.0.1:9000"
              className="w-full rounded-md border border-[#232624] bg-[#0E100F] px-3 py-2 font-mono text-sm text-[#F2F1EC] placeholder:text-[#9E9E97]/40 focus:border-[#8FA895] focus:outline-none"
            />
          </div>
        </section>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            {notice && (
              <span
                className={`inline-flex items-center gap-1.5 font-mono text-xs ${notice.type === "ok" ? "text-[#8FA895]" : "text-[#D46A6A]"
                  }`}
              >
                {notice.type === "ok" && <Check className="h-3.5 w-3.5" />}
                {notice.msg}
              </span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              disabled={saving || resetting}
              onClick={() => void handleReset()}
              className="inline-flex items-center gap-1.5 rounded-md border border-[#232624] bg-[#0E100F] px-4 py-2 text-xs font-medium text-[#9E9E97] transition-colors hover:border-[#E07A5F]/50 hover:text-[#F2F1EC] disabled:opacity-50"
            >
              <RotateCcw className={`h-3.5 w-3.5 ${resetting ? "animate-spin" : ""}`} />
              <span>{resetting ? "Resetting..." : "Reset to Recommended"}</span>
            </button>
            <button
              type="submit"
              disabled={saving || resetting}
              className="inline-flex items-center gap-2 rounded-md bg-[#8FA895] px-5 py-2 text-sm font-semibold text-[#0E100F] transition-opacity hover:opacity-90 disabled:opacity-50"
            >
              <Save className="h-4 w-4" />
              <span>{saving ? "Saving..." : "Save Configuration"}</span>
            </button>
          </div>
        </div>
      </form>

      {/* Danger Zone */}
      <section className="rounded-lg border border-[#D46A6A]/40 bg-[#141715] p-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="flex items-center gap-2 font-headline text-base font-semibold text-[#D46A6A]">
              <AlertTriangle className="h-4 w-4" />
              <span>Danger Zone</span>
            </h2>
            <p className="mt-1 text-xs text-[#9E9E97]">
              Deletes all <code className="font-mono text-[#F2F1EC]">blocklist:*</code> keys in Redis and resets the gateway's local short-circuit cache.
            </p>
          </div>

          <div className="flex items-center gap-2">
            {confirmFlush && (
              <button
                type="button"
                onClick={() => setConfirmFlush(false)}
                className="rounded-md border border-[#232624] bg-[#0E100F] px-3 py-2 text-xs text-[#9E9E97] hover:text-[#F2F1EC]"
              >
                Cancel
              </button>
            )}
            <button
              type="button"
              disabled={flushing}
              onClick={handleFlush}
              className="rounded-md border border-[#D46A6A]/50 bg-[#D46A6A]/15 px-4 py-2 text-xs font-semibold text-[#D46A6A] transition-colors hover:bg-[#D46A6A]/25 disabled:opacity-50"
            >
              {flushing
                ? "Flushing..."
                : confirmFlush
                  ? "Confirm Flush Blocklist"
                  : "Flush Redis Blocklist"}
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}


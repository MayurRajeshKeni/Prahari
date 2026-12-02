export type TimeRange = "5m" | "15m" | "1h";

export type ViewId =
  | "home"
  | "traffic"
  | "blocklist"
  | "ml"
  | "logs"
  | "settings";

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) || "";
const ADMIN_KEY_STORAGE = "prahari_admin_key";

export class AdminUnauthorizedError extends Error {
  constructor(message = "Unauthorized: valid X-Admin-Key required.") {
    super(message);
    this.name = "AdminUnauthorizedError";
  }
}

export function getStoredAdminKey(): string {
  try {
    return window.sessionStorage.getItem(ADMIN_KEY_STORAGE) || "";
  } catch {
    return "";
  }
}

export function setStoredAdminKey(key: string): void {
  try {
    const trimmed = key.trim();
    if (trimmed) {
      window.sessionStorage.setItem(ADMIN_KEY_STORAGE, trimmed);
    } else {
      window.sessionStorage.removeItem(ADMIN_KEY_STORAGE);
    }
  } catch {
    // ignore storage errors
  }
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const adminKey = getStoredAdminKey();
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(adminKey ? { "X-Admin-Key": adminKey } : {}),
      ...(init?.headers || {}),
    },
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const errBody = await res.json();
      detail = errBody.detail || errBody.error || detail;
    } catch {
      // ignore json parse error
    }
    if (res.status === 401) {
      throw new AdminUnauthorizedError(detail);
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export interface HealthResponse {
  status: string;
  service: string;
  version: string;
  timestamp: number;
  redis: { connected: boolean; status?: string; error?: string };
  admin_auth_required?: boolean;
  upstream_configured?: boolean;
  upstream_base_url?: string;
  ml_model?: {
    loaded: boolean;
    model_type?: string;
    num_features?: number;
    threshold?: number;
    min_requests_for_block?: number;
  };
}

export interface StatsSeriesPoint {
  ts: number;
  label: string;
  allowed: number;
  rate_limited: number;
  ml_blocked: number;
}

export interface StatsResponse {
  range: TimeRange;
  redis_connected: boolean;
  totals: {
    total: number;
    allowed: number;
    rate_limited: number;
    ml_blocked: number;
    req_per_sec: number;
  };
  series: StatsSeriesPoint[];
  active_blocklist_count: number;
  redis_memory: { used_memory_human: string; used_memory_bytes: number };
  feature_importances: Record<string, number>;
  ml_model: { loaded: boolean; threshold?: number; num_features?: number };
}

export interface BlocklistEntry {
  identifier: string;
  ttl_seconds: number;
  reason?: string;
  score?: number;
  blocked_at?: number;
  source?: string;
}

export interface BlocklistResponse {
  count: number;
  redis_memory: { used_memory_human: string; used_memory_bytes: number };
  counters: { allowed: number; rate_limited: number; ml_blocked: number };
  entries: BlocklistEntry[];
}

export interface GatewayEvent {
  timestamp: number;
  identifier: string;
  method: string;
  path: string;
  status: number;
  latency_ms: number;
  ml_score: number | null;
  top_signal: string;
  verdict: string;
  "4xx_ratio"?: number;
  url_entropy?: number;
}

export interface MlTelemetryResponse {
  ml_model: {
    loaded: boolean;
    model_type?: string;
    num_features?: number;
    threshold?: number;
    min_requests_for_block?: number;
  };
  offline_evaluation: {
    roc_auc: number;
    precision: number;
    recall: number;
    f1_score: number;
    false_positive_rate: number;
    confusion_matrix: { tn: number; fp: number; fn: number; tp: number };
    cross_validation?: {
      cv_folds?: number;
      cv_roc_auc_mean?: number;
      cv_roc_auc_std?: number;
    };
  };
  live_metrics: {
    inference_p50_ms: number;
    inference_p99_ms: number;
    samples_scored: number;
    ml_blocked_total: number;
  };
  feature_importances: Record<string, number>;
  score_distribution: { range: string; count: number }[];
  recent_classifications: GatewayEvent[];
}

export interface PipelineCheckpointInfo {
  file: string;
  input_path: string;
  output_path: string;
  log_type: string;
  chunk_size: number;
  chunks_processed: number;
  total_rows: number;
  input_offset: number;
  output_offset: number;
  last_lsn: number;
  status: string;
  wal_active: boolean;
  tracked_ips: number;
}

export interface RecentLogsResponse {
  redis_connected: boolean;
  count: number;
  events: GatewayEvent[];
  batch_pipeline: {
    parser_module: string;
    chunk_size: number;
    ip_state_lru_capacity: number;
    durability: string;
    checkpoints: PipelineCheckpointInfo[];
  };
}

export interface GatewaySettings {
  rate_limit_max_requests: number;
  rate_limit_window_seconds: number;
  ml_enabled: boolean;
  ml_threshold: number;
  ml_block_ttl_seconds: number;
  ml_min_requests_for_block: number;
  upstream_base_url?: string;
  proxy_route?: string;
  admin_auth_required?: boolean;
  model_path: string;
  model_loaded: boolean;
  num_features: number;
}

export const api = {
  getHealth: () => apiFetch<HealthResponse>("/health"),
  getStats: (range: TimeRange) => apiFetch<StatsResponse>(`/api/stats?range=${range}`),
  getBlocklist: () => apiFetch<BlocklistResponse>("/api/blocklist"),
  addBlock: (ip: string, ttl_seconds: number, reason: string) =>
    apiFetch<{ blocked: boolean; identifier: string }>("/api/blocklist", {
      method: "POST",
      body: JSON.stringify({ ip, ttl_seconds, reason }),
    }),
  unblockIp: (identifier: string) =>
    apiFetch<{ unblocked: boolean; identifier: string }>(
      `/api/blocklist/${encodeURIComponent(identifier)}`,
      { method: "DELETE" },
    ),
  flushBlocklist: () =>
    apiFetch<{ flushed: boolean; removed_count: number }>("/api/blocklist", {
      method: "DELETE",
    }),
  getMlTelemetry: () => apiFetch<MlTelemetryResponse>("/api/ml/telemetry"),
  getRecentLogs: (limit = 100, status: string = "all") =>
    apiFetch<RecentLogsResponse>(`/api/logs/recent?limit=${limit}&status=${status}`),
  getSettings: () => apiFetch<GatewaySettings>("/api/settings"),
  updateSettings: (patch: Partial<GatewaySettings>) =>
    apiFetch<GatewaySettings & { updated: boolean }>("/api/settings", {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),
  resetSettings: () =>
    apiFetch<GatewaySettings & { reset: boolean }>("/api/settings/reset", {
      method: "POST",
    }),
  simulateTraffic: async (
    mode: "normal" | "rate_limit" | "bot_burst",
  ): Promise<{ sent: number; ok: number; limited: number; blocked: number; label: string }> => {
    const suffix = Math.floor(10 + Math.random() * 230);
    if (mode === "normal") {
      const demoKey = `demo-client-${suffix}`;
      const results = await Promise.all(
        Array.from({ length: 10 }, () =>
          fetch(`${API_BASE}/api/v1/ping`, {
            headers: { "X-API-Key": demoKey },
          }).then((r) => r.status),
        ),
      );
      return {
        sent: results.length,
        ok: results.filter((s) => s === 200).length,
        limited: results.filter((s) => s === 429).length,
        blocked: results.filter((s) => s === 403).length,
        label: `key:${demoKey}`,
      };
    }

    if (mode === "rate_limit") {
      let maxReq = 100;
      try {
        const cfg = await apiFetch<GatewaySettings>("/api/settings");
        maxReq = cfg.rate_limit_max_requests;
      } catch {
        // fallback to default 100
      }
      if (maxReq > 250) {
        throw new Error(
          `Current Max Requests (${maxReq}) > 250; lower limit in Settings or run k6 / benchmark_gateway.py.`,
        );
      }
      const burstKey = `demo-quota-${suffix}`;
      const totalToSend = maxReq + 5;
      const results: number[] = [];
      for (let i = 0; i < totalToSend; i += 25) {
        const batchCount = Math.min(25, totalToSend - i);
        const batch = await Promise.all(
          Array.from({ length: batchCount }, () =>
            fetch(`${API_BASE}/api/v1/ping`, {
              headers: { "X-API-Key": burstKey },
            }).then((r) => r.status),
          ),
        );
        results.push(...batch);
      }
      return {
        sent: results.length,
        ok: results.filter((s) => s === 200).length,
        limited: results.filter((s) => s === 429).length,
        blocked: results.filter((s) => s === 403).length,
        label: `key:${burstKey}`,
      };
    }

    const probeIp = `198.51.100.${suffix}`;
    const paths = [
      `/api/v1/probe-${suffix}-wp-login.php`,
      `/api/v1/probe-${suffix}-config.json`,
      `/api/v1/probe-${suffix}-admin.bak`,
      `/api/v1/probe-${suffix}-secrets.yml`,
      `/api/v1/probe-${suffix}-graphql-introspect`,
      `/api/v1/probe-${suffix}-debug-env`,
      `/api/v1/probe-${suffix}-backup.sql`,
      `/api/v1/probe-${suffix}-verify`,
    ];
    const results: number[] = [];
    for (const p of paths) {
      const r = await fetch(`${API_BASE}${p}`, {
        headers: { "X-Forwarded-For": probeIp },
      });
      results.push(r.status);
    }
    return {
      sent: results.length,
      ok: results.filter((s) => s === 200).length,
      limited: results.filter((s) => s === 429).length,
      blocked: results.filter((s) => s === 403).length,
      label: `ip:${probeIp}`,
    };
  },
};

export function formatTtl(seconds: number): string {
  if (seconds <= 0) return "0s";
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return m > 0 ? `${m}m ${s}s` : `${s}s`;
}

const IST_FORMATTER = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});

export function formatTimeIst(tsSec?: number): string {
  if (!tsSec) return "—";
  return IST_FORMATTER.format(new Date(tsSec * 1000));
}


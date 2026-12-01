import { useState } from "react";
import { formatTimeUtc, type MlTelemetryResponse } from "@/lib/api";

interface MlTelemetryPageProps {
  data: MlTelemetryResponse | null;
}

export function MlTelemetryPage({ data }: MlTelemetryPageProps) {
  const [verdictFilter, setVerdictFilter] = useState<"all" | "blocked" | "allowed">("all");

  const offline = data?.offline_evaluation;
  const live = data?.live_metrics;
  const dist = data?.score_distribution ?? [];
  const maxDist = Math.max(1, ...dist.map((b) => b.count));
  const features = Object.entries(data?.feature_importances ?? {});

  const rows = (data?.recent_classifications ?? []).filter((ev) => {
    if (verdictFilter === "all") return true;
    return ev.verdict === verdictFilter;
  });

  return (
    <div className="mx-auto max-w-[1440px] space-y-6 px-6 py-6 pb-28">
      {/* KPI Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-lg border border-[#232624] bg-[#141715] p-4">
          <div className="flex items-center justify-between text-xs text-[#9E9E97]">
            <span>Model Precision</span>
            <span className="font-mono text-[#8FA895]">
              ROC-AUC {(offline?.roc_auc ?? 0).toFixed(3)}
            </span>
          </div>
          <div className="mt-2 font-mono text-3xl font-semibold tabular-nums text-[#8FA895]">
            {offline ? `${(offline.precision * 100).toFixed(2)}%` : "—"}
          </div>
        </div>

        <div className="rounded-lg border border-[#232624] bg-[#141715] p-4">
          <div className="text-xs text-[#9E9E97]">False Positive Rate (Holdout)</div>
          <div className="mt-2 font-mono text-3xl font-semibold tabular-nums text-[#F2F1EC]">
            {offline ? `${(offline.false_positive_rate * 100).toFixed(3)}%` : "—"}
          </div>
        </div>

        <div className="rounded-lg border border-[#232624] bg-[#141715] p-4">
          <div className="flex items-center justify-between text-xs text-[#9E9E97]">
            <span>Inference p99</span>
            <span className="font-mono text-[#9E9E97]">
              p50 {(live?.inference_p50_ms ?? 0).toFixed(2)}ms
            </span>
          </div>
          <div className="mt-2 font-mono text-3xl font-semibold tabular-nums text-[#F2F1EC]">
            {(live?.inference_p99_ms ?? 0).toFixed(2)} ms
          </div>
        </div>

        <div className="rounded-lg border border-[#232624] bg-[#141715] p-4">
          <div className="text-xs text-[#9E9E97]">Bot Detections (Redis)</div>
          <div className="mt-2 font-mono text-3xl font-semibold tabular-nums text-[#E07A5F]">
            {(live?.ml_blocked_total ?? 0).toLocaleString()}
          </div>
        </div>
      </div>

      {/* Distribution + Feature Gain Weights */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <div className="rounded-lg border border-[#232624] bg-[#141715] p-5 lg:col-span-5">
          <h2 className="font-headline text-base font-semibold text-[#F2F1EC]">
            Bot Confidence Score Distribution
          </h2>
          <p className="mt-1 text-xs text-[#9E9E97]">
            Live scored requests ({live?.samples_scored ?? 0} samples) vs. threshold{" "}
            <span className="font-mono text-[#E07A5F]">
              {data?.ml_model?.threshold ?? 0.7558}
            </span>
          </p>

          <div className="mt-6 flex h-52 items-end gap-3 rounded border border-[#232624] bg-[#0E100F] p-4">
            {dist.map((bucket, idx) => {
              const hPct = Math.max(bucket.count > 0 ? 10 : 4, (bucket.count / maxDist) * 100);
              const isHighRisk = idx >= 3;
              return (
                <div key={bucket.range} className="flex h-full flex-1 flex-col items-center justify-end gap-2">
                  <span className="font-mono text-[11px] tabular-nums text-[#9E9E97]">
                    {bucket.count}
                  </span>
                  <div
                    className={`w-full rounded-t-sm transition-all ${
                      isHighRisk ? "bg-[#E07A5F]" : "bg-[#8FA895]"
                    }`}
                    style={{ height: `${hPct}%` }}
                  />
                  <span className="font-mono text-[10px] text-[#9E9E97]">{bucket.range}</span>
                </div>
              );
            })}
          </div>

          {offline?.confusion_matrix && (
            <div className="mt-4 grid grid-cols-4 gap-2 border-t border-[#232624] pt-4 font-mono text-xs">
              <div className="rounded bg-[#0E100F] p-2 text-center">
                <div className="text-[10px] text-[#9E9E97]">TN</div>
                <div className="tabular-nums text-[#8FA895]">{offline.confusion_matrix.tn}</div>
              </div>
              <div className="rounded bg-[#0E100F] p-2 text-center">
                <div className="text-[10px] text-[#9E9E97]">FP</div>
                <div className="tabular-nums text-[#D9A760]">{offline.confusion_matrix.fp}</div>
              </div>
              <div className="rounded bg-[#0E100F] p-2 text-center">
                <div className="text-[10px] text-[#9E9E97]">FN</div>
                <div className="tabular-nums text-[#D46A6A]">{offline.confusion_matrix.fn}</div>
              </div>
              <div className="rounded bg-[#0E100F] p-2 text-center">
                <div className="text-[10px] text-[#9E9E97]">TP</div>
                <div className="tabular-nums text-[#8FA895]">{offline.confusion_matrix.tp}</div>
              </div>
            </div>
          )}
        </div>

        <div className="rounded-lg border border-[#232624] bg-[#141715] p-5 lg:col-span-7">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="font-headline text-base font-semibold text-[#F2F1EC]">
                XGBoost Feature Gain Weights (14 Behavioral Features)
              </h2>
              <p className="mt-1 text-xs text-[#9E9E97]">
                Regularized L1/L2 model trained on IP-disjoint 5-fold StratifiedGroupKFold
              </p>
            </div>
            <span className="rounded border border-[#232624] bg-[#0E100F] px-2.5 py-1 font-mono text-xs text-[#8FA895]">
              {data?.ml_model?.model_type ?? "XGBClassifier"}
            </span>
          </div>

          <div className="mt-4 grid grid-cols-1 gap-x-6 gap-y-2.5 sm:grid-cols-2">
            {features.map(([fname, weight]) => {
              const pct = weight * 100;
              return (
                <div key={fname}>
                  <div className="mb-1 flex items-center justify-between font-mono text-xs">
                    <span className="text-[#F2F1EC]">{fname}</span>
                    <span className="tabular-nums text-[#9E9E97]">{pct.toFixed(2)}%</span>
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#0E100F]">
                    <div
                      className="h-full rounded-full bg-[#8FA895]"
                      style={{ width: `${Math.min(100, Math.max(1.5, pct))}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* Recent ML Classifications */}
      <div className="rounded-lg border border-[#232624] bg-[#141715]">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#232624] px-5 py-4">
          <h2 className="font-headline text-base font-semibold text-[#F2F1EC]">
            Recent Live ML Classifications
          </h2>
          <div className="flex items-center gap-1.5">
            {(
              [
                ["all", "All"],
                ["blocked", "403 Blocked"],
                ["allowed", "200 Benign"],
              ] as const
            ).map(([k, label]) => (
              <button
                key={k}
                type="button"
                onClick={() => setVerdictFilter(k)}
                className={`rounded-full border px-3 py-1 font-mono text-xs transition-colors ${
                  verdictFilter === k
                    ? "border-[#8FA895]/50 bg-[#0E100F] text-[#F2F1EC]"
                    : "border-[#232624] text-[#9E9E97] hover:text-[#F2F1EC]"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-[#232624] bg-[#0E100F]/60 font-mono text-xs text-[#9E9E97]">
                <th className="px-5 py-3 font-medium">Timestamp (UTC)</th>
                <th className="px-4 py-3 font-medium">Client Identifier</th>
                <th className="px-4 py-3 font-medium">Endpoint</th>
                <th className="px-4 py-3 font-medium">Score</th>
                <th className="px-4 py-3 font-medium">Top Signal</th>
                <th className="px-4 py-3 font-medium">Latency</th>
                <th className="px-5 py-3 text-right font-medium">Verdict</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#232624] text-sm">
              {rows.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-5 py-8 text-center font-mono text-xs text-[#9E9E97]">
                    No live ML classifications recorded yet. Send traffic to `/api/v1/*` to observe scoring.
                  </td>
                </tr>
              ) : (
                rows.map((ev, i) => (
                  <tr key={`${ev.timestamp}-${i}`} className="hover:bg-[#1A1E1B]">
                    <td className="px-5 py-3 font-mono text-xs tabular-nums text-[#9E9E97]">
                      {formatTimeUtc(ev.timestamp)}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-[#F2F1EC]">
                      {ev.identifier}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-[#9E9E97]">
                      {ev.method} {ev.path}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs tabular-nums text-[#F2F1EC]">
                      {ev.ml_score !== null ? ev.ml_score.toFixed(4) : "—"}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-[#8FA895]">
                      {ev.top_signal}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs tabular-nums text-[#9E9E97]">
                      {ev.latency_ms.toFixed(2)} ms
                    </td>
                    <td className="px-5 py-3 text-right font-mono text-xs">
                      <span
                        className={`rounded px-2 py-0.5 text-[11px] ${
                          ev.verdict === "blocked"
                            ? "bg-[#D46A6A]/15 text-[#D46A6A]"
                            : "bg-[#8FA895]/15 text-[#8FA895]"
                        }`}
                      >
                        {ev.verdict === "blocked" ? "403 Blocked" : "Allowed"}
                      </span>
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


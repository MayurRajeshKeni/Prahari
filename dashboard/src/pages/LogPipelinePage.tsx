import { useState } from "react";
import { formatTimeIst, type RecentLogsResponse } from "@/lib/api";

interface LogPipelinePageProps {
  data: RecentLogsResponse | null;
  statusFilter: "all" | "200" | "429" | "403";
  onStatusFilterChange: (next: "all" | "200" | "429" | "403") => void;
}

export function LogPipelinePage({
  data,
  statusFilter,
  onStatusFilterChange,
}: LogPipelinePageProps) {
  const [searchText, setSearchText] = useState("");
  const batch = data?.batch_pipeline;
  const checkpoints = batch?.checkpoints ?? [];
  const totalParsedRows = checkpoints.reduce((acc, c) => acc + c.total_rows, 0);

  const events = (data?.events ?? []).filter((ev) => {
    if (!searchText.trim()) return true;
    const q = searchText.toLowerCase();
    return (
      ev.identifier.toLowerCase().includes(q) ||
      ev.path.toLowerCase().includes(q) ||
      ev.top_signal.toLowerCase().includes(q)
    );
  });

  return (
    <div className="mx-auto max-w-[1440px] space-y-6 px-6 py-6 pb-28">
      {/* Real Log Pipeline Metrics (Audited — zero Kafka/ClickHouse/S3 placeholders) */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-lg border border-[#232624] bg-[#141715] p-4">
          <div className="text-xs text-[#9E9E97]">Live Gateway Events</div>
          <div className="mt-2 font-mono text-3xl font-semibold tabular-nums text-[#F2F1EC]">
            {data?.count ?? 0}
          </div>
          <div className="mt-1 font-mono text-[11px] text-[#9E9E97]">
            Redis ring buffer (max 500)
          </div>
        </div>

        <div className="rounded-lg border border-[#232624] bg-[#141715] p-4">
          <div className="text-xs text-[#9E9E97]">Streaming Chunk Size</div>
          <div className="mt-2 font-mono text-3xl font-semibold tabular-nums text-[#8FA895]">
            {(batch?.chunk_size ?? 10000).toLocaleString()}
          </div>
          <div className="mt-1 font-mono text-[11px] text-[#9E9E97]">
            lines / batch (O(1) memory)
          </div>
        </div>

        <div className="rounded-lg border border-[#232624] bg-[#141715] p-4">
          <div className="text-xs text-[#9E9E97]">LRU IP Tracker Capacity</div>
          <div className="mt-2 font-mono text-3xl font-semibold tabular-nums text-[#F2F1EC]">
            {(batch?.ip_state_lru_capacity ?? 10000).toLocaleString()}
          </div>
          <div className="mt-1 font-mono text-[11px] text-[#9E9E97]">
            Cross-chunk stateful tracking
          </div>
        </div>

        <div className="rounded-lg border border-[#232624] bg-[#141715] p-4">
          <div className="text-xs text-[#9E9E97]">Checkpointed Training Rows</div>
          <div className="mt-2 font-mono text-3xl font-semibold tabular-nums text-[#E07A5F]">
            {totalParsedRows.toLocaleString()}
          </div>
          <div className="mt-1 font-mono text-[11px] text-[#9E9E97]">
            {checkpoints.length} durable checkpoint(s)
          </div>
        </div>
      </div>

      {/* Offline Batch Pipeline Durability Status */}
      <div className="rounded-lg border border-[#232624] bg-[#141715] p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="font-headline text-base font-semibold text-[#F2F1EC]">
              Batch Log Ingestion & WAL Checkpoints
            </h2>
            <p className="mt-0.5 font-mono text-xs text-[#9E9E97]">
              {batch?.parser_module ?? "data_pipeline/log_parser.py"} ·{" "}
              {batch?.durability ?? "Immediate-Update WAL + Atomic Checkpoints"}
            </p>
          </div>
          <span className="rounded border border-[#8FA895]/30 bg-[#8FA895]/10 px-2.5 py-1 font-mono text-xs text-[#8FA895]">
            {data?.redis_connected ? "Live Stream Active" : "Redis Offline"}
          </span>
        </div>

        {checkpoints.length === 0 ? (
          <div className="mt-4 rounded border border-dashed border-[#232624] bg-[#0E100F] p-4 font-mono text-xs text-[#9E9E97]">
            No active checkpoint files in <code className="text-[#F2F1EC]">data/*.ckpt.json</code> yet. Run{" "}
            <code className="text-[#8FA895]">
              python data_pipeline/log_parser.py data/raw/Apache/access.log data/processed_access.csv --type apache_access
            </code>{" "}
            to generate durable checkpoints.
          </div>
        ) : (
          <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2">
            {checkpoints.map((ckpt) => (
              <div
                key={ckpt.file}
                className="rounded-md border border-[#232624] bg-[#0E100F] p-4 font-mono text-xs"
              >
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-[#F2F1EC]">{ckpt.file}</span>
                  <span
                    className={`rounded px-2 py-0.5 text-[11px] ${
                      ckpt.status === "completed"
                        ? "bg-[#8FA895]/15 text-[#8FA895]"
                        : "bg-[#D9A760]/15 text-[#D9A760]"
                    }`}
                  >
                    {ckpt.status}
                  </span>
                </div>
                <div className="mt-2 grid grid-cols-2 gap-2 text-[#9E9E97]">
                  <div>Format: <span className="text-[#F2F1EC]">{ckpt.log_type}</span></div>
                  <div>LSN: <span className="tabular-nums text-[#F2F1EC]">{ckpt.last_lsn}</span></div>
                  <div>Rows: <span className="tabular-nums text-[#F2F1EC]">{ckpt.total_rows.toLocaleString()}</span></div>
                  <div>Chunks: <span className="tabular-nums text-[#F2F1EC]">{ckpt.chunks_processed}</span></div>
                  <div>Byte Offset: <span className="tabular-nums text-[#F2F1EC]">{ckpt.input_offset.toLocaleString()}</span></div>
                  <div>WAL Active: <span className={ckpt.wal_active ? "text-[#D9A760]" : "text-[#8FA895]"}>{ckpt.wal_active ? "Yes" : "Clean (truncated)"}</span></div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Live Structured Gateway Event Stream */}
      <div className="rounded-lg border border-[#232624] bg-[#141715]">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#232624] px-5 py-4">
          <h2 className="font-headline text-base font-semibold text-[#F2F1EC]">
            Structured Gateway Event Stream
          </h2>

          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              placeholder="Filter IP, path, signal..."
              value={searchText}
              onChange={(e) => setSearchText(e.target.value)}
              className="w-48 rounded-md border border-[#232624] bg-[#0E100F] px-3 py-1 font-mono text-xs text-[#F2F1EC] placeholder:text-[#9E9E97]/50 focus:border-[#8FA895] focus:outline-none"
            />
            {(["all", "200", "429", "403"] as const).map((st) => (
              <button
                key={st}
                type="button"
                onClick={() => onStatusFilterChange(st)}
                className={`rounded-full border px-3 py-1 font-mono text-xs transition-colors ${
                  statusFilter === st
                    ? "border-[#8FA895]/50 bg-[#0E100F] text-[#F2F1EC]"
                    : "border-[#232624] text-[#9E9E97] hover:text-[#F2F1EC]"
                }`}
              >
                {st === "all" ? "All" : st}
              </button>
            ))}
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-[#232624] bg-[#0E100F]/60 font-mono text-xs text-[#9E9E97]">
                <th className="px-5 py-3 font-medium">Timestamp (IST)</th>
                <th className="px-4 py-3 font-medium">Status</th>
                <th className="px-4 py-3 font-medium">Method & Path</th>
                <th className="px-4 py-3 font-medium">Client Identifier</th>
                <th className="px-4 py-3 font-medium">Latency</th>
                <th className="px-4 py-3 font-medium">ML Score</th>
                <th className="px-5 py-3 text-right font-medium">Signal</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#232624] text-sm">
              {events.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-5 py-8 text-center font-mono text-xs text-[#9E9E97]">
                    No gateway events matching the active filter.
                  </td>
                </tr>
              ) : (
                events.map((ev, idx) => (
                  <tr key={`${ev.timestamp}-${idx}`} className="hover:bg-[#1A1E1B]">
                    <td className="px-5 py-2.5 font-mono text-xs tabular-nums text-[#9E9E97]">
                      {formatTimeIst(ev.timestamp)}
                    </td>
                    <td className="px-4 py-2.5 font-mono text-xs tabular-nums">
                      <span
                        className={`rounded px-2 py-0.5 text-[11px] ${
                          ev.status === 403
                            ? "bg-[#D46A6A]/15 text-[#D46A6A]"
                            : ev.status === 429
                              ? "bg-[#D9A760]/15 text-[#D9A760]"
                              : ev.status >= 400
                                ? "bg-[#E07A5F]/15 text-[#E07A5F]"
                                : "bg-[#8FA895]/15 text-[#8FA895]"
                        }`}
                      >
                        {ev.status}
                      </span>
                    </td>
                    <td className="px-4 py-2.5 font-mono text-xs text-[#F2F1EC]">
                      {ev.method} {ev.path}
                    </td>
                    <td className="px-4 py-2.5 font-mono text-xs text-[#9E9E97]">
                      {ev.identifier}
                    </td>
                    <td className="px-4 py-2.5 font-mono text-xs tabular-nums text-[#9E9E97]">
                      {ev.latency_ms.toFixed(2)} ms
                    </td>
                    <td className="px-4 py-2.5 font-mono text-xs tabular-nums text-[#F2F1EC]">
                      {ev.ml_score !== null ? ev.ml_score.toFixed(4) : "—"}
                    </td>
                    <td className="px-5 py-2.5 text-right font-mono text-xs text-[#8FA895]">
                      {ev.top_signal}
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


import { useState, type FormEvent } from "react";
import { Plus, Trash2 } from "lucide-react";
import {
  formatTimeUtc,
  formatTtl,
  type BlocklistResponse,
} from "@/lib/api";

interface BlocklistPageProps {
  data: BlocklistResponse | null;
  onAddBlock: (ip: string, ttlSeconds: number, reason: string) => Promise<void>;
  onUnblock: (identifier: string) => Promise<void>;
  onBulkUnblock: (identifiers: string[]) => Promise<void>;
}

export function BlocklistPage({
  data,
  onAddBlock,
  onUnblock,
  onBulkUnblock,
}: BlocklistPageProps) {
  const [ipInput, setIpInput] = useState("");
  const [reasonInput, setReasonInput] = useState("manual_admin_block");
  const [ttlInput, setTtlInput] = useState("300");
  const [sourceFilter, setSourceFilter] = useState<"all" | "ml_auto" | "tier1_probe" | "manual">("all");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [submitting, setSubmitting] = useState(false);
  const [feedback, setFeedback] = useState<{ type: "ok" | "err"; msg: string } | null>(null);

  const entries = data?.entries ?? [];
  const filtered = entries.filter((e) => {
    if (sourceFilter === "all") return true;
    return e.source === sourceFilter;
  });

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ipInput.trim()) return;
    setSubmitting(true);
    setFeedback(null);
    try {
      const ttl = Math.max(1, Number.parseInt(ttlInput, 10) || 300);
      await onAddBlock(ipInput.trim(), ttl, reasonInput.trim() || "manual_admin_block");
      setFeedback({ type: "ok", msg: `Blocked ${ipInput.trim()} for ${ttl}s in Redis.` });
      setIpInput("");
    } catch (err) {
      setFeedback({
        type: "err",
        msg: err instanceof Error ? err.message : "Failed to block identifier",
      });
    } finally {
      setSubmitting(false);
    }
  };

  const toggleSelect = (id: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const toggleAll = () => {
    if (selected.size === filtered.length && filtered.length > 0) {
      setSelected(new Set());
    } else {
      setSelected(new Set(filtered.map((e) => e.identifier)));
    }
  };

  const handleBulkUnblock = async () => {
    if (selected.size === 0) return;
    setSubmitting(true);
    try {
      await onBulkUnblock(Array.from(selected));
      setSelected(new Set());
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="mx-auto max-w-[1440px] space-y-6 px-6 py-6 pb-28">
      {/* KPI Strip */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <div className="rounded-lg border border-[#232624] bg-[#141715] p-4">
          <div className="text-xs font-medium text-[#9E9E97]">Active Blocked Identifiers</div>
          <div className="mt-2 font-mono text-3xl font-semibold tabular-nums text-[#E07A5F]">
            {data?.count ?? 0}
          </div>
        </div>
        <div className="rounded-lg border border-[#232624] bg-[#141715] p-4">
          <div className="text-xs font-medium text-[#9E9E97]">Redis Memory Usage</div>
          <div className="mt-2 font-mono text-3xl font-semibold tabular-nums text-[#F2F1EC]">
            {data?.redis_memory?.used_memory_human ?? "N/A"}
          </div>
        </div>
        <div className="rounded-lg border border-[#232624] bg-[#141715] p-4">
          <div className="text-xs font-medium text-[#9E9E97]">Total 403 Mitigations</div>
          <div className="mt-2 font-mono text-3xl font-semibold tabular-nums text-[#8FA895]">
            {(data?.counters?.ml_blocked ?? 0).toLocaleString()}
          </div>
        </div>
      </div>

      {/* Manual Block Form */}
      <form
        onSubmit={handleSubmit}
        className="rounded-lg border border-[#232624] bg-[#141715] p-5"
      >
        <div className="mb-4">
          <h2 className="font-headline text-base font-semibold text-[#F2F1EC]">
            Manual Redis Block Rule
          </h2>
          <p className="text-xs text-[#9E9E97]">
            Adds an exact identifier (<code className="font-mono text-[#F2F1EC]">ip:&lt;addr&gt;</code> or <code className="font-mono text-[#F2F1EC]">key:&lt;token&gt;</code>) directly to <code className="font-mono text-[#F2F1EC]">blocklist:*</code> with TTL.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-12">
          <div className="md:col-span-4">
            <label
              htmlFor="manual-ip"
              className="mb-1 block text-xs font-medium text-[#9E9E97]"
            >
              Client IP or Identifier
            </label>
            <input
              id="manual-ip"
              type="text"
              required
              placeholder="203.0.113.50 or key:abc"
              value={ipInput}
              onChange={(e) => setIpInput(e.target.value)}
              className="w-full rounded-md border border-[#232624] bg-[#0E100F] px-3 py-2 font-mono text-xs text-[#F2F1EC] placeholder:text-[#9E9E97]/50 focus:border-[#E07A5F] focus:outline-none"
            />
          </div>

          <div className="md:col-span-4">
            <label
              htmlFor="manual-reason"
              className="mb-1 block text-xs font-medium text-[#9E9E97]"
            >
              Mitigation Reason
            </label>
            <input
              id="manual-reason"
              type="text"
              value={reasonInput}
              onChange={(e) => setReasonInput(e.target.value)}
              className="w-full rounded-md border border-[#232624] bg-[#0E100F] px-3 py-2 font-mono text-xs text-[#F2F1EC] focus:border-[#E07A5F] focus:outline-none"
            />
          </div>

          <div className="md:col-span-2">
            <label
              htmlFor="manual-ttl"
              className="mb-1 block text-xs font-medium text-[#9E9E97]"
            >
              Redis TTL (sec)
            </label>
            <input
              id="manual-ttl"
              type="number"
              min={1}
              max={604800}
              value={ttlInput}
              onChange={(e) => setTtlInput(e.target.value)}
              className="w-full rounded-md border border-[#232624] bg-[#0E100F] px-3 py-2 font-mono text-xs tabular-nums text-[#F2F1EC] focus:border-[#E07A5F] focus:outline-none"
            />
          </div>

          <div className="flex items-end md:col-span-2">
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-md bg-[#E07A5F] px-4 py-2 text-xs font-semibold text-[#0E100F] transition-opacity hover:opacity-90 disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>Block IP</span>
            </button>
          </div>
        </div>

        {feedback && (
          <p
            className={`mt-3 font-mono text-xs ${
              feedback.type === "ok" ? "text-[#8FA895]" : "text-[#D46A6A]"
            }`}
          >
            {feedback.msg}
          </p>
        )}
      </form>

      {/* Active Redis Keyspace Table */}
      <div className="rounded-lg border border-[#232624] bg-[#141715]">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#232624] px-5 py-4">
          <div className="flex items-center gap-3">
            <h2 className="font-headline text-base font-semibold text-[#F2F1EC]">
              Active Redis Keyspace Entries
            </h2>
            {selected.size > 0 && (
              <button
                type="button"
                disabled={submitting}
                onClick={handleBulkUnblock}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#E07A5F]/50 bg-[#E07A5F]/10 px-3 py-1 text-xs font-medium text-[#E07A5F] hover:bg-[#E07A5F]/20"
              >
                <Trash2 className="h-3 w-3" />
                <span>Unblock Selected ({selected.size})</span>
              </button>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            {(
              [
                ["all", "All"],
                ["ml_auto", "ML Auto"],
                ["tier1_probe", "Tier 1 Probe"],
                ["manual", "Manual"],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                onClick={() => setSourceFilter(key)}
                className={`rounded-full border px-3 py-1 font-mono text-xs transition-colors ${
                  sourceFilter === key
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
                <th className="w-10 px-5 py-3">
                  <input
                    type="checkbox"
                    aria-label="Select all entries"
                    checked={filtered.length > 0 && selected.size === filtered.length}
                    onChange={toggleAll}
                    className="accent-[#8FA895]"
                  />
                </th>
                <th className="px-4 py-3 font-medium">Client Identifier</th>
                <th className="px-4 py-3 font-medium">Source</th>
                <th className="px-4 py-3 font-medium">Trigger Reason</th>
                <th className="px-4 py-3 font-medium">Score</th>
                <th className="px-4 py-3 font-medium">TTL Remaining</th>
                <th className="px-4 py-3 font-medium">Created (UTC)</th>
                <th className="px-5 py-3 text-right font-medium">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#232624] text-sm">
              {filtered.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-5 py-8 text-center font-mono text-xs text-[#9E9E97]">
                    No matching entries in Redis blocklist.
                  </td>
                </tr>
              ) : (
                filtered.map((entry) => (
                  <tr
                    key={entry.identifier}
                    className="transition-colors hover:bg-[#1A1E1B]"
                  >
                    <td className="px-5 py-3">
                      <input
                        type="checkbox"
                        aria-label={`Select ${entry.identifier}`}
                        checked={selected.has(entry.identifier)}
                        onChange={() => toggleSelect(entry.identifier)}
                        className="accent-[#8FA895]"
                      />
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-[#F2F1EC] tabular-nums">
                      {entry.identifier}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs">
                      <span
                        className={`rounded px-2 py-0.5 text-[11px] ${
                          entry.source === "manual"
                            ? "bg-[#D9A760]/15 text-[#D9A760]"
                            : entry.source === "tier1_probe"
                              ? "bg-[#E07A5F]/15 text-[#E07A5F]"
                              : "bg-[#D46A6A]/15 text-[#D46A6A]"
                        }`}
                      >
                        {entry.source || "ml_auto"}
                      </span>
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-[#9E9E97]">
                      {entry.reason || "ml_abuse_detected"}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs tabular-nums text-[#F2F1EC]">
                      {entry.score !== undefined ? entry.score.toFixed(4) : "1.0000"}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs tabular-nums text-[#D9A760]">
                      {formatTtl(entry.ttl_seconds)}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs tabular-nums text-[#9E9E97]">
                      {formatTimeUtc(entry.blocked_at)}
                    </td>
                    <td className="px-5 py-3 text-right">
                      <button
                        type="button"
                        onClick={() => onUnblock(entry.identifier)}
                        className="rounded border border-[#232624] bg-[#0E100F] px-3 py-1 text-xs font-medium text-[#F2F1EC] transition-colors hover:border-[#8FA895] hover:text-[#8FA895]"
                      >
                        Unblock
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


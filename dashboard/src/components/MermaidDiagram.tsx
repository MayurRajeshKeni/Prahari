import { useState } from "react";
import { Check, Copy } from "lucide-react";

interface MermaidDiagramProps {
  chart: string;
}

export function MermaidDiagram({ chart }: MermaidDiagramProps) {
  const [showSource, setShowSource] = useState(false);
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(chart);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // clipboard unavailable
    }
  };

  return (
    <div className="rounded-lg border border-[#232624] bg-[#141715]">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#232624] px-5 py-3">
        <span className="font-mono text-xs text-[#9E9E97]">
          MERMAID ARCHITECTURE · DISJOINT 2-TIER PIPELINE
        </span>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void handleCopy()}
            className="inline-flex items-center gap-1.5 rounded border border-[#232624] bg-[#0E100F] px-2.5 py-1 font-mono text-[11px] text-[#9E9E97] transition-colors hover:border-[#8FA895]/50 hover:text-[#F2F1EC]"
          >
            {copied ? <Check className="h-3 w-3 text-[#8FA895]" /> : <Copy className="h-3 w-3" />}
            <span>{copied ? "Copied" : "Copy Mermaid"}</span>
          </button>
          <button
            type="button"
            onClick={() => setShowSource((v) => !v)}
            className="rounded border border-[#232624] bg-[#0E100F] px-2.5 py-1 font-mono text-[11px] text-[#9E9E97] transition-colors hover:border-[#8FA895]/50 hover:text-[#F2F1EC]"
          >
            {showSource ? "View Diagram" : "View Mermaid Source"}
          </button>
        </div>
      </div>

      {showSource ? (
        <pre className="overflow-x-auto bg-[#0E100F] p-5 font-mono text-xs leading-relaxed text-[#8FA895]">
          {chart}
        </pre>
      ) : (
        <div className="overflow-x-auto bg-[#0E100F]/70 p-6">
          <svg
            viewBox="0 0 1040 590"
            role="img"
            aria-label="Project Prahari Disjoint 2-Tier System Architecture Diagram"
            className="mx-auto h-auto w-full max-w-[1000px]"
          >
            <defs>
              <marker
                id="arrow-sage"
                viewBox="0 0 10 10"
                refX="8"
                refY="5"
                markerWidth="6"
                markerHeight="6"
                orient="auto-start-reverse"
              >
                <path d="M 0 1 L 10 5 L 0 9 z" fill="#8FA895" />
              </marker>
              <marker
                id="arrow-burnt"
                viewBox="0 0 10 10"
                refX="8"
                refY="5"
                markerWidth="6"
                markerHeight="6"
                orient="auto-start-reverse"
              >
                <path d="M 0 1 L 10 5 L 0 9 z" fill="#E07A5F" />
              </marker>
              <marker
                id="arrow-amber"
                viewBox="0 0 10 10"
                refX="8"
                refY="5"
                markerWidth="6"
                markerHeight="6"
                orient="auto-start-reverse"
              >
                <path d="M 0 1 L 10 5 L 0 9 z" fill="#D9A760" />
              </marker>
              <marker
                id="arrow-muted"
                viewBox="0 0 10 10"
                refX="8"
                refY="5"
                markerWidth="6"
                markerHeight="6"
                orient="auto-start-reverse"
              >
                <path d="M 0 1 L 10 5 L 0 9 z" fill="#9E9E97" />
              </marker>
            </defs>

            {/* Subgraph: Tier 1 */}
            <rect
              x="24"
              y="88"
              width="620"
              height="275"
              rx="10"
              fill="#141715"
              stroke="#232624"
              strokeWidth="1.5"
            />
            <text x="42" y="112" fill="#8FA895" fontSize="11" fontFamily="Source Code Pro, monospace">
              TIER 1 · SYNCHRONOUS EARLY GATE (0 MS ML LATENCY)
            </text>

            {/* Subgraph: Tier 2 */}
            <rect
              x="676"
              y="88"
              width="340"
              height="332"
              rx="10"
              fill="#141715"
              stroke="#232624"
              strokeWidth="1.5"
            />
            <text x="694" y="112" fill="#E07A5F" fontSize="11" fontFamily="Source Code Pro, monospace">
              TIER 2 · ASYNC PURE ML ENGINE
            </text>

            {/* Subgraph: Offline Pipeline */}
            <rect
              x="24"
              y="452"
              width="992"
              height="114"
              rx="10"
              fill="#141715"
              stroke="#232624"
              strokeWidth="1.5"
            />
            <text x="42" y="476" fill="#9E9E97" fontSize="11" fontFamily="Source Code Pro, monospace">
              OFFLINE DATA PIPELINE · O(1) STREAMING + DURABLE WAL
            </text>

            {/* Top Incoming Request & Gateway */}
            <rect x="44" y="18" width="210" height="44" rx="8" fill="#141715" stroke="#8FA895" strokeWidth="1.5" />
            <text x="149" y="45" textAnchor="middle" fill="#F2F1EC" fontSize="13" fontWeight="600">
              Incoming HTTP Request
            </text>

            <rect x="304" y="18" width="240" height="44" rx="8" fill="#141715" stroke="#232624" strokeWidth="1.5" />
            <text x="424" y="45" textAnchor="middle" fill="#F2F1EC" fontSize="13" fontWeight="600">
              FastAPI Gateway Middleware
            </text>

            <line x1="254" y1="40" x2="298" y2="40" stroke="#8FA895" strokeWidth="1.5" markerEnd="url(#arrow-sage)" />

            {/* Tier 1 Checks */}
            <rect x="46" y="132" width="180" height="52" rx="8" fill="#0E100F" stroke="#232624" strokeWidth="1.5" />
            <text x="136" y="154" textAnchor="middle" fill="#F2F1EC" fontSize="12" fontWeight="600">
              Redis blocklist:* ?
            </text>
            <text x="136" y="172" textAnchor="middle" fill="#9E9E97" fontSize="11" fontFamily="Source Code Pro, monospace">
              is_identifier_blocked
            </text>

            <rect x="46" y="216" width="180" height="52" rx="8" fill="#0E100F" stroke="#232624" strokeWidth="1.5" />
            <text x="136" y="238" textAnchor="middle" fill="#F2F1EC" fontSize="12" fontWeight="600">
              Lua ZSET Quota Valid?
            </text>
            <text x="136" y="256" textAnchor="middle" fill="#9E9E97" fontSize="11" fontFamily="Source Code Pro, monospace">
              rate_limit.lua EVALSHA
            </text>

            <rect x="46" y="298" width="180" height="52" rx="8" fill="#0E100F" stroke="#232624" strokeWidth="1.5" />
            <text x="136" y="320" textAnchor="middle" fill="#F2F1EC" fontSize="12" fontWeight="600">
              Stateless Bot Probe?
            </text>
            <text x="136" y="338" textAnchor="middle" fill="#9E9E97" fontSize="11" fontFamily="Source Code Pro, monospace">
              /.env · wp-login.php
            </text>

            {/* Gateway -> Tier 1 */}
            <path d="M 424 62 L 424 76 L 136 76 L 136 126" fill="none" stroke="#8FA895" strokeWidth="1.5" markerEnd="url(#arrow-sage)" />
            <line x1="136" y1="184" x2="136" y2="210" stroke="#8FA895" strokeWidth="1.5" markerEnd="url(#arrow-sage)" />
            <text x="144" y="201" fill="#9E9E97" fontSize="10" fontFamily="Source Code Pro, monospace">No</text>
            <line x1="136" y1="268" x2="136" y2="292" stroke="#8FA895" strokeWidth="1.5" markerEnd="url(#arrow-sage)" />
            <text x="144" y="284" fill="#9E9E97" fontSize="10" fontFamily="Source Code Pro, monospace">Yes</text>

            {/* Tier 1 Rejections */}
            <rect x="284" y="136" width="176" height="44" rx="8" fill="#2A1215" stroke="#D46A6A" strokeWidth="1.5" />
            <text x="372" y="163" textAnchor="middle" fill="#D46A6A" fontSize="12" fontWeight="600" fontFamily="Source Code Pro, monospace">
              HTTP 403 Forbidden
            </text>

            <rect x="284" y="220" width="176" height="44" rx="8" fill="#2A2012" stroke="#D9A760" strokeWidth="1.5" />
            <text x="372" y="247" textAnchor="middle" fill="#D9A760" fontSize="12" fontWeight="600" fontFamily="Source Code Pro, monospace">
              HTTP 429 Throttled
            </text>

            <rect x="284" y="302" width="194" height="44" rx="8" fill="#2A1612" stroke="#E07A5F" strokeWidth="1.5" />
            <text x="381" y="321" textAnchor="middle" fill="#E07A5F" fontSize="11.5" fontWeight="600">
              Write blocklist:* &amp; 403
            </text>
            <text x="381" y="336" textAnchor="middle" fill="#9E9E97" fontSize="10" fontFamily="Source Code Pro, monospace">
              Blocked on Req #1
            </text>

            <line x1="226" y1="158" x2="278" y2="158" stroke="#E07A5F" strokeWidth="1.5" markerEnd="url(#arrow-burnt)" />
            <text x="242" y="150" fill="#E07A5F" fontSize="10" fontFamily="Source Code Pro, monospace">Yes</text>

            <line x1="226" y1="242" x2="278" y2="242" stroke="#D9A760" strokeWidth="1.5" markerEnd="url(#arrow-amber)" />
            <text x="242" y="234" fill="#D9A760" fontSize="10" fontFamily="Source Code Pro, monospace">No</text>

            <line x1="226" y1="324" x2="278" y2="324" stroke="#E07A5F" strokeWidth="1.5" markerEnd="url(#arrow-burnt)" />
            <text x="242" y="316" fill="#E07A5F" fontSize="10" fontFamily="Source Code Pro, monospace">Yes</text>

            {/* Upstream Response */}
            <rect x="330" y="380" width="290" height="48" rx="8" fill="#132119" stroke="#8FA895" strokeWidth="1.5" />
            <text x="475" y="401" textAnchor="middle" fill="#F2F1EC" fontSize="12.5" fontWeight="600">
              Proxy to Upstream Route
            </text>
            <text x="475" y="418" textAnchor="middle" fill="#8FA895" fontSize="11" fontFamily="Source Code Pro, monospace">
              Immediate HTTP 200 Response
            </text>

            <path d="M 136 350 L 136 404 L 324 404" fill="none" stroke="#8FA895" strokeWidth="1.5" markerEnd="url(#arrow-sage)" />
            <text x="206" y="396" fill="#8FA895" fontSize="10" fontFamily="Source Code Pro, monospace">No (Allowed)</text>

            {/* Tier 2 Nodes */}
            <rect x="698" y="132" width="296" height="54" rx="8" fill="#0E100F" stroke="#232624" strokeWidth="1.5" />
            <text x="846" y="155" textAnchor="middle" fill="#F2F1EC" fontSize="12" fontWeight="600">
              Update Redis Behavioral State
            </text>
            <text x="846" y="173" textAnchor="middle" fill="#9E9E97" fontSize="10.5" fontFamily="Source Code Pro, monospace">
              velocity · 4xx/404 ratio · URL entropy
            </text>

            <rect x="698" y="216" width="296" height="54" rx="8" fill="#0E100F" stroke="#8FA895" strokeWidth="1.5" />
            <text x="846" y="239" textAnchor="middle" fill="#F2F1EC" fontSize="12" fontWeight="600">
              XGBoost 14-Feature Scoring
            </text>
            <text x="846" y="257" textAnchor="middle" fill="#8FA895" fontSize="10.5" fontFamily="Source Code Pro, monospace">
              BackgroundTasks · threshold = 0.7558
            </text>

            <rect x="698" y="302" width="296" height="44" rx="8" fill="#2A1612" stroke="#E07A5F" strokeWidth="1.5" />
            <text x="846" y="321" textAnchor="middle" fill="#E07A5F" fontSize="11.5" fontWeight="600">
              SETEX blocklist:* (Blocks Req #4+ at Tier 1)
            </text>
            <text x="846" y="337" textAnchor="middle" fill="#9E9E97" fontSize="10" fontFamily="Source Code Pro, monospace">
              if requests &gt;= 3 and score &gt;= 0.7558
            </text>

            <rect x="698" y="364" width="296" height="40" rx="8" fill="#0E100F" stroke="#232624" strokeWidth="1.5" />
            <text x="846" y="388" textAnchor="middle" fill="#9E9E97" fontSize="11" fontFamily="Source Code Pro, monospace">
              Record Event to Redis Ring Buffer
            </text>

            {/* Upstream -> Tier 2 dashed async */}
            <path
              d="M 620 404 L 660 404 L 660 159 L 692 159"
              fill="none"
              stroke="#9E9E97"
              strokeWidth="1.5"
              strokeDasharray="5 4"
              markerEnd="url(#arrow-muted)"
            />
            <line x1="846" y1="186" x2="846" y2="210" stroke="#8FA895" strokeWidth="1.5" markerEnd="url(#arrow-sage)" />
            <line x1="846" y1="270" x2="846" y2="296" stroke="#E07A5F" strokeWidth="1.5" markerEnd="url(#arrow-burnt)" />

            {/* Offline Data Pipeline Nodes */}
            <rect x="46" y="494" width="220" height="52" rx="8" fill="#0E100F" stroke="#232624" strokeWidth="1.5" />
            <text x="156" y="516" textAnchor="middle" fill="#F2F1EC" fontSize="12" fontWeight="600">
              Multi-GB Server Logs
            </text>
            <text x="156" y="534" textAnchor="middle" fill="#9E9E97" fontSize="10.5" fontFamily="Source Code Pro, monospace">
              Apache Access / Error / Syslog
            </text>

            <rect x="330" y="494" width="290" height="52" rx="8" fill="#0E100F" stroke="#232624" strokeWidth="1.5" />
            <text x="475" y="516" textAnchor="middle" fill="#F2F1EC" fontSize="12" fontWeight="600">
              log_parser.py (10k Chunks)
            </text>
            <text x="475" y="534" textAnchor="middle" fill="#8FA895" fontSize="10.5" fontFamily="Source Code Pro, monospace">
              WAL (CRC32 + fsync) + Checkpoints
            </text>

            <rect x="698" y="494" width="296" height="52" rx="8" fill="#0E100F" stroke="#232624" strokeWidth="1.5" />
            <text x="846" y="516" textAnchor="middle" fill="#F2F1EC" fontSize="12" fontWeight="600">
              train_model.py (Regularized XGBoost)
            </text>
            <text x="846" y="534" textAnchor="middle" fill="#9E9E97" fontSize="10.5" fontFamily="Source Code Pro, monospace">
              5-Fold IP-Disjoint CV + PR Calibration
            </text>

            <line x1="266" y1="520" x2="324" y2="520" stroke="#8FA895" strokeWidth="1.5" markerEnd="url(#arrow-sage)" />
            <line x1="620" y1="520" x2="692" y2="520" stroke="#8FA895" strokeWidth="1.5" markerEnd="url(#arrow-sage)" />
            <path
              d="M 994 520 L 1006 520 L 1006 243 L 999 243"
              fill="none"
              stroke="#9E9E97"
              strokeWidth="1.5"
              strokeDasharray="5 4"
              markerEnd="url(#arrow-muted)"
            />
          </svg>
        </div>
      )}
    </div>
  );
}

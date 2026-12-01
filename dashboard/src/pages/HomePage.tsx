import { ArrowRight, BrainCircuit, ShieldCheck, Terminal } from "lucide-react";
import { MermaidDiagram } from "@/components/MermaidDiagram";
import { AsciiFlow } from "@/components/ui/ascii-effect";
import { FlippingWordSwap } from "@/components/ui/flipping-word-swap";
import { KineticTextReveal } from "@/components/ui/kinetic-text-reveal";
import type { HealthResponse, StatsResponse, ViewId } from "@/lib/api";

interface HomePageProps {
  health: HealthResponse | null;
  stats: StatsResponse | null;
  onNavigate: (view: ViewId) => void;
}

// Inline SVG topology waves encoded as a data URI for crisp local AsciiFlow rendering
const HERO_WAVE_SVG = `data:image/svg+xml;utf8,${encodeURIComponent(
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">
    <defs>
      <radialGradient id="g1" cx="72%" cy="38%" r="55%">
        <stop offset="0%" stop-color="#ffffff" stop-opacity="0.95"/>
        <stop offset="45%" stop-color="#a8a8a8" stop-opacity="0.55"/>
        <stop offset="100%" stop-color="#000000" stop-opacity="0"/>
      </radialGradient>
      <radialGradient id="g2" cx="24%" cy="72%" r="48%">
        <stop offset="0%" stop-color="#e5e5e5" stop-opacity="0.75"/>
        <stop offset="55%" stop-color="#666666" stop-opacity="0.25"/>
        <stop offset="100%" stop-color="#000000" stop-opacity="0"/>
      </radialGradient>
    </defs>
    <rect width="1200" height="720" fill="#000000"/>
    <circle cx="860" cy="270" r="420" fill="url(#g1)"/>
    <circle cx="300" cy="520" r="360" fill="url(#g2)"/>
    <path d="M0,420 Q300,260 600,400 T1200,320" fill="none" stroke="#ffffff" stroke-width="26" stroke-opacity="0.5"/>
    <path d="M0,520 Q360,380 720,490 T1200,420" fill="none" stroke="#d4d4d4" stroke-width="18" stroke-opacity="0.35"/>
  </svg>`,
)}`;

const ARCHITECTURE_MERMAID = `flowchart TD
    Client["Incoming HTTP Request"] --> Gateway["FastAPI Gateway Middleware"]

    subgraph Tier1["Tier 1: Synchronous Early Gate (0 ms ML Latency)"]
        Gateway --> BlockCheck{"In Redis blocklist:*?"}
        BlockCheck -- "Yes" --> Resp403["HTTP 403 Forbidden"]
        BlockCheck -- "No" --> RateCheck{"Redis Lua ZSET Quota Valid?"}
        RateCheck -- "No" --> Resp429["HTTP 429 Too Many Requests"]
        RateCheck -- "Yes" --> ProbeCheck{"Stateless Bot Probe (/.env, wp-login)?"}
        ProbeCheck -- "Yes" --> Block403["Write blocklist:* and Return HTTP 403"]
    end

    ProbeCheck -- "No" --> Upstream["Proxy to Upstream Route and Return HTTP 200"]

    subgraph Tier2["Tier 2: Asynchronous Pure ML Engine (BackgroundTasks)"]
        Upstream -. "Post-Response Telemetry" .-> Telemetry["Update Redis Behavioral State (velocity, 4xx/404, entropy)"]
        Telemetry --> XGB["XGBoost 14-Feature Scoring (threshold = 0.7558)"]
        XGB -- "requests >= 3 and score >= threshold" --> Blacklist["SETEX blocklist:* (Blocks Req #4+ at Tier 1)"]
        XGB -- "Benign" --> EventLog["Log Event to Redis Ring Buffer (Dashboard API)"]
    end

    subgraph Offline["Offline Data Pipeline (O(1) Streaming)"]
        RawLogs["Multi-GB Server Logs"] --> Parser["log_parser.py (10k Chunks + WAL + Checkpoints)"]
        Parser --> Trainer["train_model.py (Regularized XGBoost + PR Calibration)"]
        Trainer -. "Exports Model Artifacts" .-> XGB
    end`;

export function HomePage({ health, stats, onNavigate }: HomePageProps) {
  const isHealthy = health?.status === "healthy" && health?.redis?.connected;
  const mlLoaded = health?.ml_model?.loaded;

  return (
    <div className="min-h-screen bg-[#0E100F] pb-28 text-[#F2F1EC]">
      {/* Minimal Editorial Top Nav */}
      <header className="relative z-20 border-b border-[#232624] bg-[#0E100F]">
        <div className="mx-auto flex h-14 max-w-[1280px] items-center justify-between px-6">
          <div className="flex items-center gap-2.5">
            <span
              className={`h-2 w-2 rounded-full ${
                isHealthy ? "bg-[#8FA895] animate-pulse" : "bg-[#D9A760]"
              }`}
            />
            <span className="font-headline text-sm font-semibold tracking-[0.22em] text-[#F2F1EC]">
              PRAHARI
            </span>
          </div>

          <div className="flex items-center gap-6">
            <a
              href="#architecture"
              className="text-sm font-medium text-[#9E9E97] transition-colors hover:text-[#F2F1EC]"
            >
              Architecture
            </a>
            <a
              href="https://github.com/MayurRajeshKeni/Prahari"
              target="_blank"
              rel="noreferrer"
              className="text-sm font-medium text-[#9E9E97] transition-colors hover:text-[#F2F1EC]"
            >
              GitHub
            </a>
            <button
              type="button"
              onClick={() => onNavigate("traffic")}
              className="inline-flex items-center gap-1.5 rounded-full bg-[#E07A5F] px-4 py-1.5 text-sm font-medium text-[#0E100F] transition-opacity hover:opacity-90"
            >
              <span>Enter Console</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </header>

      {/* Hero with @componentry AsciiFlow background */}
      <section className="relative overflow-hidden border-b border-[#232624]">
        <div className="pointer-events-none absolute inset-0 opacity-65">
          <AsciiFlow
            imageSrc={HERO_WAVE_SVG}
            alt="Prahari traffic topology flow"
            chars=" .:-=+*#%@"
            fontSize={10}
            flowSpeed={0.28}
            flowStrength={14}
            colors={["#0E100F", "#8FA895", "#E07A5F"]}
            backgroundColor="#0E100F"
            brightnessBoost={1.7}
          />
        </div>
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-b from-[#0E100F]/35 via-[#0E100F]/55 to-[#0E100F]" />

        <div className="relative z-10 mx-auto max-w-[1280px] px-6 py-24 md:py-32">
          <div className="mb-6 inline-flex items-center gap-2.5 rounded-full border border-[#232624] bg-[#141715]/90 px-3.5 py-1.5 text-xs">
            <span
              className={`h-2 w-2 rounded-full ${
                isHealthy ? "bg-[#8FA895] animate-pulse" : "bg-[#D9A760]"
              }`}
            />
            <span className="font-mono text-[#9E9E97]">GATEWAY STATUS:</span>
            <FlippingWordSwap
              word1={isHealthy ? "ONLINE · LUA + ZSET" : "DEGRADED · CHECK REDIS"}
              word2={mlLoaded ? "XGBOOST 14-FEAT ARMED" : "RATE LIMITER ONLY"}
              className="font-mono text-xs font-medium text-[#8FA895]"
              toClassName="text-[#E07A5F]"
            />
          </div>

          <h1 className="max-w-3xl font-headline text-4xl font-semibold tracking-tight text-[#F2F1EC] sm:text-5xl sm:leading-[1.12]">
            <KineticTextReveal
              text="Distributed Rate Limiting. Intelligent Abuse Mitigation."
              splitBy="words"
              direction="up"
              stagger={0.06}
              distance={22}
            />
          </h1>

          <p className="mt-6 max-w-2xl text-base leading-relaxed text-[#9E9E97]">
            Project Prahari protects backend services with atomic Redis Lua sliding-window rate
            limiting, a stateless Tier 1 probe guard, and asynchronous Tier 2 XGBoost behavioral
            scoring backed by durable WAL log ingestion.
          </p>

          <div className="mt-9 flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={() => onNavigate("traffic")}
              className="inline-flex items-center gap-2 rounded-full bg-[#F2F1EC] px-6 py-2.5 text-sm font-semibold text-[#0E100F] transition-colors hover:bg-[#8FA895]"
            >
              <Terminal className="h-4 w-4" />
              <span>Launch Command Center</span>
            </button>
            <button
              type="button"
              onClick={() => onNavigate("ml")}
              className="inline-flex items-center gap-2 rounded-full border border-[#232624] bg-[#141715]/90 px-6 py-2.5 text-sm font-medium text-[#F2F1EC] transition-colors hover:border-[#E07A5F] hover:text-[#E07A5F]"
            >
              <BrainCircuit className="h-4 w-4" />
              <span>View Telemetry</span>
            </button>
          </div>

          {/* Live Summary Strip */}
          <div className="mt-14 grid grid-cols-2 gap-4 border-t border-[#232624] pt-8 sm:grid-cols-4">
            <div>
              <div className="font-mono text-xs text-[#9E9E97]">TOTAL REQUESTS</div>
              <div className="mt-1 font-mono text-2xl font-semibold tabular-nums text-[#F2F1EC]">
                {stats ? stats.totals.total.toLocaleString() : "—"}
              </div>
            </div>
            <div>
              <div className="font-mono text-xs text-[#9E9E97]">ACTIVE BLOCKLIST</div>
              <div className="mt-1 font-mono text-2xl font-semibold tabular-nums text-[#E07A5F]">
                {stats ? stats.active_blocklist_count : "—"}
              </div>
            </div>
            <div>
              <div className="font-mono text-xs text-[#9E9E97]">REDIS DATASTORE</div>
              <div className="mt-1 font-mono text-2xl font-semibold tabular-nums text-[#8FA895]">
                {isHealthy ? "PONG" : "OFFLINE"}
              </div>
            </div>
            <div>
              <div className="font-mono text-xs text-[#9E9E97]">MODEL ENGINE</div>
              <div className="mt-1 font-mono text-2xl font-semibold tabular-nums text-[#F2F1EC]">
                {mlLoaded ? `${health?.ml_model?.num_features ?? 14} FEAT` : "IDLE"}
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Real Project Prahari Architecture Breakdown */}
      <section id="architecture" className="mx-auto max-w-[1280px] px-6 py-16">
        <div className="mb-8 flex items-center justify-between">
          <div>
            <h2 className="font-headline text-xl font-semibold text-[#F2F1EC]">
              Disjoint 2-Tier Defense Architecture
            </h2>
            <p className="mt-1 text-sm text-[#9E9E97]">
              Strict separation between O(1) synchronous gates and asynchronous ML scoring.
            </p>
          </div>
          <span className="hidden items-center gap-1.5 rounded-md border border-[#232624] bg-[#141715] px-3 py-1 font-mono text-xs text-[#8FA895] sm:inline-flex">
            <ShieldCheck className="h-3.5 w-3.5" />
            <span>Zero ML Latency on Hot Path</span>
          </span>
        </div>

        <div className="mb-6">
          <MermaidDiagram chart={ARCHITECTURE_MERMAID} />
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
          <button
            type="button"
            onClick={() => onNavigate("traffic")}
            className="rounded-lg border border-[#232624] bg-[#141715] p-5 text-left transition-colors hover:border-[#8FA895]/60"
          >
            <div className="font-mono text-xs text-[#8FA895]">01 · TIER 1 GATE</div>
            <h3 className="mt-2 font-headline text-base font-semibold text-[#F2F1EC]">
              Redis + Lua ZSET Limiter
            </h3>
            <p className="mt-2 text-sm leading-relaxed text-[#9E9E97]">
              Atomic sliding-window checks via <code className="font-mono text-xs text-[#F2F1EC]">EVALSHA</code> eliminate TOCTOU race conditions under high concurrency.
            </p>
          </button>

          <button
            type="button"
            onClick={() => onNavigate("blocklist")}
            className="rounded-lg border border-[#232624] bg-[#141715] p-5 text-left transition-colors hover:border-[#E07A5F]/60"
          >
            <div className="font-mono text-xs text-[#E07A5F]">02 · TIER 1 BLOCKLIST</div>
            <h3 className="mt-2 font-headline text-base font-semibold text-[#F2F1EC]">
              Probe Guard & Dynamic TTL
            </h3>
            <p className="mt-2 text-sm leading-relaxed text-[#9E9E97]">
              Blocks flagged <code className="font-mono text-xs text-[#F2F1EC]">blocklist:*</code> IPs and Request #1 exploit probes (<code className="font-mono text-xs text-[#F2F1EC]">/.env</code>, <code className="font-mono text-xs text-[#F2F1EC]">/wp-login.php</code>) with HTTP 403.
            </p>
          </button>

          <button
            type="button"
            onClick={() => onNavigate("ml")}
            className="rounded-lg border border-[#232624] bg-[#141715] p-5 text-left transition-colors hover:border-[#8FA895]/60"
          >
            <div className="font-mono text-xs text-[#8FA895]">03 · TIER 2 ASYNC ML</div>
            <h3 className="mt-2 font-headline text-base font-semibold text-[#F2F1EC]">
              XGBoost Behavioral Engine
            </h3>
            <p className="mt-2 text-sm leading-relaxed text-[#9E9E97]">
              Scores 14 features post-response (<code className="font-mono text-xs text-[#F2F1EC]">request_velocity</code>, <code className="font-mono text-xs text-[#F2F1EC]">ip_4xx_ratio</code>, <code className="font-mono text-xs text-[#F2F1EC]">url_path_entropy</code>) and auto-blacklists stealthy bots.
            </p>
          </button>

          <button
            type="button"
            onClick={() => onNavigate("logs")}
            className="rounded-lg border border-[#232624] bg-[#141715] p-5 text-left transition-colors hover:border-[#8FA895]/60"
          >
            <div className="font-mono text-xs text-[#9E9E97]">04 · DATA PIPELINE</div>
            <h3 className="mt-2 font-headline text-base font-semibold text-[#F2F1EC]">
              WAL + Checkpoint Ingestion
            </h3>
            <p className="mt-2 text-sm leading-relaxed text-[#9E9E97]">
              O(1) memory log parsing in 10,000-line chunks protected by CRC32 Write-Ahead Logs and atomic byte-offset checkpoints.
            </p>
          </button>
        </div>
      </section>
    </div>
  );
}


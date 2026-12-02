# Project Prahari
### *Distributed Rate Limiter, ML Abuse Gateway & Security Command Center*

---

## 1. Overview & Objective

**Project Prahari** is a high-throughput distributed API gateway, reverse proxy, and security command center designed to protect backend services and APIs from **volumetric floods, credential/path scanning, and sub-threshold scraper abuse**.

Traditional rate limiters stop naive floods cleanly but miss distributed or low-rate scrapers that stay below static quotas. Prahari pairs an **atomic Redis Lua sliding-window limiter** and a **stateless Tier 1 probe guard** with an **asynchronous Tier 2 XGBoost behavioral engine**, a **configurable HTTP reverse proxy**, and a **real-time React Security Command Center**.

---

## 2. Core Engineering Highlights

| Challenge | Traditional Approach Flaw | Prahari Architecture Solution |
| :--- | :--- | :--- |
| **Concurrency & Race Conditions** | Multi-step read-modify-write cache checks leak quota under concurrent bursts. | **Atomic Redis + Lua (`scripts/rate_limit.lua`):** Sliding-window `ZSET` eviction, count, insert, and TTL happen inside one atomic Lua execution. |
| **Sub-Threshold & Stealth Bot Abuse** | Smart scrapers throttle below fixed rate limits while probing or enumerating endpoints. | **Disjoint 2-Tier Screening:** Tier 1 enforces $O(1)$ blocks/quotas synchronously (`0 ms` ML latency); Tier 2 scores behavioral features asynchronously via `BackgroundTasks` and blacklists repeat offenders in Redis. |
| **Multi-Worker Drift & Restarts** | In-memory caches go stale across worker processes, and runtime tweaks vanish on restart. | **Redis Persistence + Pub/Sub Control Plane:** Custom gateway rules persist in `gateway:config` and broadcast cache evictions/reloads across workers via `prahari:control_channel`. |
| **Large-Scale Log Ingestion** | Loading multi-GB logs into RAM causes OOM crashes and loses progress on failure. | **$O(1)$ Streaming Pipeline (`data_pipeline/log_parser.py`):** 10,000-line chunked generator with bounded LRU IP state, CRC32 Write-Ahead Log, and atomic checkpoints (`--resume`). |

---

## 3. End-to-End System Architecture

```mermaid
flowchart TD
    Client["Incoming HTTP Request"] --> Gateway["FastAPI Gateway Middleware"]

    subgraph Tier1["Tier 1: Synchronous Early Gate (0 ms ML Latency)"]
        Gateway --> BlockCheck{"In Redis blocklist:*?"}
        BlockCheck -- "Yes" --> Resp403["HTTP 403 Forbidden"]
        BlockCheck -- "No" --> RateCheck{"Redis Lua ZSET Quota Valid?"}
        RateCheck -- "No" --> Resp429["HTTP 429 Too Many Requests"]
        RateCheck -- "Yes" --> ProbeCheck{"Stateless Bot Probe (/.env, wp-login)?"}
        ProbeCheck -- "Yes" --> Block403["Write blocklist:* and Return HTTP 403"]
    end

    ProbeCheck -- "No" --> Upstream["Proxy (/proxy/*) or API Route (/api/v1/*)"]

    subgraph Tier2["Tier 2: Asynchronous Pure ML Engine (BackgroundTasks)"]
        Upstream -. "Post-Response Telemetry" .-> Telemetry["Update Redis Behavioral State (velocity, 4xx/404, entropy)"]
        Telemetry --> XGB["XGBoost 14-Feature Scoring (threshold = 0.7558)"]
        XGB -- "requests >= 3 and score >= threshold" --> Blacklist["SETEX blocklist:* (Blocks Req #4+ at Tier 1)"]
        XGB -- "Benign" --> EventLog["Log Event to Redis Ring Buffer & 10s Buckets"]
    end

    subgraph ControlPlane["Control Plane & Dashboard"]
        UI["React Security Command Center (/traffic, /blocklist, /ml, /logs, /settings)"] --> AdminAPI["FastAPI Admin APIs (X-Admin-Key Auth)"]
        AdminAPI --> RedisCfg["Persist gateway:config & Publish prahari:control_channel"]
        RedisCfg -. "Live Cache Invalidation & Config Sync" .-> Gateway
    end

    subgraph Offline["Offline Data Pipeline (O(1) Streaming)"]
        RawLogs["Multi-GB Server Logs"] --> Parser["log_parser.py (10k Chunks + WAL + Checkpoints)"]
        Parser --> Trainer["train_model.py (Regularized XGBoost + PR Calibration)"]
        Trainer -. "Exports Model Artifacts" .-> XGB
    end
```

### Disjoint 2-Tier Request Lifecycle
1. **Tier 1 — Synchronous Early Gate (Zero ML Latency):**
   - Checks `blocklist:{identifier}` in Redis (`HTTP 403 Forbidden`).
   - Enforces the per-worker short-circuit cache and executes `scripts/rate_limit.lua` (`ZREMRANGEBYSCORE` + `ZCARD` + `ZADD` + `PEXPIRE`, returning `HTTP 429 Too Many Requests` when exceeded).
   - Runs `check_tier1_probe_guard` for stateless exploit signatures (automated bot UAs probing `/.env`, `/wp-login.php`, etc.).
2. **Forward / Upstream Execution:**
   - Legitimate requests execute `/api/v1/*` routes or forward via `/proxy/{path}` to the configured `UPSTREAM_BASE_URL` using a pooled `httpx.AsyncClient`.
3. **Tier 2 — Asynchronous Pure ML Inspection (`BackgroundTasks`):**
   - Runs post-response with **zero impact on user response latency**, reading/updating Redis sliding behavioral windows (`request_velocity`, `requests_per_ip`, `ip_4xx_ratio`, `ip_404_ratio`, `url_path_entropy`) once per request.
   - Scores 14 features with XGBoost (`models/xgboost_abuse_model.json`, PR-calibrated `threshold = 0.7558`). Once `requests >= 3` (`ML_MIN_REQUESTS_FOR_BLOCK`) and `score >= threshold`, writes `blocklist:{identifier}` with TTL so Tier 1 stops Request `#4+` immediately.

---

## 4. Key Capabilities

### 4.1. FastAPI Gateway & Control Plane (`backend/`)
- **Admin Dashboard API (`backend/routes/dashboard_api.py`):**
  - `GET /api/stats` — Windowed throughput (`5m`, `15m`, `1h`), `200`/`429`/`403` totals, Redis memory, and XGBoost feature importances.
  - `GET /api/blocklist`, `POST /api/blocklist`, `DELETE /api/blocklist/{ip}`, `DELETE /api/blocklist` — Full Redis TTL blocklist CRUD & bulk flush with multi-worker Pub/Sub cache invalidation.
  - `GET /api/ml/telemetry` — Offline evaluation report, live p50/p99 ML inference latency, 5-bucket score histogram, and recent ML verdicts.
  - `GET /api/logs/recent` — Bounded 500-event Redis log buffer + `data/*.ckpt.json` batch pipeline checkpoint status.
  - `GET /api/settings`, `PATCH /api/settings`, `POST /api/settings/reset` — Live tuning and Redis persistence (`gateway:config`) of sliding-window quotas, XGBoost confidence thresholds, and `upstream_base_url`.
- **Security Hardening:** Set `ADMIN_API_KEY` in `.env` for timing-safe `X-Admin-Key` / `Authorization: Bearer` validation across `/api/*` admin routes, configure allowed origins via `CORS_ORIGINS`, and restrict `X-Forwarded-For` trust via `TRUSTED_PROXY_IPS` to prevent client IP spoofing.
- **Configurable Reverse Proxy (`backend/routes/api.py`):** Protect any real backend service (e.g., set `UPSTREAM_BASE_URL=http://127.0.0.1:9000` in `.env` or Gateway Settings, then send client traffic through `http://127.0.0.1:8000/proxy/users` instead of `:9000` directly). Requests pass Tier 1 + Tier 2 security first before forwarding (`X-Forwarded-For` preserved, `503`/`502` on missing or unreachable upstreams). Leave blank to test built-in `/api/v1/*` routes only.

### 4.2. Streaming Log Pipeline & ML Training (`data_pipeline/`)
- **Multi-Format Parser (`data_pipeline/log_parser.py`):** Supports `apache_access`, `apache_error`, and `linux` syslog formats in constant $O(1)$ memory (`10,000`-line chunks), backed by bounded `IPStateTracker` (`OrderedDict` LRU), CRC32-protected Write-Ahead Logging, and `--resume` checkpoint recovery.
- **Regularized XGBoost Trainer (`data_pipeline/train_model.py`):** 5-fold IP-disjoint cross-validation, L1/L2 regularization (`reg_alpha=2.0`, `reg_lambda=8.0`, `max_depth=4`), PR-curve threshold calibration (`models/feature_metadata.json`), and evaluation report export (`models/evaluation_metrics.json`).

### 4.3. Security Command Center (`dashboard/`)
Built with **React 19, TypeScript, Tailwind CSS v4, and `@componentry`** (`MagneticDock` matte dock, `AsciiFlow`, `KineticTextReveal`, `FlippingWordSwap`) across 6 code-split URL routes (`/` Home & interactive Mermaid Architecture, `/traffic`, `/blocklist`, `/ml`, `/logs`, `/settings`):
- Includes `IST (Asia/Kolkata)` timestamps, `5m`/`15m`/`1h` window switching, `Live · 2s` polling toggle, interactive bar-bucket inspection, isolated **Live Gateway Test Harness** (`Send 10x Ping`, `Trigger 429 Quota`, `Simulate 404 Scan`, `Copy curl`), manual/bulk blocklist controls, upstream proxy configuration, and **Reset to Recommended**.

---

## 5. Technology Stack

- **Gateway & Reverse Proxy:** FastAPI, Uvicorn, `httpx`, Pydantic
- **Distributed State, Persistence & Pub/Sub:** Redis 7.x (`redis.asyncio`) + Atomic Lua (`scripts/rate_limit.lua`)
- **ML & Data Pipeline:** XGBoost, Scikit-learn, Pandas, NumPy
- **Frontend Dashboard:** React 19, Vite 8 (Rolldown code-splitting), TypeScript, Tailwind CSS v4, `@componentry`
- **Verification & Load Testing:** `pytest` (`32` unit & live-Redis integration tests), `k6` (`scripts/load_test.js`)

---

## 6. Directory Structure

```text
Prahari/
├── backend/
│   ├── config.py                    # Env config (Redis, quotas, ML, ADMIN_API_KEY, UPSTREAM_BASE_URL)
│   ├── main.py                      # FastAPI lifespan (Redis, XGBoost, Pub/Sub sync, httpx proxy client)
│   ├── middleware/
│   │   └── rate_limiter.py          # Tier 1 gate, local 429 cache, Lua limiter & Tier 2 BackgroundTasks hook
│   ├── ml_integration/
│   │   ├── detector.py              # XGBoost 14-feature inference wrapper
│   │   └── redis_telemetry.py       # Tier 1 probe guard, Tier 2 Redis telemetry & event ring buffer
│   ├── redis_client/
│   │   ├── client.py                # Async Redis pool & Lua EVALSHA runner
│   │   └── control_plane.py         # gateway:config Redis persistence & prahari:control_channel Pub/Sub
│   └── routes/
│       ├── api.py                   # /health, /api/v1/* test/status routes, /proxy/{path} reverse proxy
│       └── dashboard_api.py         # /api/* Command Center endpoints + require_admin_auth
├── data_pipeline/
│   ├── generate_sample_logs.py      # Synthetic human vs. bot traffic generator
│   ├── log_parser.py                # O(1) chunked log parser with WAL & checkpointing
│   └── train_model.py               # Regularized XGBoost training + PR threshold calibration
├── models/                          # Trained XGBoost JSON/PKL, feature_metadata.json, evaluation_metrics.json
├── scripts/
│   ├── rate_limit.lua               # Atomic Sliding Window Lua script for Redis ZSETs
│   ├── benchmark_gateway.py         # Async Python load & zero-leakage concurrency benchmark
│   └── load_test.js                 # k6 multi-scenario concurrency & abuse benchmark
├── dashboard/                       # Vite + React 19 + TypeScript + Tailwind v4 Security Command Center
├── tests/                           # 32 pytest unit & live-Redis integration tests
├── .env.example                     # Sample environment configuration
├── Architecture.md                  # System flow & multi-worker control plane specs
├── Design.md                        # Matte Charcoal editorial UI design tokens & layout
├── PRD.md                           # Product & functional requirements matrix
├── RUNBOOK.md                       # Full-stack startup, parser, training & testing commands
└── DEVLOG.md                        # Chronological engineering journal
```

---

## 7. Quick Start

### Prerequisites
- Python 3.11+ (`.venv` recommended)
- Redis 7.x (local WSL2 or Docker: `docker run -d --name prahari-redis -p 6379:6379 redis:7-alpine`)
- Node.js 18+

### 1. Configure & Install Backend
```bash
git clone https://github.com/MayurRajeshKeni/Prahari.git
cd Prahari

python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Linux/macOS:        source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
```

> **Security Note (Local vs. Production):** `.env.example` leaves `ADMIN_API_KEY` empty and defaults `CORS_ORIGINS` and `TRUSTED_PROXY_IPS` for local development (`127.0.0.1` / `localhost:5173`). Before exposing Prahari publicly, set a strong `ADMIN_API_KEY` (or upgrade to per-operator JWT/RBAC keys with audit logging), lock `CORS_ORIGINS` to your production domain(s), and restrict `TRUSTED_PROXY_IPS` strictly to your edge load balancer / reverse-proxy CIDR.

### 2. Start Redis, FastAPI Gateway & React Dashboard
```bash
# Terminal 1: Ensure Redis is running on localhost:6379
redis-cli ping

# Terminal 2: Start FastAPI Gateway (hot-reload enabled)
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload

# Terminal 3: Start React Command Center (http://localhost:5173)
cd dashboard
npm install
npm run dev
```

### 3. Run Tests, Benchmark & Frontend Build
```bash
# Full backend unit + live-Redis integration test suite (32 tests)
python -m pytest -v

# Async concurrency & zero-leakage benchmark (live Redis + in-process ASGI or --url)
python -m scripts.benchmark_gateway --requests 1500 --concurrency 60

# Frontend TypeScript check, Vite production build & zero-warning oxlint check
npm --prefix dashboard run build
npm --prefix dashboard run lint

# Optional k6 load test (requires k6 binary)
k6 run scripts/load_test.js
```

### Verified Benchmark & Test Snapshot
- **Pytest Suite:** `32 passed` (atomic Lua rate limiting, untrusted XFF spoofing defense, Tier 1/Tier 2 ML blocking, Redis config persistence, admin auth, and `/proxy/{path}` forwarding).
- **Async Concurrency Benchmark (`scripts/benchmark_gateway.py` against live Redis):**
  - `1,500` distributed benign requests (`concurrency=60`): **`432.6 req/s`**, `p50: 126.91 ms`, `p95: 142.95 ms` (`100%` HTTP `200`).
  - `150` simultaneous single-IP burst requests (`limit=100`): **`100` allowed (`200`), `50` throttled (`429`), `0` quota leakage**.
  - Tier 1 bot probe burst (`/.env`): blocked from Request `#1` onward (`[403, 403, 403, 403, 403]`).
- **Frontend Build & Lint:** `tsc -b && vite build` clean (`261.70 kB` entry JS / `82.42 kB` gzip) and `oxlint` `0 warnings, 0 errors`.

See [RUNBOOK.md](./RUNBOOK.md) for log parsing (`data_pipeline/log_parser.py`), model retraining (`data_pipeline/train_model.py`), and environment variable details.

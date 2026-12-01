# Architecture & System Flow

## 1. Tech Stack
* **Backend Framework:** FastAPI (Python) + `uvicorn` — Native async I/O and Python ML ecosystem integration.
* **Distributed State & Control Plane:** Redis (`redis.asyncio`) — Sliding-window sorted sets (`ZSET`), dynamic `blocklist:*` TTLs, bounded telemetry ring buffers (`LTRIM 0 499`), persistent runtime configuration (`gateway:config`), and multi-worker Pub/Sub synchronization (`prahari:control_channel`).
* **Atomic Concurrency Logic:** Lua Scripting (`scripts/rate_limit.lua`) — Executes atomic prune-count-insert-expire operations inside Redis without race conditions.
* **Reverse Proxy:** Pooled `httpx.AsyncClient` — Forwards `/proxy/{path:path}` to `UPSTREAM_BASE_URL`, stripping hop-by-hop headers and preserving `X-Forwarded-For`.
* **ML & Data Pipeline:** Pandas, Scikit-learn, XGBoost (14 features, PR-calibrated `threshold = 0.7558`).
* **Frontend Command Center:** React 19 + TypeScript + Vite 8 (Rolldown route-level lazy chunks) + Tailwind CSS v4 + `@componentry`.
* **Load Testing & Test Suite:** `pytest` (32 unit & live-Redis integration tests) and `k6` (`scripts/load_test.js`).

---

## 2. Disjoint 2-Tier System Flow

1. **Request Ingestion:** Client sends an HTTP request to FastAPI (`/api/v1/*`, `/proxy/{path:path}`, etc.).
2. **Tier 1 — Synchronous Early Gate (`RateLimitMiddleware`, 0 ms ML Latency):**
   * Checks `EXEMPT_PATHS` / `EXEMPT_PREFIXES` (`/health`, admin `/api/*` dashboard routes).
   * Checks Redis dynamic blocklist (`blocklist:{identifier}`) → returns `HTTP 403 Forbidden` if active.
   * Checks per-worker short-circuit cache `_local_block_cache` (`429` defense) → returns `HTTP 429` without hitting Redis.
   * Executes `scripts/rate_limit.lua` against Redis `ZSET` → if over quota, caches short-circuit Retry-After and returns `HTTP 429`.
   * Executes `check_tier1_probe_guard` (stateless signature match for automated exploit probes) → blocks into `blocklist:*` and returns `HTTP 403`.
3. **Upstream Proxy / Route Handler (`call_next`):**
   * Request executes immediately with zero synchronous ML inference delay (`HTTP 200 OK` or upstream status via `/proxy/{path}`).
4. **Tier 2 — Asynchronous Pure ML Scoring (`BackgroundTasks`):**
   * Post-response, `inspect_and_mitigate` extracts 14 behavioral + request features using a single Redis telemetry update (`request_velocity`, `requests_per_ip`, `ip_4xx_ratio`, `ip_404_ratio`, `url_path_entropy`) and scores via `AbuseDetector`.
   * If `requests_per_ip >= ml_min_requests_for_block` (default `3`) and `score >= ml_threshold` (`0.7558`), writes `blocklist:{identifier}` with TTL so Request `#4+` is dropped at Tier 1.
5. **Control Plane Synchronization:**
   * All `/api/*` dashboard endpoints optionally enforce timing-safe `X-Admin-Key` authentication when `ADMIN_API_KEY` is configured.
   * Settings updates (`PATCH /api/settings`) persist to Redis (`gateway:config`), surviving restarts, and publish events over `prahari:control_channel` so every Uvicorn worker invalidates `_local_block_cache` and reloads config immediately.

---

## 3. Directory Structure

```text
Prahari/
├── backend/
│   ├── config.py                    # Environment configuration (Redis, quotas, ML, auth, proxy)
│   ├── main.py                      # FastAPI lifespan (Redis, ML model, Pub/Sub task, proxy client)
│   ├── middleware/
│   │   └── rate_limiter.py          # Tier 1 enforcement + Tier 2 post-response hook
│   ├── ml_integration/
│   │   ├── detector.py              # XGBoost classifier loader & inference
│   │   └── redis_telemetry.py       # Probe guard, behavioral Redis features, event & latency logs
│   ├── redis_client/
│   │   ├── client.py                # Redis async pool & Lua EVALSHA wrapper
│   │   └── control_plane.py         # Persisted gateway:config & multi-worker Pub/Sub sync
│   └── routes/
│       ├── api.py                   # /health, /api/v1/* endpoints, /proxy/{path:path} forwarder
│       └── dashboard_api.py         # /api/* Security Command Center REST endpoints
├── data_pipeline/
│   ├── generate_sample_logs.py      # Synthetic benchmark dataset generator
│   ├── log_parser.py                # O(1) streaming parser with CRC32 WAL & checkpoints
│   └── train_model.py               # Regularized XGBoost trainer + PR calibration
├── models/                          # Trained model artifacts & evaluation JSON
├── scripts/
│   ├── rate_limit.lua               # Atomic Sliding Window Redis Lua script
│   └── load_test.js                 # k6 concurrency & bot probe load script
├── dashboard/                       # Vite + React 19 + TS + Tailwind v4 UI
│   └── src/
├── tests/                           # Unit & live-Redis integration test suite
└── Memory.md                        # Active engineering state tracker
```

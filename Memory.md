# AI Memory & State Tracking

*Instructions for AI Assistant (Antigravity): Always read this file at the start of a session and update it at the end of a session. Do not overwrite historical completed tasks, append to them.*

---

## 🧠 Current Status
**Project Phase:** Phase 4 (UI Dashboard & Load Benchmarking) — **Dashboard & Full-Stack Integration Complete** (`k6` CLI benchmark pending `k6` installation)
**Last Updated:** 2026-12-01

## ✅ Completed Tasks
*   Initialized project documentation (PRD, Architecture, Rules, Phases, Design, Memory).
*   Created `data_pipeline/log_parser.py` with chunked Pandas log ingestion (10k rows/chunk).
*   Implemented regex parsing for combined log format (IP, timestamp, method, URL, status, size, referer, user-agent).
*   Added feature extraction: request velocity per IP, URL depth/query/static detection, UA bot/mobile flags, time features.
*   Added data cleaning: deduplication, low-variance column dropping, numeric NaN median filling.
*   Extended `log_parser.py` to support 3 log formats: `apache_access`, `apache_error`, `linux` via `--type` CLI argument.
*   Created `requirements.txt` with all dependencies and set up virtual environment `.venv/`.
*   Tested `log_parser.py` end-to-end on Apache error logs (`data/raw/Apache/Apache.log`) and Linux syslogs (`data/raw/Linux/Linux.log`).
*   Created `data_pipeline/generate_sample_logs.py` to synthesize 35,000 realistic Apache access logs containing benign human browsing vs. rapid bot/scraper abuse traffic.
*   Executed `log_parser.py` on `access.log` to generate clean `data/processed_access.csv` with extracted behavioral features.
*   Created `data_pipeline/train_model.py` and trained an XGBoost baseline classifier achieving 100% precision/recall on stratified test data.
*   Exported trained model artifacts to `models/xgboost_abuse_model.json`, `models/xgboost_abuse_model.pkl`, `models/feature_metadata.json`, and `models/evaluation_metrics.json`.
*   Created comprehensive [README.md](file:///c:/Users/asus/OneDrive/Documents/Projects/Prahari/README.md).
*   Implemented atomic Sliding Window Counter Lua script in `scripts/rate_limit.lua` using Redis `ZSET` (`ZREMRANGEBYSCORE`, `ZCARD`, `ZADD`, `PEXPIRE`, `ZRANGE`).
*   Created environment configuration system (`.env.example`, `backend/config.py`).
*   Built async Redis client manager in `backend/redis_client/client.py` with connection pooling (`redis.asyncio.ConnectionPool`) and Lua script SHA registration.
*   Built `backend/middleware/rate_limiter.py` providing `RateLimitMiddleware` and `rate_limit_dependency` with structured JSON error responses (`{"error": "Rate limit exceeded", "retry_after": ...}`) and standard headers (`Retry-After`, `X-RateLimit-*`).
*   Constructed FastAPI route handlers in `backend/routes/api.py` (`/health`, `/api/v1/ping`, `/api/v1/data`, `/api/v1/quota`, `/api/v1/echo/*`).
*   Created `backend/main.py` with application lifespan handlers and CORS support.
*   Created comprehensive automated test suite `tests/test_rate_limiter.py` with 10 passing test cases covering sliding window enforcement, quota resets, client isolation, fail-open behavior, and header compliance.
*   Upgraded `data_pipeline/log_parser.py` to true $O(1)$ streaming CSV persistence with DBMS-style Write-Ahead Logging (`WriteAheadLog` with LSN + CRC32 + fsync + redo recovery) and atomic checkpoints (`CheckpointManager` via temp-file + `os.replace`), plus `--resume` and `--checkpoint-interval` CLI flags and `tests/test_log_parser.py`.
*   Added bounded-memory cross-chunk IP behavioral tracking (`IPStateTracker`, LRU max 10,000 IPs) in `data_pipeline/log_parser.py` with continuous `request_velocity`/`requests_per_ip`, `ip_4xx_ratio`, `ip_404_ratio`, and sliding-window `url_path_entropy`, persisted across WAL/checkpoints and verified in `tests/test_log_parser.py` (all 19 pytest tests passing).
*   Eliminated circular heuristic label leakage by updating `data_pipeline/generate_sample_logs.py` to emit 4 realistic traffic personas (normal human, bursty asset-loading human, fast bot, slow-and-low enumeration bot) with external ground-truth labels (`access_labels.csv`), updated `data_pipeline/train_model.py` to require external/`is_bot` labels and use IP-disjoint `StratifiedGroupKFold`, retrained `models/` on all 14 behavioral features, and added `tests/test_train_model.py` (20/20 tests passing).
*   Completed Phase 2 live integration: installed and started `redis-server` in WSL2 Ubuntu, configured `.env` from `.env.example`, created live Redis integration tests (`tests/test_redis_integration.py` — 23/23 tests passing including zero-concurrency-leakage and 429 recovery against live Redis), verified live Uvicorn HTTP endpoints (`/health`, `/api/v1/ping`, `/api/v1/quota`), and checked off Phase 2 in `Phases.md`.
*   Completed Phase 3 ML Integration & Dynamic Mitigation: built `backend/ml_integration/` (`detector.py` loading `models/xgboost_abuse_model.json` + `feature_metadata.json` into `app.state.ml_detector`, `redis_telemetry.py` tracking distributed `request_velocity`, `requests_per_ip`, `ip_4xx_ratio`, `ip_404_ratio`, and sliding-window `url_path_entropy` in Redis), wired early `HTTP 403` blocklist enforcement and post-response `BackgroundTasks` ML scoring into `backend/middleware/rate_limiter.py`, added `/api/v1/security/status` and ML readiness in `/health` (`backend/routes/api.py`), added `tests/test_ml_integration.py` (26/26 tests passing against live Redis), and checked off Phase 3 in `Phases.md`.
*   Upgraded ML regularization and PR-curve threshold calibration: added 200-OK enumeration scrapers & ~8% benign 404 noise in `data_pipeline/generate_sample_logs.py`, added L1/L2 (`reg_alpha=2.0`, `reg_lambda=8.0`), `min_child_weight=8`, `gamma=0.5`, `max_depth=4`, `early_stopping_rounds=20`, optional `--booster dart`, 5-fold IP-disjoint CV, and PR-curve threshold calibration (`threshold=0.7558`) in `data_pipeline/train_model.py`, and retrained `models/`.
*   Refactored Phase 3 screening into a clean **disjoint 2-tier architecture**: Tier 1 (`backend/middleware/rate_limiter.py` + `check_tier1_probe_guard`) performs only $O(1)$ Redis blocklist checks, Lua sliding-window rate limiting, and stateless bot-probe guarding before `call_next` (zero ML latency, zero Redis telemetry reads); Tier 2 (`inspect_and_mitigate` via `BackgroundTasks`) runs pure XGBoost scoring once post-response at calibrated `threshold=0.7558` and writes `blocklist:{identifier}` for Request #4+ (`28/28` tests passing).
*   Built Phase 4 full-stack Security Command Center (`dashboard/`) and backend APIs (`backend/routes/dashboard_api.py`): added `/api/stats`, `/api/blocklist` (`GET`/`POST`/`DELETE`), `/api/ml/telemetry`, `/api/logs/recent`, and `/api/settings` (`GET`/`PATCH`) with `localhost:5173` CORS + `tests/test_dashboard_api.py` (`30/30` tests passing); scaffolded Vite + React + TypeScript + Tailwind v4 + shadcn (`@componentry` registry: `MagneticDock`, `AsciiFlow`, `KineticTextReveal`, `FlippingWordSwap`) across all 6 audited views with redesigned `PRAHARI / <Active View>` top header and `scripts/load_test.js` (`vite build` verified).
*   Added the Disjoint 2-Tier Mermaid architecture diagram to `README.md` (`flowchart TD`) and integrated `dashboard/src/components/MermaidDiagram.tsx` (custom SVG diagram + `View Mermaid Source` / `Copy Mermaid` toggle) into `dashboard/src/pages/HomePage.tsx`.
*   Added `POST /api/settings/reset` (`backend/routes/dashboard_api.py`, exempted in `backend/middleware/rate_limiter.py`) and a **Reset to Recommended** button in `dashboard/src/pages/SettingsPage.tsx` to restore calibrated defaults (`30/30` pytest passing + `vite build` verified).
*   Updated `dashboard/src/components/ui/magnetic-dock.tsx` (`variant="matte"`), `BottomDock.tsx`, `TopBar.tsx`, and `HomePage.tsx` to replace glossy macOS-style gradients, diagonal shine overlays, and glass blur with flat matte charcoal (`#0E100F`/`#141715`) styling (`tsc -b && vite build` verified).
*   Hardened production readiness across backend & frontend: added Redis settings persistence (`gateway:config`) + Redis Pub/Sub multi-worker cache/config invalidation (`backend/redis_client/control_plane.py`), optional `ADMIN_API_KEY` (`X-Admin-Key`) protection with frontend unlock prompt, real `/proxy/{path:path}` upstream reverse proxy (`UPSTREAM_BASE_URL` via `httpx.AsyncClient`), History API URL routing + `React.lazy()` code splitting (entry chunk reduced from `567.80 kB` to `260.92 kB`), and an in-app **Live Gateway Test Harness** on `LiveTrafficPage.tsx` (`32/32` pytest passing + `tsc -b && vite build` verified).
*   Synchronized all project documentation (`README.md`, `Architecture.md`, `Design.md`, `PRD.md`, `Phases.md`, `RUNBOOK.md`, `Rules.md`, `dashboard/README.md`) with the Disjoint 2-Tier architecture, Redis control plane, reverse proxy, and matte Command Center UI, and simplified `RUNBOOK.md` with OS-specific copy-paste Quick Start commands.
*   Switched all dashboard and telemetry chart/table timestamps from UTC to IST (`Asia/Kolkata`, `UTC+05:30`) across `dashboard/src/lib/api.ts`, `LiveTrafficPage.tsx`, `BlocklistPage.tsx`, `LogPipelinePage.tsx`, `MlTelemetryPage.tsx`, and `backend/routes/dashboard_api.py`.
*   Completed final polish & security hardening: restricted `X-Forwarded-For` trust via `TRUSTED_PROXY_IPS` + env-configurable `CORS_ORIGINS`, replaced `ConnectionPool` with `BlockingConnectionPool(max_connections=200, timeout=2.0)` to eliminate `MaxConnectionsError` quota leakage under burst concurrency, added `Trigger 429 Quota` + interactive chart hover inspection on `LiveTrafficPage.tsx`, resolved all 3 `oxlint` warnings (`0 warnings, 0 errors`), created `scripts/benchmark_gateway.py` (`432.6 req/s`, `0` leakage on 150-call burst), and checked off Phase 4 in `Phases.md`.

## 🚧 Active File / Current Focus
*   All Phase 1–4 deliverables are complete, hardened, benchmarked (`32/32` pytest, `0` lint warnings, `tsc -b && vite build` clean), and ready to commit/push.

## 🎯 Next Steps (Immediate)
1.  Commit and push final verified state to `origin/main`.

## 📝 Developer Notes & Context
*   The developer is leveraging knowledge of time-complexity algorithms for the Lua backend and modern web development (JS/React) for the dashboard.
*   Memory constraints exist on the host machine; large CSV files MUST be processed in chunks. No exceptions.
*   Model artifacts and feature schema in `models/` are prepped for zero-copy inference integration in Phase 3.
*   Virtual environment at `.venv/` - activate with `.venv\Scripts\activate` (Windows) or `source .venv/bin/activate` (Linux/Mac).
*   **Session Wrap-Up Rule:** Always follow [UPDATE_PROMPT.md](file:///c:/Users/asus/OneDrive/Documents/Projects/Prahari/UPDATE_PROMPT.md) when modifying project files—update `Memory.md` (Tasks, Current Focus, Next Steps) and append a structured session entry to `DEVLOG.md`.
# Project Phases & Roadmap

## Phase 1: Data Engineering & ML Pipeline
**Goal:** Process raw server logs and train the abuse detection model.
* [x] Set up streaming chunked Pandas reader in `data_pipeline/log_parser.py` to keep RAM usage $O(1)$.
* [x] Sanitize data and add CRC32 Write-Ahead Log + atomic checkpointing (`--resume`).
* [x] Extract 14 behavioral features (`request_velocity`, `requests_per_ip`, `ip_4xx_ratio`, `ip_404_ratio`, `url_path_entropy`, UA heuristics, URL shape).
* [x] Support Apache access, Apache error, and Linux syslog formats (`--type`).
* [x] Train regularized XGBoost with 5-fold IP-disjoint cross-validation and PR-curve threshold calibration (`data_pipeline/train_model.py`).
* [x] Export `.json`, `.pkl`, `feature_metadata.json`, and `evaluation_metrics.json` into `models/`.

## Phase 2: Gateway Core & Distributed Concurrency
**Goal:** Build the FastAPI reverse proxy and atomic rate limiter.
* [x] Initialize FastAPI gateway (`backend/main.py`, `backend/routes/api.py`) with `/health`, `/api/v1/*`, and configurable `/proxy/{path:path}` upstream forwarding.
* [x] Write `scripts/rate_limit.lua` implementing atomic Sliding Window Counter using Redis Sorted Sets (`ZSET`).
* [x] Integrate Lua execution and per-worker `429` short-circuit cache into `RateLimitMiddleware`.
* [x] Integrate live Redis execution and concurrency tests (`tests/test_redis_integration.py` — 0 leakage on 40 concurrent requests).

## Phase 3: ML Integration & Dynamic Mitigation
**Goal:** Connect the ML model to live traffic via Disjoint 2-Tier Screening.
* [x] Load XGBoost artifacts into `app.state.ml_detector` at startup (`AbuseDetector`).
* [x] Implement Tier 1 `check_tier1_probe_guard` (`0 ms` ML latency) and Tier 2 post-response `BackgroundTasks` ML scoring (`inspect_and_mitigate`).
* [x] Dynamically persist abusive IPs/keys into Redis `blocklist:*` with TTL to block Request `#4+` with `HTTP 403`.
* [x] Expose `/api/v1/security/status` and ML readiness in `/health` (`tests/test_ml_integration.py`).

## Phase 4: Security Command Center, Control Plane & Production Hardening
**Goal:** Build the operational UI, multi-worker control plane, and load-test harness.
* [x] Build 6 code-split React views (`/`, `/traffic`, `/blocklist`, `/ml`, `/logs`, `/settings`) wired to `/api/stats`, `/api/blocklist`, `/api/ml/telemetry`, `/api/logs/recent`, `/api/settings`, and `/api/settings/reset` (`32/32` pytest passing).
* [x] Persist runtime gateway configuration in Redis (`gateway:config`) across restarts and synchronize multi-worker caches/configs via Redis Pub/Sub (`prahari:control_channel`).
* [x] Protect `/api/*` admin routes behind optional timing-safe `ADMIN_API_KEY` (`X-Admin-Key`) authentication + UI unlock prompt.
* [x] Add isolated Live Gateway Test Harness (`Send 10x Ping`, `Trigger 429 Quota`, `Simulate 404 Scan`, `Copy curl`) and upstream proxy configuration (`UPSTREAM_BASE_URL`).
* [x] Write multi-scenario `k6` benchmark script (`scripts/load_test.js`) and Python async load runner (`scripts/benchmark_gateway.py`).
* [x] Execute live Redis concurrency benchmark (`scripts/benchmark_gateway.py`: 1,500 requests at 432.6 req/s + 150 concurrent burst with `0` quota leakage; optional `k6` CLI script included for external load testing).

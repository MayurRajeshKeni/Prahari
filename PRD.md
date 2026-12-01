# Project Requirement Document (PRD)

## 1. Project Name
**Project Prahari** (Distributed Rate Limiter, ML Abuse Gateway & Security Command Center)

## 2. Objective
Build an intelligent, distributed API gateway and reverse proxy that intercepts incoming HTTP traffic, enforces atomic sliding-window rate-limiting rules, and dynamically detects and mitigates bot/abuse traffic using an asynchronous machine learning classifier backed by a real-time operations console.

## 3. Target Users
* **Backend Engineers & System Admins:** To protect upstream microservices and APIs from volumetric floods, automated path scanning, and stealth scraping.
* **API Providers:** To enforce tier-based API quotas reliably across distributed clients with live threshold tuning and blocklist controls.

## 4. Core Features
* **Distributed Rate Limiting:** Atomic Sliding Window Counter via Redis Sorted Sets (`ZSET`) and Lua (`scripts/rate_limit.lua`).
* **Disjoint 2-Tier Security Screening:**
  * *Tier 1 (Inline, 0 ms ML latency):* Redis blocklist check (`403`), Lua rate limiting (`429`), and stateless bot-probe guard (`403`).
  * *Tier 2 (Async `BackgroundTasks`):* Redis behavioral feature aggregation (`request_velocity`, `ip_4xx_ratio`, `ip_404_ratio`, `url_path_entropy`) scored by XGBoost (`threshold = 0.7558`).
* **Configurable Reverse Proxy (`/proxy/{path:path}`):** Pooled `httpx.AsyncClient` forwarding protected traffic to `UPSTREAM_BASE_URL`.
* **Persistent Control Plane & Multi-Worker Sync:** Settings stored in Redis (`gateway:config`) survive restarts and broadcast live updates/evictions across workers via Redis Pub/Sub (`prahari:control_channel`).
* **Data Pipeline:** $O(1)$ chunked log ingestion (`data_pipeline/log_parser.py`) with CRC32 WAL & checkpoint recovery for XGBoost training (`data_pipeline/train_model.py`).
* **Security Command Center (`dashboard/`):** Real-time 6-view React UI with optional `ADMIN_API_KEY` (`X-Admin-Key`) authentication, Redis blocklist CRUD, ML telemetry, WAL/log stream inspection, and an isolated live traffic simulator.

## 5. Out of Scope (Current Release)
* End-user account registration / OAuth workflows (gateway enforces API keys / IPs + single-token admin auth via `ADMIN_API_KEY`).
* Billing or Stripe quota metering integration.
* Automated online retraining (model artifacts are updated via the offline training pipeline).

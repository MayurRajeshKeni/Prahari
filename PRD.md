# Product Requirements Document (PRD) — Project Prahari

**Product:** Distributed Rate Limiter, Disjoint ML Abuse Gateway & Security Command Center  
**Version:** `0.2.0`  
**Status:** Implemented & Verified (`32/32` pytest passing, `0` burst quota leakage)

---

## 1. Problem Statement & Threat Model

Public HTTP APIs and microservices face three distinct traffic abuse vectors that naive rate limiters fail to solve simultaneously:
1. **Volumetric Concurrency Bursts:** Concurrent requests hitting non-atomic rate limiters (`GET` -> `INCR`) exploit TOCTOU race conditions to exceed quota caps.
2. **Slow-and-Low Enumeration Scrapers:** Automated bots throttle request speed below fixed quota thresholds (`< 100 req/min`) and spoof browser User-Agents while systematically scanning sequential endpoints or forcing `404` probes.
3. **Exploit / Vulnerability Probes:** Automated scripts probe high-signal targets (`/.env`, `/.git`, `/wp-login.php`, `/phpmyadmin`) before behavioral history accumulates.

Running ML scoring *synchronously* before every request protects accuracy at the cost of hurting normal users' latency. **Project Prahari** solves this by placing an $O(1)$ atomic Redis + Lua gate in front of upstream services, deferring 14-feature XGBoost scoring post-response (`0 ms` ML tax on allowed traffic), and operating an isolated Command Center for live control.

---

## 2. Target Personas & Jobs-to-be-Done

| Persona | Primary Needs | Prahari Solution |
| :--- | :--- | :--- |
| **API Platform Engineer** | Drop-in reverse proxy preventing quota leaks across multi-worker gateways without hurting p95 latency. | `/proxy/{path}` forwarding via pooled `httpx.AsyncClient`, atomic `scripts/rate_limit.lua`, `BlockingConnectionPool`, and Redis Pub/Sub worker sync. |
| **Security Operator (SOC)** | Real-time visibility (`IST`) into `200`/`429`/`403` traffic, instant IP banning/unblocking, and live threshold tuning without server restarts. | 6-view matte Security Command Center (`/traffic`, `/blocklist`, `/ml`, `/logs`, `/settings`) with optional `X-Admin-Key` auth and persistent Redis config. |
| **ML / Data Engineer** | Crash-safe offline log parsing on gigabyte access logs and leak-free model evaluation before deploying weights. | $O(1)$ RAM `log_parser.py` with Immediate-Update CRC32 WAL + `--resume` checkpoints, IP-disjoint `StratifiedGroupKFold`, and PR-curve calibration. |

---

## 3. Functional Requirements & Verification Matrix

| ID | Requirement | Implementation | Verified By |
| :--- | :--- | :--- | :--- |
| **FR-01** | **Atomic Sliding-Window Quota:** Enforce rolling millisecond windows per API key or client IP with zero race-condition leakage under concurrency. | `scripts/rate_limit.lua` (`ZREMRANGEBYSCORE`, `ZCARD`, `ZADD`, `PEXPIRE`) + `BlockingConnectionPool(max_connections=200)`. | `tests/test_redis_integration.py` + `scripts/benchmark_gateway.py` (`0` leakage across 150 burst calls) |
| **FR-02** | **Disjoint 2-Tier Security Screening:** Block active blacklists & automated exploit probes synchronously (`0 ms` ML delay); score stealthy abuse asynchronously post-response and ban Repeat #4+. | `RateLimitMiddleware` Tier 1 gate + `check_tier1_probe_guard` + post-response `BackgroundTasks` (`inspect_and_mitigate`). | `tests/test_ml_integration.py` (pre-upstream `403` on Request #1; ML `403` on Request #4+) |
| **FR-03** | **Configurable Reverse Proxy:** Protect real external services behind an arbitrary upstream origin (`UPSTREAM_BASE_URL`), stripping hop-by-hop headers and preserving `X-Forwarded-For`. | `/proxy` & `/proxy/{path:path}` in `backend/routes/api.py` (`503` unconfigured, `502` unreachable). | `tests/test_dashboard_api.py::test_settings_persistence_and_reverse_proxy` |
| **FR-04** | **Multi-Worker Persistence & Sync:** Rate limits, thresholds, and blocklist evictions survive Uvicorn restarts and propagate immediately across worker processes. | `gateway:config` persistence + `prahari:control_channel` Pub/Sub in `backend/redis_client/control_plane.py`. | `tests/test_dashboard_api.py::test_settings_persistence_and_reverse_proxy` |
| **FR-05** | **Control Plane Security:** Prevent spoofed `X-Forwarded-For` quota evasion and optionally lock down `/api/*` admin routes behind timing-safe API keys. | `TRUSTED_PROXY_IPS` CIDR check, configurable `CORS_ORIGINS`, `require_admin_auth` (`X-Admin-Key`), UI sessionStorage unlock bar. | `tests/test_rate_limiter.py`, `tests/test_dashboard_api.py::test_admin_auth_enforcement` |
| **FR-06** | **Crash-Durable Log Ingestion & Training:** Parse Apache Access, Apache Error, and Linux Syslog in constant RAM with crash recovery and export leak-free XGBoost artifacts. | `data_pipeline/log_parser.py` (Immediate-Update CRC32 WAL, `--resume`) & `data_pipeline/train_model.py`. | `tests/test_log_parser.py`, `tests/test_train_model.py` |
| **FR-07** | **Live Security Command Center:** Real-time dashboard with IST telemetry, manual/bulk blocklists, ML score histograms, WAL checkpoint visibility, and an isolated traffic test harness. | Code-split React 19 UI (`dashboard/src/pages/*`) backed by `/api/*` endpoints. | `tsc -b && vite build`, `oxlint` (`0 warnings, 0 errors`), `tests/test_dashboard_api.py` |

---

## 4. Non-Functional Requirements & Observed SLOs

* **Throughput & Tail Latency (Verified Locally):** Sustained **`432.6 req/s`** (`1,500` distributed calls at `concurrency=60`) with `p50: 126.91 ms`, `p95: 142.95 ms`, and **`0`** burst quota leakage against live Redis.
* **Bounded Memory Footprint:**
  * *Redis Telemetry:* Gateway events capped at `500` entries (`LTRIM 0 499`), per-IP URL history capped at `64`, latencies capped at `200`, and time-series buckets auto-expire in `3600s`.
  * *Per-Worker Cache:* `_local_block_cache` capped at `10,000` entries with expired-entry sweeping.
  * *Offline Log Parser:* Strict $O(1)$ RAM via `10,000`-line streaming chunks and bounded `10,000`-IP LRU tracker.
* **Resilience (Fail-Open Gateway):** If Redis becomes unreachable, normal proxied traffic fails open with `X-RateLimit-Error: Service Degraded` rather than cascading into a total API outage.
* **Frontend Payload Budget:** Lazy route-level chunking keeps the initial entry bundle at **`261.70 kB`** (`82.42 kB` gzip).

---

## 5. Out of Scope (Deferred to V2 Infrastructure Scale-Out)

* TLS termination & HTTP/2 / gRPC / WebSocket proxying (intended for an edge Nginx/Envoy hop in front of Prahari).
* Multi-region Redis Cluster / Sentinel orchestration and Prometheus `/metrics` OpenTelemetry exporters.
* Scheduled continuous model retraining pipelines with drift detection.

# Architecture & System Design — Project Prahari

This document specifies the internal data flow, Redis data model, 14-feature ML contract, multi-worker synchronization, and failure-mode behavior of **Project Prahari**.

---

## 1. High-Level Two-Plane Architecture

Prahari separates **hot-path request enforcement (Data Plane)** from **runtime configuration & telemetry aggregation (Control Plane)** and **offline training (Data Pipeline)**:

```mermaid
flowchart LR
    subgraph Edge["Client & Edge"]
        C["HTTP Clients / Browsers / Bots"]
    end

    subgraph Workers["FastAPI Gateway Workers (Uvicorn --workers N)"]
        T1["Tier 1 Gate (0 ms ML Tax)\n1. Redis Blocklist (403)\n2. Local Cache (429)\n3. Lua ZSET Quota (429)\n4. Stateless Probe Guard (403)"]
        Proxy["Router / Reverse Proxy\n(/api/v1/* & /proxy/{path})"]
        T2["Tier 2 Async ML\n(BackgroundTasks)\n14-Feature Vector -> XGBoost"]
        PubSub["Pub/Sub Listener Task\n(prahari:control_channel)"]
    end

    subgraph Redis["Redis 7.x State & Control Store"]
        RK_Rate["rate_limit:* (ZSET)"]
        RK_Block["blocklist:* (STRING + TTL)"]
        RK_ML["ml_stats:* (HASH)\nml_urls:* (LIST <= 64)"]
        RK_Met["metrics:ts:* (HASH)\nmetrics:gateway:events (LIST <= 500)"]
        RK_Cfg["gateway:config (JSON)"]
    end

    subgraph Admin["Security Command Center (React 19 + Vite)"]
        UI["6 Lazy Routes (IST UI)\nX-Admin-Key Unlock"]
    end

    C --> T1
    T1 -- "Allowed" --> Proxy
    Proxy --> Upstream["Configured UPSTREAM_BASE_URL\n(via pooled httpx.AsyncClient)"]
    Proxy -. "Post-Response" .-> T2

    T1 <--> RK_Block
    T1 <--> RK_Rate
    T2 <--> RK_ML
    T2 -- "score >= 0.7558 & req >= 3" --> RK_Block
    T2 --> RK_Met

    UI -- "Admin REST (/api/*)" --> Workers
    Workers <--> RK_Cfg
    PubSub <--> Redis
```

---

## 2. Disjoint 2-Tier Request Lifecycle (`sequenceDiagram`)

```mermaid
sequenceDiagram
    autonumber
    participant Client
    participant Tier1 as RateLimitMiddleware (Tier 1)
    participant Redis as Redis (Lua + State)
    participant Route as Upstream /proxy/* Handler
    participant Tier2 as BackgroundTasks (Tier 2 ML)

    Client->>Tier1: HTTP Request (X-API-Key / Trusted XFF / IP)
    Tier1->>Redis: PIPELINE EXISTS + TTL blocklist:{id}
    alt Previously Blacklisted
        Redis-->>Tier1: ttl > 0
        Tier1-->>Client: 403 Forbidden (Access forbidden)
    else Not Blocked
        Tier1->>Tier1: Check _local_block_cache (429 short-circuit)
        Tier1->>Redis: EVALSHA rate_limit.lua (now_ms, window_ms, limit)
        alt Quota Exceeded
            Redis-->>Tier1: {0, 0, retry_after}
            Tier1-->>Client: 429 Too Many Requests + Cache in RAM
        else Within Quota
            Tier1->>Tier1: check_tier1_probe_guard(path, UA)
            alt Bot Probe Match (/.env, wp-login)
                Tier1->>Redis: SETEX blocklist:{id}
                Tier1-->>Client: 403 Forbidden (Pre-Upstream)
            else Clean Traffic
                Tier1->>Route: Forward request (call_next)
                Route-->>Client: 200 OK / Upstream Response (0 ms ML delay)
                Route--)Tier2: Trigger async inspect_and_mitigate()
                Tier2->>Redis: Single Pipeline (ml_stats + ml_urls)
                Tier2->>Tier2: Score 14 float32 features via XGBoost
                opt requests >= 3 and score >= 0.7558
                    Tier2->>Redis: SETEX blocklist:{id} (Blocks Req #4+)
                end
                Tier2->>Redis: LPUSH metrics:gateway:events + HINCRBY metrics:ts:*
            end
        end
    end
```

---

## 3. Redis Keyspace & Data Model Contract

Every distributed key inside Redis has bounded cardinality or explicit TTL cleanup:

| Key Pattern | Redis Type | TTL / Bound | Producer | Consumer |
| :--- | :--- | :--- | :--- | :--- |
| `rate_limit:{id}` | `ZSET` | `PEXPIRE window_ms + 1000ms` | `scripts/rate_limit.lua` | `scripts/rate_limit.lua`, `/api/v1/quota` |
| `blocklist:{id}` | `STRING` (JSON) | `ml_block_ttl_seconds` (default `300s`) | Tier 1 probe guard, Tier 2 ML, `POST /api/blocklist` | Tier 1 gate, `/api/blocklist`, `/api/v1/security/status` |
| `ml_stats:{id}` | `HASH` | `ML_BEHAVIOR_WINDOW_SECONDS` (`300s`) | Tier 2 (`record_and_extract_behavioral_features`) | Tier 2 XGBoost inference |
| `ml_urls:{id}` | `LIST` | Trimmed `<= 64`, TTL `300s` | Tier 2 (`LPUSH` + `LTRIM 0 63`) | Tier 2 Shannon `url_path_entropy` |
| `metrics:gateway:allowed` / `rate_limited` / `ml_blocked` | `STRING` (int) | Persistent counters (`INCR`) | Tier 1 & Tier 2 (`record_gateway_metric`) | `/api/stats`, `/api/blocklist`, `/api/ml/telemetry` |
| `metrics:ts:{epoch_10s}` | `HASH` | `3600s` (10-second buckets) | `record_gateway_event()` | `/api/stats` (`5m`/`15m`/`1h` time-series) |
| `metrics:gateway:events` | `LIST` (JSON) | Trimmed `<= 500`, TTL `86400s` | `record_gateway_event()` | `/api/logs/recent`, `/api/ml/telemetry` |
| `metrics:ml:latencies` | `LIST` (float ms) | Trimmed `<= 200`, TTL `3600s` | `record_gateway_event()` | `/api/ml/telemetry` (`p50` / `p99` ms) |
| `gateway:config` | `STRING` (JSON) | Persistent (deleted on `/settings/reset`) | `PATCH /api/settings` | FastAPI `lifespan` startup & Pub/Sub reload |
| `prahari:control_channel` | `PUBSUB` | Transient broadcast | `DELETE /api/blocklist*`, `PATCH`/`POST /api/settings*` | All Uvicorn workers (`control_plane_listener`) |

---

## 4. Machine Learning Pipeline & Schema Parity (`14` Features)

Feature extraction in `data_pipeline/log_parser.py` (offline CSV training) and `backend/ml_integration/detector.py` + `redis_telemetry.py` (online inference) shares the exact ordered 14-column schema from `models/feature_metadata.json`:

1. **Request Context:** `status`, `size`, `hour` (UTC hour), `url_depth`, `has_query`, `is_static`
2. **Client Fingerprint:** `ua_length`, `is_bot_ua`, `is_mobile_ua`
3. **Behavioral History (Stateful):** `request_velocity` (seconds since prior request), `requests_per_ip`, `ip_4xx_ratio`, `ip_404_ratio`, `url_path_entropy` (Shannon entropy over sliding 64-URL window)

* **Training Hygiene (`data_pipeline/train_model.py`):** Uses external ground-truth actor labels (`access_labels.csv`), IP-disjoint `StratifiedGroupKFold` cross-validation (preventing same-IP leakage between train and validation folds), L1/L2 penalties (`reg_alpha=2.0`, `reg_lambda=8.0`, `max_depth=4`), and Precision-Recall threshold calibration (`threshold = 0.7558`).

---

## 5. Failure Modes & Degraded Operations Matrix

| Failure Scenario | System Response | Protection / Recovery Mechanism |
| :--- | :--- | :--- |
| **Redis Unreachable on Request** | Gateway stays up; request forwarded (`X-RateLimit-Error: Service Degraded`). | Fail-open exception handler in `RateLimitMiddleware.dispatch()`. |
| **High Concurrency Connection Spike (`> 50` sockets)** | Coroutines wait briefly for an available pooled socket instead of throwing `MaxConnectionsError`. | `aioredis.BlockingConnectionPool(max_connections=200, timeout=2.0)` ensures `0` fail-open leakage. |
| **Untrusted Client Spoofs `X-Forwarded-For`** | Spoofed header ignored; client rate-limited by true socket IP. | `TRUSTED_PROXY_IPS` CIDR validation inside `get_client_identifier()`. |
| **Missing / Unreachable `UPSTREAM_BASE_URL` on `/proxy/*`** | Returns structured JSON error without crashing gateway workers. | `HTTP 503` (unconfigured) or `HTTP 502` (`httpx.RequestError`). |
| **Uvicorn Worker Restart** | Custom rate limits, ML thresholds, and upstream URL survive restart. | `load_persisted_config()` reads `gateway:config` from Redis in `lifespan`. |
| **Admin Unblocks IP in Multi-Worker Cluster** | Every Uvicorn worker evicts stale `429` cache immediately. | `prahari:control_channel` Pub/Sub broadcast triggers `remove_local_block_entry()`. |
| **Power Loss Mid-Log Ingestion (`log_parser.py`)** | Zero duplicate/torn rows on restart. | Immediate-Update CRC32 WAL + `truncate(output_offset)` + REDO on `--resume`. |

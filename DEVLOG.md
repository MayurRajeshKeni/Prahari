# Development Log - Session 2026-08-20

## 1. What Was Built Today (High-Level Summary)
Built a memory-efficient log parser (`data_pipeline/log_parser.py`) that reads massive web server log files in small chunks (10,000 lines at a time), parses each line using regex into structured fields, extracts behavioral features for ML training (request velocity, URL patterns, User-Agent anomalies), and outputs clean CSV data ready for XGBoost model training.

## 2. Significance & Engineering Purpose
This component sits at the start of the ML pipeline (Phase 1). Production API gateways generate gigabytes of logs daily—loading all into RAM crashes the process. Chunked streaming keeps memory usage constant (O(1) w.r.t. file size) regardless of log volume. The extracted features (IP velocity, bot-like UA, request patterns) are the exact signals the XGBoost model needs to distinguish benign users from scrapers/bots in Phase 3.

## 3. Core Code Concepts Explained Simply

**Key Functions/Methods:**
- `read_logs_chunked()` — Generator yielding DataFrames of 10k rows; uses Python iterator protocol to stream from disk
- `parse_log_line()` — Regex with named capture groups extracts 8 fields from combined log format
- `extract_features()` — Vectorized Pandas ops: `dt.hour`, `str.contains()`, `groupby().diff()` for per-IP velocity
- `clean_data()` — Drops duplicate rows, removes columns with ≤1 unique value, fills numeric NaNs with median

**Time & Space Complexity:**
- Time: O(N) single pass through file; feature extraction is vectorized (C-speed)
- Space: O(chunk_size) = O(1) w.r.t. total file size; only one chunk in memory at a time

**Why Not the Naive Way?**
`pd.read_csv(file)` loads entire file → RAM. A 10GB log file on an 8GB machine = OOM kill. Chunking processes 10k rows, releases memory, processes next 10k — constant footprint.

## 4. Viva / Interview Quick-Check

**Q:** How does `read_logs_chunked` avoid loading the full file into memory?  
**A:** It's a Python generator (`yield`) that reads line-by-line, accumulates 10k parsed dicts, yields a DataFrame, then clears the list — only one chunk exists in RAM at any moment.

**Q:** Why use `groupby('ip')['timestamp'].diff()` for request velocity?  
**A:** Computes time delta between consecutive requests per IP in vectorized C code; O(N) vs O(N²) loop. Identifies burst traffic (bot signature).

**Q:** What happens if a log line doesn't match the regex?  
**A:** `parse_log_line` returns `None`; the chunk builder skips it — malformed lines are silently dropped, keeping pipeline robust.

---

# Development Log - Session 2026-08-30

## 1. What Was Built Today (High-Level Summary)
Completed Phase 1 of Project Prahari by building a synthetic Apache access log generator (`data_pipeline/generate_sample_logs.py`), testing the multi-format log parser on 3 distinct log formats (Apache error, Linux syslog, and Apache access), and implementing the end-to-end XGBoost model training script (`data_pipeline/train_model.py`) that outputs production-ready model artifacts (`.json` and `.pkl`) along with runtime feature metadata.

## 2. Significance & Engineering Purpose
This milestone completes the data science foundation of Prahari. To protect live API endpoints against sophisticated scrapers and DDoS traffic in Phase 3, the gateway needs a trained binary classifier capable of distinguishing human browsing patterns from automated attack vectors based on behavioral features. By exporting both the serialized model and schema metadata (`feature_metadata.json`), the FastAPI gateway can load and execute zero-copy inferences in real time.

## 3. Core Code Concepts Explained Simply

**Key Functions/Methods:**
- `generate_apache_access_logs()` — Synthesizes realistic HTTP access traffic with randomized human inter-arrival pacing (1.5–25s) vs. bot burst intervals (0.01–0.45s).
- `load_and_prepare_data()` — Ingests clean CSV, resolves abuse labels via behavioral heuristics, and fills null values.
- `train_xgboost_model()` — Trains an `XGBClassifier` with class-weight rebalancing (`scale_pos_weight`) to handle real-world class imbalance between benign users and attack traffic.
- `evaluate_model()` — Computes Precision, Recall, F1-Score, ROC-AUC (1.0000 on test split), and ranks feature importances (`request_velocity` = 66.7%, `requests_per_ip` = 12.5%, `ua_length` = 12.2%).
- `export_artifacts()` — Exports native XGBoost JSON (`xgboost_abuse_model.json`), Joblib pickle (`xgboost_abuse_model.pkl`), feature metadata, and metrics.

**Time & Space Complexity:**
- **Training Time:** $O(M \cdot K \cdot d \cdot n_{\text{trees}})$ where $M$ is sample count (35,000), $K$ is feature count (11), and $d$ is max tree depth (5) — completes in sub-second CPU time.
- **Inference Time (Phase 3 Gateway):** $O(\text{depth} \cdot n_{\text{trees}})$ per request — executes in $<0.5\text{ ms}$, ensuring near-zero gateway latency overhead.

**Why Not the Naive Way?**
A naive approach would use hardcoded regex or static IP rules. However, attackers continuously rotate IPs and spoof User-Agents. Combining multiple behavioral signals (request velocity, volume density, URI depth) into a gradient-boosted decision tree allows the gateway to catch attackers even when they forge individual header fields.

## 4. Viva / Interview Quick-Check

**Q:** Why is `request_velocity` the top feature in the XGBoost model (~67% importance)?  
**A:** Automated bots and scrapers execute HTTP requests in rapid programmatic bursts (<500ms), creating an unambiguous mathematical separation from human click intervals.

**Q:** Why did we export both `.json` and `.pkl` formats for the trained model?  
**A:** Native JSON format is cross-platform, version-independent, and safe from pickle deserialization vulnerabilities; `.pkl` enables instant Python loading with scikit-learn compatibility.

**Q:** What is the purpose of `feature_metadata.json`?  
**A:** It records the exact list and order of feature columns expected by the model so the live FastAPI gateway in Phase 3 can construct identical feature vectors for incoming requests without schema drift.

---

# Development Log - Session 2026-09-08

## 1. What Was Built Today (High-Level Summary)
Implemented the core distributed gateway infrastructure for Phase 2:
1. Created an atomic Sliding Window Counter script in Lua (`scripts/rate_limit.lua`) running directly inside Redis via Sorted Sets (`ZSET`).
2. Built asynchronous Redis connection pooling and script SHA registration (`backend/redis_client/client.py`).
3. Implemented `RateLimitMiddleware` and dependency injection (`backend/middleware/rate_limiter.py`) providing standardized HTTP 429 JSON responses and rate-limit headers (`Retry-After`, `X-RateLimit-*`).
4. Created the FastAPI reverse proxy core (`backend/main.py`) with configurable environment settings (`backend/config.py`, `.env.example`) and API routes (`backend/routes/api.py`).
5. Created an automated test suite (`tests/test_rate_limiter.py`) with 10 passing tests verifying atomic window enforcement, quota resets, fail-open resilience, and client IP isolation.

## 2. Significance & Engineering Purpose
This milestone establishes the high-performance traffic control foundation of Project Prahari. In distributed architectures, naive rate limiting in Python process memory suffers from double-counting and race conditions under concurrent requests. By delegating sliding-window calculations to an atomic Lua script executed inside Redis via `EVALSHA`, we ensure:
- Zero race conditions across distributed gateway replicas.
- O(1) network overhead per check by caching script SHAs.
- Precise millisecond sliding-window granularity with exact `retry_after` calculation.
- Memory leak prevention via automatic `PEXPIRE` key lifecycle management.

## 3. Core Code Concepts Explained Simply

**Key Functions/Methods:**
- `scripts/rate_limit.lua` — Prunes timestamps older than `now - window` (`ZREMRANGEBYSCORE`), checks count (`ZCARD`), adds current timestamp (`ZADD`), and sets key TTL (`PEXPIRE`).
- `init_redis()` — Establishes `redis.asyncio.ConnectionPool` and pre-compiles the Lua script SHA using `register_script`.
- `RateLimitMiddleware.dispatch()` — Intercepts non-exempt HTTP requests, extracts client identity (supporting `X-Forwarded-For` and `X-API-Key`), invokes atomic Redis evaluation, and injects standard rate-limit headers.
- `get_client_identifier()` — Resolves unique client fingerprints prioritizing API keys, upstream load-balancer headers, and socket addresses.

**Time & Space Complexity:**
- **Time Complexity:** $O(\log N + M)$ where $N$ is total elements in the client's ZSET and $M$ is the number of expired items pruned. Since $N \le \text{limit}$ (e.g. 100), execution completes in $<1\text{ ms}$.
- **Space Complexity:** $O(\text{limit})$ memory per active client in Redis. Keys automatically expire after the window duration via `PEXPIRE`, yielding $O(1)$ idle state.

**Why Not the Naive Way?**
The naive way executes separate Redis commands (`ZREMRANGEBYSCORE`, then `ZCARD`, then `ZADD`). In a concurrent environment with multiple clients hitting the gateway at the same millisecond, two requests can both read `count = 99` and both succeed, leaking through a hard quota of 100 (TOCTOU: Time-of-Check to Time-of-Use race condition). An in-engine Lua script runs single-threaded and atomically inside Redis, preventing concurrency leaks entirely.

## 4. Viva / Interview Quick-Check

**Q:** Why use Redis Sorted Sets (`ZSET`) instead of simple Redis counters (`INCR`) for rate limiting?  
**A:** `INCR` only supports fixed-window counters, which suffer from the "boundary burst" problem (a client sends 100 requests at 00:59 and 100 requests at 01:00, achieving 200 requests within 2 seconds). `ZSET` stores request timestamps as scores, enabling a true rolling sliding window.

**Q:** What is the benefit of registering the Lua script (`register_script`) instead of sending the script text each time?  
**A:** It computes the SHA1 digest of the script once and executes via `EVALSHA`. This drastically minimizes network payload between FastAPI and Redis on every request.

**Q:** How does the gateway handle Redis outages or network partitions?  
**A:** The middleware implements a fail-open pattern with an `X-RateLimit-Error: Service Degraded` header, ensuring critical backend availability is maintained during temporary datastore hiccups.

---

# Development Log - Session 2026-09-10

## 1. What Was Built Today (High-Level Summary)
Hardened the Sliding Window rate limiter infrastructure against cache stampedes, thundering herds, and Redis CPU saturation under high-velocity attacks:
1. **Redis TTL Safety Buffer & Continuous Expiration (`scripts/rate_limit.lua`)**: Added a 1,000 ms safety buffer (`window_ms + 1000`) to `PEXPIRE` to protect against premature key eviction caused by clock drift or latency. Ensured `PEXPIRE` is invoked during both allowed and blocked request branches so active DDoS bursts don't let keys expire ungracefully.
2. **In-Memory Short-Circuit Defense (`backend/middleware/rate_limiter.py`)**: Implemented local in-memory short-circuit caching (`_local_block_cache`) with bounded memory management (`_MAX_LOCAL_BLOCK_ENTRIES = 10,000`). Repeated requests from an already-blocked client during their `retry_after` window are immediately served `HTTP 429` from memory, eliminating redundant `EVALSHA` round-trips and protecting the Redis single thread from event loop saturation.
3. **Comprehensive Test Suite Expansion (`tests/test_rate_limiter.py`)**: Added test coverage (`test_in_memory_short_circuit_defends_redis`) proving that flood requests during an active block are absorbed in memory without calling Redis. All 11 tests passing.

## 2. Significance & Engineering Purpose
While Redis is the primary state store (precluding traditional database cache miss stampedes), high-throughput gateways face adjacent risks:
- **Connection & CPU Stampede on Redis:** A single abusive client sending 50,000 req/sec can saturate the Redis event loop, degrading latency for legitimate users across the system. Local in-memory short-circuiting drops these requests at wire speed in FastAPI memory.
- **Clock Drift & Premature Eviction:** Setting TTL to exactly `window_ms` risks edge-case eviction while requests are still valid. A 1s buffer guarantees monotonic window integrity.

## 3. Core Code Concepts Explained Simply

**Key Functions/Methods:**
- `_get_short_circuit_retry(identifier, now)` — Constant-time ($O(1)$) dictionary lookup in Python RAM to check if client is within an active block window.
- `_record_short_circuit(identifier, retry_after, now)` — Records blocked client with TTL expiration and enforces maximum entry bounds to prevent memory bloat under spoofed IP attacks.
- `clear_local_block_cache()` — Utility function for deterministic test teardown and cache eviction.

## 4. Viva / Interview Quick-Check

**Q:** Does a classic cache stampede happen in this rate limiter?  
**A:** No. Redis is the primary datastore, not a cache in front of a slow SQL database. A missing key simply means the client was idle and is granted a new sliding window without triggering heavy downstream computations.

**Q:** How does in-memory short-circuiting prevent Redis event loop starvation?  
**A:** Once Redis rejects a client and assigns a `retry_after` duration, FastAPI caches that block timestamp locally in RAM. All subsequent burst requests from that client are rejected with HTTP 429 directly in Python, saving thousands of network calls and Lua executions on Redis.

---

# Development Log - Session 2026-12-01

## 1. What Was Built Today (High-Level Summary)
Upgraded the log ingestion pipeline (`data_pipeline/log_parser.py`) from in-memory batch buffering to true $O(1)$ streaming CSV persistence backed by DBMS-style durability primitives and stateful cross-chunk behavioral features:
1. **True Streaming CSV Persistence:** Replaced `all_chunks` accumulation in `process_logs()` with incremental per-chunk CSV appending and byte-offset tracking (`read_logs_chunks_with_offsets()`).
2. **Immediate-Update Write-Ahead Log (`WriteAheadLog`):** Logs LSN-ordered `WRITE_CHUNK` records (byte offsets, schema columns, CSV payload, `zlib.crc32` checksum) and `fsync`s the WAL before mutating the output CSV, then writes a `COMMIT` record after the CSV is `fsync`ed.
3. **Atomic Checkpoints & Crash Recovery (`CheckpointManager`):** Persists checkpoints atomically via temp-file + `os.fsync()` + `os.replace()` every `--checkpoint-interval` chunks, truncates the WAL, and supports `--resume` recovery (including tearing-safe output truncation + WAL redo and log tailing).
4. **Cross-Chunk Stateful Behavioral Signals (`IPStateTracker`):** Added a bounded LRU per-IP tracker (`max_ips=10000`, `url_window=64`) serialized across checkpoints and WAL deltas to compute continuous `request_velocity` and `requests_per_ip`, cumulative `ip_4xx_ratio` and `ip_404_ratio`, and sliding-window Shannon `url_path_entropy`.
5. **Leak-Free Ground-Truth Labeling & Retraining (`generate_sample_logs.py`, `train_model.py`):** Removed deterministic feature-based heuristic labeling from `train_model.py`. Updated `generate_sample_logs.py` to generate 4 traffic personas (including bursty asset-loading humans and slow-and-low enumeration bots with spoofed UAs) alongside external actor labels (`access_labels.csv`), switched `train_model.py` to IP-disjoint `StratifiedGroupKFold`, and retrained the 14-feature XGBoost model (`models/`).
6. **Automated Durability, Feature & Training Tests (`tests/test_log_parser.py`, `tests/test_train_model.py`):** Added 9 new tests verifying WAL/checkpoint recovery, cross-chunk IP state, error ratios, URL entropy, external label enforcement, and IP-disjoint train/test splitting.
7. **Phase 2 Live Redis Integration (`WSL2 Ubuntu`, `.env`, `tests/test_redis_integration.py`):** Installed and launched `redis-server` in WSL2 Ubuntu, configured `.env`, added live Redis + Lua integration tests (verifying `/health`, `/api/v1/quota`, `HTTP 429` + `2s` window recovery, and `40` concurrent requests with zero race-condition leakage), and probed a live Uvicorn gateway (`23/23` tests passing).

## 2. Significance & Engineering Purpose
Previously, `read_logs_chunked()` streamed 10,000-line batches, but `process_logs()` still collected all chunks into a list (`all_chunks`) and held the entire dataset in RAM before writing a single CSV at the end ($O(N)$ memory, zero crash resilience). By streaming directly to disk under an **Immediate-Update WAL + Checkpoint** protocol:
- Multi-gigabyte log files now execute in true **$O(1)$ memory**.
- Process crashes or power loss mid-write cannot leave torn/duplicate rows in the output CSV.
- Long-running ingestion jobs can resume from the last durable byte offset (`--resume`) or tail newly appended log lines without reprocessing earlier chunks.

## 3. Core Code Concepts Explained Simply

**Key Functions/Methods:**
- `read_logs_chunks_with_offsets()` — Reads raw log files in binary mode (`'rb'`) using `readline()` so `f.tell()` returns exact byte offsets for checkpointing and seeking on resume.
- `WriteAheadLog` — Appends `WRITE_CHUNK` (with CRC32) and `COMMIT` records to `<output>.wal.jsonl` with `os.fsync()`, and discards incomplete/corrupted WAL tail records on startup.
- `CheckpointManager` — Atomically writes `<output>.ckpt.json` via a `.tmp` file + `os.fsync()` + `os.replace()`.
- `_recover_from_checkpoint_and_wal()` — Loads the last checkpoint and replays (`REDO`) any uncommitted `WRITE_CHUNK` WAL records by truncating the CSV to `output_offset` before re-writing.
- `IPStateTracker` — Bounded LRU (`OrderedDict`, `max_ips=10000`) maintaining continuous `request_velocity`, `requests_per_ip`, `ip_4xx_ratio`, `ip_404_ratio`, and sliding-window Shannon `url_path_entropy` across chunk boundaries and crash recovery.

**Time & Space Complexity:**
- **Time Complexity:** $O(N)$ linear scan over $N$ log lines, with $O(\text{uncheckpointed WAL})$ recovery time on restart.
- **Space Complexity:** $O(C)$ where $C = 10,000$ lines per chunk ($O(1)$ relative to total file size), plus bounded WAL disk space that resets on every checkpoint.

**Why Not the Naive Way?**
Simply appending chunks directly to a CSV without a WAL or checkpoint causes **torn writes** (half-written lines) and **duplicate rows** if the process crashes between writing the CSV and saving progress. Using Immediate-Update WAL with `output_offset` truncation guarantees all-or-nothing chunk durability without buffering the whole file in RAM.

## 4. Viva / Interview Quick-Check

**Q:** Is this pipeline using an **Immediate Update** or **Deferred (Delayed) Update** WAL protocol?  
**A:** **Immediate Update**, because each chunk is written and `fsync`ed directly to `output.csv` *after* its `WRITE_CHUNK` WAL record is `fsync`ed, but *before* its `COMMIT` record is written to the WAL.

**Q:** Immediate Update usually requires both UNDO and REDO—why doesn't this pipeline store old-value UNDO images?  
**A:** Because CSV ingestion is strictly **append-only** at `output_offset`. Recording the pre-chunk byte length (`output_offset`) lets recovery undo any torn/uncommitted write simply by calling `truncate(output_offset)` before replaying the `WRITE_CHUNK` payload (`REDO`).

**Q:** Why does `read_logs_chunks_with_offsets()` open the file in binary mode (`'rb'`) with `readline()` instead of iterating `for line in f:` in text mode?  
**A:** In Python, iterating a text file with `for line in f:` uses internal read-ahead buffering that disables `f.tell()` (`OSError`), and newline translation makes byte offsets unreliable; binary `readline()` keeps `f.tell()` exact across Windows and Linux.

---

# Development Log - Session 2026-12-01 (Phase 3: ML Integration & Dynamic Mitigation)

## 1. What Was Built Today (High-Level Summary)
Connected the trained 14-feature XGBoost model to the live FastAPI gateway so abusive clients are detected asynchronously and dynamically blacklisted in Redis:
1. **Model Loader & Zero-DataFrame Inference (`backend/ml_integration/detector.py`):** Implemented `AbuseDetector.load()` to load `models/xgboost_abuse_model.json` and `models/feature_metadata.json` into `app.state.ml_detector` once on startup (`backend/main.py`), scoring traffic directly via `numpy` `float32` vectors.
2. **Distributed Redis Telemetry & Dynamic Blocklist (`backend/ml_integration/redis_telemetry.py`):** Tracks per-identifier `request_velocity`, `requests_per_ip`, `ip_4xx_ratio`, `ip_404_ratio`, and a 64-URL sliding window (`url_path_entropy`) inside Redis hashes/lists with TTL, and blacklists flagged IPs via `SETEX blocklist:{identifier}`.
3. **Disjoint Two-Tier Gateway Lifecycle Integration (`backend/middleware/rate_limiter.py`, `backend/routes/api.py`):** Separated screening into two strictly disjoint layers:
   - **Tier 1 (Synchronous Pre-Request Gate, 0 ML latency):** Checks Redis `blocklist:{identifier}` (`HTTP 403`), enforces Redis Lua sliding-window rate limits (`HTTP 429`), and runs a stateless signature probe guard (`check_tier1_probe_guard`) blocking automated bot UAs probing sensitive exploit paths (`/.env`, `/.git`, `/wp-login.php`, etc.) on Request #1 *before* `call_next` — with zero Redis behavioral reads and zero ML inference.
   - **Tier 2 (Asynchronous Post-Response Pure ML Engine, `BackgroundTasks`):** Runs **once** per allowed request after the response is sent, reading/updating Redis behavioral state (`ml_stats`, `ml_urls`) once and scoring the full 14-feature vector with pure XGBoost at calibrated `threshold=0.7558`. Stealthy bots flagged on Request #3+ are written to `blocklist:{identifier}` so Tier 1 blocks Request #4+ immediately.
   - Added ML readiness to `/health` and monitoring telemetry at `/api/v1/security/status`.
4. **Regularized Training & PR-Curve Threshold Calibration (`generate_sample_logs.py`, `train_model.py`):** Added 200-OK enumeration scrapers and ~8% benign 404 noise; added L1/L2 penalties (`reg_alpha=2.0`, `reg_lambda=8.0`), `min_child_weight=8`, `gamma=0.5`, `max_depth=4`, `early_stopping_rounds=20`, optional `--booster dart`, 5-fold IP-disjoint CV (`1.0000` mean ROC-AUC), and data-driven PR-curve threshold calibration (`threshold=0.7558`), distributing feature importance across `is_static` (`0.6427`), `request_velocity` (`0.1113`), `ip_4xx_ratio` (`0.1049`), and `url_path_entropy` (`0.0580`).
5. **Phase 3 Unit & Live Integration Tests (`tests/test_ml_integration.py`, `tests/test_train_model.py`):** Verified model loading, regularization & PR-curve calibration, Tier 1 Request #1 pre-upstream blocking (`upstream_hits == 0`), and Tier 2 stealthy-bot post-response flagging leading to Tier 1 `HTTP 403` on Request #4+ (`28/28` total tests passing).

## 2. Significance & Engineering Purpose
Static rate limiting alone cannot catch slow-and-low scrapers or vulnerability scanners staying below fixed request quotas. Running XGBoost scoring **asynchronously post-response** (`BackgroundTasks` + `asyncio.to_thread`) adds zero ML latency to legitimate user responses while immediately protecting subsequent requests via an `O(1)` Redis `blocklist:{identifier}` lookup.

## 3. Core Code Concepts Explained Simply

**Key Functions/Methods:**
- `AbuseDetector.load()` / `predict_bot_probability()` — Loads XGBoost once at startup and scores 14-feature `numpy` arrays without creating Pandas `DataFrame`s on the hot path.
- `check_tier1_probe_guard()` — Stateless Tier 1 signature check blocking automated bot UAs hitting exploit probe paths (`/.env`, `/wp-login.php`, etc.) before `call_next` with zero ML latency or Redis telemetry reads.
- `record_and_extract_behavioral_features()` — Runs once per allowed request in Tier 2 via Redis pipelines (`HSET`, `LPUSH`, `LTRIM`, `EXPIRE`) to compute real-time velocity, error ratios, and Shannon URL entropy across distributed gateway workers.
- `inspect_and_mitigate()` — Executes post-response pure ML scoring and writes `blocklist:{identifier}` with TTL when `requests_per_ip >= ML_MIN_REQUESTS_FOR_BLOCK` and `score >= threshold`, enabling Tier 1 to block subsequent requests immediately.

**Time & Space Complexity:**
- **Time Complexity:** $O(1)$ Redis lookup + stateless regex check on Tier 1; $O(W + T)$ post-response async scoring on Tier 2 ($W \le 64$ URL window, $T \le 300$ XGBoost trees).
- **Space Complexity:** Bounded per active IP in Redis (`1` hash + `64`-entry list + `1` blocklist key), all auto-expiring via Redis TTLs.

**Why Not the Naive Way?**
Running ML feature extraction and model inference synchronously *before* proxying the request blocks the FastAPI response, adds tail latency to legitimate users, and duplicates Redis telemetry reads if ML also runs post-response. Keeping Tier 1 strictly deterministic/stateless and Tier 2 strictly asynchronous/pure-ML gives zero ML latency on user responses, zero duplicate Redis reads, and full protection from both immediate exploit-probe blocking and behavioral bot detection.

## 4. Viva / Interview Quick-Check

**Q:** Why does `AbuseDetector` use `numpy` arrays instead of `pandas.DataFrame` during live gateway requests?  
**A:** Constructing a single-row Pandas `DataFrame` on every HTTP request adds significant object allocation overhead, whereas a pre-ordered `float32` `numpy` array runs XGBoost inference in sub-millisecond time.

**Q:** Why wait for `ML_MIN_REQUESTS_FOR_BLOCK` before blacklisting an IP?  
**A:** A legitimate user mistyping a single URL on their first request has `ip_404_ratio = 1.0`; requiring at least 3 requests prevents one-off accidental 404s from triggering false-positive blocks.

**Q:** Why store per-IP behavioral telemetry and the blocklist in Redis instead of Python dictionaries?  
**A:** Storing state in Redis keeps multiple FastAPI gateway replicas synchronized with a single distributed source of truth and leverages Redis TTLs for automatic memory cleanup.

**Q:** Why keep Tier 1 (inline gate) and Tier 2 (async ML) strictly disjoint?  
**A:** Keeping Tier 1 purely deterministic (Redis blocklist, Lua rate limit, and stateless exploit-probe signatures) avoids running ML or reading behavioral telemetry twice, guarantees 0 ms ML latency on user responses, and lets Tier 2 run pure ML once post-response to blacklist stealthy bots for Request #4+.

---

# Development Log - Session 2026-12-01 (Phase 4: Full-Stack Security Command Center)

## 1. What Was Built Today (High-Level Summary)
Built the full-stack Project Prahari React Command Center (`dashboard/`) and wired every screen to live FastAPI + Redis state:
1. **Stitch Design Audit & Cleanup:** Inspected all 6 Stitch screens (`Project Prahari Security Dashboard`) and removed hallucinated controls/services (`Kafka Lag`, `ClickHouse Sink`, `S3 & SIEM Forwarder`, `Active ONNX Model`, `Burst Allowance`, `SIEM Webhook`) so every UI control maps to a real Prahari backend capability.
2. **Backend Dashboard APIs (`backend/routes/dashboard_api.py`, `backend/middleware/rate_limiter.py`):** Added `/api/stats` (10s/30s/120s Redis time-series buckets for `5m`/`15m`/`1h`, `200`/`429`/`403` totals, Redis memory, XGBoost feature weights), `/api/blocklist` (`GET`/`POST`/`DELETE` + bulk flush), `/api/ml/telemetry` (evaluation metrics, live p50/p99 inference latency, 5-bucket score histogram), `/api/logs/recent` (gateway event stream + real `data/*.ckpt.json` WAL checkpoint metadata), and `/api/settings` (`GET`/`PATCH` mutating live `app.state.gateway_config` and `ml_detector.threshold` with `localhost:5173` CORS).
3. **Vite + React + `@componentry` UI (`dashboard/`):** Scaffolded React 19 + TypeScript + Tailwind CSS v4 with `@componentry` registry components (`MagneticDock` bottom navigation, `AsciiFlow` hero canvas in `#0E100F`/`#8FA895`/`#E07A5F`, `KineticTextReveal` headline, and `FlippingWordSwap` live status badge), plus the redesigned `PRAHARI / <Active View>` top header (`5m`/`15m`/`1h`, `Live · 2s` toggle, quick-refresh, `Return Home`).
4. **Load Benchmark Script (`scripts/load_test.js`):** Added multi-scenario `k6` script covering distributed benign traffic, single-IP concurrency burst (`0` race-condition leakage), and automated `/.env` bot probe testing.
5. **Mermaid Architecture Diagram (`README.md`, `dashboard/src/components/MermaidDiagram.tsx`, `HomePage.tsx`):** Replaced the static ASCII diagram in `README.md` with a GitHub-native Mermaid `flowchart TD` illustrating Tier 1, Tier 2, and the WAL/Checkpoint offline pipeline, and integrated an interactive SVG + Mermaid source viewer onto the Home Page.
6. **Gateway Settings Reset (`POST /api/settings/reset`, `SettingsPage.tsx`):** Added `POST /api/settings/reset` (exempted from rate limiting in `backend/middleware/rate_limiter.py`) to restore sliding-window defaults from `settings` and calibrated `threshold` / `min_requests_for_block` from `models/feature_metadata.json`, cleared the in-process local block cache, and wired a **Reset to Recommended** button (`RotateCcw`) in `dashboard/src/pages/SettingsPage.tsx` (`30 passed` pytest + `vite build` verified).
7. **Matte Dock & Header Chrome (`magnetic-dock.tsx`, `BottomDock.tsx`, `TopBar.tsx`, `HomePage.tsx`):** Added a `"matte"` variant to `MagneticDock` that removes icon tile gradients, white `inset` specular borders, diagonal shine overlays, and glass backdrop blur in favor of flat `#0E100F`/`#141715` surfaces with `#8FA895` active highlights and `#E07A5F` badges (`tsc -b && vite build` verified).
8. **Production Hardening, Reverse Proxy & Code Splitting (`control_plane.py`, `api.py`, `dashboard_api.py`, `dashboard/`):**
   - **Persistent Settings & Multi-Worker Pub/Sub (`backend/redis_client/control_plane.py`, `backend/main.py`):** Persisted `gateway:config` overrides in Redis across Uvicorn restarts and added a background Redis Pub/Sub subscriber on `prahari:control_channel` so unblock/flush/settings mutations immediately clear `_local_block_cache` and reload config across all worker processes.
   - **Optional Admin Auth (`require_admin_auth`, `App.tsx`):** Added timing-safe `X-Admin-Key` / `Bearer` token verification across all `/api/*` dashboard routes when `ADMIN_API_KEY` is configured in `.env`, plus an inline browser `sessionStorage` unlock bar in `App.tsx`.
   - **Real Reverse Proxy (`/proxy/{path:path}` in `backend/routes/api.py`, `SettingsPage.tsx`):** Added pooled `httpx.AsyncClient` forwarding (stripping hop-by-hop headers, forwarding `X-Forwarded-For`, returning `503`/`502` on missing or unreachable upstreams) protected inline by Tier 1 + Tier 2 ML, with live `upstream_base_url` editing in Settings.
   - **URL Routing, Lazy Splitting & Traffic Simulator (`App.tsx`, `vite.config.ts`, `LiveTrafficPage.tsx`):** Replaced hash routing with History API URL paths (`/`, `/traffic`, `/blocklist`, `/ml`, `/logs`, `/settings`), wrapped all 6 pages in `React.lazy()` + `Suspense` with Rolldown vendor chunking (main entry JS cut from `567.80 kB` to `260.92 kB`), and added an isolated **Live Gateway Test Harness** on `LiveTrafficPage.tsx` (`32/32` pytest passing + `vite build` verified).
9. **Full Markdown Documentation Sync (`README.md`, `Architecture.md`, `Design.md`, `PRD.md`, `Phases.md`, `RUNBOOK.md`, `Rules.md`, `dashboard/README.md`):** Updated all documentation files to reflect the Disjoint 2-Tier architecture, updated Mermaid diagram, matte `#0E100F`/`#141715` design tokens, `/proxy/{path:path}` reverse proxy, `ADMIN_API_KEY` protection, Redis control-plane persistence/Pub/Sub, and OS-split Quick Start copy-paste commands in `RUNBOOK.md`.
10. **IST (`Asia/Kolkata`) Dashboard Timestamps (`dashboard_api.py`, `api.ts`, UI pages):** Replaced UTC display formatting with `formatTimeIst` (`Intl.DateTimeFormat` in `Asia/Kolkata`) and `UTC+05:30` backend chart bucket labels across Traffic, Blocklist, ML Telemetry, and Log Pipeline views.
11. **Final Hardening, Concurrency Pool Fix, Zero-Warning Lint & Live Benchmark (`client.py`, `rate_limiter.py`, `main.py`, `LiveTrafficPage.tsx`, `benchmark_gateway.py`):**
    - Switched `backend/redis_client/client.py` from default `ConnectionPool` (which threw `MaxConnectionsError` and failed-open during a 150-request concurrency spike) to `BlockingConnectionPool.from_url(max_connections=200, timeout=2.0)`, reducing burst quota leakage from `50` down to **`0`**.
    - Added `TRUSTED_PROXY_IPS` (`ipaddress` / CIDR validation in `get_client_identifier`) to prevent untrusted `X-Forwarded-For` spoofing and configurable `CORS_ORIGINS` (replacing wildcard `"*"`).
    - Added **Trigger 429 Quota** simulation and custom IST bar-hover inspection to `LiveTrafficPage.tsx`, refactored `SettingsPage.tsx`, `App.tsx`, and `magnetic-dock.tsx` to achieve `oxlint` **`0 warnings, 0 errors`**.
    - Executed `python -m scripts.benchmark_gateway --requests 1500 --concurrency 60` against live Redis: **`432.6 req/s`**, `p50: 126.91 ms`, `p95: 142.95 ms`, `150` concurrent single-IP burst → `100` `200`, `50` `429`, **`0` leakage**, and `5/5` `403` bot probe blocks.
12. **Portfolio Repo Hygiene & Spec Upgrades (`PRD.md`, `Architecture.md`, `README.md`, `RUNBOOK.md`):** Upgraded `PRD.md` (threat model, personas, `FR-01`–`FR-07`, observed SLOs) and `Architecture.md` (two-plane diagram, request `sequenceDiagram`, Redis keyspace contract, failure-mode matrix), added `.env` production security disclaimers (`ADMIN_API_KEY`, JWT/RBAC note, `CORS_ORIGINS`, `TRUSTED_PROXY_IPS`), appended this engineering retrospective, and removed AI session scratch/roadmap files (`UPDATE_PROMPT.md`, `Rules.md`, `Memory.md`, `Phases.md`).

## 2. Significance & Engineering Purpose
Separating real-time telemetry (`metrics:ts:*`, `metrics:gateway:events`, `blocklist:*`) into Redis lists/hashes with bounded sizes (`LTRIM 0 499`) and TTLs lets the dashboard poll every `2s` without slowing down proxied API traffic or growing Redis memory unboundedly. Dynamic `app.state.gateway_config` lets operators tune rate-limit windows and XGBoost confidence thresholds live without restarting Uvicorn.

## 3. Core Code Concepts Explained Simply

**Key Modules:**
- `backend/routes/dashboard_api.py` — Aggregates live Redis metrics, offline XGBoost evaluation JSON, and WAL/checkpoint state from `data/*.ckpt.json`.
- `dashboard/src/components/TopBar.tsx` & `BottomDock.tsx` — Minimal breadcrumb header tied to `/health` + centered `@componentry/magnetic-dock` navigation with live blocklist count badge.
- `dashboard/src/pages/*` — 6 audited views (`HomePage`, `LiveTrafficPage`, `BlocklistPage`, `MlTelemetryPage`, `LogPipelinePage`, `SettingsPage`).

**Time & Space Complexity:**
- **Gateway Event Logging:** $O(1)$ per request via `LPUSH` + `LTRIM 0 499` + `HINCRBY` on 10-second buckets.
- **Dashboard Polling:** $O(K)$ bounded scan (`<= 100` blocklist entries) and fixed-size (`<= 30`) time-series bucket lookups.

**Why Not the Naive Way?**
Using a generic dashboard template with mocked client-side JSON or unimplemented "Export / Webhook" buttons creates dead controls and hides real system state. Auditing every Stitch screen against actual backend routes guarantees every button (`Block IP`, `Unblock`, `Flush Redis Blocklist`, `Save Configuration`, `Live · 2s`) executes a real Redis or runtime state mutation.

## 4. Viva / Interview Quick-Check

**Q:** How does changing settings in the Gateway Settings page take effect without restarting FastAPI?  
**A:** `PATCH /api/settings` mutates `app.state.gateway_config` and `app.state.ml_detector.threshold` in place, which `RateLimitMiddleware.dispatch()` reads dynamically on each incoming request.

**Q:** Why does `RateLimitMiddleware` exempt `/api/stats`, `/api/blocklist`, `/api/ml/telemetry`, `/api/logs/recent`, and `/api/settings`?  
**A:** The admin UI polls these endpoints every 2 seconds; exempting them ensures dashboard monitoring never consumes user rate-limit quota or triggers self-blocking.

**Q:** How is Redis memory bounded when recording live request logs for the UI?  
**A:** `record_gateway_event()` uses `LPUSH` + `LTRIM 0 499` (a fixed 500-event ring buffer) and sets TTLs on both `metrics:ts:*` buckets (`3600s`) and `metrics:ml:latencies` (`3600s`).

---

# Engineering Retrospective (1st-Person Reflections, Trade-offs & Interview Prep)

## 1. Architecture & Tool Choices (Why These, What Alternatives I Rejected)

* **FastAPI (Python) instead of Flask, Django, or Go:**
  * *Why chosen:* FastAPI gives native `async/await` event-loop concurrency (`uvicorn`) for high I/O workloads alongside direct access to Python's ML ecosystem (`xgboost`, `numpy`, `pandas`).
  * *Alternatives rejected:* **Django/Flask** (synchronous WSGI defaults add thread overhead under async Redis/HTTP calls and bring ORM bloat we don't need) and **Go/Rust** (faster raw HTTP parsing, but calling Python XGBoost models would require gRPC/ONNX sidecars, complicating the stack unnecessarily for v1).
* **Redis Sorted Sets (`ZSET`) + Lua Scripts (`scripts/rate_limit.lua`) instead of `INCR` Fixed Windows, Token Bucket, or Python Dictionaries:**
  * *Why chosen:* Storing millisecond timestamps in a `ZSET` gives an exact rolling window with zero "boundary burst" spikes (unlike simple `INCR` counters at `00:59`/`01:00`). Executing prune + count + insert inside a single-threaded Redis Lua script (`EVALSHA`) eliminates Time-of-Check to Time-of-Use (TOCTOU) race conditions across workers.
  * *Alternatives rejected:* **Python dicts** break as soon as you run >1 worker process; **Redis `INCR` fixed windows** let attackers double their quota across minute boundaries; **SQL databases** are too slow on the request hot path.
* **XGBoost + Pre-Ordered `NumPy` Vectors instead of Pure Regex Rules or Deep Learning (LSTM/Transformers):**
  * *Why chosen:* Tabular behavioral features (`request_velocity`, `ip_4xx_ratio`, `ip_404_ratio`, `url_path_entropy`, `is_static`) separate scrapers cleanly without needing GPU inference. Running `predict_proba` on pre-allocated `float32` NumPy arrays runs in sub-millisecond CPU time.
  * *Alternatives rejected:* **Pure regex/IP rules** catch naive scripts (`curl`) easily, but fail against slow scrapers that spoof Chrome headers; **Deep Learning / RNNs** add massive inference latency and training cost for 14 tabular features where tree ensembles already excel.
* **Disjoint 2-Tier Screening (`Tier 1` Gate + `Tier 2` `BackgroundTasks`) instead of Inline ML Blocking:**
  * *Why chosen:* Checking XGBoost *before* proxying would add ML latency to every normal user. Keeping Tier 1 purely $O(1)$ deterministic (Redis blocklist, Lua quota, stateless `/.env` probe guard) adds **0 ms ML latency** to user responses while Tier 2 scores asynchronously post-response and bans bots from Request `#4+`.
* **Redis Persistence (`gateway:config`) + Redis Pub/Sub (`prahari:control_channel`) instead of Postgres/SQLite:**
  * *Why chosen:* Redis was already mandatory for rate limiting and telemetry. Persisting live settings JSON in `gateway:config` and broadcasting cache evictions over `prahari:control_channel` solved multi-worker drift without adding another database server.
* **Immediate-Update WAL + Byte-Offset Checkpoints (`log_parser.py`) instead of Full-File `pandas.read_csv()`:**
  * *Why chosen:* Reading multi-GB server logs into memory causes OOM kills. Combining 10,000-line streaming chunks with CRC32 WAL + atomic checkpoints gives true $O(1)$ RAM and crash recovery (`--resume`).
* **Vite + React 19 + Tailwind CSS v4 + `@componentry` instead of Server-Side Templates or Heavy Enterprise UI Kits:**
  * *Why chosen:* Clean, lightweight matte editorial dashboard with route-level `React.lazy()` code splitting (`261.70 kB` entry JS), zero unnecessary chart bloat, and strict 1:1 mapping between every UI button and a real FastAPI endpoint.

---

## 2. Problems I Faced While Building (1st-Person Story)

1. **False $O(1)$ Memory Claim & Missing Crash Recovery (`log_parser.py`):**
   * *Problem:* Early on, `read_logs_chunked()` read 10k lines at a time, yet `process_logs()` collected every chunk into `all_chunks = []` in RAM before writing the CSV at the end—meaning large files would still crash with OOM and lose all progress. Also, Python's text-mode `for line in f:` disabled `f.tell()` byte offsets.
   * *Fix:* I rewrote ingestion to open files in binary mode (`'rb'`) with `readline()`, append chunks directly to disk, track bounded cross-chunk IP state via an `OrderedDict` LRU (`IPStateTracker`), and implement a CRC32 Immediate-Update Write-Ahead Log + atomic temp-file checkpoints (`os.fsync` + `os.replace`) with `--resume` recovery.
2. **Data Leakage & Fake 100% ML Scores (`train_model.py`):**
   * *Problem:* Initially, `train_model.py` generated labels using hardcoded feature formulas (`is_bot_ua == 1`) and split rows randomly—so the model memorized synthetic heuristics and saw the same IPs in both train and test sets.
   * *Fix:* I moved ground-truth labels out into external actor metadata (`access_labels.csv`), added stealthy bots and ~8% benign 404 noise, switched to IP-disjoint `StratifiedGroupKFold`, added L1/L2 XGBoost regularization (`reg_alpha=2.0`, `reg_lambda=8.0`, `max_depth=4`), and calibrated the decision threshold via Precision-Recall curves (`0.7558`).
3. **Coupled Security Tiers & Duplicate Redis Reads:**
   * *Problem:* Mixing heuristic flags directly inside live ML features or reading Redis behavioral state twice slowed down requests and diluted the ML model's role.
   * *Fix:* I strictly decoupled **Tier 1** (Redis blocklist, Lua quota, stateless exploit-probe signature guard) from **Tier 2** (`BackgroundTasks` async ML reading Redis telemetry once post-response).
4. **Vite Startup Errors, Hallucinated UI Buttons & Glossy Mismatch (`dashboard/`):**
   * *Problem:* During frontend setup, Vite hit ESM `__dirname` errors, Stitch AI generated fake controls (`Kafka Lag`, `ClickHouse`, `SIEM Webhook`), and the dock had glossy macOS gradients clashing with our matte theme.
   * *Fix:* Switched `vite.config.ts` to `import.meta.dirname`, removed every fake UI widget so 100% of buttons hit live FastAPI routes, added a flat `"matte"` variant to `MagneticDock`, switched timestamps to IST (`Asia/Kolkata`), and cleared all React Compiler `oxlint` warnings (`0 warnings, 0 errors`).
5. **`403` / `404` Errors on New Admin Routes (`SettingsPage.tsx`):**
   * *Problem:* When testing the new **Reset to Recommended** button, `/api/settings/reset` returned `403 Access forbidden` because an older `uvicorn` process (started without `--reload`) didn't have the new route or its `EXEMPT_PATHS` entry yet while `127.0.0.1` had been temporarily blacklisted during probe testing.
   * *Fix:* Added `/api/settings/` exemption prefix, updated [RUNBOOK.md](./RUNBOOK.md) to always launch `uvicorn --reload`, and built an isolated **Live Gateway Test Harness** using synthetic `X-API-Key` / `198.51.100.*` headers so local testing never locks out localhost.
6. **Silent Connection Pool Quota Leakage Under Real Burst Load (`backend/redis_client/client.py`):**
   * *Problem:* When I wrote and ran `scripts/benchmark_gateway.py` with 150 concurrent burst requests against live Redis, **all 150 got `200 OK` instead of stopping at 100 (`quota_leakage: 50`)**. Digging into logs revealed `redis.exceptions.MaxConnectionsError: Too many connections` on the default `ConnectionPool`, triggering the middleware's fail-open fallback.
   * *Fix:* Replaced `ConnectionPool` with `BlockingConnectionPool.from_url(max_connections=200, timeout=2.0)` so concurrent burst coroutines cleanly share pooled sockets instead of failing open—reducing leakage to **`0`** at **`432.6 req/s`**.
7. **`.gitignore` Blocking `package.json` & Trained JSON Models:**
   * *Problem:* A blanket `*.json` rule in `.gitignore` hid `dashboard/package.json`, TypeScript configs, and `models/xgboost_abuse_model.json` right before pushing to GitHub.
   * *Fix:* Added explicit `!dashboard/*.json`, `!dashboard/.oxlintrc.json`, and `!models/*.json` exceptions while keeping raw logs, WAL/checkpoint files, `*.pkl`, and `.env` ignored.

---

## 3. Known Trade-Offs & Real-World Drawbacks

1. **`X-Forwarded-For` Spoofing Risk (and How `TRUSTED_PROXY_IPS` Mitigates It):**
   * *Trade-off:* Trusting `X-Forwarded-For` blindly lets attackers bypass IP limits simply by changing a header. I mitigated this by adding `TRUSTED_PROXY_IPS` (`127.0.0.1,::1,testclient` locally) so direct untrusted socket peers cannot spoof it—**however**, in cloud deployment behind Nginx/AWS ALB, `TRUSTED_PROXY_IPS` *must* be updated cleanly to the load balancer's private CIDR range.
2. **Optional `ADMIN_API_KEY` & Local-Friendly `CORS_ORIGINS` Defaults:**
   * *Trade-off:* For zero-friction local setup, `ADMIN_API_KEY` defaults to empty in `.env.example` (allowing anyone reaching port `8000` locally to open `/settings` or `/blocklist`) and `CORS_ORIGINS` allows localhost origins. In real production, setting a strong `ADMIN_API_KEY` and strict domain origins in `.env` is mandatory—and for multi-admin teams, a single shared token would eventually need RBAC/JWT + audit logs.
3. **In-Memory `_local_block_cache` (`429`) vs. Redis Lookups (`403`):**
   * *Trade-off:* Caching `429` rejections in per-worker RAM saves Redis CPU during brute floods, and Redis Pub/Sub (`prahari:control_channel`) invalidates it on admin unblock/flush/settings updates. However: (a) Pub/Sub is fire-and-forget (if a worker temporarily disconnects from Pub/Sub, its short-circuit entry lingers until its `retry_after` TTL expires naturally), and (b) `403` ML blocklists always query Redis (`O(1)` lookup) rather than relying purely on local memory.
4. **Fail-Open Rate Limiting Availability Choice:**
   * *Trade-off:* When Redis goes down, `RateLimitMiddleware` fails **open** (allows traffic with `X-RateLimit-Error: Service Degraded`) to prioritize uptime over strict protection. High-security banking/auth gateways sometimes prefer **fail-closed** (`503`) on critical endpoints.
5. **Memory Overhead of Sliding Window Log (`ZSET`) at Massive Scale:**
   * *Trade-off:* Storing every single request timestamp in a `ZSET` is mathematically exact (`0` boundary spikes), whereas **Sliding Window Counters** (two fixed buckets + interpolation) or **Token Buckets** use constant 2 integers per user. At 10M active IPs with high limits (`10,000 req/min`), `ZSET` RAM grows linearly with `limit`.
6. **Offline Static ML Model vs. Concept Drift:**
   * *Trade-off:* XGBoost weights (`models/xgboost_abuse_model.json`) are trained offline and frozen until retrained. If attackers change behavior ("concept drift"), the gateway won't adapt automatically without scheduled offline retraining on newly collected logs (and synthetic Apache training logs don't capture every real-world browser quirk).
7. **Local Process & Reverse Proxy Scope:**
   * *Trade-off:* Prahari includes built-in test routes + a clean `/proxy/{path}` `httpx` forwarder, but does not implement WebSockets, gRPC tunneling, TLS termination (normally handled by Nginx/Envoy in front), or multi-region Redis replication (`Sentinel` / `Cluster`).

---

## 4. What to Study & Prepare Next for Interviews (B.Tech Engineering Roadmap)

If an interviewer drills into Project Prahari on your resume, be ready to go deep on these 7 topics:

1. **Rate-Limiting Algorithms & Memory Math:** Know exact pros/cons and space complexity of **Token Bucket** ($O(1)$), **Leaky Bucket** ($O(1)$), **Fixed Window Counter** ($O(1)$, boundary bursts), **Sliding Window Log (`ZSET` — what Prahari uses, $O(K)$)**, and **Sliding Window Counter** ($O(1)$ approximation).
2. **Concurrency, Race Conditions & Connection Pooling:** Explain TOCTOU races, why Redis Lua executes atomically on Redis's single thread, and how a small default `ConnectionPool` failing silently can turn a fail-open circuit into a quota bypass (great real debugging story from this project!).
3. **CAP Theorem & Failure Modes (`Fail-Open` vs `Fail-Closed`):** Why gateways choose Availability over Consistency during a cache outage on read routes vs. rejecting writes/logins (`Fail-Closed`).
4. **OSI Layer 7 Proxying & IP Spoofing:** How `X-Forwarded-For` header chains work (`client, proxy1, proxy2`), why reading the leftmost untrusted value is dangerous unless filtered by trusted proxy hops, and what hop-by-hop HTTP headers (`Connection`, `Transfer-Encoding`, `Keep-Alive`) must never be blindly forwarded by proxies.
5. **Latency Budgets & Async Decoupling:** How moving XGBoost from synchronous middleware into post-response `BackgroundTasks` protects p99 response latency (`0 ms` ML tax on allowed responses).
6. **ML Evaluation Beyond Accuracy:** Why `Accuracy` is misleading on imbalanced bot datasets, how **IP-disjoint splitting** prevents data leakage across requests from the same attacker, and why tuning thresholds on a **Precision-Recall curve** controls false-positive bans on real users.
7. **Natural Next Enhancements (If Asked "How Would You Scale This to Production?"):**
   * Swap `uvicorn` standalone TLS for Envoy/Nginx TLS termination in front + Redis Cluster / Sentinel for HA.
   * Export Prometheus `/metrics` + Grafana dashboards + OpenTelemetry distributed traces.
   * Package with multi-stage `Dockerfile` + `docker-compose.yml` and GitHub Actions CI running `pytest` + `oxlint` + `vite build` on every PR.

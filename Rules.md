# Rules & AI Boundaries

## 1. General Guidelines
* **Code Portability:** All code must be modular. Avoid hardcoded paths or secrets; use environment variables (`.env` / `backend/config.py`) for Redis URIs, ports, `ADMIN_API_KEY`, and `UPSTREAM_BASE_URL`.
* **Asynchronous Paradigm:** Utilize `async`/`await` strictly in FastAPI route handlers, middleware, reverse-proxy calls (`httpx.AsyncClient`), and Redis calls (`redis.asyncio`).

## 2. Libraries & Tools
* **Backend Allowed:** `fastapi`, `uvicorn`, `redis`, `httpx`, `pandas`, `xgboost`, `scikit-learn`, `numpy`, `python-dotenv`, `pytest`.
* **Frontend Stack (`dashboard/`):** React 19, TypeScript, Vite 8, Tailwind CSS v4, `@componentry` (`MagneticDock`, `AsciiFlow`, `KineticTextReveal`, `FlippingWordSwap`), `lucide-react`, `framer-motion`.
* **Avoid:** Heavy ORMs (SQLAlchemy, Prisma) since relational databases are not part of the gateway data path; avoid heavy plotting libraries in Python backend runtime.

## 3. Concurrency & Performance Rules
* **Distributed State First:** All rate-limit counters (`ZSET`), dynamic blocklist entries (`blocklist:*`), telemetry ring buffers, and persisted runtime config (`gateway:config`) live in Redis.
* **Control-Plane Consistency:** Any in-process worker optimization (`_local_block_cache` for `429` short-circuiting and `app.state.gateway_config`) MUST stay synchronized across workers via `prahari:control_channel` Redis Pub/Sub invalidation events (`backend/redis_client/control_plane.py`).
* **Lua Atomicity:** Sliding-window read-prune-count-insert logic MUST run inside `scripts/rate_limit.lua` via `EVALSHA`.
* **Zero ML Latency on Tier 1:** Never block `call_next` on XGBoost inference; execute ML scoring strictly in post-response `BackgroundTasks`.
* **Time & Space Complexity:** Keep log ingestion strictly $O(1)$ RAM using 10,000-line streaming chunks and bounded LRU tracking (`IPStateTracker`).

## 4. Error & Security Handling
* Standardize gateway rejections to structured JSON:
  ```json
  { "error": "Rate limit exceeded", "retry_after": 30 }
  ```
* HTTP status codes: `429` (Rate Limit Exceeded), `403` (Forbidden / Bot Detected), `401` (Invalid/Missing `X-Admin-Key` when `ADMIN_API_KEY` is configured), `503`/`502` (Upstream proxy unconfigured or unreachable).

## 5. AI Instructions (Antigravity Constraints)
* **Do not hallucinate performance metrics.** Only report observed `pytest`, `vite build`, or `k6` outputs actually run in-session.
* **Read `Memory.md` and `DEVLOG.md`:** Keep `Memory.md` and `DEVLOG.md` updated whenever project files change.
* **Keep UI Non-Glossy & Functional:** Maintain the matte `#0E100F` / `#141715` aesthetic without dummy buttons or fabricated metrics.

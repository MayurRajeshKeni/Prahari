# Runbook: Project Prahari — Operations, Pipeline & Gateway

> Step-by-step commands for running Redis, the FastAPI Gateway / Reverse Proxy, the React Security Command Center, the offline ML pipeline, and tests.

---

## Prerequisites

- **Python 3.11+** (tested on 3.14; `.venv/` at repository root)
- **Redis 7.x** (WSL2 Ubuntu `redis-server` or Docker `redis:7-alpine`)
- **Node.js 18+** (for `dashboard/`)
- **k6** (optional, for running `scripts/load_test.js`)

---

## 1. Quick Start (Copy-Paste Commands)

### Step 1: Clone the Repository
```bash
git clone https://github.com/MayurRajeshKeni/Prahari.git
cd Prahari
```

### Step 2: Install Dependencies & Create `.env`

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txtesxit
Copy-Item .env.example .env
npm --prefix dashboard install
```

**Linux / macOS:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
npm --prefix dashboard install
```

### Step 3: Run the Program (3 Terminals)

**Terminal 1 — Start Redis:**
```bash
# WSL2 Ubuntu / Linux:
sudo service redis-server start && redis-cli ping

# Or Docker (Windows / macOS / Linux):
docker run -d --name prahari-redis -p 6379:6379 redis:7-alpine
```

**Terminal 2 — Start the FastAPI Gateway (`http://127.0.0.1:8000`):**
```powershell
# Windows (PowerShell):
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```
```bash
# Linux / macOS:
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```
*(For multi-worker mode with Redis Pub/Sub cache sync, replace `--reload` with `--workers 4`.)*

**Terminal 3 — Start the React Dashboard (`http://localhost:5173`):**
```bash
npm --prefix dashboard run dev
```

Open **`http://localhost:5173`** in your browser.

---

## Configuration (`.env`)
| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `REDIS_URL` | `redis://localhost:6379/0` | Async Redis pool target |
| `RATE_LIMIT_MAX_REQUESTS` | `100` | Default sliding-window request cap |
| `RATE_LIMIT_WINDOW_SECONDS` | `60` | Default sliding-window duration |
| `ML_ENABLED` | `true` | Enable/disable Tier 2 XGBoost scoring |
| `ML_BLOCK_TTL_SECONDS` | `300` | Auto-blacklist 403 TTL in seconds |
| `ML_MIN_REQUESTS_FOR_BLOCK` | `3` | Minimum requests before auto-blacklisting |
| `ADMIN_API_KEY` | *(empty)* | Optional secret token required as `X-Admin-Key` for `/api/*` admin routes |
| `CORS_ORIGINS` | `http://localhost:5173,...` | Comma-separated allowed CORS origins for dashboard/API clients |
| `TRUSTED_PROXY_IPS` | `127.0.0.1,::1,testclient` | Reverse-proxy IPs/CIDRs permitted to supply `X-Forwarded-For` |
| `UPSTREAM_BASE_URL` | *(empty)* | Target origin for `/proxy/{path:path}` forwarding (e.g. `http://127.0.0.1:9000`) |

> **Production Disclaimer:** `.env.example` ships with `ADMIN_API_KEY` blank and loopback proxy/CORS defaults for zero-friction local setup (note that Prahari also runs with matching code defaults even if `.env` isn't copied yet, though copying `.env.example` to `.env` gives you the full template). In any production deployment, you **must** set a strong `ADMIN_API_KEY` (or migrate to per-operator JWT/RBAC tokens for multi-admin teams), narrow `CORS_ORIGINS`, and set `TRUSTED_PROXY_IPS` strictly to your load balancer's private IP/CIDR.

---

## Verify Live Health & Reverse Proxy
```bash
curl http://127.0.0.1:8000/health
curl -i -H "X-API-Key: test-client" http://127.0.0.1:8000/api/v1/ping

# Protected reverse proxy (after setting UPSTREAM_BASE_URL in .env or Gateway Settings):
curl -i http://127.0.0.1:8000/proxy/your-upstream-endpoint
```

---

## Testing & Build Verification

**Windows (PowerShell):**
```powershell
.\.venv\Scripts\python.exe -m pytest -v
npm --prefix dashboard run build
npm --prefix dashboard run lint
```

**Linux / macOS:**
```bash
.venv/bin/python -m pytest -v
npm --prefix dashboard run build
npm --prefix dashboard run lint
```

```bash
# Async load, latency & zero-leakage concurrency benchmark (built into .venv):
.\.venv\Scripts\python.exe -m scripts.benchmark_gateway --requests 1500 --concurrency 60

# Optional k6 load test (requires k6 binary):
k6 run scripts/load_test.js
```

---

## Offline Data Pipeline & ML Training

### Synthetic Data Generation
```bash
python data_pipeline/generate_sample_logs.py
```

### Multi-Format Log Parser (`data_pipeline/log_parser.py`)
```bash
python data_pipeline/log_parser.py <input_log_file> <output_csv_file> --type <apache_access|apache_error|linux> [--chunk-size 10000] [--resume]
```

| Argument | Required | Description |
| :--- | :--- | :--- |
| `input` | Yes | Path to raw log file |
| `output` | Yes | Path for output CSV (extracted features) |
| `--type` | Yes | Log format: `apache_access`, `apache_error`, `linux` |
| `--chunk-size` | No | Rows per streaming batch (default: `10000`) |
| `--resume` | No | Recover from WAL/checkpoint (`data/*.ckpt.json`) and tail newly appended lines |
| `--checkpoint-interval` | No | Chunks between atomic checkpoint flushes (default: `1`) |

### Model Training & Calibration (`data_pipeline/train_model.py`)
```bash
python data_pipeline/train_model.py data/processed_access.csv --labels data/raw/Apache/access_labels.csv --output-dir models
```

**Exported Artifacts in `models/`:**
* `models/xgboost_abuse_model.json` — Native XGBoost tree model for fast startup loading.
* `models/xgboost_abuse_model.pkl` — Joblib / Scikit-learn serialized model.
* `models/feature_metadata.json` — Feature names, column order, and PR-calibrated `threshold`.
* `models/evaluation_metrics.json` — Precision, recall, F1, ROC-AUC, confusion matrix, and feature gain weights.

---

## Troubleshooting

| Issue | Fix |
| :--- | :--- |
| `POST /api/settings/reset` returns `403` / `404` | Restart the running `uvicorn` process with `--reload` so newly exempted admin routes are loaded |
| `401 Unauthorized` in Command Center | `ADMIN_API_KEY` is set in `.env`; enter the key in the top unlock bar or pass `X-Admin-Key` header |
| `Redis status: disconnected` in `/health` | Ensure `redis-server` is running on `localhost:6379` (`redis-cli ping`) |
| `503 No upstream_base_url configured` on `/proxy/*` | Set `UPSTREAM_BASE_URL` in `.env` or on the `/settings` page |
| Localhost blocked during bot testing | Unblock `ip:127.0.0.1` on `/blocklist` or use the Traffic page's isolated **Live Gateway Test Harness** |

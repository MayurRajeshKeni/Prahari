# Design & UI Specifications

*Project Prahari pairs its FastAPI gateway with a matte-finish Security Command Center (`dashboard/`).*

## 1. Aesthetic Theme
* **Vibe:** Editorial cybersecurity telemetry & systems command center — calm, high-contrast, non-glossy, zero synthetic placeholder noise.
* **Theme:** Dark Matte Charcoal exclusively (no glassmorphism gloss or specular gradients).

## 2. Color Palette
* **Background (Canvas):** Matte Charcoal (`#0E100F`)
* **Panels / Cards:** Dark Slate Charcoal (`#141715`) with elevated hover `#1A1E1B`
* **Hairline Borders:** Subtle Charcoal (`#232624`)
* **Text (Primary):** Warm Off-White (`#F2F1EC`)
* **Text (Muted):** Warm Stone Gray (`#9E9E97`)
* **Accent (Healthy / Allowed `200`):** Muted Sage Green (`#8FA895`)
* **Accent (Critical / ML Block `403`):** Warm Burnt Orange (`#E07A5F`)
* **Accent (Throttle / Warning `429`):** Warm Amber (`#D9A760`)
* **Accent (Danger / Error):** Muted Crimson (`#D46A6A`)

## 3. Typography
* **Headlines & Display:** `Space Grotesk` (sans-serif)
* **UI Body:** `Inter` / system sans-serif
* **Metrics, IPs, Code & Tables:** `JetBrains Mono` with `tabular-nums`

## 4. Dashboard Architecture & Views (React 19 + Vite + `@componentry`)
* **Top Header (`TopBar.tsx`):** Solid `#0E100F` bar with live `/health` status dot, `PRAHARI / <Active View>` breadcrumb, segmented time-range selector (`5m`, `15m`, `1h`), `Live · 2s` polling toggle, manual refresh, and `Return Home` button.
* **Bottom Navigation (`BottomDock.tsx`):** Centered `@componentry/magnetic-dock` (`variant="matte"`) with live Redis blocklist badge count.
* **Code-Split History API Routes (`/`, `/traffic`, `/blocklist`, `/ml`, `/logs`, `/settings`):**
  1. **`/` (`HomePage.tsx`):** `@componentry` `AsciiFlow` hero texture (`#0E100F` / `#8FA895` / `#E07A5F`), `KineticTextReveal` headline, `FlippingWordSwap` live gateway telemetry pill, and interactive **System Architecture** SVG + Mermaid source toggle (`MermaidDiagram.tsx`).
  2. **`/traffic` (`LiveTrafficPage.tsx`):** `200`/`429`/`403` KPI cards, live isolated **Gateway Test Harness** (`Send 10x Ping`, `Simulate 404 Scan`, `Copy curl`), stacked Redis time-series velocity bars, top XGBoost feature signals, and active blocklist table with instant **Unblock**.
  3. **`/blocklist` (`BlocklistPage.tsx`):** Redis memory & 403 mitigation KPIs, manual IP/API-key TTL rule form, source filters (`all`, `ml_auto`, `tier1_probe`, `manual`), and single/bulk unblock actions.
  4. **`/ml` (`MlTelemetryPage.tsx`):** Holdout precision/ROC-AUC/FPR KPIs, live p50/p99 XGBoost inference latency, confusion matrix (`TN/FP/FN/TP`), 5-bucket confidence distribution, feature weights, and recent ML verdicts table.
  5. **`/logs` (`LogPipelinePage.tsx`):** Live Redis 500-event ring buffer viewer (status/search filters) alongside `data_pipeline/log_parser.py` WAL & `data/*.ckpt.json` checkpoint status cards.
  6. **`/settings` (`SettingsPage.tsx`):** Live forms for Redis sliding-window limits, XGBoost enable toggle/threshold/TTL/min-requests, `Upstream Reverse Proxy` base URL (`/proxy/{path}`), **Save Configuration** (persists to Redis + syncs workers via Pub/Sub), **Reset to Recommended**, and two-step **Flush Redis Blocklist**.

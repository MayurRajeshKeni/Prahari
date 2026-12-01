# Project Prahari Dashboard

Matte-charcoal React 19 + TypeScript + Tailwind CSS v4 Security Command Center for Project Prahari, built with Vite 8 and `@componentry` UI primitives (`MagneticDock`, `AsciiFlow`, `KineticTextReveal`, `FlippingWordSwap`).

## Routes (`History API` + Lazy Code Splitting)
- `/` — Editorial overview hero (`AsciiFlow`) and interactive **Disjoint 2-Tier Mermaid Architecture** viewer
- `/traffic` — Live Redis throughput chart (`5m`/`15m`/`1h`), isolated **Live Gateway Test Harness**, XGBoost signal weights, and instant blocklist actions
- `/blocklist` — Redis `blocklist:*` management, manual IP/API-key TTL blocking, source filters, and bulk unblocking
- `/ml` — Holdout evaluation metrics, live p50/p99 ML inference latency, confusion matrix, score histogram, and recent verdicts
- `/logs` — Bounded 500-event Redis log stream alongside `data/*.ckpt.json` WAL batch pipeline checkpoints
- `/settings` — Dynamic rate-limit & XGBoost controls persisted to Redis (`gateway:config`), `/proxy/{path}` upstream URL config, **Reset to Recommended**, and **Flush Redis Blocklist**

## Scripts

```bash
npm install
npm run dev     # Starts Vite dev server at http://localhost:5173 (proxies /api, /health, /proxy -> :8000)
npm run build   # Type-checks with tsc -b and bundles production assets
npm run lint    # Runs oxlint across src/
```

If `ADMIN_API_KEY` is enabled on the backend, the dashboard prompts for `X-Admin-Key` automatically and stores it in `sessionStorage` for the browser session.

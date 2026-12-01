# Frontend

React + Vite SPA for Fantasy Tracker. Reads generated JSON from `public/nba_data/`, `public/nba_gamelog/`, and `public/ff_data/` — it never touches the source CSVs directly.

See the [repo root README](../README.md), [docs/DATA_PIPELINE.md](../docs/DATA_PIPELINE.md) for how that JSON gets generated, and [docs/FRONTEND.md](../docs/FRONTEND.md) for exactly how each component behaves.

```powershell
npm install
npm run dev      # local dev server
npm run build    # production build -> dist/
```

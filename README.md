# Fantasy Tracker

A local sports analytics dashboard for NBA and NFL fantasy data. React frontend, Python data pipelines, flat CSV/JSON storage — no database.

- `NBA`: All Time Leaders, By Season, Player View (search + game logs)
- `NFL`: All Time Leaders, By Season, Weekly Lineups, Metric Graphs

For exact implementation details — formulas, algorithms, file schemas, and every script/component's behavior — see:
- **[docs/DATA_PIPELINE.md](docs/DATA_PIPELINE.md)** — overview, data flow, cross-cutting gaps
- **[docs/NBA_PIPELINE.md](docs/NBA_PIPELINE.md)** — NBA fetch logic, fantasy-point formula, every script
- **[docs/NFL_PIPELINE.md](docs/NFL_PIPELINE.md)** — cutoff/WAR/consistency math, Monte Carlo simulation, every script
- **[docs/FRONTEND.md](docs/FRONTEND.md)** — every React component's exact behavior

## Repo layout

```
Past FBB Data/        NBA season-total CSVs (raw + derived, mixed)
Past FBB Gamelog/     NBA per-game logs (no in-repo fetcher — see docs/DATA_PIPELINE.md)
Past FF Data/         NFL weekly CSVs by season+position (raw + derived, mixed)
Past FF Gamelog/      NFL per-game logs (currently unused by the frontend)
python/
  FBB pipeline/       NBA: fetch, aggregate, build JSON
  FF pipeline/        NFL: cutoffs/WAR, lineup simulation, build JSON
  serve_frontend_dist.py   local server for the built frontend
frontend/             React + Vite app (reads generated JSON only)
docs/                 detailed implementation docs (pipelines + frontend)
apply_fp_ids.py        one-off script: patches FantasyPros player IDs into NFL data
fantasypros.txt         manually-captured FantasyPros data dump, input to the above
```

## Quick start

```powershell
cd frontend
npm install
npm run build
cd ..
python python\serve_frontend_dist.py
```

Open `http://localhost:4174/`.

## Refreshing data

### NBA

```powershell
python "python\FBB pipeline\update_nba_daily.py"
```

Rebuild JSON only, from existing CSVs:

```powershell
python "python\FBB pipeline\build_nba_json.py"
```

### NFL

Fetch the season's raw weekly CSVs (full PPR) from FantasyPros, then rebuild the site data in one pass (about a minute; no bootstrap order needed):

```powershell
$env:FP_COOKIE = "<your fantasypros.com cookie>"   # without it FantasyPros returns only ~8 players
python fetch_fantasypros_leaders.py --year 2026
python "python\FF pipeline\build_ff_site_data.py"
```

`build_ff_datasets.py` runs the same math for every league config into `Past FF Data/league_configs/` for validation; the site doesn't read it.

### Automatic daily refresh

`.github/workflows/daily-data.yml` runs both refreshes daily at 11:00 UTC, commits any changes, and redeploys GitHub Pages. The NFL steps only run Sep–Feb and need an `FP_COOKIE` repository secret.

## Notes

- The browser only ever reads generated JSON (`frontend/public/nba_data/`, `nba_gamelog/`, `ff_data/`). If you change a CSV, rebuild the matching JSON before expecting the site to reflect it.
- Deployed to both Firebase Hosting and GitHub Pages (see docs/DATA_PIPELINE.md) — check which one you actually mean when verifying a change went live.
- Python dependencies (`requests`, `pandas`, `urllib3`) aren't pinned anywhere in this repo yet; install them as needed.

## License

Internal sports analytics project.

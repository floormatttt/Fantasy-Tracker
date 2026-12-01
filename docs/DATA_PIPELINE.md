# Data Pipeline — Overview

High-level map of how data moves through this repo. For exact formulas, column schemas, and script-by-script behavior, see:
- **[NBA_PIPELINE.md](NBA_PIPELINE.md)** — fetch logic, fantasy-point formula, every script in `python/FBB pipeline/`
- **[NFL_PIPELINE.md](NFL_PIPELINE.md)** — cutoff/WAR/consistency math, Monte Carlo lineup simulation, every script in `python/FF pipeline/` and `apply_fp_ids.py`
- **[FRONTEND.md](FRONTEND.md)** — every React component's exact behavior

There is no database anywhere in this project — every stage is a flat CSV or JSON file on disk.

## NBA ("FBB") — flow

```
stats.nba.com (leagueLeaders, leaguegamelog)
        │  nbatracker.py
        ▼
Past FBB Data/nba_stats_<season>.csv  ──┐
        │  update_nba_daily.py          │ (concatenates all seasons)
        ▼                               ▼
Past FBB Data/nba_stats_full.csv ◄──────┘
        │  build_nba_json.py
        ▼
frontend/public/nba_data/*.json  →  React (AllTimeLeaders, BySeason)

Past FBB Gamelog/*.csv (source unknown — no fetcher in repo)
        │  build_nba_gamelog_json.py
        ▼
frontend/public/nba_gamelog/*.json  →  React (Player View game logs)
```

## NFL ("FF") — flow

```
FantasyPros ppr-{pos} leaders pages
        │  fetch_fantasypros_leaders.py (needs FP_COOKIE)
        ▼
Past FF Data/{season}{POS}.csv
        │  build_ff_site_data.py — one in-memory pass, default league config:
        │    cutoffs -> points above cutoff -> Monte Carlo lineup distribution -> WAR -> consistency
        ▼
player_points_above_cutoff.csv, player_weekly_war.csv, both *_consistency.csv,
weekly_lineup_distribution_summary.csv
        │  build_ff_json.py (called by build_ff_site_data.py)
        ▼
frontend/public/ff_data/*.json  →  React (AllTimeFootball, FootballBySeason,
                                     MetricGraphs, WeeklyLineupDistribution)
```

`apply_fp_ids.py` is a separate, manually-run enrichment step that patches FantasyPros player IDs into both the raw CSVs and the built JSON — see NFL_PIPELINE.md for exact matching/run-order behavior.

## Cross-cutting gaps (apply to both sides)

- **No fetcher exists** for `Past FF Gamelog/*.csv` or `Past FBB Gamelog/*.csv` — these are sourced externally and placed in the repo manually. NBA season totals come from `nbatracker.py`; NFL weekly CSVs from `fetch_fantasypros_leaders.py`.
- **`Past FF Gamelog/`** (per-game NFL logs, GSIS-style player ids) is entirely unused — no JSON builder, no frontend reference.
- **Three incompatible player-ID schemes**, never cross-referenced by any script:

  | Dataset | ID scheme |
  |---|---|
  | `Past FBB Data/*.csv`, `Past FBB Gamelog/*.csv` | Numeric `stats.nba.com` `PLAYER_ID` |
  | `Past FF Data/*.csv`, `frontend/public/ff_data/*.json` | FantasyPros numeric ID (via `apply_fp_ids.py`) |
  | `Past FF Gamelog/*.csv` | NFL GSIS-format ID (e.g. `00-0035676`) |
- **Two hardcoded "current season" assumptions** that both need manual updates every year and aren't linked to each other: `update_nba_daily.py`'s `TARGET_SEASON` and `BySeason.jsx`'s `'2025-26'` auto-select default.
- **`nbatracker.py` doesn't match its own output data**: the checked-in script never writes `PLAYER_ID`/`Team` columns, but the actual `Past FBB Data/*.csv` files have both — something else produced (or hand-edited) the current files.
- **Mixed raw/derived files, same directory, no subfolder split**: `Past FF Data/` holds both the raw `{season}{POS}.csv` files and all 5 pipeline-generated aggregates; `Past FBB Data/` holds both raw per-season files and the derived `nba_stats_full.csv`. Regenerating derived files is always safe; editing raw files by hand is a real data-source change.
- **Deployed to two places** with no documented source of truth: Firebase Hosting (`firebase.json`, project `rimjob-sports`) and GitHub Pages (`.github/workflows/pages.yml`, builds on push to `main`).

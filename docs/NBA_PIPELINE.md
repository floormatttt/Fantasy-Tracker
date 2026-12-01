# NBA Pipeline — Exact Implementation

Source: `python/FBB pipeline/`. Covers fetching, the fantasy-point formula, file formats, and every script's exact behavior.

## `nbatracker.py`

Standalone fetcher, runnable directly (`python nbatracker.py`) or imported by `update_nba_daily.py`.

**HTTP session** (`create_session()`): `requests.Session` with a `urllib3.Retry` adapter — 5 total retries, `backoff_factor=2`, retries on status codes `[429, 500, 502, 503, 504]`, GET only. All requests send:
```
User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64)
Referer: https://www.nba.com/
Origin: https://www.nba.com
Accept: application/json, text/plain, */*
```

**Endpoints called:**
- `get_league_leaders(session, statcategory, season)` → `GET https://stats.nba.com/stats/leagueLeaders` with `LeagueID=00, PerMode=Totals, Season=<season>, SeasonType=Regular Season, StatCategory=<statcategory>`. Called with `statcategory="PTS"`. Response shape: `data["resultSet"]["headers"]` + `["rowSet"]`.
- `fetch_league_gamelog(session, season)` → `GET https://stats.nba.com/stats/leaguegamelog` with `Season=<season>, SeasonType=Regular Season, PlayerOrTeam=P, LeagueID=00, Direction=DESC, Sorter=DATE`. Response shape: `data["resultSets"][0]["headers"]` + `["rowSet"]`. Used **only** to count milestone games — it does not persist per-game rows anywhere.

**Fantasy point formula** (`calculate_fantasy_points`), applied to season *totals* (not per-game):
```
total_fp = 0.5*PTS + 1.0*REB + 1.0*AST + 2.0*STL + 2.0*BLK + 0.5*FG3M - 1.0*TOV
         + 1*(40-point games) + 1*(50-point games) + 1*(double-doubles) + 2*(triple-doubles)
fppg = total_fp / GP   (0 if GP == 0)
```
Milestone games (`process_games()`, from the gamelog endpoint, per individual game row):
- `40+`: `PTS >= 40`
- `50+`: `PTS >= 50`
- Double-double (`DD`): at least 2 of `{PTS,REB,AST,STL,BLK} >= 10`
- Triple-double (`TD`): at least 3 of the same five `>= 10`

Note a 50-point game also satisfies 40+, and the `DD` count is **not excluded** from `TD` — a triple-double game increments both counters.

**Output** (`save_combined_csv`): one row per player appearing in either the leaders or gamelog response (`set union`, so a player with 0 counted games but no leader stats, or vice versa, is still included with blanks). Sorted by Fantasy Points Per Game descending. Columns:
```
Player, GP, PTS, REB, AST, STL, BLK, FG3M, TOV,
40-Point Games, 50-Point Games, Double Doubles, Triple Doubles,
Total Fantasy Points, Fantasy Points Per Game
```
Written to `Past FBB Data/nba_stats_<season>.csv` (season format `YYYY-YY`, e.g. `2024-25`).

**⚠️ Discrepancy**: this is the complete column list the script writes. The actual files in `Past FBB Data/*.csv` also contain `PLAYER_ID` and `Team` columns. No version of this script in git history produces those — something else (a manual edit, or an undocumented tool) added them. Re-running this script today will **not** reproduce the current files' schema.

**CLI**: `--season 2025-26` (explicit) or `--end-year 2026` (converts to `2025-26`) or interactive prompt if neither given; `--output-dir` to change the write location.

## `update_nba_daily.py`

Daily orchestrator. **`TARGET_SEASON = "2025-26"` is hardcoded at the top of the file** — must be bumped manually every season (there is no auto-detection of "current season").

`main()` runs, in order:
1. `generate_season_csv(TARGET_SEASON)` — same fetch calls as `nbatracker.py`, written to `Past FBB Data/nba_stats_<TARGET_SEASON>.csv`.
2. `rebuild_full_csv()` — globs every `Past FBB Data/nba_stats_*.csv` except `nba_stats_full.csv` itself, sorted by filename, and concatenates them into `Past FBB Data/nba_stats_full.csv` with a `Season` column inserted (derived from the filename, not stored per-row in the source files). Full-file column order:
   ```
   Player, Season, GP, PTS, REB, AST, STL, BLK, FG3M, TOV,
   40-Point Games, 50-Point Games, Double Doubles, Triple Doubles,
   Total Fantasy Points, Fantasy Points Per Game
   ```
   (Note: this rebuild reads each season file via `csv.DictReader` keyed by these exact column names — if `PLAYER_ID`/`Team` are present in the per-season files, they're silently dropped here since they're not in `FULL_HEADERS`.)
3. `build_nba_json.main()` — see below.

## `build_nba_json.py`

Converts `Past FBB Data/*.csv` → `frontend/public/nba_data/*.json`.
- `data_dir` resolution checks `Past FBB Data` first, then falls back to a `Past Fantasy Data` directory (a dead reference to the old pre-rename folder name — that path never exists in the current repo, so this is always a no-op fallback).
- `nba_stats_full.csv` → `nba_stats_full.json` (array of row objects, exact CSV string values, `csv.DictReader` — **no numeric coercion in Python**; the frontend does that in `dataLoader.js`).
- Every `nba_stats_<season>.csv` (excluding anything with "full" in the name) → `nba_stats_<season>.json`, one per season.
- `manifest.json`: `{"years": [<all seasons found>, sorted descending], "last_updated": "<mtime of nba_stats_full.csv as a string>"}`.
- All JSON is pretty-printed (`indent=2`).

## `build_nba_gamelog_json.py`

Converts `Past FBB Gamelog/nba_gamelog_<season>.csv` → `frontend/public/nba_gamelog/nba_gamelog_<season>.json`, one file per season, **keyed by `PLAYER_ID`** (the stats.nba.com numeric id) → array of per-game dicts. Per-game fields (renamed/lowercased from the CSV, parsed with `safe_int`/`safe_float` which return `None` on blank/unparsable):
```
date (GAME_DATE), matchup (MATCHUP), team (TEAM_ABBREVIATION), wl (WL),
min, fgm, fga, fg3m, fg3a, ftm, fta, reb, ast, stl, blk, tov, pts,
pm (PLUS_MINUS), fpts (FANTASY_PTS, rounded to 2 decimals)
```
Output JSON is **minified** (`separators=(",", ":")`, no indent) since these files can be large. Also writes `manifest.json` = `{"seasons": [...sorted descending]}`.

**⚠️ No fetcher exists for `Past FBB Gamelog/*.csv` anywhere in this repo.** `fpts` comes from a `FANTASY_PTS` column that must already exist in the source CSV — nothing in this codebase computes it. This dataset's origin and refresh process are undocumented; if it needs updating, that tooling has to be written or found.

## Player ID / schema caveat

`Past FBB Data` and `Past FBB Gamelog` share the same numeric `PLAYER_ID` scheme (stats.nba.com's own ids) — this is the one dataset pair in the whole repo where IDs line up directly, which is what makes the Player View's `PLAYER_ID`-keyed game log lookup (`frontend/src/components/PlayerView.jsx`) work at all.

## Running order (full daily refresh)

```powershell
python "python\FBB pipeline\update_nba_daily.py"
```
This alone does NOT refresh `Past FBB Gamelog`/`nba_gamelog` JSON — run `build_nba_gamelog_json.py` separately if the gamelog CSVs were updated:
```powershell
python "python\FBB pipeline\build_nba_gamelog_json.py"
```

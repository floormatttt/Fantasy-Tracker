# Frontend — Exact Implementation

React 19 + Vite 7 SPA in `frontend/`. No router — all navigation is local component state. No backend calls other than `fetch()` of static JSON files under `public/`. Firebase is initialized but unused beyond `initializeApp` (analytics is explicitly commented out in `firebase.js`; no Firestore/Auth usage anywhere).

## App shell (`App.jsx`)

Top-level state: `activeTab` (`'nba' | 'nfl'`), `nbaView`, `nflView`, `theme`, plus all loaded data (`allTimeData`, `footballData`, `weeklyLineupData`, `seasonData`, `availableSeasons`) and `loading`/`error`.

**Theme**: on mount, reads `localStorage['fantasy-tracker-theme']`; if unset, falls back to `window.matchMedia('(prefers-color-scheme: dark)')`. Every theme change writes `data-theme` onto `<html>` and persists to localStorage.

**Data loading**: a single `useEffect` on mount runs sequentially (not in parallel) — `loadAllTimeData()` → `loadFootballAllTimeData()` → `loadWeeklyLineupDistributionData()` → `loadManifest()` → then loops `loadSeasonData(season)` for every season in the manifest, `await`ed one at a time in a `for` loop. `loading` stays `true` until **all** of this finishes, including every per-season fetch — so the NBA "By Season" picker isn't usable any sooner than the slowest sequential step completes, even though only one season is shown at a time.

**Views**: `nbaView` ∈ `alltime | byseason | playerview`; `nflView` ∈ `alltime | byseason | weeklylineups | metricgraphs`. All four NFL views are handed the *same* `footballData` (loaded once) except `weeklylineups`, which gets `weeklyLineupData` instead — filtering/sorting/pagination all happen client-side inside each component.

## `utils/dataLoader.js` — all fetch + parsing logic

Every fetch path is **relative** (`./nba_data/...`, `./ff_data/...`) so the app works whether served from `/` or a sub-path (relevant for the GitHub Pages deployment).

- `loadAllTimeData()`: fetches `nba_data/nba_stats_full.json`, maps every row through `parsePlayer`, **drops any row where `player` is empty or `gp <= 0`**.
- `loadFootballAllTimeData()`: fetches 3 files in parallel (`Promise.all`) — points-above-cutoff, weekly WAR, and points-consistency — then joins WAR and consistency onto each points row via an in-memory `Map` keyed by `footballPlayerKey = season::Player::Pos::Team`. **Note**: this join only pulls the WAR *total* (`warRow.WAR`) and the *points*-consistency score/improvement, never the separate WAR-consistency file (`player_weekly_war_consistency.json` is produced by the pipeline but never fetched anywhere in the frontend).
- `loadWeeklyLineupDistributionData()`: fetches and parses the lineup-distribution summary; drops rows with empty `season` or `week <= 0`.
- `loadManifest()` / `loadSeasonData(season)`: NBA-only; manifest failures return `[]` silently (swallowed, logged to console) rather than throwing, so a missing manifest degrades to "no seasons" instead of crashing the app.
- `parsePlayer(row, season)`: coerces every NBA numeric field with `parseInt`/`parseFloat`, defaulting to `0` on `NaN`. `season` comes from the function argument when provided (season-specific loads), else from `row.Season` (used for the full/all-time file, which does have a `Season` column).
- `parseFootballPlayer(row, warRow, consistencyRow)`: same coercion pattern; `war`, `consistencyScore`, `improvementScore` all default to `0` if the corresponding joined row is `null`/missing.
- `sortData` / `sortFootballData`: generic comparator — text columns (`player`/`team`/`season`/`position`) use `localeCompare`; everything else is numeric subtraction. Ties in `sortData` fall back to player-name alphabetical. `direction` is `'asc' | 'desc'`, applied as a `±1` multiplier.
- `formatNumber(n, decimals)`: returns `'—'` for anything that isn't a JS `number` (guards against `NaN`/`undefined` reaching the DOM as text).

## Shared components

**`Header.jsx`**: logo + "Updated Daily" tagline + theme toggle button (☀️/🌙 icon swap). Pure presentational, two props (`theme`, `onThemeToggle`).

**`Navigation.jsx`**: the two top-level tabs (`NBA 🏀` / `NFL 🏈`). Pure presentational.

**`DataTable.jsx`** (NBA tables): fixed 13-column layout (`SORTABLE_COLUMNS` constant) — Player, Team, [Season], GP, PTS, REB, AST, FG3M, STL, BLK, TOV, FP, FP/G. The `Season` column is conditionally included via `includeAllSeasonColumn` (true for All-Time Leaders, false for By Season, since the latter is already scoped to one season). Clicking a header calls `onSortChange(columnKey)` — the parent owns sort state. Rows ranked `1..N` get a `top5`/`highlight-row` CSS class for the top 5 / top 10 respectively (purely visual).

**`FootballTable.jsx`** (NFL tables): 10 columns — Player, Season, Team, Pos, GP, AVG, TTL, WAR, Consistency, Improvement. Position pill color is fixed per position (`QB`→red, `RB`→green, `WR`→blue, `TE`→orange, anything else→amber). Consistency/Improvement cell color is a manual threshold ladder:
```
consistency:  <40 accent, <60 amber, <80 green, else blue
improvement:  <40 accent, <48 amber, <=52 text-secondary (neutral), <60 green, else blue
```
(Improvement is centered at 50 by construction — see NFL_PIPELINE.md — so the neutral band straddles 50.)

**`Pagination.jsx`**: rows-per-page selector (10/25/50/100) + prev/next + a free-text page-number input that clamps to `[1, totalPages]` on change. Fully controlled by the parent (no internal page state).

## NBA views

**`AllTimeLeaders.jsx`**: filters `allTimeData` by free-text player-name substring match (case-insensitive) and a min-games-played dropdown (0/10/25/50), sorts via `sortData`, paginates client-side. Default sort: `fpg` descending. Clicking the currently-active sort column header flips direction; picking a new column from the dropdown resets direction to ascending only for `player`/`season`, descending otherwise.

**`BySeason.jsx`**: same filter/sort/paginate pattern, scoped to `seasonData[selectedSeason]`. Auto-selects `'2025-26'` on load if present in the manifest, else the first (most recent, since the manifest is sorted descending) available season — this auto-select is itself a hardcoded current-season assumption that will need updating/generalizing in future seasons, mirroring `update_nba_daily.py`'s hardcoded `TARGET_SEASON`.

**`PlayerView.jsx`** (the newest feature — "Player viewer page"): builds a player index by **`PLAYER_ID`** from `allTimeData` (`buildPlayerIndex`) — one entry per unique id, tracking first/last season and most-recent team. Up to several players can be added to a side-by-side comparison (`selectedPlayers` array; CSS class `pv-count-1/2/3` adjusts the grid layout by count — no hard cap in the JS itself, though the layout is only styled for up to 3). Each `PlayerProfile` card renders:
- `SeasonTotalsTable.jsx`: one row per season for that player (season/team/GP/PTS/REB/AST/STL/BLK/3PM/TOV/FP·G/FPTS), sourced entirely from the already-loaded `allTimeData` — no extra fetch.
- `ExpandableGameLog.jsx` per season, collapsed by default. On first expand, lazily fetches `nba_gamelog/nba_gamelog_<season>.json` via a **module-level promise cache** (`seasonFetches`, keyed by season) — so expanding the same season across multiple compared players, or re-expanding after collapsing, only ever triggers one network fetch per season for the whole app session. Looks up the specific player's games via `data[playerId]`. Shows loading/error/empty states distinctly.

**`PlayerSearchBar.jsx`**: 200ms debounced search (manual `setTimeout`, not a library) over the player index. Ranking (`rankPlayers`) is a simple heuristic, not fuzzy search: exact name match = 100, starts-with = 80, any word starts-with the query = 60, substring-anywhere = 40; anything scoring 0 is excluded. Top 12 results shown, sorted by score then name. Arrow keys / Enter navigate the dropdown; outside-click closes it (manual `mousedown` listener, not a library).

## NFL views

**`AllTimeFootball.jsx`** / **`FootballBySeason.jsx`**: near-identical structure to the NBA equivalents, plus a `Position` filter (`ALL/QB/RB/WR/TE`) and a min-GP dropdown (0/5/10/15, different buckets than NBA's 0/10/25/50). Default sort is `war` descending (NBA default is `fpg`). `FootballBySeason` auto-selects the most recent season present in `footballData` (no hardcoded season string, unlike NBA's `BySeason.jsx`).

**`WeeklyLineupDistribution.jsx`**: renders `weeklyLineupData` (the Monte Carlo summary). A season selector (`ALL` or one specific season) and a metric selector (mean / median / p75 / p90 / replacement score / replacement win rate / 100+ rate) drive a hand-rolled SVG line chart (no charting library):
- When a specific season is picked, x-axis = week 1..18, one point per week.
- When `ALL` is picked, rows are **averaged per season** across all its weeks (`seasonRows` collapses to one point per season) — this is an average-of-averages, not re-derived from raw per-week samples.
- The shaded band is the week's/season's **25th–75th percentile interquartile range**, except for percentage-type metrics (`scoreGe100Rate`, `replacementPercentile`, `replacementWinRate`), where the band instead just fills from 0 up to the metric's own value (a simple rate bar, not an IQR).
- A dashed "Replacement Team" line overlays `replacementScore` per week/season, suppressed when the selected metric is itself a percent metric or `replacementScore`.
- All chart geometry (axis scaling, tick generation, path strings) is computed manually in `chartState` — a 760×320 viewBox, y-domain padded 12% beyond the data's actual min/max (or a flat ±10%/min-1 pad if min==max).
- A "Weekly Snapshot" table below the chart shows the same rows numerically, with an "Overall Avg" pinned first row computed from the entire (unfiltered-by-season) dataset.

**`MetricGraphs.jsx`** (the largest component, ~900 lines) — three hand-built interactive scatter plots, no charting library, over football player-seasons (`war`, `consistencyScore`, `improvementScore`):
- `GRAPH_CONFIGS`: WAR-vs-Consistency, WAR-vs-Improvement, Consistency-vs-Improvement. One is shown at a time via a dropdown.
- Dot color is fixed per position (`POSITION_COLORS`, same four as `FootballTable`'s pills but as CSS var references instead of pill classes).
- **Pan/zoom**: implemented from scratch with pointer events — drag to pan (`handlePointerDown/Move`, converts pixel delta to data-space delta using the current px-per-unit ratio), scroll-wheel to zoom (zoom factor `exp(-deltaY * intensity)`, `intensity` doubles when Ctrl is held), zoom clamped to `[1, 12]`, +/- buttons step by `×1.4`/`÷1.4`, a Reset button recenters on the data's average point at zoom 1. Panning is clamped (`clampCenter`) so the viewport can't drift past the data's actual bounding box.
- **Per-point tooltip** on hover/move: shows player/position/team/season and both axis values, position-clamped so it never renders off the right/bottom edge of the plot.
- **Range filter** (`FilterPopover` + `RangeSlider`): a dual-handle slider per axis (X, Y, and Games Played) built with raw pointer events (no library) — dragging either handle filters the plotted population live. Filter state is kept **per graph** (`rangeFilters` keyed by graph key), so switching graphs and back preserves that graph's filter settings; switching to a graph for the first time defaults its range to the full data bounds (`createDefaultRange`). Dragging a handle past its counterpart clamps them together rather than crossing.
- Dashed average-X/average-Y reference lines are drawn when within the current (possibly zoomed) viewport.
- A stat-card row above the chart (filtered player-season count, average WAR/consistency/improvement) reflects the **currently filtered** population, not the full dataset.

## Known frontend-level gaps (for future work, not acted on here)

- `player_weekly_war_consistency.json` (the WAR-based consistency/improvement pipeline output) is generated by the Python pipeline but never fetched by `dataLoader.js` — only the points-above-cutoff consistency file is used. If WAR-based consistency/improvement is ever meant to appear in the UI, the join in `loadFootballAllTimeData()` needs a second lookup added.
- `BySeason.jsx`'s `'2025-26'` auto-select and `update_nba_daily.py`'s `TARGET_SEASON` are two independent hardcoded season strings that both need bumping every year — nothing ties them together.
- NBA has no per-position breakdown or player-vs-player metric graphs equivalent to the NFL `MetricGraphs` — Player View is the closest NBA analog, and it only shows raw box-score stats and game logs, not WAR/consistency-style derived metrics (NBA has no such derived metrics computed at all).

# NFL Pipeline — Exact Implementation

Source: `python/FF pipeline/` plus the root-level `apply_fp_ids.py`. Covers the raw data format, the exact cutoff/WAR/consistency math, the Monte Carlo lineup simulation, and the real run order (including the bootstrap case the scripts don't document themselves).

## Raw input format

`Past FF Data/{season}{POS}.csv` — e.g. `2013QB.csv`. `season` = first 4 characters of the filename, `position` = the rest, uppercased (`build_ff_points_above_cutoff.py:140-145`). **No script in this repo produces these files** — they're sourced externally and placed manually. Columns (wide weekly format):
```
#, PLAYER_ID, Player, Pos, Team, GP, 1, 2, ..., 18, AVG, TTL
```
Week-cell values: a number, or `BYE`/`-`/empty for a missed week. `parse_points()` treats `""`, `"-"`, and `"BYE"` all as "no game" (`None`), not zero.

## `build_ff_points_above_cutoff.py` — cutoffs, WAR, consistency

This is the core analytics script. Reads **every** `Past FF Data/{season}{POS}.csv`, groups rows by `(season, position)`, and for each season computes weekly replacement-level cutoffs, then rewrites every player's weekly score as points *above* that cutoff.

### Cutoff algorithm (`build_weekly_cutoffs_for_season`, per season, per week)

**QB**: the 11th-highest QB score that week (`QB_CUTOFF_RANK = 11`). If fewer than 11 QBs played that week, the cutoff is the lowest score available (`cutoff_for_week`).

**RB / WR / TE share one "flex cutoff"**, computed as:
1. Take the top 20 RBs, top 20 WRs, and top 10 TEs that week by raw score (`FLEX_STARTER_COUNTS = {RB: 20, WR: 20, TE: 10}`) — these are "starters," excluded from the pool.
2. Pool everyone else (`remaining_entries`) from those three positions together, sorted descending.
3. The cutoff is the score of the player **20 slots into that combined remaining pool** (`FLEX_BENCH_OFFSET = 20`, i.e. `score_after_top(remaining_scores, 20)` — the 21st-best remaining RB/WR/TE that week). If the pool has ≤20 players, the cutoff is the lowest score in the pool.
4. This single number is applied as the cutoff for RB, WR, and TE alike that week.

Rationale baked into the constants: a standard 12-team league starts ~20 RBs, ~20 WRs, ~10 TEs as "starters," plus a bench/flex pool roughly 20 deep beyond that — so the cutoff approximates replacement level for a flex-eligible bench player.

### Points-above-cutoff

For each player-week: `diff = raw_points - cutoff_for_that_week_and_position`. If either the player didn't play that week or no cutoff could be computed, the raw (usually blank/BYE) value is kept as-is and WAR for that week is left blank. `AVG`/`TTL` per player are the mean/sum of only the weeks with a computed `diff` (not all 18 weeks).

### WAR formula

Weekly WAR converts points-above-cutoff into a win-probability shift, using **`weekly_lineup_distribution_summary.csv`** (see the Monte Carlo section below) for that season/week's `replacement_win_rate` and `stdev`:
```python
sigma_d = stdev * sqrt(2)
z = inv_cdf(clamp(replacement_win_rate, 1e-9, 1-1e-9))
weekly_war = cdf(z + diff / sigma_d) - replacement_win_rate
```
In words: it shifts the replacement team's standard-normal win probability by the player's point differential (scaled by `sigma_d`, the stdev of a *difference* of two iid lineup scores — hence `*sqrt(2)`), and reports the resulting change in win probability. Season `WAR` = sum of weekly WAR values.

**⚠️ Circular dependency**: this WAR calculation depends on `weekly_lineup_distribution_summary.csv`, which is itself produced by `estimate_weekly_ff_lineup_distribution.py` — and *that* script in turn reads `player_points_above_cutoff.csv`, an output of this same script. See "Bootstrap order" below.

### Row filtering (`should_keep_row`)

After computing points-above-cutoff for every player, marginal players are dropped before output, position-specific:
| Position | Dropped if |
|---|---|
| RB | `games_played <= 4` AND `best_week <= -5` |
| TE | `games_played <= 5` AND `best_week <= -4` |
| WR | `best_week <= -8` (regardless of games), OR `games_played <= 5` AND `best_week <= -4` |
| QB | `games_played <= 5` AND `best_week <= -6` |

A player with no weeks at all (`best_week is None`) is always dropped. `best_week` here is the player's single best points-above-cutoff value across all 18 weeks (can be negative).

### Consistency / improvement scores

Two parallel consistency CSVs are built — one from points-above-cutoff, one from weekly WAR — using the same math, just on different input columns:

- **`stdev`**: population standard deviation (`statistics.pstdev`) across that player's weekly values (points-above-cutoff or WAR).
- **`improvement_score`**: linear-regression slope of weekly value vs. week index, normalized by `stdev`, compressed through `tanh`:
  ```python
  trend = slope / stdev
  powered_trend = sign(trend) * |trend|^0.7
  improvement_score = 50 + 50 * tanh(powered_trend)
  ```
  Centered at 50 (flat trend); `stdev == 0` short-circuits to exactly 50.
- **`consistency_score`**: `stdev` is **inverted and rescaled within each position group** for that output (points or WAR), so lower variance = higher score:
  ```python
  raw_score = 100 * (stdev_max - stdev) / (stdev_max - stdev_min)   # per position, across all season-rows
  consistency_score = 100 * (raw_score / 100) ^ 0.75
  ```
  The `^0.75` compresses the top end less than the bottom — most players cluster higher than a linear scale would put them. If every player at a position has identical stdev, everyone scores 100.

### Outputs written (all in `Past FF Data/`)

| File | Columns |
|---|---|
| `player_points_above_cutoff.csv` | `season, #, Player, Pos, Team, GP, 1..18 (points above cutoff), AVG, TTL` |
| `player_weekly_war.csv` | `season, #, Player, Pos, Team, GP, week 1 WAR..week 18 WAR, WAR` |
| `player_points_above_cutoff_consistency.csv` | `season, #, Player, Pos, Team, GP, TTL, AVG, stdev, improvement_score, consistency_score` |
| `player_weekly_war_consistency.csv` | `season, #, Player, Pos, Team, GP, WAR, AVG, stdev, improvement_score, consistency_score` |

`#` is a per-season-per-position rank (1 = highest `AVG`), assigned after filtering.

## `estimate_weekly_ff_lineup_distribution.py` — Monte Carlo lineup simulation

For every `(season, week)`, estimates the distribution of scores a *valid random lineup* would produce, by sampling thousands of random valid lineups and summing each sampled player's **actual** raw weekly points (not points-above-cutoff — it reads the original `Past FF Data/{season}{POS}.csv` files directly via `load_actual_points()`).

### Eligibility (`is_eligible`, shared with `build_weekly_ff_lineups.py` via import)

A player-week is eligible for the simulation if **either**:
- their season `AVG` (points above cutoff) is at/above a position threshold AND they've played at least `min_games`, **or**
- their *this-week* points-above-cutoff value alone is at/above a (usually looser) week threshold.

```
POSITION_RULES = {
  QB: min_games=7,  avg_threshold=-4.0,  week_threshold=-3.0,
  RB: min_games=5,  avg_threshold=-2.5,  week_threshold=-2.5,
  WR: min_games=4,  avg_threshold=-4.0,  week_threshold=-3.0,
  TE: min_games=4,  avg_threshold=-2.9,  week_threshold=-2.0,
}
```
These thresholds are read from `player_points_above_cutoff.csv` — so this step depends on that file already existing (part of the bootstrap-order issue).

### Lineup shape

1 QB + 2 RB + 2 WR + 1 TE + 2 FLEX (RB/WR/TE). The flex slots are modeled as one of six possible position "patterns" for the 7 non-QB skill slots, defined in `build_weekly_ff_lineups.py`:
```
SKILL_PATTERNS = [(2,2,3), (2,3,2), (2,4,1), (3,2,2), (3,3,1), (4,2,1)]   # (RB, WR, TE) counts
```
Each pattern's sampling **weight** is the number of distinct lineups it represents: `comb(RB_pool, rb_needed) * comb(WR_pool, wr_needed) * comb(TE_pool, te_needed)` — so patterns with more valid combinations are proportionally more likely to be the one sampled, correctly weighting the random draw toward how real roster construction would distribute.

### Sampling (`sample_lineup_score`, per draw)
1. Pick a QB uniformly at random from eligible QBs.
2. Pick one skill-position pattern, weighted by its combination count (`rng.randrange` over cumulative weights).
3. Sample that many RB/WR/TE uniformly at random (`rng.sample`, no replacement) from the eligible pools.
4. Sum each selected player's actual raw points that week (0 if missing).

Default **20,000 samples per week** (`--samples`), seeded deterministically per `(season, week)`: `seed_value = (cli_seed * 10_000) + (int(season) * 100) + int(week)`, default `cli_seed=7` — so results are reproducible run-to-run given the same inputs.

### Replacement-team score

A synthetic "worst starting lineup" score for the week: `qb_cutoff + 7 * flex_cutoff` (one QB at that week's QB cutoff, plus all 7 skill slots valued at that week's flex cutoff — see the points-above-cutoff section for how those cutoffs are computed). Its **percentile rank** within the simulated score distribution (`percentile_rank`, using `below + 0.5*equal` to handle ties) becomes `replacement_percentile`, and this same value is also stored as `replacement_win_rate` — the number `build_ff_points_above_cutoff.py` later consumes for its WAR formula.

### Output: `weekly_lineup_distribution_summary.csv`

One row per `(season, week)` with: `eligible_qb/rb/wr/te` counts, `samples`, `mean`, `stdev` (population), `min`, `p05/p10/p25/p50/p75/p90/p95`, `max`, `score_ge100_rate` (fraction of samples scoring ≥100), `replacement_score`, `replacement_percentile`, `replacement_win_rate`. A week is skipped entirely (not written) if there are fewer than 1 QB / 2 RB / 2 WR / 1 TE eligible, or no valid skill pattern fits the pool sizes.

CLI: `--season`, `--week` (restrict to one), `--samples` (default 20000), `--seed` (default 7).

## Bootstrap order — historical (pre-refactor)

> **Superseded.** The pipeline now runs in one in-memory pass with no circular file dependency: `python "python\FF pipeline\build_ff_site_data.py"`. The per-script sections in this document predate the league-config refactor (`league_config.py`, `build_ff_datasets.py`). The math for the default 10-team config is unchanged, but line references and entry points may not match. Kept for reference.

Because of the circular dependency above, running the "normal" three-script sequence once from a cold start under-computes WAR for any season/week not yet in `weekly_lineup_distribution_summary.csv`:

```powershell
# 1. First pass — WAR will be blank/wrong wherever the distribution file has no row yet
python "python\FF pipeline\build_ff_points_above_cutoff.py"

# 2. Builds/refreshes weekly_lineup_distribution_summary.csv from the points-above-cutoff file just written
python "python\FF pipeline\estimate_weekly_ff_lineup_distribution.py"

# 3. Second pass — now WAR has real replacement_win_rate/stdev to read
python "python\FF pipeline\build_ff_points_above_cutoff.py"

# 4. Rebuild frontend JSON
python "python\FF pipeline\build_ff_json.py"
```
On routine re-runs where every season/week already has a distribution-summary row, step 1's "first pass" quality doesn't matter in practice — but a brand-new season's weeks will always need this double-pass treatment the first time.

## `build_weekly_ff_lineups.py` — optional, not part of the live pipeline

Exhaustively enumerates every *unique* valid lineup per `(season, week)` using `itertools.combinations` over eligible players (same `is_eligible`/`POSITION_RULES`/`SKILL_PATTERNS` as the Monte Carlo script). A lineup is deduplicated by a `lineup_key` built from sorted player labels, so swapping which same-position player occupies "RB1" vs. "FLEX1" doesn't produce a duplicate row.

Writes to `Past FF Data/weekly_lineups/{season}_week_{NN}_lineups.csv` — **this directory does not exist in the repo**, and nothing downstream (`build_ff_json.py`, the frontend) reads its output. Has a safety cap (`--max-lineups`, default 2,000,000) that skips a week instead of generating a combinatorially huge file unless `--force` is passed. Treat this as a standalone analysis tool, not something the regular refresh depends on.

## `build_ff_json.py`

Simple CSV → JSON converter, no transformation logic. Converts these 5 files from `Past FF Data/` into `frontend/public/ff_data/*.json` (same basename, `.json` extension), each as a pretty-printed array of row objects via `csv.DictReader`:
```
player_points_above_cutoff.csv, player_weekly_war.csv,
player_points_above_cutoff_consistency.csv, player_weekly_war_consistency.csv,
weekly_lineup_distribution_summary.csv
```
The raw per-season `{season}{POS}.csv` files are **never** converted to JSON or served to the frontend — only these 5 derived aggregates are.

## `apply_fp_ids.py` — FantasyPros ID enrichment (one-off, manual)

Not part of the regular rebuild sequence; run manually when you have a fresh `fantasypros.txt`.

1. Reads `fantasypros.txt` (root of repo) — a manually captured dump containing multiple embedded `"rows": [...]` JSON blocks (found via bracket-depth scanning, not a JSON parse of the whole file, since the file is actually several HTML documents concatenated). Each row has `row.player.name` and `row.player.id`; builds a `{name: fantasypros_id}` map (last match for a given name wins, since later blocks overwrite earlier `dict` entries).
2. For every `Past FF Data/*.csv`: adds a `PLAYER_ID` column right after `Player` if missing, then fills `PLAYER_ID` **only where currently blank** and the player name matches the map exactly (case-sensitive, exact string match — no fuzzy matching, no handling of suffixes like "Jr."/"II" or name variants). Writes the CSV back in place via pandas.
3. Does the same patch, independently, against every `frontend/public/ff_data/*.json` file — matching `item['Player']` the same way.
4. Prints a summary of unmatched names (players in the CSVs/JSON with no FantasyPros match and no existing ID).

Because steps 2 and 3 are independent, ID patches to the CSV are not automatically reflected in already-built JSON (and vice versa) — if you run this after editing raw CSVs, rebuild JSON (`build_ff_json.py`) afterward, or re-run `apply_fp_ids.py` again post-rebuild to catch anything the CSV patch didn't carry forward.

## ID scheme reminder

`Past FF Data`/`ff_data` JSON use these FantasyPros-sourced numeric ids. `Past FF Gamelog/*.csv` (unused by the frontend) uses a completely different NFL GSIS-format id (`00-0035676`). The two are not cross-referenced anywhere.

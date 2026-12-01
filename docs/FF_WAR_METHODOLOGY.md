# Fantasy Football WAR: How It Is Calculated

A self-contained specification of the "Wins Above Replacement" (WAR) metric used for NFL fantasy players. It assumes no access to any codebase: everything needed to reproduce the numbers is here.

WAR answers one question per player-week: **how much did this player's score raise the chance of beating a typical opponent, compared with a freely available replacement player?** Weekly values sum to a season WAR.

## 1. Inputs

One table per season per position (QB, RB, WR, TE). Each row is a player-season:

| Field | Meaning |
|---|---|
| Player, Team, Pos | Identity. `(Player, Team, Pos)` is the player key within a season. |
| GP | Games played, as given by the source. Used only by the eligibility rule in §5. |
| Weeks 1–18 | Fantasy points scored that week. Blank, `-` or `BYE` means no game. Some seasons have only 17 weeks. |

The scoring system (PPR or otherwise) is already baked into the weekly points. Nothing below depends on it.

## 2. League configuration

Everything is relative to a league shape:

- `teams`: number of teams (default **10**)
- `starters[pos]`: locked starting slots per team (default **QB 1, RB 2, WR 2, TE 1**)
- `flex`: slots any RB/WR/TE can fill (default **2**)
- `superflex`: slots any QB/RB/WR/TE can fill (default **0**)

The default is an 8-man lineup in a 10-team league.

## 3. Weekly replacement cutoffs

The cutoff is the score of the best player nobody would start that week, league-wide. For each week, using every player who played:

1. **Locked slots.** At each position, the top `teams × starters[pos]` scorers are "started".
2. **Flex.** From RB/WR/TE players not yet started, the top `teams × flex` scorers are started.
3. **Superflex.** From QB/RB/WR/TE players not yet started, the top `teams × superflex` scorers are started.
4. **Replacement level of a slot group** = the highest score among eligible players left unstarted.
5. **A position's cutoff** = the replacement level of the *most flexible* group it can fill: superflex if it exists, otherwise flex for RB/WR/TE, otherwise its own position.

With the default config this reduces to:

- **QB cutoff** = the 11th-highest QB score that week.
- **RB, WR and TE share one cutoff.** Take the top 20 RB, top 20 WR and top 10 TE, pool everyone else, and use the 21st-highest score in that pool.

Consequences: with `flex = 0`, RB, WR and TE get separate cutoffs. With superflex, all four positions share one cutoff.

**Fallback.** If a pool runs out and every eligible player was started, which can happen in very large leagues, the replacement level becomes the lowest score among all eligible players. Treat the results as unreliable for that week.

## 4. Points above cutoff

For each week a player played:

```
diff = points − cutoff[pos][week]
```

- **AVG** = mean of `diff` over weeks played.
- **TTL** = sum of `diff`.
- Values are displayed rounded to 0.1. **WAR uses the unrounded `diff`.**

### Row filter (applied before anything downstream)

Player-seasons are dropped as noise when they are clearly sub-replacement in limited play. Both quantities are computed from the rounded weekly `diff`:

- `G` = number of weeks played
- `B` = best weekly `diff`

| Pos | Dropped if |
|---|---|
| QB | G ≤ 5 and B ≤ −6 |
| RB | G ≤ 4 and B ≤ −5 |
| WR | B ≤ −8, or (G ≤ 5 and B ≤ −4) |
| TE | G ≤ 5 and B ≤ −4 |

A row with no games played is also dropped.

## 5. The "typical opponent": a simulated lineup distribution

For each season-week the method builds a distribution of plausible lineup scores by sampling random lineups from players who were realistically startable.

### Eligibility (per week, from the kept rows only)

A player is eligible in a week if they played that week **and** either of these rules holds:

- **Season rule:** `GP ≥ min_games` and `AVG ≥ avg_threshold`
- **Week rule:** that week's rounded `diff ≥ week_threshold`

| Pos | min_games | avg_threshold | week_threshold |
|---|---|---|---|
| QB | 7 | −4.0 | −3.0 |
| RB | 5 | −2.5 | −2.5 |
| WR | 4 | −4.0 | −3.0 |
| TE | 4 | −2.9 | −2.0 |

These thresholds are in points-above-cutoff space, so they automatically follow whatever cutoff the league config produces. A week is skipped entirely when any position has fewer eligible players than its locked starter count.

### Lineup patterns

A pattern is a count of `(QB, RB, WR, TE)` in one full lineup once flex and superflex slots are filled. The default config has 6 patterns, written as (RB, WR, TE) with QB fixed at 1:

(2,2,3), (2,3,2), (2,4,1), (3,2,2), (3,3,1), (4,2,1)

Each pattern is weighted by how many distinct lineups it allows: `C(n_RB, k_RB) × C(n_WR, k_WR) × C(n_TE, k_TE)`, where `n` is the eligible count and `C` is "n choose k". When the QB count varies across patterns (superflex), `C(n_QB, k_QB)` is included in the weight too. The effect is that every distinct lineup, viewed as a set of players, is equally likely.

### Sampling

For each of **20,000** samples:

1. Pick a QB uniformly at random from the eligible QBs. This happens before step 2 when the QB count is fixed.
2. Pick a pattern with probability proportional to its weight.
3. Draw the pattern's RBs, WRs and TEs uniformly **without replacement** from their eligible pools.
4. **Lineup score** = sum of those players' **raw fantasy points** that week, not points above cutoff.

The RNG is Python's `random.Random`, seeded per week with `seed × 10000 + season × 100 + week`, where `seed = 7`. Draw order is QB, then pattern, then RB, WR, TE.

### Summary statistics per week

- `mean`, and `stdev` as the **population** standard deviation of the 20,000 scores
- Percentiles (p05 … p95) using linear interpolation
- **Replacement lineup score** `R` = every slot valued at its cutoff:
  `R = Σ_pos starters[pos] × cutoff[pos] + flex × flex_level + superflex × sf_level`.
  Default: `R = QB_cutoff + 7 × flex_cutoff`.
- **Replacement win rate** `p` = percentile rank of `R` among the samples:
  `p = (count(score < R) + 0.5 × count(score = R)) / 20000`

`stdev` is rounded to 3 decimals and `p` to 4 decimals before the WAR step uses them. Reproduce that rounding to match published numbers.

## 6. WAR

For a player-week with unrounded margin `diff`, and that week's `p` and `stdev`:

```
σ_d    = stdev × √2
p_c    = clamp(p, 1e-9, 1 − 1e-9)
WAR_w  = Φ( Φ⁻¹(p_c) + diff / σ_d ) − p
```

`Φ` is the standard normal CDF and `Φ⁻¹` its inverse.

**Interpretation.** A replacement lineup wins with probability `p`. Swapping in this player shifts the lineup's margin by `diff` points. That moves the win probability along a normal curve whose spread is the difference of two lineup scores, `σ_d`. WAR is the change in win probability: a fraction of one win, for one week.

**Season WAR** = sum of `WAR_w` over weeks the player played **and** the week has a distribution. Weeks without one contribute nothing.

### Worked example (default config)

Peyton Manning, 2013 week 1: 46.3 points, QB cutoff 20.0, so `diff = 26.3`. That week `p = 0.3951` and `stdev = 23.667`.

```
σ_d   = 23.667 × 1.41421 = 33.470
Φ⁻¹(0.3951) = −0.26605
z     = −0.26605 + 26.3 / 33.470 = 0.51972
WAR_w = Φ(0.51972) − 0.3951 = 0.6984 − 0.3951 = 0.3033
```

## 7. Reference pseudocode

```python
for season in seasons:
    cutoffs = slot_fill_cutoffs(raw[season], config)        # §3, per week
    rows = [points_above_cutoff(r, cutoffs) for r in raw[season]]
    rows = [r for r in rows if keep(r)]                      # §4 filter

for season, week in season_weeks:
    pool = {pos: [r for r in rows_in(season) if eligible(r, week)] for pos in POSITIONS}
    if any(len(pool[pos]) < config.starters[pos] for pos in POSITIONS):
        continue                                             # no distribution this week
    rng = Random(7 * 10000 + season * 100 + week)
    scores = [sample_lineup(rng, pool, patterns_and_weights, week) for _ in range(20000)]
    R = replacement_score(cutoffs, config, week)
    p = round(percentile_rank(scores, R), 4)
    sd = round(pstdev(scores), 3)
    ctx[season, week] = (p, sd)

for r in rows:
    r.WAR = sum(
        Φ(Φ⁻¹(clamp(p)) + r.diff[w] / (sd * √2)) - p
        for w in weeks_played(r) if (p, sd) := ctx.get((r.season, w))
    )
```

## 8. Dependency order

Raw points → cutoffs → points above cutoff → keep filter → eligibility → lineup distribution → WAR.

Cutoffs never depend on the distribution. Only WAR does. Compute in this order in one pass; no circular step is needed.

## 9. Known limitations and open design questions

- **Inconsistent variance assumption.** `p` places a *fixed* replacement score inside the distribution of random lineups, so it ignores the replacement team's own variance. `σ_d = stdev × √2` assumes *both* teams vary. A consistent normal model would use `p = Φ((R − mean) / (stdev × √2))`, which pulls `p` toward 0.5. This likely moves WAR more than the choice of simulation method does.
- **Opponent model.** The "typical opponent" is a uniformly random lineup from the eligible pool, not a lineup a real manager would set.
- **Hand-tuned thresholds.** The keep filter and the eligibility rules were set by hand.
- **Normality is already assumed in the WAR step.** The WAR formula treats the score margin as normal, so a closed-form approximation of `p` and `stdev` loses little in principle. Options: mean and variance of a without-replacement lineup sum, a skew-corrected normal, or convolving per-position score histograms. Any of these is fast enough to compute WAR live for arbitrary league settings in a browser. The Monte Carlo above is the reference those approximations should be validated against.
- **Large leagues.** Big leagues with many flex slots can exhaust the pool of players with recorded scores (§3 fallback), which inflates points above cutoff.
- **Scoring changes need new data.** Scoring rules are fixed upstream in the raw data. Changing scoring requires different source data, not a config change.

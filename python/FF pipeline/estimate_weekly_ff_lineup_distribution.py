#!/usr/bin/env python3
"""
Estimate weekly lineup score distributions for one league config using Monte
Carlo sampling.

Eligibility is based on points-above-cutoff rows (in memory, for the same
config), while lineup scores use the original weekly fantasy points.

Draw order matches the original script for configs with a fixed QB count, so
the default config reproduces the original summary for the same seed.
"""

from __future__ import annotations

import random
import statistics
from math import comb
from typing import Dict, List

from build_ff_points_above_cutoff import POSITIONS, WEEK_COLUMNS, parse_points, replacement_lineup_score
from build_weekly_ff_lineups import POSITION_RULES, parse_float
from league_config import LeagueConfig


SUMMARY_FIELDNAMES = [
    "season",
    "week",
    "eligible_qb",
    "eligible_rb",
    "eligible_wr",
    "eligible_te",
    "samples",
    "mean",
    "stdev",
    "min",
    "p05",
    "p10",
    "p25",
    "p50",
    "p75",
    "p90",
    "p95",
    "max",
    "score_ge_100_rate",
    "replacement_score",
    "replacement_percentile",
    "replacement_win_rate",
]

ActualPoints = Dict[tuple[str, str, str, str], Dict[str, float]]


def build_actual_points(season_rows_by_position: Dict[str, Dict[str, List[dict]]]) -> ActualPoints:
    actual_points: ActualPoints = {}

    for season in sorted(season_rows_by_position):
        for position, rows in sorted(season_rows_by_position[season].items()):
            for row in rows:
                player = (row.get("Player") or "").strip()
                team = (row.get("Team") or "").strip()
                weekly_points = {}
                for week in WEEK_COLUMNS:
                    value = parse_points(row.get(week))
                    if value is not None:
                        weekly_points[week] = value
                actual_points[(season, player, team, position)] = weekly_points

    return actual_points


def is_eligible(row: dict, week: str) -> bool:
    position = row["Pos"]
    rules = POSITION_RULES[position]
    games_played = int(row["GP"]) if row["GP"] else 0
    average = parse_float(row["AVG"])
    week_value = parse_float(row[week])

    if week_value is None:
        return False

    meets_average_rule = (
        average is not None
        and games_played >= rules["min_games"]
        and average >= rules["avg_threshold"]
    )
    meets_week_rule = week_value is not None and week_value >= rules["week_threshold"]
    return meets_average_rule or meets_week_rule


def eligible_players_by_position(season_rows: list[dict], week: str) -> dict[str, list[dict]]:
    grouped = {position: [] for position in POSITIONS}
    for row in season_rows:
        if is_eligible(row, week):
            grouped[row["Pos"]].append(row)
    return grouped


def pattern_weights(
    grouped: dict[str, list[dict]],
    config: LeagueConfig,
    weighted_positions: List[str],
) -> tuple[list[tuple[int, ...]], list[int]]:
    """
    Feasible (QB, RB, WR, TE) patterns, each weighted by how many distinct
    lineups it yields. Positions whose count never varies are left out of the
    weight; they scale every pattern equally.
    """
    patterns = []
    weights = []
    available = [len(grouped[position]) for position in POSITIONS]

    for pattern in config.lineup_patterns():
        if any(have < need for have, need in zip(available, pattern)):
            continue
        weight = 1
        for position, have, need in zip(POSITIONS, available, pattern):
            if position in weighted_positions:
                weight *= comb(have, need)
        patterns.append(pattern)
        weights.append(weight)

    return patterns, weights


def draw_players(rng: random.Random, players: list[dict], count: int) -> list[dict]:
    if count == 0:
        return []
    return rng.sample(players, count)


def sample_lineup_score(
    rng: random.Random,
    grouped: dict[str, list[dict]],
    week: str,
    patterns: list[tuple[int, ...]],
    weights: list[int],
    fixed_qb: int | None,
    actual_points: ActualPoints,
) -> float:
    # A fixed QB count is drawn before the pattern, as the original script did.
    qbs = None
    if fixed_qb == 1:
        qbs = [rng.choice(grouped["QB"])]
    elif fixed_qb is not None:
        qbs = draw_players(rng, grouped["QB"], fixed_qb)

    total_weight = sum(weights)
    draw = rng.randrange(total_weight)
    cumulative = 0
    selected_pattern = patterns[0]
    for pattern, weight in zip(patterns, weights):
        cumulative += weight
        if draw < cumulative:
            selected_pattern = pattern
            break

    qb_needed, rb_needed, wr_needed, te_needed = selected_pattern
    if qbs is None:
        qbs = draw_players(rng, grouped["QB"], qb_needed)
    players = [
        *qbs,
        *draw_players(rng, grouped["RB"], rb_needed),
        *draw_players(rng, grouped["WR"], wr_needed),
        *draw_players(rng, grouped["TE"], te_needed),
    ]

    total = 0.0
    for player in players:
        key = (player["season"], player["Player"], player["Team"], player["Pos"])
        total += actual_points.get(key, {}).get(week, 0.0)
    return total


def percentile(sorted_values: list[float], q: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]

    index = (len(sorted_values) - 1) * q
    lower = int(index)
    upper = min(lower + 1, len(sorted_values) - 1)
    fraction = index - lower
    return sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * fraction


def summarize_scores(scores: list[float]) -> dict[str, str]:
    sorted_scores = sorted(scores)
    mean = statistics.fmean(scores)
    stdev = statistics.pstdev(scores) if len(scores) > 1 else 0.0

    return {
        "samples": str(len(scores)),
        "mean": f"{mean:.3f}",
        "stdev": f"{stdev:.3f}",
        "min": f"{sorted_scores[0]:.3f}",
        "p05": f"{percentile(sorted_scores, 0.05):.3f}",
        "p10": f"{percentile(sorted_scores, 0.10):.3f}",
        "p25": f"{percentile(sorted_scores, 0.25):.3f}",
        "p50": f"{percentile(sorted_scores, 0.50):.3f}",
        "p75": f"{percentile(sorted_scores, 0.75):.3f}",
        "p90": f"{percentile(sorted_scores, 0.90):.3f}",
        "p95": f"{percentile(sorted_scores, 0.95):.3f}",
        "max": f"{sorted_scores[-1]:.3f}",
        "score_ge_100_rate": f"{sum(score >= 100 for score in scores) / len(scores):.4f}",
    }


def percentile_rank(scores: list[float], target: float) -> float:
    below = sum(score < target for score in scores)
    equal = sum(score == target for score in scores)
    return (below + (0.5 * equal)) / len(scores)


def estimate_week(
    season_rows: list[dict],
    actual_points: ActualPoints,
    season_cutoffs: dict[str, dict[str, float | None]],
    config: LeagueConfig,
    season: str,
    week: str,
    samples: int,
    seed: int,
) -> dict[str, str] | None:
    grouped = eligible_players_by_position(season_rows, week)
    if any(len(grouped[position]) < need for position, need in config.starters):
        return None

    qb_counts = {pattern[0] for pattern in config.lineup_patterns()}
    fixed_qb = next(iter(qb_counts)) if len(qb_counts) == 1 else None
    weighted_positions = [position for position in POSITIONS if position != "QB" or fixed_qb is None]

    patterns, weights = pattern_weights(grouped, config, weighted_positions)
    if not patterns:
        return None

    rng = random.Random((seed * 10_000) + (int(season) * 100) + int(week))
    scores = [
        sample_lineup_score(rng, grouped, week, patterns, weights, fixed_qb, actual_points)
        for _ in range(samples)
    ]

    replacement_score = replacement_lineup_score(season_cutoffs, config, week)
    replacement_percentile = None
    if replacement_score is not None:
        replacement_percentile = percentile_rank(scores, replacement_score)

    summary = summarize_scores(scores)
    summary.update(
        {
            "season": season,
            "week": week,
            "eligible_qb": str(len(grouped["QB"])),
            "eligible_rb": str(len(grouped["RB"])),
            "eligible_wr": str(len(grouped["WR"])),
            "eligible_te": str(len(grouped["TE"])),
            "replacement_score": "" if replacement_score is None else f"{replacement_score:.3f}",
            "replacement_percentile": "" if replacement_percentile is None else f"{replacement_percentile:.4f}",
            "replacement_win_rate": "" if replacement_percentile is None else f"{replacement_percentile:.4f}",
        }
    )
    return summary


def estimate_distribution(
    points_rows: list[dict],
    actual_points: ActualPoints,
    cutoffs_by_season: dict[str, dict[str, dict[str, float | None]]],
    config: LeagueConfig,
    samples: int = 20_000,
    seed: int = 7,
) -> list[dict[str, str]]:
    rows_by_season: dict[str, list[dict]] = {}
    for row in points_rows:
        rows_by_season.setdefault(row["season"], []).append(row)

    summaries = []
    for season in sorted(rows_by_season):
        for week in WEEK_COLUMNS:
            summary = estimate_week(
                rows_by_season[season],
                actual_points,
                cutoffs_by_season.get(season, {}),
                config,
                season,
                week,
                samples,
                seed,
            )
            if summary is not None:
                summaries.append(summary)
    return summaries

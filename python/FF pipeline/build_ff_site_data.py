#!/usr/bin/env python3
"""
Build the NFL CSVs the site reads, for the default league config, then
regenerate frontend/public/ff_data/*.json.

Writes to Past FF Data/:
    player_points_above_cutoff.csv
    player_weekly_war.csv
    player_points_above_cutoff_consistency.csv
    player_weekly_war_consistency.csv
    weekly_lineup_distribution_summary.csv

The cutoff / lineup-distribution / WAR math is the shared pipeline used by
build_ff_datasets.py (which writes per-config validation output instead).
The consistency scores are the same formulas the site has always used.

Usage:
    python build_ff_site_data.py
    python build_ff_site_data.py --samples 2000   # quick look
"""

from __future__ import annotations

import argparse
import csv
import math
from pathlib import Path
from statistics import pstdev
from typing import Dict, List

import build_ff_json
from build_ff_points_above_cutoff import (
    DATA_DIR,
    POINTS_FIELDNAMES,
    WAR_FIELDNAMES,
    WAR_WEEK_COLUMNS,
    WEEK_COLUMNS,
    add_war,
    build_points_rows,
    build_weekly_cutoffs_for_season,
    distribution_context,
    format_points,
    format_war,
    load_season_rows,
    parse_points,
)
from estimate_weekly_ff_lineup_distribution import (
    SUMMARY_FIELDNAMES,
    build_actual_points,
    estimate_distribution,
)
from league_config import DEFAULT_CONFIG

POINTS_CONSISTENCY_FIELDNAMES = [
    "season", "PLAYER_ID", "#", "Player", "Pos", "Team", "GP",
    "TTL", "AVG", "stdev", "improvement_score", "consistency_score",
]
WAR_CONSISTENCY_FIELDNAMES = [
    "season", "PLAYER_ID", "#", "Player", "Pos", "Team", "GP",
    "WAR", "AVG", "stdev", "improvement_score", "consistency_score",
]


def column_values(row: dict, columns: List[str]) -> List[float]:
    return [value for column in columns if (value := parse_points(row.get(column))) is not None]


def average_for_columns(row: dict, columns: List[str]) -> float:
    values = column_values(row, columns)
    return sum(values) / len(values) if values else 0.0


def stddev_for_columns(row: dict, columns: List[str]) -> float:
    values = column_values(row, columns)
    return pstdev(values) if len(values) > 1 else 0.0


def slope_for_columns(row: dict, columns: List[str]) -> float:
    points = [
        (index, value)
        for index, column in enumerate(columns, start=1)
        if (value := parse_points(row.get(column))) is not None
    ]
    if len(points) <= 1:
        return 0.0
    x_mean = sum(x for x, _ in points) / len(points)
    y_mean = sum(y for _, y in points) / len(points)
    numerator = sum((x - x_mean) * (y - y_mean) for x, y in points)
    denominator = sum((x - x_mean) ** 2 for x, _ in points)
    return 0.0 if math.isclose(denominator, 0.0) else numerator / denominator


def improvement_score_for_columns(row: dict, columns: List[str]) -> float:
    stddev = stddev_for_columns(row, columns)
    if math.isclose(stddev, 0.0):
        return 50.0
    trend = slope_for_columns(row, columns) / stddev
    powered_trend = math.copysign(abs(trend) ** 0.7, trend)
    return 50.0 + 50.0 * math.tanh(powered_trend)


def add_consistency_scores(rows: List[dict]) -> List[dict]:
    """0-100 score from weekly stdev, scaled within each position group."""
    stdevs_by_position: Dict[str, List[float]] = {}
    for row in rows:
        stdevs_by_position.setdefault(row["Pos"], []).append(float(row["stdev"]))
    ranges = {pos: (min(values), max(values)) for pos, values in stdevs_by_position.items()}

    for row in rows:
        stdev = float(row["stdev"])
        stdev_min, stdev_max = ranges[row["Pos"]]
        if math.isclose(stdev_max, stdev_min):
            score = 100.0
        else:
            raw_score = (stdev_max - stdev) / (stdev_max - stdev_min)
            score = 100.0 * (raw_score ** 0.75)
        row["consistency_score"] = format_war(score)
    return rows


def consistency_rows(player_rows: List[dict], columns: List[str], total_key: str, fmt) -> List[dict]:
    rows = []
    for player_row in player_rows:
        rows.append({
            "season": player_row["season"],
            "PLAYER_ID": player_row["PLAYER_ID"],
            "#": player_row["#"],
            "Player": player_row["Player"],
            "Pos": player_row["Pos"],
            "Team": player_row["Team"],
            "GP": player_row["GP"],
            total_key: player_row[total_key],
            "AVG": fmt(average_for_columns(player_row, columns)),
            "stdev": format_war(stddev_for_columns(player_row, columns)),
            "improvement_score": format_war(improvement_score_for_columns(player_row, columns)),
        })
    return add_consistency_scores(rows)


def write_csv(path: Path, fieldnames: List[str], rows: List[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} rows to {path.name}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--samples", type=int, default=20_000, help="Monte Carlo samples per week")
    parser.add_argument("--seed", type=int, default=7, help="Random seed")
    args = parser.parse_args()

    config = DEFAULT_CONFIG
    season_rows = load_season_rows()
    actual_points = build_actual_points(season_rows)
    cutoffs_by_season = {
        season: build_weekly_cutoffs_for_season(rows_by_position, config)
        for season, rows_by_position in season_rows.items()
    }
    points_rows = build_points_rows(season_rows, cutoffs_by_season)
    summaries = estimate_distribution(points_rows, actual_points, cutoffs_by_season, config, args.samples, args.seed)
    add_war(points_rows, distribution_context(summaries))

    write_csv(DATA_DIR / "player_points_above_cutoff.csv", POINTS_FIELDNAMES, points_rows)
    write_csv(DATA_DIR / "player_weekly_war.csv", WAR_FIELDNAMES, points_rows)
    write_csv(DATA_DIR / "player_points_above_cutoff_consistency.csv", POINTS_CONSISTENCY_FIELDNAMES,
              consistency_rows(points_rows, WEEK_COLUMNS, "TTL", format_points))
    write_csv(DATA_DIR / "player_weekly_war_consistency.csv", WAR_CONSISTENCY_FIELDNAMES,
              consistency_rows(points_rows, WAR_WEEK_COLUMNS, "WAR", format_war))
    write_csv(DATA_DIR / "weekly_lineup_distribution_summary.csv", SUMMARY_FIELDNAMES, summaries)

    build_ff_json.main()


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
Single entry point for the NFL cutoff/WAR pipeline.

Loads the raw weekly CSVs once, then for each league config runs the whole
dependency graph in memory - no script reads another's output file:

    raw points -> weekly cutoffs -> points above cutoff
               -> simulated lineup distribution -> WAR

Writes validation CSVs under Past FF Data/league_configs/ (nothing the site
reads is touched):

    manifest.csv                     one row per config
    <key>/players.csv                kept player-seasons: GP, AVG, TTL, WAR
    <key>/weekly_cutoffs.csv         each week's cutoffs and replacement lineup
    <key>/lineup_distribution.csv    the Monte Carlo summary WAR is built on
    <key>/points_above_cutoff.csv    weekly detail (default config, or --weekly)
    <key>/weekly_war.csv             weekly detail (default config, or --weekly)

Usage:
    python build_ff_datasets.py                       # all configs
    python build_ff_datasets.py --configs t10-1qb2rb2wr1te-2flex
    python build_ff_datasets.py --samples 2000        # quick look
"""

from __future__ import annotations

import argparse
import csv
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from build_ff_points_above_cutoff import (
    DATA_DIR,
    POINTS_FIELDNAMES,
    WAR_FIELDNAMES,
    WEEK_COLUMNS,
    add_war,
    build_points_rows,
    build_weekly_cutoffs_for_season,
    distribution_context,
    load_season_rows,
)
from estimate_weekly_ff_lineup_distribution import (
    SUMMARY_FIELDNAMES,
    build_actual_points,
    estimate_distribution,
)
from league_config import DEFAULT_CONFIG, POSITIONS, LeagueConfig, config_by_key, config_matrix


OUTPUT_DIR = DATA_DIR / "league_configs"

PLAYER_FIELDNAMES = ["season", "PLAYER_ID", "#", "Player", "Pos", "Team", "GP", "AVG", "TTL", "WAR"]
MANIFEST_FIELDNAMES = [
    "key",
    "label",
    "preset",
    "teams",
    "qb",
    "rb",
    "wr",
    "te",
    "flex",
    "superflex",
    "lineup_size",
    "player_rows",
    "distribution_weeks",
    "exhausted_weeks",
]


def format_level(value: float | None) -> str:
    return "" if value is None else f"{value:.1f}"


def write_csv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def cutoff_rows(
    cutoffs_by_season: dict,
    summaries: list[dict],
    config: LeagueConfig,
) -> tuple[list[str], list[dict]]:
    groups = [*(["FLEX"] if config.flex else []), *(["SF"] if config.superflex else [])]
    fieldnames = ["season", "week", *[f"{p}_cutoff" for p in POSITIONS], *[f"{g}_level" for g in groups],
                  "replacement_score", "exhausted"]
    replacement_by_week = {(row["season"], row["week"]): row["replacement_score"] for row in summaries}

    rows = []
    for season in sorted(cutoffs_by_season):
        season_cutoffs = cutoffs_by_season[season]
        for week in WEEK_COLUMNS:
            if all(season_cutoffs[position][week] is None for position in POSITIONS):
                continue
            row = {"season": season, "week": week}
            row.update({f"{p}_cutoff": format_level(season_cutoffs[p][week]) for p in POSITIONS})
            row.update({f"{g}_level": format_level(season_cutoffs[g][week]) for g in groups})
            row["replacement_score"] = replacement_by_week.get((season, week), "")
            row["exhausted"] = ";".join(season_cutoffs["exhausted"][week])
            rows.append(row)
    return fieldnames, rows


def build_config(config: LeagueConfig, samples: int, seed: int, weekly: bool) -> dict:
    started = time.perf_counter()
    season_rows = load_season_rows()
    actual_points = build_actual_points(season_rows)

    cutoffs_by_season = {
        season: build_weekly_cutoffs_for_season(rows_by_position, config)
        for season, rows_by_position in season_rows.items()
    }
    points_rows = build_points_rows(season_rows, cutoffs_by_season)
    summaries = estimate_distribution(points_rows, actual_points, cutoffs_by_season, config, samples, seed)
    add_war(points_rows, distribution_context(summaries))

    out_dir = OUTPUT_DIR / config.key
    write_csv(out_dir / "players.csv", PLAYER_FIELDNAMES, points_rows)
    write_csv(out_dir / "lineup_distribution.csv", SUMMARY_FIELDNAMES, summaries)
    fieldnames, rows = cutoff_rows(cutoffs_by_season, summaries, config)
    write_csv(out_dir / "weekly_cutoffs.csv", fieldnames, rows)
    if weekly or config == DEFAULT_CONFIG:
        write_csv(out_dir / "points_above_cutoff.csv", POINTS_FIELDNAMES, points_rows)
        write_csv(out_dir / "weekly_war.csv", WAR_FIELDNAMES, points_rows)

    starters = config.starters_by_position
    return {
        "key": config.key,
        "label": config.label,
        "preset": config.preset,
        "teams": config.teams,
        "qb": starters["QB"],
        "rb": starters["RB"],
        "wr": starters["WR"],
        "te": starters["TE"],
        "flex": config.flex,
        "superflex": config.superflex,
        "lineup_size": config.lineup_size,
        "player_rows": len(points_rows),
        "distribution_weeks": len(summaries),
        "exhausted_weeks": sum(1 for row in rows if row["exhausted"]),
        "_seconds": time.perf_counter() - started,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--configs", nargs="*", help="Config keys to build (default: the whole matrix)")
    parser.add_argument("--samples", type=int, default=20_000, help="Monte Carlo samples per week")
    parser.add_argument("--seed", type=int, default=7, help="Random seed")
    parser.add_argument("--workers", type=int, default=None, help="Parallel processes (default: CPU count)")
    parser.add_argument("--weekly", action="store_true", help="Also write weekly detail CSVs for every config")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    configs = [config_by_key(key) for key in args.configs] if args.configs else config_matrix()

    results = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(build_config, config, args.samples, args.seed, args.weekly) for config in configs]
        for future in futures:
            result = future.result()
            results.append(result)
            flag = f", {result['exhausted_weeks']} exhausted weeks" if result["exhausted_weeks"] else ""
            print(f"{result['key']}: {result['player_rows']} players, "
                  f"{result['distribution_weeks']} weeks{flag} ({result['_seconds']:.0f}s)")

    # Merge into an existing manifest so a partial rebuild keeps the other configs' rows.
    manifest_path = OUTPUT_DIR / "manifest.csv"
    manifest = {}
    if manifest_path.exists():
        with manifest_path.open(newline="", encoding="utf-8") as csv_file:
            manifest = {row["key"]: row for row in csv.DictReader(csv_file)}
    manifest.update({result["key"]: result for result in results})
    order = [config.key for config in config_matrix()]
    rows = sorted(manifest.values(), key=lambda row: order.index(row["key"]) if row["key"] in order else len(order))
    write_csv(manifest_path, MANIFEST_FIELDNAMES, rows)
    print(f"Wrote {len(results)} configs to {OUTPUT_DIR}")


if __name__ == "__main__":
    main()

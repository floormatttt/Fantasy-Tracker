#!/usr/bin/env python3
"""
Create unique weekly fantasy football lineups from a points-above-cutoff CSV.

The lineup shape comes from a league config (--config, default 10-team
1 QB / 2 RB / 2 WR / 1 TE / 2 FLEX). Non-default configs read the
points_above_cutoff.csv that build_ff_datasets.py writes for that config.

Lineups are treated as unique regardless of swapping players between same-position
slots and FLEX slots. For example, a lineup with the same QB and the same set of
RB/WR/TE players is written only once.

To avoid accidentally generating an unmanageable number of rows, the script
estimates the lineup count for each week and skips weeks above --max-lineups
unless --force is provided.
"""

from __future__ import annotations

import argparse
import csv
from itertools import combinations, product
from math import comb
from pathlib import Path
from typing import Iterable

from league_config import DEFAULT_CONFIG, LeagueConfig, config_by_key


ROOT_DIR = Path(__file__).resolve().parents[2]
INPUT_FILE = ROOT_DIR / "Past FF Data" / "player_points_above_cutoff.csv"
CONFIGS_DIR = ROOT_DIR / "Past FF Data" / "league_configs"
OUTPUT_DIR = ROOT_DIR / "Past FF Data" / "weekly_lineups"

WEEK_COLUMNS = [str(week) for week in range(1, 19)]
POSITIONS = ["QB", "RB", "WR", "TE"]

POSITION_RULES = {
    "QB": {"min_games": 7, "avg_threshold": -4.0, "week_threshold": -3.0},
    "RB": {"min_games": 5, "avg_threshold": -2.5, "week_threshold": -2.5},
    "WR": {"min_games": 4, "avg_threshold": -4.0, "week_threshold": -3.0},
    "TE": {"min_games": 4, "avg_threshold": -2.9, "week_threshold": -2.0},
}


def parse_float(value: str | None) -> float | None:
    if value is None:
        return None

    stripped = value.strip()
    if stripped in {"", "-", "BYE"}:
        return None
    return float(stripped)


def input_file_for(config: LeagueConfig) -> Path:
    if config == DEFAULT_CONFIG:
        return INPUT_FILE
    return CONFIGS_DIR / config.key / "points_above_cutoff.csv"


def load_rows(input_file: Path) -> list[dict]:
    with input_file.open(newline="", encoding="utf-8-sig") as csv_file:
        return list(csv.DictReader(csv_file))


def player_label(row: dict) -> str:
    return f"{row['Player']} ({row['Team']})"


def sort_players(players: Iterable[dict]) -> list[dict]:
    return sorted(players, key=lambda row: (row["Player"], row["Team"]))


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
    meets_week_rule = (
        week_value is not None and week_value >= rules["week_threshold"]
    )

    return meets_average_rule or meets_week_rule


def feasible_patterns(counts: dict[str, int], config: LeagueConfig) -> list[tuple[int, ...]]:
    return [
        pattern
        for pattern in config.lineup_patterns()
        if all(counts[position] >= need for position, need in zip(POSITIONS, pattern))
    ]


def estimate_lineups(counts: dict[str, int], config: LeagueConfig) -> int:
    total = 0
    for pattern in feasible_patterns(counts, config):
        lineups = 1
        for position, need in zip(POSITIONS, pattern):
            lineups *= comb(counts[position], need)
        total += lineups
    return total


def slot_names(config: LeagueConfig) -> list[str]:
    names = [
        f"{position.lower()}{index}"
        for position, count in config.starters
        for index in range(1, count + 1)
    ]
    names += [f"flex{index}" for index in range(1, config.flex + 1)]
    names += [f"sf{index}" for index in range(1, config.superflex + 1)]
    return names


def build_lineup_row(
    season: str,
    week: str,
    groups: dict[str, tuple[dict, ...]],
    config: LeagueConfig,
) -> dict:
    sorted_groups = {position: sort_players(groups[position]) for position in POSITIONS}

    slots: list[dict] = []
    leftovers: list[dict] = []
    for position, count in config.starters:
        slots.extend(sorted_groups[position][:count])
        leftovers.extend(sorted_groups[position][count:])

    # Flex takes the first skill-position leftovers; superflex takes the rest (QBs included).
    leftovers = sort_players(leftovers)
    flex_players = [row for row in leftovers if row["Pos"] != "QB"][: config.flex]
    superflex_players = [row for row in leftovers if not any(row is used for used in flex_players)]
    slots.extend(flex_players)
    slots.extend(superflex_players)

    skill_players = sort_players(
        player for position in ("RB", "WR", "TE") for player in sorted_groups[position]
    )
    lineup_key = " | ".join(player_label(row) for row in [*sorted_groups["QB"], *skill_players])

    row = {"season": season, "week": week}
    row.update({name: player_label(player) for name, player in zip(slot_names(config), slots)})
    row.update({f"{position.lower()}_count": str(len(groups[position])) for position in POSITIONS})
    row["lineup_key"] = lineup_key
    return row


def write_weekly_lineups(
    rows: list[dict],
    config: LeagueConfig,
    season: str,
    week: str,
    max_lineups: int,
    force: bool,
) -> None:
    eligible_by_position = {position: [] for position in POSITIONS}
    for row in rows:
        if row["season"] != season:
            continue
        if is_eligible(row, week):
            eligible_by_position[row["Pos"]].append(row)

    players = {position: sort_players(eligible_by_position[position]) for position in POSITIONS}
    counts = {position: len(players[position]) for position in POSITIONS}
    estimate = estimate_lineups(counts, config)

    output_dir = OUTPUT_DIR if config == DEFAULT_CONFIG else OUTPUT_DIR / config.key
    output_path = output_dir / f"{season}_week_{int(week):02d}_lineups.csv"

    print(
        f"{season} week {week}: QB={counts['QB']} RB={counts['RB']} "
        f"WR={counts['WR']} TE={counts['TE']} estimated_lineups={estimate}"
    )

    if any(counts[position] < need for position, need in config.starters) or estimate == 0:
        print(f"Skipping {season} week {week}: not enough eligible players")
        return

    if estimate > max_lineups and not force:
        print(
            f"Skipping {season} week {week}: estimate {estimate} exceeds "
            f"--max-lineups {max_lineups}. Re-run with --force to generate it."
        )
        return

    output_dir.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "season",
        "week",
        *slot_names(config),
        *[f"{position.lower()}_count" for position in POSITIONS],
        "lineup_key",
    ]

    lineup_count = 0
    with output_path.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fieldnames)
        writer.writeheader()

        for pattern in feasible_patterns(counts, config):
            choices = [combinations(players[position], need) for position, need in zip(POSITIONS, pattern)]
            for qb_group, rb_group, wr_group, te_group in product(*choices):
                groups = {"QB": qb_group, "RB": rb_group, "WR": wr_group, "TE": te_group}
                writer.writerow(build_lineup_row(season, week, groups, config))
                lineup_count += 1

    print(f"Wrote {lineup_count} lineups to {output_path}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default=DEFAULT_CONFIG.key, help="League config key (see league_config.py)")
    parser.add_argument("--season", help="Only generate lineups for one season")
    parser.add_argument("--week", help="Only generate lineups for one week (1-18)")
    parser.add_argument(
        "--max-lineups",
        type=int,
        default=2_000_000,
        help="Skip weeks estimated above this count unless --force is used",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Generate even if the estimated lineup count is above --max-lineups",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config = config_by_key(args.config)
    rows = load_rows(input_file_for(config))

    seasons = sorted({row["season"] for row in rows})
    target_seasons = [args.season] if args.season else seasons
    target_weeks = [str(int(args.week))] if args.week else WEEK_COLUMNS

    for season in target_seasons:
        for week in target_weeks:
            write_weekly_lineups(rows, config, season, week, args.max_lineups, args.force)


if __name__ == "__main__":
    main()

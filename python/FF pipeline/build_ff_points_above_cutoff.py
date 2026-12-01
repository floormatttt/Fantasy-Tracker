#!/usr/bin/env python3
"""
Points-above-cutoff and WAR for one league configuration.

Each weekly cell becomes the number of points above that week's positional
cutoff. WAR converts those weekly margins into wins above a replacement lineup,
using the simulated lineup distribution for the same config.

Cutoffs come from league-wide slot filling (see LeagueConfig):
1. Fill every position-locked slot: the top teams * starters[pos] at each position.
2. Fill the flex slots with the best remaining RB/WR/TE.
3. Fill the superflex slots with the best remaining QB/RB/WR/TE.
4. A slot's replacement level is the best player eligible for it whom nobody
   started; a position's cutoff is that of the most flexible slot it can fill.

For the default 10-team config this is the same arithmetic as the original
hardcoded constants (QB rank 11; top 20 RB / 20 WR / 10 TE, then index 20 of
the remaining flex pool).

This module has no entry point of its own: build_ff_datasets.py runs the whole
pipeline in memory, so nothing here reads another script's output file.
"""

from __future__ import annotations

import csv
import math
from pathlib import Path
from statistics import NormalDist
from typing import Dict, List

from league_config import FLEX_POSITIONS, POSITIONS, SUPERFLEX_POSITIONS, LeagueConfig


ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT_DIR / "Past FF Data"

WEEK_COLUMNS = [str(week) for week in range(1, 19)]
WAR_WEEK_COLUMNS = [f"week {week} WAR" for week in WEEK_COLUMNS]
STANDARD_NORMAL = NormalDist()

POINTS_FIELDNAMES = ["season", "PLAYER_ID", "#", "Player", "Pos", "Team", "GP", *WEEK_COLUMNS, "AVG", "TTL"]
WAR_FIELDNAMES = ["season", "PLAYER_ID", "#", "Player", "Pos", "Team", "GP", *WAR_WEEK_COLUMNS, "WAR"]


def parse_points(raw_value: str | None) -> float | None:
    if raw_value is None:
        return None

    value = raw_value.strip()
    if value in {"", "-", "BYE"}:
        return None
    return float(value)


def format_points(value: float) -> str:
    formatted = f"{value:.1f}"
    if formatted.endswith(".0"):
        return formatted[:-2]
    return formatted


def format_war(value: float) -> str:
    return f"{value:.4f}"


def load_rows(file_path: Path) -> List[dict]:
    with file_path.open(newline="", encoding="utf-8-sig") as csv_file:
        rows = []
        for row in csv.DictReader(csv_file):
            player = (row.get("Player") or "").strip()
            if player:
                rows.append(row)
        return rows


def season_from_name(file_path: Path) -> str:
    return file_path.stem[:4]


def position_from_name(file_path: Path) -> str:
    return file_path.stem[4:].upper()


def load_season_rows(data_dir: Path = DATA_DIR) -> Dict[str, Dict[str, List[dict]]]:
    """Raw weekly source rows, keyed by season then position."""
    season_rows_by_position: Dict[str, Dict[str, List[dict]]] = {}

    for file_path in sorted(data_dir.glob("20*.csv")):
        position = position_from_name(file_path)
        if position not in POSITIONS:
            continue

        season = season_from_name(file_path)
        season_rows_by_position.setdefault(season, {})[position] = load_rows(file_path)

    return season_rows_by_position


def player_key(row: dict) -> tuple[str, str, str]:
    return (
        (row.get("Player") or "").strip(),
        (row.get("Team") or "").strip(),
        (row.get("Pos") or "").strip(),
    )


def score_after_top(scores: List[float], count: int) -> float | None:
    if not scores:
        return None
    if len(scores) <= count:
        return scores[-1]
    return scores[count]


def fill_week(
    entries_by_position: Dict[str, List[tuple]],
    config: LeagueConfig,
) -> tuple[Dict[str, float | None], List[str]]:
    """
    Slot-fill one week league-wide and return each slot group's replacement level.

    entries_by_position holds (player_key, points) sorted best first. Returns
    replacement scores keyed by slot group (QB, RB, WR, TE, plus FLEX and SF when
    the config has those slots) and the groups whose pool ran out, where the
    level fell back to the worst eligible player.
    """
    exhausted: List[str] = []
    assigned: set = set()
    unassigned: Dict[str, List[tuple]] = {}

    for position in POSITIONS:
        entries = entries_by_position.get(position, [])
        count = config.league_starters(position)
        assigned.update(key for key, _ in entries[:count])
        unassigned[position] = entries[count:]

    def remaining(positions: List[str]) -> List[tuple]:
        pool = [
            entry
            for position in positions
            for entry in unassigned[position]
            if entry[0] not in assigned
        ]
        pool.sort(key=lambda entry: entry[1], reverse=True)
        return pool

    for slot_positions, count in (
        (FLEX_POSITIONS, config.flex_pool_size),
        (SUPERFLEX_POSITIONS, config.superflex_pool_size),
    ):
        if count:
            assigned.update(key for key, _ in remaining(slot_positions)[:count])

    def replacement(group: str, positions: List[str]) -> float | None:
        pool = remaining(positions)
        if pool:
            return pool[0][1]
        # Every eligible player started: fall back to the worst of them.
        every_score = [points for position in positions for _, points in entries_by_position.get(position, [])]
        if every_score:
            exhausted.append(group)
        return min(every_score) if every_score else None

    levels = {position: replacement(position, [position]) for position in POSITIONS}
    if config.flex:
        levels["FLEX"] = replacement("FLEX", FLEX_POSITIONS)
    if config.superflex:
        levels["SF"] = replacement("SF", SUPERFLEX_POSITIONS)
    return levels, exhausted


def build_weekly_cutoffs_for_season(
    season_rows_by_position: Dict[str, List[dict]],
    config: LeagueConfig,
) -> Dict[str, Dict[str, float | None]]:
    """
    Weekly cutoffs for one season, keyed by position (QB/RB/WR/TE) and also by
    slot group (FLEX/SF when present) so callers can price a full lineup.
    "exhausted" maps each week to the slot groups whose pool ran out.
    """
    groups = [*POSITIONS, *(["FLEX"] if config.flex else []), *(["SF"] if config.superflex else [])]
    weekly_levels: Dict[str, Dict[str, float | None]] = {group: {} for group in groups}
    weekly_exhausted: Dict[str, List[str]] = {}

    for week in WEEK_COLUMNS:
        entries_by_position = {}
        for position in POSITIONS:
            entries = []
            for row in season_rows_by_position.get(position, []):
                points = parse_points(row.get(week))
                if points is not None:
                    entries.append((player_key(row), points))
            entries.sort(key=lambda entry: entry[1], reverse=True)
            entries_by_position[position] = entries

        if not any(entries_by_position.values()):
            levels, exhausted = {group: None for group in groups}, []
        else:
            levels, exhausted = fill_week(entries_by_position, config)

        for group in groups:
            weekly_levels[group][week] = levels[group]
        # Only report groups that actually set a cutoff or price a slot.
        used_groups = {config.cutoff_stage(position) for position in POSITIONS} | {"FLEX", "SF"}
        weekly_exhausted[week] = [group for group in exhausted if group in used_groups]

    cutoffs = {position: weekly_levels[config.cutoff_stage(position)] for position in POSITIONS}
    cutoffs.update({group: weekly_levels[group] for group in groups if group not in POSITIONS})
    cutoffs["exhausted"] = weekly_exhausted
    return cutoffs


def replacement_lineup_score(
    season_cutoffs: Dict[str, Dict[str, float | None]],
    config: LeagueConfig,
    week: str,
) -> float | None:
    """A full lineup of replacement-level players: every slot valued at its cutoff."""
    slots_by_group: Dict[str, int] = {}
    for position, count in config.starters:
        group = config.cutoff_stage(position)
        slots_by_group[group] = slots_by_group.get(group, 0) + count
    if config.flex:
        slots_by_group["FLEX"] = slots_by_group.get("FLEX", 0) + config.flex
    if config.superflex:
        slots_by_group["SF"] = slots_by_group.get("SF", 0) + config.superflex

    total = 0.0
    for group, count in slots_by_group.items():
        level = season_cutoffs.get(group, {}).get(week)
        if level is None:
            return None
        total += count * level
    return total


def build_points_row(
    season: str,
    position: str,
    source_row: dict,
    weekly_cutoffs: Dict[str, float | None],
) -> dict:
    """Weekly points above cutoff as formatted strings, plus the raw diffs under _diffs."""
    diffs: Dict[str, float] = {}
    player_row = {
        "season": season,
        "PLAYER_ID": (source_row.get("PLAYER_ID") or "").strip(),
        "#": "",
        "Player": (source_row.get("Player") or "").strip(),
        "Pos": position,
        "Team": (source_row.get("Team") or "").strip(),
        "GP": (source_row.get("GP") or "").strip(),
    }

    for week in WEEK_COLUMNS:
        raw_value = (source_row.get(week) or "").strip()
        points = parse_points(raw_value)
        cutoff_points = weekly_cutoffs[week]

        if points is None or cutoff_points is None:
            player_row[week] = raw_value
            continue

        diff = points - cutoff_points
        diffs[week] = diff
        player_row[week] = format_points(diff)

    total_points = sum(diffs.values())
    average_points = total_points / len(diffs) if diffs else 0.0
    player_row["AVG"] = format_points(average_points)
    player_row["TTL"] = format_points(total_points)
    player_row["_diffs"] = diffs

    return player_row


def played_game_count(row: dict) -> int:
    return sum(1 for week in WEEK_COLUMNS if parse_points(row.get(week)) is not None)


def best_week_value(row: dict) -> float | None:
    values = []
    for week in WEEK_COLUMNS:
        value = parse_points(row.get(week))
        if value is not None:
            values.append(value)
    if not values:
        return None
    return max(values)


def should_keep_row(row: dict) -> bool:
    position = row["Pos"]
    games_played = played_game_count(row)
    best_week = best_week_value(row)

    if best_week is None:
        return False

    if position == "RB":
        if games_played <= 4 and best_week <= -5:
            return False
        return True

    if position == "TE":
        if games_played <= 5 and best_week <= -4:
            return False
        return True

    if position == "WR":
        if best_week <= -8:
            return False
        if games_played <= 5 and best_week <= -4:
            return False
        return True

    if position == "QB":
        if games_played <= 5 and best_week <= -6:
            return False
        return True

    return True


def build_points_rows(
    season_rows_by_position: Dict[str, Dict[str, List[dict]]],
    cutoffs_by_season: Dict[str, Dict[str, Dict[str, float | None]]],
) -> List[dict]:
    """Every kept player-season, ranked by AVG within season and position."""
    output_rows: List[dict] = []

    for season in sorted(season_rows_by_position):
        rows_by_position = season_rows_by_position[season]
        season_cutoffs = cutoffs_by_season[season]

        for position in POSITIONS:
            position_rows = [
                build_points_row(season, position, source_row, season_cutoffs[position])
                for source_row in rows_by_position.get(position, [])
            ]
            position_rows = [row for row in position_rows if should_keep_row(row)]
            position_rows.sort(key=lambda row: (row["season"], row["Pos"], -float(row["AVG"]), row["Player"]))

            for index, row in enumerate(position_rows, start=1):
                row["#"] = str(index)

            output_rows.extend(position_rows)

    return output_rows


def distribution_context(summary_rows: List[dict]) -> Dict[tuple[str, str], dict[str, float]]:
    """WAR inputs per (season, week), read from the formatted distribution summary."""
    context: Dict[tuple[str, str], dict[str, float]] = {}

    for row in summary_rows:
        season = (row.get("season") or "").strip()
        week = (row.get("week") or "").strip()
        replacement_win_rate = parse_points(row.get("replacement_win_rate"))
        stdev = parse_points(row.get("stdev"))

        if not season or not week or replacement_win_rate is None or stdev is None or stdev <= 0:
            continue

        context[(season, week)] = {
            "replacement_win_rate": replacement_win_rate,
            "sigma_d": stdev * math.sqrt(2),
        }

    return context


def add_war(rows: List[dict], context: Dict[tuple[str, str], dict[str, float]]) -> None:
    """Fill weekly WAR columns and season WAR in place."""
    for row in rows:
        weekly_wars: List[float] = []

        for week in WEEK_COLUMNS:
            column = f"week {week} WAR"
            diff = row["_diffs"].get(week)
            week_context = context.get((row["season"], week))

            if diff is None or week_context is None:
                row[column] = ""
                continue

            replacement_win_rate = min(max(week_context["replacement_win_rate"], 1e-9), 1 - 1e-9)
            weekly_war = (
                STANDARD_NORMAL.cdf(
                    STANDARD_NORMAL.inv_cdf(replacement_win_rate) + (diff / week_context["sigma_d"])
                )
                - week_context["replacement_win_rate"]
            )
            weekly_wars.append(weekly_war)
            row[column] = format_war(weekly_war)

        row["WAR"] = format_war(sum(weekly_wars))

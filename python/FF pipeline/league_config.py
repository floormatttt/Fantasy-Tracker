#!/usr/bin/env python3
"""
League configuration model for the NFL cutoff/WAR pipeline.

A LeagueConfig describes league size and lineup shape. Every constant the
pipeline used to hardcode (QB cutoff rank, flex starter counts, flex bench
offset, lineup skill patterns) is derived from it.

The default config (10 teams, 1 QB / 2 RB / 2 WR / 1 TE / 2 FLEX) reproduces
the original hardcoded behavior exactly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import product
from typing import Dict, List, Tuple


POSITIONS = ["QB", "RB", "WR", "TE"]
FLEX_POSITIONS = ["RB", "WR", "TE"]
SUPERFLEX_POSITIONS = ["QB", "RB", "WR", "TE"]


@dataclass(frozen=True)
class LeagueConfig:
    teams: int
    starters: Tuple[Tuple[str, int], ...]  # (("QB", 1), ("RB", 2), ...) - tuple so the dataclass stays hashable
    flex: int = 2
    superflex: int = 0
    preset: str = field(default="", compare=False)

    @classmethod
    def build(
        cls,
        teams: int,
        qb: int,
        rb: int,
        wr: int,
        te: int,
        flex: int = 0,
        superflex: int = 0,
        preset: str = "",
    ) -> "LeagueConfig":
        return cls(
            teams=teams,
            starters=(("QB", qb), ("RB", rb), ("WR", wr), ("TE", te)),
            flex=flex,
            superflex=superflex,
            preset=preset,
        )

    @property
    def starters_by_position(self) -> Dict[str, int]:
        return dict(self.starters)

    def league_starters(self, position: str) -> int:
        return self.teams * self.starters_by_position.get(position, 0)

    @property
    def flex_pool_size(self) -> int:
        return self.teams * self.flex

    @property
    def superflex_pool_size(self) -> int:
        return self.teams * self.superflex

    @property
    def lineup_size(self) -> int:
        return sum(self.starters_by_position.values()) + self.flex + self.superflex

    @property
    def key(self) -> str:
        s = self.starters_by_position
        lineup = f"{s['QB']}qb{s['RB']}rb{s['WR']}wr{s['TE']}te"
        key = f"t{self.teams}-{lineup}-{self.flex}flex"
        if self.superflex:
            key += f"-{self.superflex}sf"
        return key

    @property
    def label(self) -> str:
        s = self.starters_by_position
        slots = f"{s['QB']}QB/{s['RB']}RB/{s['WR']}WR/{s['TE']}TE"
        extras = []
        if self.flex:
            extras.append(f"{self.flex} FLEX")
        if self.superflex:
            extras.append(f"{self.superflex} SF")
        if not extras:
            extras.append("no FLEX")
        return f"{self.teams}-team · {slots} · {' + '.join(extras)}"

    def cutoff_stage(self, position: str) -> str:
        """The most flexible slot group a position can fill; its cutoff is that group's."""
        if self.superflex and position in SUPERFLEX_POSITIONS:
            return "SF"
        if self.flex and position in FLEX_POSITIONS:
            return "FLEX"
        return position

    def lineup_patterns(self) -> List[Tuple[int, int, int, int]]:
        """
        Every distinct (QB, RB, WR, TE) count a full lineup can have.

        Lineups are treated as sets of players, so a pattern is just how many of
        each position start once flex and superflex slots are filled. Sorted, so
        the default config yields today's SKILL_PATTERNS order.
        """
        base = self.starters_by_position
        patterns = set()

        for flex_split in _compositions(self.flex, len(FLEX_POSITIONS)):
            for sf_split in _compositions(self.superflex, len(SUPERFLEX_POSITIONS)):
                counts = dict(base)
                for position, extra in zip(FLEX_POSITIONS, flex_split):
                    counts[position] += extra
                for position, extra in zip(SUPERFLEX_POSITIONS, sf_split):
                    counts[position] += extra
                patterns.add(tuple(counts[position] for position in POSITIONS))

        return sorted(patterns)

    def skill_patterns(self) -> List[Tuple[int, int, int]]:
        """(RB, WR, TE) counts per lineup, for configs where the QB count is fixed."""
        return sorted({pattern[1:] for pattern in self.lineup_patterns()})


def _compositions(total: int, parts: int) -> List[Tuple[int, ...]]:
    return [
        split
        for split in product(range(total + 1), repeat=parts)
        if sum(split) == total
    ]


LEAGUE_SIZES = [8, 10, 12, 14, 16, 20, 24, 32]

PRESETS = [
    ("Standard", dict(qb=1, rb=2, wr=2, te=1, flex=2)),
    ("Three-wide", dict(qb=1, rb=2, wr=3, te=1, flex=1)),
    ("Superflex", dict(qb=1, rb=2, wr=2, te=1, flex=1, superflex=1)),
    ("Single flex", dict(qb=1, rb=2, wr=2, te=1, flex=1)),
    ("No flex", dict(qb=1, rb=2, wr=3, te=1, flex=0)),
    ("Two-QB", dict(qb=2, rb=2, wr=2, te=1, flex=1)),
]

DEFAULT_CONFIG = LeagueConfig.build(teams=10, qb=1, rb=2, wr=2, te=1, flex=2, preset="Standard")


def config_matrix() -> List[LeagueConfig]:
    return [
        LeagueConfig.build(teams=teams, preset=name, **slots)
        for name, slots in PRESETS
        for teams in LEAGUE_SIZES
    ]


def config_by_key(key: str) -> LeagueConfig:
    for config in config_matrix():
        if config.key == key:
            return config
    raise KeyError(f"Unknown league config key: {key}")

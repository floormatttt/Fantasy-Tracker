"""
Fetch FantasyPros weekly leaders directly from fantasypros.com and write them
out in the same format as Past FF Data/{season}{POS}.csv (full PPR scoring).

NOTE: without an authenticated session cookie, FantasyPros truncates the
leaders table to a small teaser (top ~8 players) instead of the full roster.
Pass a cookie string via --cookie (or the FP_COOKIE env var) to get full data.
"""
import argparse
import csv
import json
import os
import re

import requests

POSITIONS = ["qb", "rb", "wr", "te"]
MAX_WEEKS = 18


def fetch_rows(position: str, year: int, cookie: str | None) -> list[dict]:
    # Full PPR to match the repo's history; plain {pos}.php is a lower-scoring
    # default. QBs have no ppr- page (receptions don't affect them).
    page = position if position == "qb" else f"ppr-{position}"
    url = f"https://www.fantasypros.com/nfl/reports/leaders/{page}.php?year={year}"
    headers = {"User-Agent": "Mozilla/5.0"}
    if cookie:
        headers["Cookie"] = cookie
    resp = requests.get(url, headers=headers, timeout=20)
    resp.raise_for_status()
    html = resp.text

    m = re.search(r'"rows"\s*:\s*\[', html)
    if not m:
        raise RuntimeError(f"no rows block found for {position} {year}")
    start = m.end() - 1
    depth = 0
    end = start
    for i in range(start, len(html)):
        if html[i] == "[":
            depth += 1
        elif html[i] == "]":
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    return json.loads(html[start:end])


def write_csv(path: str, position: str, rows: list[dict]) -> None:
    header = ["#", "PLAYER_ID", "Player", "Pos", "Team", "GP"] + [str(w) for w in range(1, MAX_WEEKS + 1)] + ["AVG", "TTL"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        for row in rows:
            player = row.get("player", {})
            week_values = []
            for w in range(1, MAX_WEEKS + 1):
                val = row.get(f"wk_{w}", "")
                week_values.append(val)
            writer.writerow(
                [row.get("rank", ""), player.get("id", ""), player.get("name", ""),
                 position.upper(), player.get("team", ""), row.get("games", "")]
                + week_values
                + [row.get("avg", ""), row.get("points", "")]
            )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument("--cookie", default=os.environ.get("FP_COOKIE"))
    parser.add_argument("--out-dir", default="Past FF Data")
    args = parser.parse_args()

    for position in POSITIONS:
        rows = fetch_rows(position, args.year, args.cookie)
        out_path = os.path.join(args.out_dir, f"{args.year}{position.upper()}.csv")
        write_csv(out_path, position, rows)
        print(f"{position.upper()}: {len(rows)} players -> {out_path}")


if __name__ == "__main__":
    main()

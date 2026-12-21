#!/usr/bin/env python3
"""Fetch PWHL leaders from the HockeyTech feeds and write leaders.json + leaders.html.

Three feeds become three tabs on the page:
  1. Skater leaders  (top 5 in each skater stat)
  2. Top scorers     (top 100 by points)
  3. Goalie leaders  (top 5 in each goalie stat)

Usage:
    export HOCKEYTECH_KEY=your_key_here      # the key=... value from the feed links
    python build_leaders.py                  # fetch live, season SEASON_ID below
    python build_leaders.py --input-dir DIR  # test with saved feeds (skaters.json, topscorers.json, goalies.json)

The key is read from the environment on purpose so it never has to be saved in the repo.
Any section with a Minnesota Frost player in its top 5 is flagged "highlight": true.
"""
import argparse
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).parent
SEASON_ID = 11
CLIENT_CODE = "pwhl"
BASE_URL = "https://lscluster.hockeytech.com/feed/index.php"
HIGHLIGHT_TEAM = {"code": "MIN", "name": "Minnesota Frost"}
LEADERS_SHOWN = 5  # a section is highlighted if a Frost player is in its top N

# id, tab title, feed kind, query parameters, file name used by --input-dir
FEEDS = [
    ("skater-leaders", "Skater leaders", "combined",
     {"view": "combinedplayers", "type": "skaters"}, "skaters.json"),
    ("top-scorers", "Top scorers", "list",
     {"view": "statviewtype", "type": "topscorers", "first": 0, "limit": 100}, "topscorers.json"),
    ("goalie-leaders", "Goalie leaders", "combined",
     {"view": "combinedplayers", "type": "goalies"}, "goalies.json"),
]

TITLES = {
    "goals": "Goals",
    "assists": "Assists",
    "points": "Points",
    "power_play_goals": "Power-play goals",
    "power_play_assists": "Power-play assists",
    "short_handed_goals": "Short-handed goals",
    "game_winning_goals": "Game-winning goals",
    "first_goals": "First goals",
    "insurance_goals": "Insurance goals",
    "penalty_minutes": "Penalty minutes",
    "plus_minus": "Plus/minus",
    "shootout_games_played": "Shootout games played",
    "goals_against_average": "Goals against average",
    "save_percentage": "Save percentage",
    "wins": "Wins",
    "shutouts": "Shutouts",
}

# columns for the top-scorers table: (feed field, label)
TABLE_COLUMNS = [
    ("games_played", "GP"), ("goals", "G"), ("assists", "A"), ("points", "PTS"),
    ("plus_minus", "+/-"), ("penalty_minutes", "PIM"), ("power_play_goals", "PPG"),
    ("game_winning_goals", "GWG"), ("shots", "S"), ("shooting_percentage", "S%"),
]

DEFAULT_ATTRIBUTION = {
    "text": "Official statistics provided by Professional Women's Hockey League",
    "link": "http://leaguestat.com",
    "powered_by": "Powered by HockeyTech.com",
    "powered_by_url": "http://hockeytech.com",
}


def to_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def fetch(params, key):
    query = {"feed": "modulekit", **params, "season_id": SEASON_ID, "key": key, "client_code": CLIENT_CODE}
    url = BASE_URL + "?" + urllib.parse.urlencode(query)
    req = urllib.request.Request(url, headers={"User-Agent": "pwhl-leaders/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def base_row(p, fallback_rank):
    code = p.get("team_code", "")
    row = {
        "rank": p.get("rank", fallback_rank),
        "player_id": p.get("player_id"),
        "name": p.get("name"),
        "team": p.get("team_name"),
        "team_code": code,
        "number": to_int(p.get("jersey_number")),
        "position": p.get("position"),
        "games_played": to_int(p.get("games_played")),
        "highlight": code == HIGHLIGHT_TEAM["code"],
    }
    if p.get("photo"):
        row["photo"] = p["photo"]
    return row


def section(key, title, rows):
    return {
        "key": key,
        "title": title,
        "has_highlight": any(r["highlight"] for r in rows[:LEADERS_SHOWN]),
        "rows": rows,
    }


def build_tab(tab_id, title, kind, raw):
    kit = raw["SiteKit"]
    if kind == "combined":
        sections = []
        for key, players in kit["Combinedplayers"].items():
            rows = []
            for i, p in enumerate(players, 1):
                r = base_row(p, i)
                r["value"] = str(p.get(key, ""))
                rows.append(r)
            sections.append(section(key, TITLES.get(key, key.replace("_", " ").capitalize()), rows))
        return {"id": tab_id, "title": title, "type": "categories", "sections": sections}
    rows = []
    for i, p in enumerate(kit["Statviewtype"], 1):
        r = base_row(p, i)
        r["stats"] = {k: p.get(k) for k, _ in TABLE_COLUMNS}
        rows.append(r)
    return {
        "id": tab_id, "title": title, "type": "table",
        "columns": [{"key": k, "label": lbl} for k, lbl in TABLE_COLUMNS],
        "sections": [section("topscorers", "Top scorers by points", rows)],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input-dir", help="read saved feeds from this folder instead of fetching")
    args = ap.parse_args()

    key = os.environ.get("HOCKEYTECH_KEY")
    if not args.input_dir and not key:
        sys.exit("Set the HOCKEYTECH_KEY environment variable (the key=... value from the feed links).")

    tabs, attribution = [], None
    for tab_id, title, kind, params, filename in FEEDS:
        try:
            if args.input_dir:
                raw = json.loads((Path(args.input_dir) / filename).read_text(encoding="utf-8"))
            else:
                raw = fetch(params, key)
            tabs.append(build_tab(tab_id, title, kind, raw))
            attribution = attribution or raw["SiteKit"].get("Copyright") or raw.get("Copyright")
        except Exception as exc:  # fail loudly: never overwrite good files with a half-built page
            sys.exit(f"Could not build '{title}': {type(exc).__name__}: {exc}")

    attribution = attribution or {}
    data = {
        "league": "PWHL",
        "season_id": SEASON_ID,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "highlight_team": HIGHLIGHT_TEAM,
        "attribution": {
            "text": attribution.get("required_copyright", DEFAULT_ATTRIBUTION["text"]),
            "link": attribution.get("required_link", DEFAULT_ATTRIBUTION["link"]),
            "powered_by": attribution.get("powered_by", DEFAULT_ATTRIBUTION["powered_by"]),
            "powered_by_url": attribution.get("powered_by_url", DEFAULT_ATTRIBUTION["powered_by_url"]),
        },
        "tabs": tabs,
    }
    (HERE / "leaders.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    template = (HERE / "leaders_template.html").read_text(encoding="utf-8")
    embedded = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    (HERE / "leaders.html").write_text(template.replace("__DATA__", embedded), encoding="utf-8")
    for t in tabs:
        hl = sum(s["has_highlight"] for s in t["sections"])
        print(f"  {t['title']:<16}{len(t['sections'])} sections, {hl} with a Frost player in the top {LEADERS_SHOWN}")
    print("Wrote leaders.json and leaders.html")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Fetch PWHL standings from ESPN and write standings.json + index.html.

Usage:
    python pwhl_standings.py                 # fetch live from ESPN
    python pwhl_standings.py --input raw.json  # use a saved ESPN response

No third-party packages needed (Python 3.8+).
Serve the folder to view it:  python -m http.server  ->  http://localhost:8000
"""
import argparse
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

SOURCE_URL = "https://site.api.espn.com/apis/v2/sports/hockey/pwhl/standings"
HERE = Path(__file__).parent

# (output key, label, ESPN stat names to try, in order)
COLUMNS = [
    ("gp", "GP", ["gamesPlayed"]),
    ("w", "W", ["wins"]),
    ("rw", "RW", ["regulationWins"]),
    ("otw", "OTW", ["otwins", "overtimewins"]),
    ("otl", "OTL", ["otlosses", "overtimelosses"]),
    ("l", "L", ["losses"]),
    ("pts", "PTS", ["points"]),
    ("gf", "GF", ["pointsFor", "goalsFor"]),
    ("ga", "GA", ["pointsAgainst", "goalsAgainst"]),
    ("diff", "DIFF", ["pointDifferential", "goalDifferential"]),
    ("streak", "STRK", ["streak"]),
]


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "pwhl-standings/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.load(resp)


def num(stat):
    v = stat.get("value")
    return v if isinstance(v, (int, float)) else None


def to_int(value):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def parse_entry(entry):
    team = entry.get("team", {})
    # names are matched case-insensitively (ESPN uses e.g. OTWINS, OTLOSSES)
    stats = {s["name"].lower(): s for s in entry.get("stats", []) if s.get("name")}
    row = {
        "team": team.get("displayName") or team.get("name") or "Unknown",
        "abbr": team.get("abbreviation", ""),
        "logo": (team.get("logos") or [{}])[0].get("href", ""),
        "stats": {},
        "_sort": num(stats.get("points", {})) or 0,
    }
    for key, _label, names in COLUMNS:
        for name in names:
            name = name.lower()
            if name in stats:
                row["stats"][key] = stats[name].get("displayValue", "")
                break
    seed = stats.get("playoffseed") or stats.get("rank")
    row["_seed"] = num(seed) if seed else None
    return row


def collect_groups(raw):
    """ESPN nests standings under children[] (conferences/divisions), or sometimes top level."""
    groups = []

    def walk(node, name):
        entries = (node.get("standings") or {}).get("entries")
        if entries:
            groups.append((node.get("name") or name, entries))
        for child in node.get("children", []):
            walk(child, child.get("name") or name)

    walk(raw, "League")
    return groups


def normalize(raw):
    groups_out = []
    for name, entries in collect_groups(raw):
        teams = [parse_entry(e) for e in entries]
        if all(t["_seed"] for t in teams):
            teams.sort(key=lambda t: t["_seed"])
        else:
            teams.sort(key=lambda t: -t["_sort"])
        for i, t in enumerate(teams, 1):
            t["rank"] = i
            t.pop("_sort")
            t.pop("_seed")
            s = t["stats"]
            t["wins"] = to_int(s.get("w"))
            t["otw"] = to_int(s.get("otw"))
            t["otl"] = to_int(s.get("otl"))
            t["losses"] = to_int(s.get("l"))
            # Local image paths built from the team tricode (ESPN's abbreviation)
            code = t["abbr"]
            t["color_path"] = rf"D:\PWHL 24\Images\TEAM COLORS\{code}.png" if code else None
            t["logo_path"] = rf"D:\PWHL 24\Images\PWHL LOGOS\WORD LOGOS\{code}.png" if code else None
            # W-OTW-OTL-L, with ? for anything ESPN didn't supply
            t["record"] = "-".join(
                "?" if v is None else str(v)
                for v in (t["wins"], t["otw"], t["otl"], t["losses"])
            )
        groups_out.append({"name": name, "teams": teams})

    present = {k for g in groups_out for t in g["teams"] for k in t["stats"]}
    columns = [{"key": k, "label": lbl} for k, lbl, _ in COLUMNS if k in present]
    return {
        "league": "PWHL",
        "source": SOURCE_URL,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "columns": columns,
        "groups": groups_out,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", help="read a saved ESPN response instead of fetching")
    args = ap.parse_args()

    try:
        raw = json.loads(Path(args.input).read_text()) if args.input else fetch(SOURCE_URL)
    except Exception as exc:
        sys.exit(f"Could not load standings: {exc}")

    data = normalize(raw)
    if not data["groups"]:
        print("ESPN returned no PWHL standings right now; writing an empty page.")

    (HERE / "standings.json").write_text(json.dumps(data, indent=2, ensure_ascii=False))
    template = (HERE / "template.html").read_text()
    # "</" is escaped so team names can never close the script tag
    embedded = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    (HERE / "index.html").write_text(template.replace("__DATA__", embedded))
    teams = sum(len(g["teams"]) for g in data["groups"])
    print(f"Wrote standings.json and index.html ({teams} teams).")


if __name__ == "__main__":
    main()

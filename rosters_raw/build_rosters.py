#!/usr/bin/env python3
"""Build rosters.json + rosters.html from the hand-checked files in rosters_raw/.

Each team file is a plain-text copy of the roster the team published on thepwhl.com
(Dec 4, 2026 opening rosters), updated from each team's official roster sheet (Dec 20, 2026). To update after a trade or signing, edit the team's
.txt file and run:  python build_rosters.py

Player line format:   Name [*] [^] [| #12] [| status:ltir|leave] [| note:text]
  #12 = jersey number (optional; players without one are simply left blank)
  *  = returning to the team (established teams) / PWHL experience (expansion teams)
  ^  = 2026 PWHL Draft pick
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).parent
RAW = HERE / "rosters_raw"
AS_OF = "2026-12-20"
EXPANSION = {"HAM", "SJ", "LV", "DET"}  # '*' means PWHL experience on these pages
POS = {"forwards": "F", "defenders": "D", "goaltenders": "G", "ltir": None}


def parse_player(line, pos, abbr):
    parts = [p.strip() for p in line.split("|")]
    head, extras = parts[0], parts[1:]
    m = re.match(r"^(.*?)\s*([*^]*)$", head)
    name, marks = m.group(1).strip(), m.group(2)
    status, note, number = "active", None, None
    for e in extras:
        if re.fullmatch(r"#\d{1,2}", e):
            number = int(e[1:])
        elif e.startswith("status:"):
            status = e.split(":", 1)[1]
        elif e.startswith("note:"):
            note = e.split(":", 1)[1]
        elif e in ("D", "F", "G"):
            pos = e
    star = "*" in marks
    # A player on leave/LTIR with no marker at all: the team page doesn't say, so leave unknown
    unknown = status != "active" and not marks
    returning = None if (abbr in EXPANSION or unknown) else star
    experience = None if (abbr not in EXPANSION or unknown) else star
    player = {
        "name": name,
        "number": number,
        "position": pos,
        "returning_to_team": returning,
        "pwhl_experience": experience,
        "draft_pick_2026": "^" in marks,
        "status": status,
    }
    if note:
        player["note"] = note
    return player


def parse_team(path):
    lines = [l.rstrip() for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    team, abbr, conf = re.match(r"TEAM: (.*?) \| abbr (\S+) \| conf (\S+)", lines[0]).groups()
    url = lines[1].replace("URL: ", "")
    players, pos, group = [], None, None
    expected, listed = {}, {}
    for l in lines[2:]:
        h = re.match(r"^(Forwards|Defenders|Goaltenders|LTIR) \((\d+)\):$", l)
        if h:
            group = h.group(1).lower()
            pos = POS[group]
            expected[group] = int(h.group(2))
            listed[group] = 0
            continue
        p = parse_player(l, pos, abbr)
        if group == "ltir":
            p["status"] = "ltir"
        listed[group] += 1
        players.append(p)
    # the counts printed in each file header must match the names listed under it
    for g, n in expected.items():
        if listed[g] != n:
            raise SystemExit(f"{path.name}: {g} header says {n} but {listed[g]} listed")
    return {
        "team": team,
        "abbr": abbr,
        "conference": conf,
        "source_url": url,
        "counts": {
            "forwards": sum(p["position"] == "F" for p in players),
            "defenders": sum(p["position"] == "D" for p in players),
            "goaltenders": sum(p["position"] == "G" for p in players),
            "active": sum(p["status"] == "active" for p in players),
            "total": len(players),
        },
        "players": players,
    }


def main():
    teams = sorted((parse_team(p) for p in RAW.glob("*.txt")), key=lambda t: t["team"])
    data = {
        "league": "PWHL",
        "season": "2026-27",
        "as_of": AS_OF,
        "note": "Compiled Dec 20, 2026 from each team's official 2026-27 roster sheet (numbers, injured "
                "reserve and leave status) plus the Dec 4 roster announcements (draft-pick and returning flags). "
                "Later trades, signings and injuries are not reflected.",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "teams": teams,
    }
    (HERE / "rosters.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    template = (HERE / "rosters_template.html").read_text(encoding="utf-8")
    embedded = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    (HERE / "rosters.html").write_text(template.replace("__DATA__", embedded), encoding="utf-8")
    total = sum(t["counts"]["total"] for t in teams)
    print(f"Wrote rosters.json and rosters.html ({len(teams)} teams, {total} players).")
    for t in teams:
        c = t["counts"]
        nums = sum(p["number"] is not None for p in t["players"])
        print(f"  {t['abbr']:<4}{c['forwards']}F {c['defenders']}D {c['goaltenders']}G  active {c['active']}  total {c['total']}  numbers {nums}/{c['total']}")


if __name__ == "__main__":
    main()

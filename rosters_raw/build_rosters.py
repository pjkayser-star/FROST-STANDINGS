#!/usr/bin/env python3
"""Build rosters.json + rosters.html from the league's own roster pages.

Where each piece of data comes from
  * Names, numbers, positions : the 12 team roster pages on the league media site (no key needed)
  * Recent signings           : the HockeyTech "transactions" feed (needs HOCKEYTECH_KEY; skipped without it)
  * LTIR / leave status       : roster_status.txt   (small, hand-kept)
  * Draft-pick / returning    : roster_flags.json   (static snapshot, never needs editing)

Usage
    export HOCKEYTECH_KEY=...                # only needed for recent signings
    python build_rosters.py                  # fetch live
    python build_rosters.py --input-dir DIR  # test with saved pages: team<ID>.html and transactions.json

The build stops with an error (and writes nothing) if any team page looks wrong, so a
broken page is never published over good data.
"""
import argparse
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).parent
SEASON_ID = 11
CLIENT_CODE = "pwhl"
MEDIA_URL = "https://lscluster.hockeytech.com/media/pwhl/pwhl/index.php"
FEED_URL = "https://lscluster.hockeytech.com/feed/index.php"

# media-site team id -> (our code, team name, conference). The page's own title is checked
# against the name, so a changed id is caught instead of filing players under the wrong team.
TEAMS = {
    1: ("BOS", "Boston Fleet", "East"),
    2: ("MIN", "Minnesota Frost", "West"),
    3: ("MTL", "Montréal Victoire", "East"),
    4: ("NY", "New York Sirens", "East"),
    5: ("OTT", "Ottawa Charge", "East"),
    6: ("TOR", "Toronto Sceptres", "East"),
    8: ("SEA", "Seattle Torrent", "West"),
    9: ("VAN", "Vancouver Goldeneyes", "West"),
    10: ("DET", "Detroit Clutch", "West"),
    11: ("HAM", "Hamilton Havoc", "East"),
    12: ("LV", "Vegas Vanguards", "West"),
    13: ("SJ", "San Jose Sea Lions", "West"),
}
GROUP = {"G": "G", "LD": "D", "RD": "D", "D": "D", "C": "F", "LW": "F", "RW": "F", "F": "F"}
SIGNINGS_SHOWN = 15


def fold(s):
    return re.sub(r"[^a-z]", "", unicodedata.normalize("NFD", s).encode("ascii", "ignore").decode().lower())


def last_name(s):
    return fold(s.split()[-1]) if s.split() else ""


def media_url(team_id):
    q = {"step": 4, "sub": 4, "format": "HTML", "season_id": SEASON_ID, "team": team_id}
    return MEDIA_URL + "?" + urllib.parse.urlencode(q)


# ---------------------------------------------------------------- fetching

def http_get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "pwhl-rosters/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read().decode(charset, errors="replace")


# ---------------------------------------------------------------- roster page parsing

class RosterParser(HTMLParser):
    """Collects every table on the page (the page nests layout tables), plus the 'Roster for X' title."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self.stack = [], []
        self.title = None
        self._want_next_for_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.stack.append({"rows": [], "row": None, "cell": None})
        elif tag == "tr" and self.stack:
            self.stack[-1]["row"] = []
        elif tag in ("td", "th") and self.stack:
            t = self.stack[-1]
            if t["row"] is None:
                t["row"] = []
            t["cell"] = []
        elif tag == "br" and self.stack and self.stack[-1]["cell"] is not None:
            self.stack[-1]["cell"].append(" ")

    def handle_endtag(self, tag):
        if not self.stack:
            return
        t = self.stack[-1]
        if tag in ("td", "th") and t["cell"] is not None:
            t["row"].append(" ".join("".join(t["cell"]).split()))
            t["cell"] = None
        elif tag == "tr" and t["row"] is not None:
            if t["row"]:
                t["rows"].append(t["row"])
            t["row"] = None
        elif tag == "table":
            self.tables.append(self.stack.pop()["rows"])

    def handle_data(self, data):
        if self.stack and self.stack[-1]["cell"] is not None:
            self.stack[-1]["cell"].append(data)
        text = " ".join(data.split())
        if not text or self.title is not None:
            return
        if self._want_next_for_title:  # title was split across two text nodes
            self._want_next_for_title = False
            if text.lower() not in ("no.", "no", "#", "player"):  # an empty page goes straight to its header row
                self.title = text
            return
        m = re.match(r"^Roster for\b\s*(.*)$", text, re.I)
        if m and not m.group(1).lower().startswith("this team"):  # the menu also says "Roster for this team"
            if m.group(1):
                self.title = m.group(1)
            else:
                self._want_next_for_title = True


def parse_roster_page(html, team_id):
    abbr, name, _ = TEAMS[team_id]
    p = RosterParser()
    p.feed(html)
    p.close()
    if not p.title:
        raise ValueError(f"team {team_id} ({name}): the page has no team title or players (an unused team id?)")
    if fold(p.title) != fold(name):
        raise ValueError(f"team {team_id}: expected 'Roster for {name}' but the page says {p.title!r}")
    for rows in p.tables:
        for i, row in enumerate(rows):
            cells = [c.lower().strip() for c in row]
            if "player" in cells and any(c in ("no.", "no", "#") for c in cells):
                idx = {c: j for j, c in enumerate(cells)}
                return [r for r in (_player(idx, row2) for row2 in rows[i + 1:]) if r]
    raise ValueError(f"team {team_id} ({name}): no roster table found on the page")


def _player(idx, row):
    def cell(*names):
        for n in names:
            j = idx.get(n)
            if j is not None and j < len(row):
                return row[j].strip()
        return ""
    number = cell("no.", "no", "#")
    if not number.isdigit():
        return None
    detail = cell("pos.", "pos").upper()
    if detail not in GROUP:
        raise ValueError(f"unknown position {detail!r} for {cell('player')!r}")
    return {"number": int(number), "name": cell("player"), "position_detail": detail}


# ---------------------------------------------------------------- transactions

def load_transactions(input_dir, key):
    if input_dir:
        f = Path(input_dir) / "transactions.json"
        raw = json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
    elif key:
        q = {"feed": "modulekit", "view": "statviewtype", "type": "transactions",
             "season_id": SEASON_ID, "key": key, "client_code": CLIENT_CODE}
        raw = json.loads(http_get(FEED_URL + "?" + urllib.parse.urlencode(q)))
    else:
        print("note: HOCKEYTECH_KEY not set, skipping recent signings")
        return None, None
    if raw is None:
        return None, None
    kit = raw["SiteKit"]
    items = kit["Statviewtype"]["transactions"]
    items.sort(key=lambda t: (t.get("transaction_date", ""), t.get("transaction_time", "")), reverse=True)
    return items, kit.get("Copyright")


# ---------------------------------------------------------------- overlay files

def load_status(path):
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 3 or parts[2] not in ("ltir", "leave", "active"):
            raise ValueError(f"{path.name} line {n}: expected 'TEAM | Name | ltir/leave/active', got {line!r}")
        entry = {"team": parts[0], "name": parts[1], "status": parts[2], "note": None, "number": None, "pos": None}
        for e in parts[3:]:
            if e.startswith("note:"):
                entry["note"] = e[5:]
            elif re.fullmatch(r"#\d{1,2}", e):
                entry["number"] = int(e[1:])
            elif e in ("F", "D", "G"):
                entry["pos"] = e
        out.append(entry)
    return out


def match_flags(flags, abbr, players):
    """Exact name match first, then 'same team + same last name' for spelling differences (Sam/Samantha)."""
    by_fold = {fold(n): (n, f) for n, f in flags.items()}
    used, result = set(), {}
    for p in players:
        hit = by_fold.get(fold(p["name"]))
        if hit:
            result[id(p)] = hit[1]
            used.add(hit[0])
    for p in players:
        if id(p) in result:
            continue
        cands = [(n, f) for n, f in flags.items()
                 if n not in used and f.get("team") == abbr and last_name(n) == last_name(p["name"])]
        if len(cands) == 1:
            result[id(p)] = cands[0][1]
            used.add(cands[0][0])
    return result


# ---------------------------------------------------------------- main build

def build(pages, status, flags, transactions):
    warnings, teams = [], []
    for team_id, (abbr, name, conf) in TEAMS.items():
        players = pages[team_id]
        if not 18 <= len(players) <= 40:
            raise ValueError(f"{name}: {len(players)} players looks wrong")
        nums = [p["number"] for p in players]
        for n in {n for n in nums if nums.count(n) > 1}:
            warnings.append(f"{abbr}: jersey number {n} appears more than once")
        for p in players:
            p["position"] = GROUP[p["position_detail"]]
            p["status"], p["note"] = "active", None

        # status file: change status, or add players the league pages leave out (e.g. on leave)
        for s in (e for e in status if e["team"] == abbr):
            hit = next((p for p in players if fold(p["name"]) == fold(s["name"])), None)
            if hit:
                hit["status"], hit["note"] = s["status"], s["note"]
            elif s["number"] is not None and s["pos"]:
                players.append({"number": s["number"], "name": s["name"], "position": s["pos"],
                                "position_detail": None, "status": s["status"], "note": s["note"]})
            else:
                warnings.append(f"{abbr}: '{s['name']}' in roster_status.txt isn't on the league page (traded or released?)")

        matched = match_flags(flags, abbr, players)
        for p in players:
            f = matched.get(id(p))
            same_team = bool(f) and f.get("team") == abbr
            p["returning_to_team"] = f.get("returning_to_team") if same_team else None
            p["pwhl_experience"] = f.get("pwhl_experience") if same_team else None
            p["draft_pick_2026"] = bool(f and f.get("draft_pick_2026"))
        players.sort(key=lambda p: p["number"])

        out_players = []
        for p in players:
            row = {k: p[k] for k in ("name", "number", "position", "position_detail", "returning_to_team",
                                     "pwhl_experience", "draft_pick_2026", "status")}
            if p["note"]:
                row["note"] = p["note"]
            out_players.append(row)
        teams.append({
            "team": name, "abbr": abbr, "conference": conf, "source_url": media_url(team_id),
            "counts": {
                "forwards": sum(p["position"] == "F" for p in players),
                "defenders": sum(p["position"] == "D" for p in players),
                "goaltenders": sum(p["position"] == "G" for p in players),
                "active": sum(p["status"] == "active" for p in players),
                "total": len(players),
            },
            "players": out_players,
        })
    teams.sort(key=lambda t: t["team"])

    signings = None
    if transactions is not None:
        id_to_abbr = {tid: v[0] for tid, v in TEAMS.items()}
        roster_names = {t["abbr"]: {fold(p["name"]) for p in t["players"]} for t in teams}
        signings = []
        for t in transactions[:SIGNINGS_SHOWN]:
            abbr = id_to_abbr.get(int(t.get("team_id") or 0))
            player = f"{t.get('first_name', '')} {t.get('last_name', '')}".strip()
            on_roster = bool(abbr) and fold(player) in roster_names.get(abbr, set())
            signings.append({"date": t.get("transaction_date"), "type": t.get("title") or t.get("ttype_text"),
                             "player": player, "position": t.get("position"), "team": t.get("team_name"),
                             "team_code": abbr, "on_roster_page": on_roster})
            if not on_roster:
                warnings.append(f"signing not on the {abbr or '?'} roster page yet: {player} ({t.get('transaction_date')})")
    return teams, signings, warnings


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input-dir", help="read saved pages (team<ID>.html, transactions.json) instead of fetching")
    args = ap.parse_args()
    key = os.environ.get("HOCKEYTECH_KEY")

    pages = {}
    for i, (team_id, (abbr, name, _)) in enumerate(TEAMS.items()):
        try:
            if args.input_dir:
                html = (Path(args.input_dir) / f"team{team_id}.html").read_text(encoding="utf-8")
            else:
                if i:
                    time.sleep(0.5)
                html = http_get(media_url(team_id))
            pages[team_id] = parse_roster_page(html, team_id)
        except Exception as exc:
            sys.exit(f"Could not read the {name} roster page: {type(exc).__name__}: {exc}")

    try:
        status = load_status(HERE / "roster_status.txt")
        flags = json.loads((HERE / "roster_flags.json").read_text(encoding="utf-8"))
        transactions, copyright_ = load_transactions(args.input_dir, key)
        teams, signings, warnings = build(pages, status, flags, transactions)
    except Exception as exc:
        sys.exit(f"Could not build rosters: {type(exc).__name__}: {exc}")

    now = datetime.now(timezone.utc)
    cr = copyright_ or {}
    data = {
        "league": "PWHL",
        "season": "2026-27",
        "season_id": SEASON_ID,
        "as_of": now.date().isoformat(),
        "note": "Names, numbers and positions come from the league's roster pages. LTIR and leave status "
                "come from roster_status.txt. Players on leave are not on the league pages.",
        "generated_at": now.isoformat(timespec="seconds"),
        "attribution": {
            "text": cr.get("required_copyright", "Official statistics provided by Professional Women's Hockey League"),
            "link": cr.get("required_link", "http://leaguestat.com"),
            "powered_by": cr.get("powered_by", "Powered by HockeyTech.com"),
            "powered_by_url": cr.get("powered_by_url", "http://hockeytech.com"),
        },
        "recent_signings": signings,
        "teams": teams,
    }
    (HERE / "rosters.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    template = (HERE / "rosters_template.html").read_text(encoding="utf-8")
    embedded = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    (HERE / "rosters.html").write_text(template.replace("__DATA__", embedded), encoding="utf-8")

    total = sum(t["counts"]["total"] for t in teams)
    print(f"Wrote rosters.json and rosters.html ({len(teams)} teams, {total} players)")
    for t in teams:
        c = t["counts"]
        print(f"  {t['abbr']:<4}{c['forwards']}F {c['defenders']}D {c['goaltenders']}G  active {c['active']}  total {c['total']}")
    for w in warnings:
        print("WARNING:", w)


if __name__ == "__main__":
    main()

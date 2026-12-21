
#!/usr/bin/env python3
"""
PWHL Leaderboard Generator
Fetches three HockeyTech feeds and generates leaders.json + leaders.html.

Feeds:
  1. Combined skater statistics
  2. Top 100 scorers
  3. Combined goalie statistics

Usage:
  python build_leaders.py
  python build_leaders.py --input-dir test_feeds
"""

import argparse
import json
import os
import re
import sys
import urllib.parse
import urllib.request

from datetime import datetime, timezone
from pathlib import Path


HERE = Path(__file__).parent

SEASON_ID = 11
CLIENT_CODE = "pwhl"
BASE_URL = "https://lscluster.hockeytech.com/feed/index.php"

HIGHLIGHT_TEAM = {
    "code": "MIN",
    "name": "Minnesota Frost"
}

LEADERS_SHOWN = 5
TOP_SCORERS_LIMIT = 100

FEEDS = [
    (
        "skater-leaders",
        "Skater leaders",
        "combined",
        {
            "view": "combinedplayers",
            "type": "skaters"
        },
        "skaters.json"
    ),
    (
        "top-scorers",
        "Top scorers",
        "list",
        {
            "view": "statviewtype",
            "type": "topscorers",
            "first": 0,
            "limit": TOP_SCORERS_LIMIT
        },
        "topscorers.json"
    ),
    (
        "goalie-leaders",
        "Goalie leaders",
        "combined",
        {
            "view": "combinedplayers",
            "type": "goalies"
        },
        "goalies.json"
    )
]


TITLES = {
    "goals": "Goals",
    "assists": "Assists",
    "points": "Points",
    "power_play_goals": "Power-play goals",
    "power_play_assists": "Power-play assists",
    "short_handed_goals": "Short-handed goals",
    "short_handed_assists": "Short-handed assists",
    "game_winning_goals": "Game-winning goals",
    "first_goals": "First goals",
    "insurance_goals": "Insurance goals",
    "penalty_minutes": "Penalty minutes",
    "plus_minus": "Plus/minus",
    "shots": "Shots",
    "shooting_percentage": "Shooting percentage",
    "shootout_goals": "Shootout goals",
    "shootout_games_played": "Shootout games played",
    "goals_against_average": "Goals against average",
    "save_percentage": "Save percentage",
    "wins": "Wins",
    "losses": "Losses",
    "overtime_losses": "Overtime losses",
    "shutouts": "Shutouts",
    "games_played": "Games played",
    "minutes_played": "Minutes played",
    "saves": "Saves",
    "goals_against": "Goals against",
}


TABLE_COLUMNS = [
    ("games_played", "GP"),
    ("goals", "G"),
    ("assists", "A"),
    ("points", "PTS"),
    ("plus_minus", "+/-"),
    ("penalty_minutes", "PIM"),
    ("power_play_goals", "PPG"),
    ("game_winning_goals", "GWG"),
    ("shots", "S"),
    ("shooting_percentage", "S%"),
]


DEFAULT_ATTRIBUTION = {
    "text": "Official statistics provided by Professional Women's Hockey League",
    "link": "http://leaguestat.com",
    "powered_by": "Powered by HockeyTech.com",
    "powered_by_url": "http://hockeytech.com",
}


def number(value):
    """Convert a value to a number for sorting."""
    if value is None or value == "":
        return None

    try:
        return float(str(value).replace("%", "").replace(",", ""))
    except (ValueError, TypeError):
        return None


def to_int(value):
    n = number(value)
    return int(n) if n is not None else None


def first_value(player, *keys):
    """Return the first available, non-empty field."""
    for key in keys:
        value = player.get(key)
        if value is not None and value != "":
            return value
    return None



def fetch(params, key):
    """Fetch and validate a HockeyTech feed."""

    query = {
        "feed": "modulekit",
        **params,
        "season_id": SEASON_ID,
        "key": key,
        "client_code": CLIENT_CODE
    }

    url = BASE_URL + "?" + urllib.parse.urlencode(query)

    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 PWHL-Leaders/1.0",
            "Accept": "application/json"
        }
    )

    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            status = response.status
            content_type = response.headers.get("Content-Type", "")
            raw = response.read().decode("utf-8-sig", errors="replace")

    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"HockeyTech HTTP error {exc.code}: {body[:500]}"
        )

    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Could not connect to HockeyTech: {exc.reason}"
        )

    if not raw.strip():
        raise RuntimeError(
            f"HockeyTech returned an empty response. HTTP {status}"
        )

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"HockeyTech did not return valid JSON. "
            f"HTTP status: {status}. "
            f"Content-Type: {content_type}. "
            f"Response begins: {raw[:500]!r}"
        ) from exc

    if not isinstance(data, dict):
        raise RuntimeError(
            "HockeyTech response was not a JSON object."
        )

    if "SiteKit" not in data:
        raise RuntimeError(
            f"HockeyTech response is missing SiteKit. "
            f"Response keys: {list(data.keys())}. "
            f"Response: {str(data)[:500]}"
        )

    return data



def get_players(raw, kind):
    """Extract players from a HockeyTech response."""

    kit = raw.get("SiteKit", {})

    if kind == "combined":
        combined = kit.get("Combinedplayers")

        if isinstance(combined, dict):
            return combined

        raise ValueError(
            "Missing or invalid SiteKit.Combinedplayers."
        )

    players = kit.get("Statviewtype")

    if isinstance(players, list):
        return players

    raise ValueError(
        "Missing or invalid SiteKit.Statviewtype."
    )


def base_row(player, fallback_rank):
    """Build the common player information."""

    team_code = first_value(
        player,
        "team_code",
        "team_abbreviation",
        "team_short_name",
        "team"
    )

    if isinstance(team_code, dict):
        team_code = team_code.get("code", "")

    team_code = str(team_code or "").upper()

    first_name = first_value(player, "first_name", "firstname")
    last_name = first_value(player, "last_name", "lastname")

    name = first_value(
        player,
        "name",
        "player_name",
        "full_name"
    )

    if not name and (first_name or last_name):
        name = " ".join(
            str(v) for v in (first_name, last_name) if v
        )

    if not name:
        name = "Unknown player"

    row = {
        "rank": fallback_rank,
        "player_id": first_value(
            player, "player_id", "playerid", "id"
        ),
        "name": name,
        "team": first_value(
            player, "team_name", "team_full_name"
        ),
        "team_code": team_code,
        "number": to_int(first_value(
            player,
            "jersey_number",
            "jersey",
            "sweater_number"
        )),
        "position": first_value(
            player,
            "position",
            "position_code"
        ),
        "games_played": to_int(first_value(
            player,
            "games_played",
            "games",
            "gp"
        )),
        "highlight": team_code == HIGHLIGHT_TEAM["code"]
    }

    photo = first_value(
        player,
        "photo",
        "player_photo",
        "image",
        "headshot"
    )

    if photo:
        row["photo"] = photo

    return row


def section(key, title, rows):
    return {
        "key": key,
        "title": title,
        "has_highlight": any(
            row["highlight"] for row in rows[:LEADERS_SHOWN]
        ),
        "rows": rows
    }


def sort_players(players, key):
    """Sort a statistical category by its actual numeric value."""

    reverse = key not in (
        "goals_against_average",
        "gaa"
    )

    return sorted(
        players,
        key=lambda player: (
            number(player.get(key)) is not None,
            number(player.get(key)) or 0
        ),
        reverse=reverse
    )


def build_combined_tab(tab_id, title, raw):
    combined = get_players(raw, "combined")

    sections = []

    for key, players in combined.items():

        if not isinstance(players, list):
            continue

        sorted_players = sort_players(players, key)

        rows = []

        for rank, player in enumerate(sorted_players, 1):

            row = base_row(player, rank)

            value = first_value(
                player,
                key
            )

            row["value"] = (
                str(value) if value is not None else "–"
            )

            rows.append(row)

        if rows:
            section_title = TITLES.get(
                key,
                key.replace("_", " ").capitalize()
            )

            sections.append(
                section(key, section_title, rows)
            )

    if not sections:
        raise ValueError(
            f"No statistical categories found for {title}."
        )

    return {
        "id": tab_id,
        "title": title,
        "type": "categories",
        "sections": sections
    }


def build_scorers_tab(raw):
    players = get_players(raw, "list")

    if not players:
        raise ValueError("Top scorers feed returned no players.")

    players = sorted(
        players,
        key=lambda player: (
            number(first_value(player, "points")) or 0,
            number(first_value(player, "goals")) or 0,
            number(first_value(player, "assists")) or 0
        ),
        reverse=True
    )[:TOP_SCORERS_LIMIT]

    rows = []

    for rank, player in enumerate(players, 1):

        row = base_row(player, rank)

        row["rank"] = rank

        row["stats"] = {}

        for key, label in TABLE_COLUMNS:
            value = first_value(player, key)
            row["stats"][key] = value

        rows.append(row)

    return {
        "id": "top-scorers",
        "title": "Top scorers",
        "type": "table",
        "columns": [
            {"key": key, "label": label}
            for key, label in TABLE_COLUMNS
        ],
        "sections": [
            section(
                "topscorers",
                "Top scorers by points",
                rows
            )
        ]
    }


def build_tab(tab_id, title, kind, raw):

    if kind == "combined":
        return build_combined_tab(
            tab_id,
            title,
            raw
        )

    if kind == "list":
        return build_scorers_tab(raw)

    raise ValueError(f"Unknown feed type: {kind}")


def get_attribution(raw):
    kit = raw.get("SiteKit", {})

    attribution = (
        kit.get("Copyright")
        or raw.get("Copyright")
        or {}
    )

    if not isinstance(attribution, dict):
        return {}

    return attribution


def build_data(input_dir=None, key=None):

    tabs = []
    attribution = {}

    for tab_id, title, kind, params, filename in FEEDS:

        print(f"Fetching {title}...")

        if input_dir:
            path = Path(input_dir) / filename

            if not path.exists():
                raise FileNotFoundError(
                    f"Missing input file: {path}"
                )

            raw = json.loads(
                path.read_text(encoding="utf-8")
            )

        else:
            raw = fetch(params, key)

        tab = build_tab(
            tab_id,
            title,
            kind,
            raw
        )

        tabs.append(tab)

        if not attribution:
            attribution = get_attribution(raw)

        total = sum(
            len(s["rows"]) for s in tab["sections"]
        )

        print(
            f"  {title}: {len(tab['sections'])} sections, "
            f"{total} player entries"
        )

    return {
        "league": "PWHL",
        "season_id": SEASON_ID,
        "generated_at": datetime.now(
            timezone.utc
        ).isoformat(timespec="seconds"),
        "highlight_team": HIGHLIGHT_TEAM,
        "attribution": {
            "text": attribution.get(
                "required_copyright",
                DEFAULT_ATTRIBUTION["text"]
            ),
            "link": attribution.get(
                "required_link",
                DEFAULT_ATTRIBUTION["link"]
            ),
            "powered_by": attribution.get(
                "powered_by",
                DEFAULT_ATTRIBUTION["powered_by"]
            ),
            "powered_by_url": attribution.get(
                "powered_by_url",
                DEFAULT_ATTRIBUTION["powered_by_url"]
            )
        },
        "tabs": tabs
    }


def replace_embedded_data(html, data):
    """Support both __DATA__ templates and the existing EMBEDDED variable."""

    embedded = json.dumps(
        data,
        ensure_ascii=False
    ).replace("</", "<\\/")

    if "__DATA__" in html:
        return html.replace("__DATA__", embedded)

    marker = "const EMBEDDED"

    start = html.find(marker)

    if start < 0:
        raise ValueError(
            "HTML must contain __DATA__ or const EMBEDDED."
        )

    equals = html.find("=", start)

    if equals < 0:
        raise ValueError("Could not find EMBEDDED assignment.")

    opening = html.find("{", equals)

    if opening < 0:
        raise ValueError("Could not find embedded JSON object.")

    depth = 0
    in_string = False
    escaped = False
    closing = None

    for index in range(opening, len(html)):
        char = html[index]

        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1

            if depth == 0:
                closing = index + 1
                break

    if closing is None:
        raise ValueError("Could not locate end of embedded JSON.")

    return (
        html[:opening]
        + embedded
        + html[closing:]
    )


def write_files(data):

    json_path = HERE / "leaders.json"

    html_path = HERE / "leaders.html"

    template_path = HERE / "leaders_template.html"

    # Prefer a separate template if one exists.
    # Otherwise use the existing leaders.html.
    source_path = (
        template_path
        if template_path.exists()
        else html_path
    )

    if not source_path.exists():
        raise FileNotFoundError(
            "Could not find leaders_template.html or leaders.html."
        )

    html_template = source_path.read_text(
        encoding="utf-8"
    )

    # Validate and prepare HTML before replacing files.
    generated_html = replace_embedded_data(
        html_template,
        data
    )

    generated_json = json.dumps(
        data,
        indent=2,
        ensure_ascii=False
    )

    # Write temporary files first.
    json_tmp = HERE / "leaders.json.tmp"
    html_tmp = HERE / "leaders.html.tmp"

    json_tmp.write_text(
        generated_json,
        encoding="utf-8"
    )

    html_tmp.write_text(
        generated_html,
        encoding="utf-8"
    )

    # Replace outputs only after both are successfully generated.
    json_tmp.replace(json_path)
    html_tmp.replace(html_path)

    print("\nSuccessfully generated:")
    print("  leaders.json")
    print("  leaders.html")


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--input-dir",
        help="Read saved HockeyTech feeds instead of fetching live."
    )

    args = parser.parse_args()

    key = os.environ.get("HOCKEYTECH_KEY")

    if not args.input_dir and not key:
        sys.exit(
            "ERROR: HOCKEYTECH_KEY environment variable is missing."
        )

    try:

        data = build_data(
            input_dir=args.input_dir,
            key=key
        )

        print("\nLeaderboard summary:")

        for tab in data["tabs"]:

            frost_sections = sum(
                s["has_highlight"]
                for s in tab["sections"]
            )

            players = sum(
                len(s["rows"])
                for s in tab["sections"]
            )

            print(
                f"  {tab['title']}: "
                f"{players} entries, "
                f"{frost_sections} Frost-highlighted sections"
            )

        write_files(data)

    except Exception as exc:

        print(
            f"\nERROR: {type(exc).__name__}: {exc}",
            file=sys.stderr
        )

        sys.exit(1)


if __name__ == "__main__":
    main()

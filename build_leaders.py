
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
    """Fetch a HockeyTech feed."""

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
            "User-Agent": "pwhl-leaders/1.1",
            "Accept": "application/json"
        }
    )

    with urllib.request.urlopen(request, timeout=45) as response:
        raw = response.read().decode("utf-8")

    data = json.loads(raw)

    if not isinstance(data, dict):
        raise ValueError("HockeyTech returned an unexpected response.")

    if data.get("SiteKit") is None:
        raise ValueError(
            "Response does not contain SiteKit. "
            "Check the API key, feed parameters, and season."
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
        "team": first_value(
    player,
    "team_name",
    "team_full_name"

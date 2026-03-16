"""
FILE: sources/injury_news_scraper.py
Injury & Player Availability Scraper

Sources:
  1. ESPN undocumented public JSON API (primary for injury status)
  2. CBS Sports roster/injury pages (secondary)

IMPORTANT: These are undocumented APIs — endpoints may break without notice.
Treat as enrichment-only. Never as the sole data source for availability.
Verify endpoints at season start.
"""

import time
import logging
from pathlib import Path
from datetime import datetime, date
from typing import Optional

import requests
import pandas as pd

logger = logging.getLogger(__name__)

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; MarchMadnessResearch/1.0)"}
DEFAULT_DELAY = 1.5
CACHE_DIR = Path("data_raw/injury_cache")
CACHE_DIR.mkdir(parents=True, exist_ok=True)


# ─── ESPN Team ID Mapping ─────────────────────────────────────────────────────
# ESPN uses its own internal team IDs. This is a partial mapping.
# A full mapping requires scraping the ESPN team directory.

ESPN_TEAM_ID_MAP = {
    # canonical_name: espn_id
    "Duke": 150,
    "North Carolina": 153,
    "Kentucky": 96,
    "Kansas": 2305,
    "Gonzaga": 2250,
    "Villanova": 222,
    "Connecticut": 41,
    "Michigan State": 127,
    "Arizona": 12,
    "UCLA": 26,
    "Indiana": 84,
    "Ohio State": 194,
    "Virginia": 258,
    "Auburn": 2,
    "Houston": 248,
    "Purdue": 2509,
    "Baylor": 239,
    "Tennessee": 2633,
    "Texas": 251,
    # Add more as needed — full list requires scraping ESPN team directory
}


def get_espn_team_directory() -> pd.DataFrame:
    """
    Fetch the full ESPN NCAAB team directory to build espn_id mappings.
    Returns DataFrame with team_name and espn_id.
    """
    url = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/teams"
    params = {"limit": 500}

    try:
        time.sleep(DEFAULT_DELAY)
        resp = requests.get(url, headers=HEADERS, params=params, timeout=30)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        logger.error(f"ESPN team directory failed: {e}")
        return pd.DataFrame()

    teams = []
    for item in data.get("sports", [{}])[0].get("leagues", [{}])[0].get("teams", []):
        t = item.get("team", {})
        teams.append({
            "espn_team_id": int(t.get("id", 0)),
            "espn_team_name": t.get("displayName", ""),
            "espn_abbreviation": t.get("abbreviation", ""),
            "espn_slug": t.get("slug", ""),
        })

    return pd.DataFrame(teams)


# ─── ESPN Injury Status ───────────────────────────────────────────────────────

def get_espn_injuries(espn_team_id: int, status_date: Optional[date] = None) -> pd.DataFrame:
    """
    Fetch injury/availability status for a team from ESPN's undocumented API.
    Returns DataFrame of player availability records.

    NOTE: This endpoint is not officially documented. Validate before each use.
    """
    url = (
        f"https://site.api.espn.com/apis/site/v2/sports/basketball/"
        f"mens-college-basketball/teams/{espn_team_id}/injuries"
    )

    if status_date is None:
        status_date = date.today()

    cache_path = CACHE_DIR / f"injuries_{espn_team_id}_{status_date.isoformat()}.json"

    if cache_path.exists():
        import json
        with open(cache_path) as f:
            data = json.load(f)
    else:
        try:
            time.sleep(DEFAULT_DELAY)
            resp = requests.get(url, headers=HEADERS, timeout=30)
            resp.raise_for_status()
            data = resp.json()
            import json
            with open(cache_path, "w") as f:
                json.dump(data, f)
        except requests.HTTPError as e:
            if e.response.status_code == 404:
                logger.debug(f"No injury data for ESPN team {espn_team_id}")
                return pd.DataFrame()
            logger.error(f"ESPN injuries fetch failed for team {espn_team_id}: {e}")
            return pd.DataFrame()

    records = []
    for item in data.get("injuries", []):
        athlete = item.get("athlete", {})
        records.append({
            "espn_team_id": espn_team_id,
            "espn_player_id": athlete.get("id"),
            "player_name": athlete.get("displayName", ""),
            "position": athlete.get("position", {}).get("abbreviation", ""),
            "status": item.get("status", ""),
            "injury_type": item.get("type", {}).get("description", ""),
            "short_comment": item.get("shortComment", ""),
            "status_date": status_date.isoformat(),
            "source_id": "espn_ncaab",
            "scraped_at": datetime.utcnow().isoformat(),
        })

    return pd.DataFrame(records)


def get_all_team_injuries(
    team_id_map: dict = None,
    status_date: Optional[date] = None
) -> pd.DataFrame:
    """
    Fetch injury status for all teams in the ID map.
    team_id_map: {canonical_name: espn_id} (defaults to ESPN_TEAM_ID_MAP)
    """
    if team_id_map is None:
        team_id_map = ESPN_TEAM_ID_MAP

    if status_date is None:
        status_date = date.today()

    frames = []
    for canonical_name, espn_id in team_id_map.items():
        try:
            df = get_espn_injuries(espn_id, status_date)
            if not df.empty:
                df["canonical_team_name"] = canonical_name
                frames.append(df)
        except Exception as e:
            logger.error(f"Injury fetch failed for {canonical_name}: {e}")
        time.sleep(DEFAULT_DELAY)

    result = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    logger.info(f"Injury fetch complete: {len(result)} records for {len(frames)} teams")
    return result


# ─── ESPN Roster ──────────────────────────────────────────────────────────────

def get_espn_roster(espn_team_id: int) -> pd.DataFrame:
    """
    Fetch current roster for a team from ESPN.
    Useful for detecting lineup changes and availability.
    """
    url = (
        f"https://site.api.espn.com/apis/site/v2/sports/basketball/"
        f"mens-college-basketball/teams/{espn_team_id}/roster"
    )

    try:
        time.sleep(DEFAULT_DELAY)
        resp = requests.get(url, headers=HEADERS, timeout=30)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        logger.error(f"ESPN roster fetch failed for {espn_team_id}: {e}")
        return pd.DataFrame()

    players = []
    for athlete in data.get("athletes", []):
        players.append({
            "espn_team_id": espn_team_id,
            "espn_player_id": athlete.get("id"),
            "player_name": athlete.get("displayName", ""),
            "jersey": athlete.get("jersey", ""),
            "position": athlete.get("position", {}).get("abbreviation", ""),
            "height": athlete.get("height", None),
            "weight": athlete.get("weight", None),
            "year_eligibility": athlete.get("experience", {}).get("abbreviation", ""),
            "scraped_at": datetime.utcnow().isoformat(),
            "source_id": "espn_ncaab",
        })

    return pd.DataFrame(players)


# ─── Recent Game Results (Absence Detection) ──────────────────────────────────

def get_espn_recent_boxscores(espn_team_id: int, num_games: int = 5) -> pd.DataFrame:
    """
    Fetch recent game events for a team to infer DNP (did not play) patterns.
    Returns player game-level data that can be compared to roster to flag absences.
    """
    url = (
        f"https://site.api.espn.com/apis/site/v2/sports/basketball/"
        f"mens-college-basketball/teams/{espn_team_id}/schedule"
    )

    try:
        time.sleep(DEFAULT_DELAY)
        resp = requests.get(url, headers=HEADERS, timeout=30)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        logger.error(f"Schedule fetch failed for {espn_team_id}: {e}")
        return pd.DataFrame()

    events = data.get("events", [])
    completed = [e for e in events if e.get("status", {}).get("type", {}).get("completed", False)]
    recent = completed[-num_games:] if len(completed) >= num_games else completed

    rows = []
    for event in recent:
        rows.append({
            "espn_team_id": espn_team_id,
            "event_id": event.get("id"),
            "game_date": event.get("date", "")[:10],
            "opponent": next(
                (c["team"]["displayName"] for c in event.get("competitions", [{}])[0].get("competitors", [])
                 if str(c.get("team", {}).get("id", "")) != str(espn_team_id)), "Unknown"
            ),
            "home_away": next(
                (c.get("homeAway", "") for c in event.get("competitions", [{}])[0].get("competitors", [])
                 if str(c.get("team", {}).get("id", "")) == str(espn_team_id)), ""
            ),
        })

    return pd.DataFrame(rows)

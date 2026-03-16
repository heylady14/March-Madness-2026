"""
FILE: sources/bart_torvik_scraper.py
Bart Torvik T-Rank Advanced Metrics Scraper

Torvik provides the best FREE alternative to KenPom:
  - Adjusted offensive/defensive efficiency
  - Adjusted tempo
  - Four factors (eFG%, TO%, OReb%, FTR)
  - Strength of schedule
  - T-Rank composite rating

Base URL: https://barttorvik.com
Primary endpoint: https://barttorvik.com/trank.php?year={year}&json=1

IMPORTANT: Verify endpoint availability before each season.
Torvik has been reliably free for 2008–present as of 2025.
"""

import time
import logging
from pathlib import Path
from datetime import datetime
from typing import Optional

import requests
import pandas as pd

logger = logging.getLogger(__name__)

BASE_URL = "https://barttorvik.com"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; MarchMadnessResearch/1.0)"
}
DEFAULT_DELAY = 2.0
CACHE_DIR = Path("data_raw/torvik_cache")
CACHE_DIR.mkdir(parents=True, exist_ok=True)


# ─── T-Rank Team Ratings ─────────────────────────────────────────────────────

def get_trank_ratings(year: int, use_cache: bool = True) -> pd.DataFrame:
    """
    Fetch T-Rank team ratings for a given season year.
    JSON endpoint returns an array of team objects.

    Key fields returned:
      - team: team name
      - conf: conference
      - adjoe: adjusted offensive efficiency (points per 100 poss vs avg defense)
      - adjde: adjusted defensive efficiency (points allowed per 100 poss vs avg offense)
      - barthag: power rating (probability of beating average D1 team)
      - efg: effective FG% for
      - efgd: effective FG% allowed
      - tord: turnover rate (TO per 100 poss)
      - tore: steal rate / forced TO rate
      - orb: offensive rebound rate
      - drb: defensive rebound rate
      - ftrd: free throw rate
      - ftre: opponent free throw rate
      - adjt: adjusted tempo (possessions per 40 min vs avg opponent)
      - wab: wins above bubble
    """
    cache_path = CACHE_DIR / f"trank_{year}.json"

    if use_cache and cache_path.exists():
        logger.debug(f"Cache hit: T-Rank {year}")
        import json
        with open(cache_path) as f:
            data = json.load(f)
    else:
        url = f"{BASE_URL}/trank.php?year={year}&json=1"
        logger.info(f"Fetching T-Rank {year}: {url}")
        time.sleep(DEFAULT_DELAY)

        resp = requests.get(url, headers=HEADERS, timeout=30)
        resp.raise_for_status()

        data = resp.json()

        if use_cache:
            import json
            with open(cache_path, "w") as f:
                json.dump(data, f)

    if not data:
        logger.warning(f"Empty T-Rank response for {year}")
        return pd.DataFrame()

    # Torvik JSON: list of lists or list of dicts depending on version
    # As of 2024, format is a list of arrays with a header
    # Try both formats
    if isinstance(data[0], dict):
        df = pd.DataFrame(data)
    elif isinstance(data[0], list):
        # First element may be headers
        if all(isinstance(x, str) for x in data[0]):
            df = pd.DataFrame(data[1:], columns=data[0])
        else:
            df = pd.DataFrame(data)
    else:
        logger.error(f"Unexpected T-Rank data format for {year}")
        return pd.DataFrame()

    # Rename to schema columns
    rename_map = {
        "team":     "torvik_team_name",
        "conf":     "conference_abbrev",
        "adjoe":    "adj_off_eff",
        "adjde":    "adj_def_eff",
        "barthag":  "barthag",          # power rating
        "efg":      "efg_pct",
        "efgd":     "opp_efg_pct",
        "tord":     "tov_rate",
        "tore":     "opp_tov_rate",
        "orb":      "orb_rate",
        "drb":      "opp_orb_rate",
        "ftrd":     "ft_rate",
        "ftre":     "opp_ft_rate",
        "adjt":     "adj_tempo",
        "wab":      "wins_above_bubble",
        "rk":       "torvik_rank",
        "rec":      "record",
        "wins":     "wins",
        "losses":   "losses",
        "sos":      "sos_torvik",
        "nsosd":    "non_conf_sos",
    }
    df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns}, inplace=True)

    # Compute net efficiency
    if "adj_off_eff" in df.columns and "adj_def_eff" in df.columns:
        df["adj_off_eff"] = pd.to_numeric(df["adj_off_eff"], errors="coerce")
        df["adj_def_eff"] = pd.to_numeric(df["adj_def_eff"], errors="coerce")
        df["adj_net_eff"] = df["adj_off_eff"] - df["adj_def_eff"]

    # Coerce all numerics
    numeric_skip = {"torvik_team_name", "conference_abbrev", "record"}
    for col in df.columns:
        if col not in numeric_skip:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    df["season_id"] = year
    df["source_id"] = "bart_torvik"
    df["scraped_at"] = datetime.utcnow().isoformat()

    logger.info(f"Loaded T-Rank {year}: {len(df)} teams")
    return df


def get_trank_history(years: list, delay: float = DEFAULT_DELAY) -> pd.DataFrame:
    """Fetch T-Rank data for multiple seasons."""
    frames = []
    for year in years:
        try:
            df = get_trank_ratings(year)
            if not df.empty:
                frames.append(df)
        except Exception as e:
            logger.error(f"T-Rank {year} failed: {e}")
        time.sleep(delay)

    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


# ─── Game Stats ───────────────────────────────────────────────────────────────

def get_game_stats(year: int) -> pd.DataFrame:
    """
    Fetch per-game stats from Torvik's game stats endpoint.
    URL: https://barttorvik.com/getgamestats.php?year={year}&csv=1
    Returns one row per team per game with efficiency metrics.
    """
    cache_path = CACHE_DIR / f"gamestats_{year}.csv"

    if cache_path.exists():
        logger.debug(f"Cache hit: game stats {year}")
        return pd.read_csv(cache_path)

    url = f"{BASE_URL}/getgamestats.php?year={year}&csv=1"
    logger.info(f"Fetching game stats {year}")
    time.sleep(DEFAULT_DELAY)

    try:
        resp = requests.get(url, headers=HEADERS, timeout=60)
        resp.raise_for_status()
        from io import StringIO
        df = pd.read_csv(StringIO(resp.text))
        df.to_csv(cache_path, index=False)
    except Exception as e:
        logger.error(f"Game stats fetch failed for {year}: {e}")
        return pd.DataFrame()

    df["season_id"] = year
    df["source_id"] = "bart_torvik"
    return df


# ─── Player Data ──────────────────────────────────────────────────────────────

def get_player_stats(year: int) -> pd.DataFrame:
    """
    Fetch player-level stats from Torvik.
    URL: https://barttorvik.com/playerstat.php?year={year}&csv=1
    Includes usage rate, OBPR, DBPR, BPR composite.
    """
    cache_path = CACHE_DIR / f"playerstats_{year}.csv"

    if cache_path.exists():
        return pd.read_csv(cache_path)

    url = f"{BASE_URL}/playerstat.php?year={year}&csv=1"
    logger.info(f"Fetching player stats {year}")
    time.sleep(DEFAULT_DELAY)

    try:
        resp = requests.get(url, headers=HEADERS, timeout=60)
        resp.raise_for_status()
        from io import StringIO
        df = pd.read_csv(StringIO(resp.text))
        df.to_csv(cache_path, index=False)
    except Exception as e:
        logger.error(f"Player stats fetch failed for {year}: {e}")
        return pd.DataFrame()

    rename_map = {
        "Player":  "player_name",
        "Team":    "torvik_team_name",
        "Year":    "year_eligibility",
        "Pos":     "position",
        "Min%":    "min_pct",
        "usg%":    "usage_rate",
        "ORtg":    "off_rtg",
        "OBP":     "obpr",
        "DBP":     "dbpr",
        "BPM":     "bpm",
    }
    df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns}, inplace=True)

    df["season_id"] = year
    df["source_id"] = "bart_torvik"
    return df

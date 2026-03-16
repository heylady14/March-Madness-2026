"""
FILE: sources/sports_reference_scraper.py
Sports Reference College Basketball Scraper
Scrapes team stats, game logs, and coach data from sports-reference.com/cbb

IMPORTANT: Respect robots.txt. Add delays between requests.
sports-reference rate limits aggressively — use 3-5 second delays minimum.
Cache HTML locally to avoid repeated fetches.
"""

import time
import logging
import hashlib
import re
from pathlib import Path
from datetime import datetime
from typing import Optional

import requests
import pandas as pd
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

# ─── Configuration ───────────────────────────────────────────────────────────

BASE_URL = "https://www.sports-reference.com/cbb"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (compatible; MarchMadnessResearch/1.0; "
        "+https://github.com/yourrepo)"
    )
}
DEFAULT_DELAY = 4.0       # seconds between requests
CACHE_DIR = Path("data_raw/sports_reference_cache")
CACHE_DIR.mkdir(parents=True, exist_ok=True)


# ─── Request Utilities ───────────────────────────────────────────────────────

def _cache_key(url: str) -> str:
    return hashlib.md5(url.encode()).hexdigest()


def _get_html(url: str, use_cache: bool = True, delay: float = DEFAULT_DELAY) -> str:
    """Fetch HTML from URL with local caching and rate limiting."""
    cache_path = CACHE_DIR / f"{_cache_key(url)}.html"

    if use_cache and cache_path.exists():
        logger.debug(f"Cache hit: {url}")
        return cache_path.read_text(encoding="utf-8")

    logger.info(f"Fetching: {url}")
    time.sleep(delay)

    resp = requests.get(url, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    html = resp.text

    if use_cache:
        cache_path.write_text(html, encoding="utf-8")

    return html


def _parse_sr_table(html: str, table_id: str) -> Optional[pd.DataFrame]:
    """Parse a specific table from sports-reference HTML by id attribute."""
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table", {"id": table_id})

    if table is None:
        # SR sometimes wraps tables in comments — unwrap
        comments = soup.find_all(string=lambda t: isinstance(t, str) and table_id in t)
        for comment in comments:
            inner_soup = BeautifulSoup(comment, "html.parser")
            table = inner_soup.find("table", {"id": table_id})
            if table:
                break

    if table is None:
        logger.warning(f"Table '{table_id}' not found in HTML")
        return None

    try:
        dfs = pd.read_html(str(table))
        return dfs[0] if dfs else None
    except Exception as e:
        logger.error(f"Failed to parse table '{table_id}': {e}")
        return None


# ─── Team Season Stats ────────────────────────────────────────────────────────

def get_team_season_stats(year: int) -> pd.DataFrame:
    """
    Fetch team-level season statistics for a given year.
    Returns per-game totals and shooting percentages.
    URL: /cbb/seasons/men/{year}-school-stats.html
    """
    url = f"{BASE_URL}/seasons/men/{year}-school-stats.html"
    html = _get_html(url)
    df = _parse_sr_table(html, "basic_school_stats")

    if df is None:
        raise ValueError(f"Could not parse team stats for {year}")

    df = df.copy()

    # Drop header rows repeated inside the table
    df = df[df["School"].notna()]
    df = df[df["School"] != "School"]

    # Rename to standard schema columns
    rename_map = {
        "School": "sr_team_name",
        "W":      "wins",
        "L":      "losses",
        "Tm.":    "pts_pg",
        "Opp.":   "opp_pts_pg",
        "FG":     "fgm_pg",
        "FGA":    "fga_pg",
        "FG%":    "fg_pct",
        "3P":     "fg3m_pg",
        "3PA":    "fg3a_pg",
        "3P%":    "fg3_pct",
        "FT":     "ftm_pg",
        "FTA":    "fta_pg",
        "FT%":    "ft_pct",
        "ORB":    "oreb_pg",
        "TRB":    "treb_pg",
        "AST":    "ast_pg",
        "STL":    "stl_pg",
        "BLK":    "blk_pg",
        "TOV":    "tov_pg",
        "PF":     "pf_pg",
    }
    df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns}, inplace=True)

    # Add metadata
    df["season_id"] = year
    df["source_id"] = "sports_reference_cbb"
    df["scraped_at"] = datetime.utcnow().isoformat()

    # Coerce numeric
    numeric_cols = [c for c in df.columns if c not in ("sr_team_name", "source_id", "scraped_at")]
    for col in numeric_cols:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    # Extract conference from Conf column if present
    if "Conf" in df.columns:
        df.rename(columns={"Conf": "conference_abbrev"}, inplace=True)

    # Add dreb if not directly provided
    if "dreb_pg" not in df.columns and "treb_pg" in df.columns and "oreb_pg" in df.columns:
        df["dreb_pg"] = df["treb_pg"] - df["oreb_pg"]

    # Clean school name: remove NCAA tournament markers like '*'
    df["sr_team_name"] = df["sr_team_name"].str.replace(r"\s*NCAA$", "", regex=True).str.strip()

    logger.info(f"Loaded {len(df)} teams for season {year}")
    return df


def get_team_advanced_stats(year: int) -> pd.DataFrame:
    """
    Fetch advanced team stats (SRS, SOS, etc.) for a given year.
    URL: /cbb/seasons/men/{year}-advanced-school-stats.html
    """
    url = f"{BASE_URL}/seasons/men/{year}-advanced-school-stats.html"
    html = _get_html(url)
    df = _parse_sr_table(html, "adv_school_stats")

    if df is None:
        logger.warning(f"No advanced stats found for {year}")
        return pd.DataFrame()

    df = df[df["School"].notna()]
    df = df[df["School"] != "School"]

    rename_map = {
        "School": "sr_team_name",
        "SRS":    "srs",          # simple rating system
        "SOS":    "sos_sr",       # strength of schedule
        "ORtg":   "raw_off_rtg",
        "DRtg":   "raw_def_rtg",
        "Pace":   "raw_tempo",
        "FTr":    "ft_rate",
        "3PAr":   "fg3a_rate",    # 3PA per FGA
        "TS%":    "ts_pct",
        "TRB%":   "treb_rate",
        "eFG%":   "efg_pct",
    }
    df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns}, inplace=True)

    df["season_id"] = year
    df["source_id"] = "sports_reference_cbb"
    df["scraped_at"] = datetime.utcnow().isoformat()
    df["sr_team_name"] = df["sr_team_name"].str.replace(r"\s*NCAA$", "", regex=True).str.strip()

    numeric_cols = [c for c in df.columns if c not in ("sr_team_name", "source_id", "scraped_at")]
    for col in numeric_cols:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    return df


# ─── Game Logs ────────────────────────────────────────────────────────────────

def get_team_game_log(team_slug: str, year: int) -> pd.DataFrame:
    """
    Fetch game-by-game log for a specific team-season.
    URL: /cbb/schools/{slug}/{year}-gamelogs.html
    """
    url = f"{BASE_URL}/schools/{team_slug}/{year}-gamelogs.html"
    try:
        html = _get_html(url)
    except requests.HTTPError as e:
        logger.warning(f"Game log not found for {team_slug} {year}: {e}")
        return pd.DataFrame()

    df = _parse_sr_table(html, "sgl-basic_NCAAM")

    if df is None:
        df = _parse_sr_table(html, "sgl-basic")
    if df is None:
        logger.warning(f"No game log table for {team_slug} {year}")
        return pd.DataFrame()

    # Filter out header rows
    df = df[df.iloc[:, 0].notna()]
    df = df[df.iloc[:, 0].astype(str) != "Rk"]

    rename_map = {
        "Date":   "game_date",
        "Tm":     "team_score",
        "Opp":    "opp_score",
        "W/L":    "result",
        "Opp.1":  "opponent",
    }
    df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns}, inplace=True)

    df["team_slug"] = team_slug
    df["season_id"] = year
    df["source_id"] = "sports_reference_cbb"

    # Determine home/away/neutral
    if "Unnamed: 4_level_0" in df.columns or "" in df.columns:
        loc_col = df.columns[df.columns.str.startswith("Unnamed: 4") | (df.columns == "")].tolist()
        if loc_col:
            df["location_type"] = df[loc_col[0]].map(
                {"@": "away", "N": "neutral", "": "home"}
            ).fillna("home")

    if "game_date" in df.columns:
        df["game_date"] = pd.to_datetime(df["game_date"], errors="coerce")
        df = df[df["game_date"].notna()]

    return df


def get_game_logs_batch(team_slugs: list, year: int, delay: float = DEFAULT_DELAY) -> pd.DataFrame:
    """Fetch game logs for multiple teams with rate limiting."""
    frames = []
    for slug in team_slugs:
        try:
            df = get_team_game_log(slug, year)
            if not df.empty:
                frames.append(df)
        except Exception as e:
            logger.error(f"Error fetching {slug}: {e}")
        time.sleep(delay)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


# ─── Team Slugs ──────────────────────────────────────────────────────────────

def get_all_team_slugs(year: int) -> list:
    """
    Scrape team slugs from the season index page.
    Returns list of (team_name, slug) tuples.
    """
    url = f"{BASE_URL}/seasons/men/{year}-school-stats.html"
    html = _get_html(url)
    soup = BeautifulSoup(html, "html.parser")

    table = soup.find("table", {"id": "basic_school_stats"})
    if not table:
        return []

    slugs = []
    for a in table.find_all("a", href=True):
        href = a["href"]
        match = re.match(r"/cbb/schools/([^/]+)/", href)
        if match:
            slugs.append((a.text.strip(), match.group(1)))

    # Deduplicate
    seen = set()
    unique = []
    for name, slug in slugs:
        if slug not in seen:
            seen.add(slug)
            unique.append((name, slug))

    return unique


# ─── Coach Data ───────────────────────────────────────────────────────────────

def get_coach_record(coach_slug: str) -> dict:
    """
    Fetch career coaching record and tournament history for a coach.
    Returns dict with keys: coach_slug, seasons (list of dicts)
    """
    url = f"{BASE_URL}/coaches/{coach_slug}.html"
    try:
        html = _get_html(url)
    except requests.HTTPError as e:
        logger.warning(f"Coach not found: {coach_slug}: {e}")
        return {}

    soup = BeautifulSoup(html, "html.parser")

    # Parse coaching record table
    df = _parse_sr_table(html, "coach")
    if df is None:
        logger.warning(f"No coach table for {coach_slug}")
        return {"coach_slug": coach_slug, "seasons": []}

    df = df[df.iloc[:, 0].notna()]
    df["coach_slug"] = coach_slug
    df["source_id"] = "sports_reference_coaches"

    # Try to get coach full name from page header
    name_tag = soup.find("h1", {"itemprop": "name"})
    full_name = name_tag.text.strip() if name_tag else coach_slug

    return {
        "coach_slug": coach_slug,
        "full_name": full_name,
        "seasons_df": df,
    }


def get_coach_index() -> pd.DataFrame:
    """Fetch the full coach index from sports-reference."""
    url = f"{BASE_URL}/coaches/index.html"
    html = _get_html(url)
    soup = BeautifulSoup(html, "html.parser")

    coaches = []
    for a in soup.select("table#coaches a[href*='/cbb/coaches/']"):
        href = a["href"]
        match = re.match(r"/cbb/coaches/([^.]+)\.html", href)
        if match:
            coaches.append({"full_name": a.text.strip(), "coach_slug": match.group(1)})

    return pd.DataFrame(coaches).drop_duplicates("coach_slug")


# ─── Player Stats ─────────────────────────────────────────────────────────────

def get_player_season_stats(year: int) -> pd.DataFrame:
    """
    Fetch player-level season averages.
    URL: /cbb/seasons/men/{year}-players.html — per-game leaders table
    Note: Full player data requires scraping individual school roster pages.
    This returns the top-N leaders visible on the season page.
    """
    url = f"{BASE_URL}/seasons/men/{year}-players.html"
    try:
        html = _get_html(url)
    except requests.HTTPError:
        logger.warning(f"Player season page not found for {year}")
        return pd.DataFrame()

    df = _parse_sr_table(html, "players_per_g")
    if df is None:
        logger.warning(f"No player stats table for {year}")
        return pd.DataFrame()

    df = df[df["Player"].notna()]
    df = df[df["Player"] != "Player"]

    rename_map = {
        "Player": "player_name",
        "School": "sr_team_name",
        "G":      "games_played",
        "GS":     "games_started",
        "MP":     "minutes_pg",
        "FG":     "fgm_pg",
        "FGA":    "fga_pg",
        "FG%":    "fg_pct",
        "3P":     "fg3m_pg",
        "3PA":    "fg3a_pg",
        "3P%":    "fg3_pct",
        "FT":     "ftm_pg",
        "FTA":    "fta_pg",
        "FT%":    "ft_pct",
        "ORB":    "oreb_pg",
        "DRB":    "dreb_pg",
        "TRB":    "treb_pg",
        "AST":    "ast_pg",
        "STL":    "stl_pg",
        "BLK":    "blk_pg",
        "TOV":    "tov_pg",
        "PTS":    "pts_pg",
    }
    df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns}, inplace=True)

    df["season_id"] = year
    df["source_id"] = "sports_reference_cbb"
    df["scraped_at"] = datetime.utcnow().isoformat()

    numeric_cols = [c for c in df.columns if c not in ("player_name", "sr_team_name", "source_id", "scraped_at", "Class", "Pos")]
    for col in numeric_cols:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    return df

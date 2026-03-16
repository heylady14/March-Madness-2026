"""
FILE: sources/kaggle_loader.py
Kaggle NCAA March Madness Dataset Loader

Downloads and parses the official Kaggle March Machine Learning Mania dataset.
This is the canonical source for:
  - team IDs (MTeams.csv)
  - tournament seeds and results (1985–present)
  - Massey Ordinals (30+ ranking systems by day)
  - Regular season game outcomes
  - Coach assignments (MTeamCoaches.csv)

Requires: kaggle API key configured at ~/.kaggle/kaggle.json
  OR: manual CSV download placed in data_raw/kaggle/

Setup:
  pip install kaggle
  kaggle competitions download -c march-machine-learning-mania-2025 -p data_raw/kaggle/
"""

import logging
import zipfile
import subprocess
from pathlib import Path
from datetime import datetime

import pandas as pd

logger = logging.getLogger(__name__)

KAGGLE_DIR = Path("data_raw/kaggle")
COMPETITION = "march-machine-learning-mania-2025"

# ─── Download Utilities ──────────────────────────────────────────────────────

def download_kaggle_dataset(competition: str = COMPETITION, output_dir: Path = KAGGLE_DIR) -> bool:
    """
    Download Kaggle competition dataset using the Kaggle CLI.
    Requires kaggle API credentials at ~/.kaggle/kaggle.json
    Returns True on success.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        "kaggle", "competitions", "download",
        "-c", competition,
        "-p", str(output_dir),
        "--unzip"
    ]
    logger.info(f"Running: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        logger.error(f"Kaggle download failed: {result.stderr}")
        return False

    logger.info("Kaggle download complete")
    return True


def _load_csv(filename: str, kaggle_dir: Path = KAGGLE_DIR, **kwargs) -> pd.DataFrame:
    """Load a CSV from the Kaggle data directory."""
    path = kaggle_dir / filename
    if not path.exists():
        # Try without the 'M' prefix (some years differ)
        alt = kaggle_dir / filename.replace("M", "", 1)
        if alt.exists():
            path = alt
        else:
            logger.error(f"File not found: {path}")
            return pd.DataFrame()

    df = pd.read_csv(path, **kwargs)
    logger.info(f"Loaded {filename}: {len(df)} rows")
    return df


# ─── Teams ───────────────────────────────────────────────────────────────────

def load_teams(kaggle_dir: Path = KAGGLE_DIR) -> pd.DataFrame:
    """
    Load canonical team list from MTeams.csv.
    This is the authoritative team_id source.
    Schema: TeamID, TeamName, FirstD1Season, LastD1Season
    """
    df = _load_csv("MTeams.csv", kaggle_dir)
    df.rename(columns={
        "TeamID":         "team_id",
        "TeamName":       "kaggle_name",
        "FirstD1Season":  "first_d1_season",
        "LastD1Season":   "last_d1_season",
    }, inplace=True)
    df["source_id"] = "kaggle_march_madness"
    return df


def load_seasons(kaggle_dir: Path = KAGGLE_DIR) -> pd.DataFrame:
    """
    Load season metadata from MSeasons.csv.
    Schema: Season, DayZero (date of day 0), RegionW, RegionX, RegionY, RegionZ
    """
    df = _load_csv("MSeasons.csv", kaggle_dir)
    df.rename(columns={
        "Season":    "season_id",
        "DayZero":   "day_zero_date",
        "RegionW":   "region_w",
        "RegionX":   "region_x",
        "RegionY":   "region_y",
        "RegionZ":   "region_z",
    }, inplace=True)
    df["day_zero_date"] = pd.to_datetime(df["day_zero_date"], errors="coerce")
    return df


# ─── Regular Season Results ───────────────────────────────────────────────────

def load_regular_season_results(
    kaggle_dir: Path = KAGGLE_DIR,
    detailed: bool = True
) -> pd.DataFrame:
    """
    Load regular season game results.
    detailed=True loads box-score level data (MRegularSeasonDetailedResults.csv).
    detailed=False loads compact results only (MRegularSeasonCompactResults.csv).

    Season: season year (e.g. 2024)
    DayNum: day number relative to DayZero
    WTeamID / LTeamID: winning / losing team IDs
    WScore / LScore: final scores
    WLoc: W=home, L=away, N=neutral (from winning team perspective)
    """
    filename = "MRegularSeasonDetailedResults.csv" if detailed else "MRegularSeasonCompactResults.csv"
    df = _load_csv(filename, kaggle_dir)

    base_rename = {
        "Season":   "season_id",
        "DayNum":   "day_num",
        "WTeamID":  "winner_id",
        "LTeamID":  "loser_id",
        "WScore":   "winner_score",
        "LScore":   "loser_score",
        "WLoc":     "location",   # W=home, L=away, N=neutral (winner's perspective)
        "NumOT":    "overtime_periods",
    }
    df.rename(columns={k: v for k, v in base_rename.items() if k in df.columns}, inplace=True)

    if detailed:
        # Rename box score columns for winner (W prefix) and loser (L prefix)
        stat_cols = ["FGM","FGA","FGM3","FGA3","FTM","FTA","OR","DR","Ast","TO","Stl","Blk","PF"]
        for col in stat_cols:
            if f"W{col}" in df.columns:
                df.rename(columns={f"W{col}": f"winner_{col.lower()}", f"L{col}": f"loser_{col.lower()}"}, inplace=True)

    df["source_id"] = "kaggle_march_madness"
    df["game_type"] = "regular"
    return df


# ─── Tournament Data ──────────────────────────────────────────────────────────

def load_tournament_seeds(kaggle_dir: Path = KAGGLE_DIR) -> pd.DataFrame:
    """
    Load tournament seeds from MNCAATourneySeeds.csv.
    Schema: Season, Seed (e.g. 'W01', 'X16a'), TeamID

    Seed format: {Region}{Number}[a/b for play-in teams]
    """
    df = _load_csv("MNCAATourneySeeds.csv", kaggle_dir)
    df.rename(columns={
        "Season": "season_id",
        "Seed":   "kaggle_seed_str",
        "TeamID": "team_id",
    }, inplace=True)

    # Parse seed components
    df["region"] = df["kaggle_seed_str"].str[0]
    df["seed_number"] = df["kaggle_seed_str"].str[1:3].astype(int)
    df["playin_flag"] = df["kaggle_seed_str"].str.len() > 3

    # Map region letter to name (varies by year — populated from MSeasons.csv)
    df["source_id"] = "kaggle_march_madness"
    return df


def load_tournament_results(
    kaggle_dir: Path = KAGGLE_DIR,
    detailed: bool = True
) -> pd.DataFrame:
    """
    Load tournament game results from MNCAATourneyDetailedResults.csv.
    Same schema as regular season results but with Slot column indicating round.

    Slot format: R1W1 = Round 1, Region W, Game 1
    Round mapping: R1=64, R2=32, R3=Sweet16, R4=Elite8, R5=Final4, R6=NCG
    """
    filename = "MNCAATourneyDetailedResults.csv" if detailed else "MNCAATourneyCompactResults.csv"
    df = _load_csv(filename, kaggle_dir)

    rename = {
        "Season":  "season_id",
        "DayNum":  "day_num",
        "WTeamID": "winner_id",
        "LTeamID": "loser_id",
        "WScore":  "winner_score",
        "LScore":  "loser_score",
        "WLoc":    "location",
        "NumOT":   "overtime_periods",
    }
    df.rename(columns={k: v for k, v in rename.items() if k in df.columns}, inplace=True)

    # Add round info from DayNum
    # Tournament typical days: play-in ~134, R64 ~136-137, R32 ~138-139,
    # S16 ~143-144, E8 ~145-146, F4 ~152, NCG ~154
    def day_to_round(day):
        if day < 135:
            return 0   # play-in
        elif day <= 137:
            return 1   # R64
        elif day <= 139:
            return 2   # R32
        elif day <= 146:
            return 3 if day <= 144 else 4   # S16 or E8
        elif day <= 152:
            return 5   # Final Four
        else:
            return 6   # NCG

    round_labels = {0: "Play-In", 1: "Round of 64", 2: "Round of 32",
                    3: "Sweet Sixteen", 4: "Elite Eight", 5: "Final Four", 6: "National Championship"}

    if "day_num" in df.columns:
        df["tournament_round"] = df["day_num"].apply(day_to_round)
        df["round_label"] = df["tournament_round"].map(round_labels)

    df["upset_flag"] = False  # Will be populated after joining seeds
    df["source_id"] = "kaggle_march_madness"
    df["game_type"] = "ncaa_tourney"
    return df


def load_massey_ordinals(
    kaggle_dir: Path = KAGGLE_DIR,
    systems: list = None,
    min_season: int = 2010
) -> pd.DataFrame:
    """
    Load Massey Ordinals ranking data.
    This contains 30+ ranking systems by day for each season.
    Schema: Season, RankingDayNum, SystemName, TeamID, OrdinalRank

    systems: list of system names to filter (e.g. ['KP','SAG','BPI','NET','MOR'])
             None = load all systems
    min_season: only load seasons from this year forward (saves memory)
    """
    df = _load_csv("MMasseyOrdinals.csv", kaggle_dir)
    if df.empty:
        return df

    df.rename(columns={
        "Season":         "season_id",
        "RankingDayNum":  "rank_day_num",
        "SystemName":     "ranking_system",
        "TeamID":         "team_id",
        "OrdinalRank":    "rank_value",
    }, inplace=True)

    # Filter by season
    if min_season:
        df = df[df["season_id"] >= min_season]

    # Filter by systems
    if systems:
        df = df[df["ranking_system"].isin(systems)]

    df["source_id"] = "kaggle_march_madness"
    logger.info(f"Massey Ordinals: {df['ranking_system'].nunique()} systems, {len(df)} rows")
    return df


def load_team_coaches(kaggle_dir: Path = KAGGLE_DIR) -> pd.DataFrame:
    """
    Load coach-team-season assignments from MTeamCoaches.csv.
    Schema: Season, TeamID, FirstDayNum, LastDayNum, CoachName
    """
    df = _load_csv("MTeamCoaches.csv", kaggle_dir)
    df.rename(columns={
        "Season":      "season_id",
        "TeamID":      "team_id",
        "FirstDayNum": "first_day_num",
        "LastDayNum":  "last_day_num",
        "CoachName":   "coach_name",
    }, inplace=True)

    # Identify season-end coaches (last day in season)
    df["is_tournament_coach"] = df["last_day_num"] >= 154

    df["source_id"] = "kaggle_march_madness"
    return df


def load_team_conferences(kaggle_dir: Path = KAGGLE_DIR) -> pd.DataFrame:
    """Load team-conference assignments by season from MTeamConferences.csv."""
    df = _load_csv("MTeamConferences.csv", kaggle_dir)
    df.rename(columns={
        "Season":       "season_id",
        "TeamID":       "team_id",
        "ConfAbbrev":   "conference_abbrev",
    }, inplace=True)
    df["source_id"] = "kaggle_march_madness"
    return df


def load_conference_tourney_games(kaggle_dir: Path = KAGGLE_DIR) -> pd.DataFrame:
    """Load conference tournament game results from MConferenceTourneyGames.csv."""
    df = _load_csv("MConferenceTourneyGames.csv", kaggle_dir)
    if df.empty:
        return df

    df.rename(columns={
        "Season":      "season_id",
        "ConfAbbrev":  "conference_abbrev",
        "DayNum":      "day_num",
        "WTeamID":     "winner_id",
        "LTeamID":     "loser_id",
        "WScore":      "winner_score",
        "LScore":      "loser_score",
    }, inplace=True)

    df["source_id"] = "kaggle_march_madness"
    return df


# ─── Full Load Utility ────────────────────────────────────────────────────────

def load_all(kaggle_dir: Path = KAGGLE_DIR) -> dict:
    """
    Load all Kaggle datasets and return as a dict of DataFrames.
    Keys match table names in the schema.
    """
    return {
        "teams":                load_teams(kaggle_dir),
        "seasons":              load_seasons(kaggle_dir),
        "regular_season":       load_regular_season_results(kaggle_dir, detailed=True),
        "tournament_seeds":     load_tournament_seeds(kaggle_dir),
        "tournament_results":   load_tournament_results(kaggle_dir, detailed=True),
        "massey_ordinals":      load_massey_ordinals(kaggle_dir),
        "team_coaches":         load_team_coaches(kaggle_dir),
        "team_conferences":     load_team_conferences(kaggle_dir),
        "conf_tourney_games":   load_conference_tourney_games(kaggle_dir),
    }

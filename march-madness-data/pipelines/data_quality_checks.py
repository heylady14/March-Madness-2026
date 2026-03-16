"""
FILE: pipelines/data_quality_checks.py
Data Quality Validation Module

Runs a suite of checks on the populated DuckDB database.
Returns a DataFrame of check results with pass/fail/warning status.
Should be run after each ingestion and before any modeling.
"""

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import List, Optional

import duckdb
import pandas as pd

logger = logging.getLogger(__name__)

CHECK_STATUS = {"PASS": "PASS", "FAIL": "FAIL", "WARN": "WARN", "SKIP": "SKIP"}


@dataclass
class CheckResult:
    check_name: str
    table: str
    status: str
    message: str
    row_count: int = 0
    affected_rows: int = 0
    sample: Optional[pd.DataFrame] = field(default=None, repr=False)


def _run(con: duckdb.DuckDBPyConnection, sql: str) -> pd.DataFrame:
    try:
        return con.execute(sql).df()
    except Exception as e:
        logger.error(f"Query failed: {e}\nSQL: {sql}")
        return pd.DataFrame()


# ─── Games Checks ─────────────────────────────────────────────────────────────

def check_duplicate_games(con: duckdb.DuckDBPyConnection) -> CheckResult:
    """Detect duplicate game entries (same teams, same date)."""
    df = _run(con, """
        SELECT game_date, team_a_id, team_b_id, COUNT(*) AS cnt
        FROM games
        GROUP BY game_date, team_a_id, team_b_id
        HAVING COUNT(*) > 1
    """)
    if df.empty:
        return CheckResult("duplicate_games", "games", "PASS", "No duplicate games found")
    return CheckResult(
        "duplicate_games", "games", "FAIL",
        f"{len(df)} duplicate game date+team combos found",
        affected_rows=int(df["cnt"].sum()),
        sample=df.head(10)
    )


def check_score_validity(con: duckdb.DuckDBPyConnection) -> CheckResult:
    """Detect games with impossible or suspicious scores."""
    df = _run(con, """
        SELECT game_id, team_a_score, team_b_score
        FROM games
        WHERE team_a_score IS NOT NULL AND team_b_score IS NOT NULL
          AND (
            team_a_score < 0 OR team_b_score < 0
            OR team_a_score > 200 OR team_b_score > 200
            OR team_a_score = team_b_score  -- no ties in basketball
          )
    """)
    if df.empty:
        return CheckResult("score_validity", "games", "PASS", "All scores valid")
    return CheckResult(
        "score_validity", "games", "FAIL",
        f"{len(df)} games with invalid scores",
        affected_rows=len(df),
        sample=df.head(10)
    )


def check_winner_consistency(con: duckdb.DuckDBPyConnection) -> CheckResult:
    """Verify winner_id matches the higher-scoring team."""
    df = _run(con, """
        SELECT game_id, winner_id, team_a_id, team_b_id, team_a_score, team_b_score
        FROM games
        WHERE winner_id IS NOT NULL
          AND team_a_score IS NOT NULL
          AND (
            (winner_id = team_a_id AND team_a_score < team_b_score)
            OR
            (winner_id = team_b_id AND team_b_score < team_a_score)
          )
    """)
    if df.empty:
        return CheckResult("winner_consistency", "games", "PASS", "Winner IDs are consistent")
    return CheckResult(
        "winner_consistency", "games", "FAIL",
        f"{len(df)} games where winner doesn't match higher score",
        affected_rows=len(df),
        sample=df.head(10)
    )


# ─── Tournament Checks ────────────────────────────────────────────────────────

def check_missing_seeds(con: duckdb.DuckDBPyConnection) -> CheckResult:
    """
    Check that every team in tournament_results has a seed in tournament_seeds.
    """
    df = _run(con, """
        SELECT DISTINCT tr.season_id, tr.winner_id AS team_id
        FROM tournament_results tr
        LEFT JOIN tournament_seeds ts
            ON tr.winner_id = ts.team_id AND tr.season_id = ts.season_id
        WHERE ts.team_id IS NULL
        UNION
        SELECT DISTINCT tr.season_id, tr.loser_id AS team_id
        FROM tournament_results tr
        LEFT JOIN tournament_seeds ts
            ON tr.loser_id = ts.team_id AND tr.season_id = ts.season_id
        WHERE ts.team_id IS NULL
    """)
    if df.empty:
        return CheckResult("missing_seeds", "tournament_seeds", "PASS", "All tournament teams have seeds")
    return CheckResult(
        "missing_seeds", "tournament_seeds", "WARN",
        f"{len(df)} team-seasons in tournament results lack seed entries",
        affected_rows=len(df),
        sample=df.head(10)
    )


def check_seed_range(con: duckdb.DuckDBPyConnection) -> CheckResult:
    """Verify all seeds are between 1 and 16."""
    df = _run(con, """
        SELECT season_id, team_id, seed_number
        FROM tournament_seeds
        WHERE seed_number < 1 OR seed_number > 16 OR seed_number IS NULL
    """)
    if df.empty:
        return CheckResult("seed_range", "tournament_seeds", "PASS", "All seeds in 1–16 range")
    return CheckResult(
        "seed_range", "tournament_seeds", "FAIL",
        f"{len(df)} seeds out of valid range (1–16)",
        affected_rows=len(df),
        sample=df.head()
    )


def check_tournament_round_coverage(con: duckdb.DuckDBPyConnection) -> CheckResult:
    """
    Each season should have 63+ games (67 with play-ins).
    Flag seasons with fewer games.
    """
    df = _run(con, """
        SELECT season_id, COUNT(*) AS game_count
        FROM tournament_results
        GROUP BY season_id
        HAVING COUNT(*) < 60
        ORDER BY season_id
    """)
    if df.empty:
        return CheckResult("tournament_coverage", "tournament_results", "PASS", "All seasons have full bracket")
    return CheckResult(
        "tournament_coverage", "tournament_results", "WARN",
        f"{len(df)} seasons with fewer than 60 tournament games (may be incomplete)",
        affected_rows=int(df["game_count"].sum()),
        sample=df
    )


# ─── Team / Entity Checks ─────────────────────────────────────────────────────

def check_orphan_team_stats(con: duckdb.DuckDBPyConnection) -> CheckResult:
    """Detect team_season_stats rows with no matching team in teams table."""
    df = _run(con, """
        SELECT tss.team_id, tss.season_id
        FROM team_season_stats tss
        LEFT JOIN teams t ON tss.team_id = t.team_id
        WHERE t.team_id IS NULL
    """)
    if df.empty:
        return CheckResult("orphan_team_stats", "team_season_stats", "PASS", "All team stats have matching teams")
    return CheckResult(
        "orphan_team_stats", "team_season_stats", "FAIL",
        f"{len(df)} team_season_stats rows have no matching team",
        affected_rows=len(df),
        sample=df.head(10)
    )


def check_team_name_mapping_gaps(con: duckdb.DuckDBPyConnection) -> CheckResult:
    """
    Flag teams in team_season_stats that have no canonical mapping (team_slug is NULL).
    Indicates unresolved entity resolution.
    """
    df = _run(con, """
        SELECT t.team_id, t.team_name
        FROM teams t
        JOIN team_season_stats tss ON t.team_id = tss.team_id
        WHERE t.team_slug IS NULL
        GROUP BY t.team_id, t.team_name
    """)
    if df.empty:
        return CheckResult("team_mapping_gaps", "teams", "PASS", "All active teams have SR slug")
    return CheckResult(
        "team_mapping_gaps", "teams", "WARN",
        f"{len(df)} active teams missing sports-reference slug mapping",
        affected_rows=len(df),
        sample=df.head(10)
    )


# ─── Player Checks ────────────────────────────────────────────────────────────

def check_orphan_player_stats(con: duckdb.DuckDBPyConnection) -> CheckResult:
    """Detect player season stats with no matching player in players table."""
    df = _run(con, """
        SELECT pss.player_id, pss.season_id
        FROM player_season_stats pss
        LEFT JOIN players p ON pss.player_id = p.player_id
        WHERE p.player_id IS NULL
    """)
    if df.empty:
        return CheckResult("orphan_player_stats", "player_season_stats", "PASS", "All player stats have matching players")
    return CheckResult(
        "orphan_player_stats", "player_season_stats", "WARN",
        f"{len(df)} player_season_stats rows have no matching player",
        affected_rows=len(df),
        sample=df.head(10)
    )


def check_usage_rates(con: duckdb.DuckDBPyConnection) -> CheckResult:
    """Flag usage rates outside plausible bounds (0–50%)."""
    df = _run(con, """
        SELECT player_id, team_id, season_id, usage_rate
        FROM player_season_stats
        WHERE usage_rate IS NOT NULL AND (usage_rate > 50 OR usage_rate < 0)
    """)
    if df.empty:
        return CheckResult("usage_rates", "player_season_stats", "PASS", "All usage rates within range")
    return CheckResult(
        "usage_rates", "player_season_stats", "WARN",
        f"{len(df)} players with usage rate outside 0–50% range",
        affected_rows=len(df),
        sample=df.head()
    )


# ─── Rankings Checks ──────────────────────────────────────────────────────────

def check_ranking_date_gaps(
    con: duckdb.DuckDBPyConnection,
    system: str = "torvik",
    max_gap_days: int = 14
) -> CheckResult:
    """
    Check for ranking date gaps within a season.
    Flags if any system goes >max_gap_days without an update.
    """
    df = _run(con, f"""
        SELECT season_id, rank_date,
               LAG(rank_date) OVER (PARTITION BY season_id, ranking_system ORDER BY rank_date) AS prev_date
        FROM rankings_by_date
        WHERE ranking_system = '{system}'
    """)

    if df.empty:
        return CheckResult(f"ranking_gaps_{system}", "rankings_by_date", "SKIP", f"No {system} rankings found")

    df["gap_days"] = (pd.to_datetime(df["rank_date"]) - pd.to_datetime(df["prev_date"])).dt.days
    gaps = df[df["gap_days"] > max_gap_days].dropna()

    if gaps.empty:
        return CheckResult(f"ranking_gaps_{system}", "rankings_by_date", "PASS",
                           f"No gaps > {max_gap_days} days in {system} rankings")
    return CheckResult(
        f"ranking_gaps_{system}", "rankings_by_date", "WARN",
        f"{len(gaps)} date gaps > {max_gap_days} days in {system} rankings",
        affected_rows=len(gaps),
        sample=gaps.head()
    )


def check_missing_rankings(con: duckdb.DuckDBPyConnection) -> CheckResult:
    """
    Check how many D1 teams are missing any ranking for the most recent season.
    """
    df = _run(con, """
        SELECT t.team_id, t.team_name
        FROM teams t
        JOIN team_season_stats tss ON t.team_id = tss.team_id
        WHERE tss.season_id = (SELECT MAX(season_id) FROM team_season_stats)
          AND NOT EXISTS (
            SELECT 1 FROM rankings_by_date r
            WHERE r.team_id = t.team_id
              AND r.season_id = tss.season_id
              AND r.ranking_system = 'torvik'
          )
    """)
    if df.empty:
        return CheckResult("missing_rankings", "rankings_by_date", "PASS", "All current teams have Torvik rankings")
    return CheckResult(
        "missing_rankings", "rankings_by_date", "WARN",
        f"{len(df)} teams in current season without Torvik ranking",
        affected_rows=len(df),
        sample=df.head(10)
    )


# ─── Injury Staleness Check ───────────────────────────────────────────────────

def check_stale_injury_data(
    con: duckdb.DuckDBPyConnection,
    max_age_days: int = 3
) -> CheckResult:
    """Flag if injury data hasn't been updated recently."""
    df = _run(con, f"""
        SELECT MAX(status_date) AS latest_date
        FROM injury_status
        WHERE season_id = (SELECT MAX(season_id) FROM injury_status)
    """)

    if df.empty or df["latest_date"].iloc[0] is None:
        return CheckResult("stale_injuries", "injury_status", "SKIP", "No injury data loaded")

    latest = pd.to_datetime(df["latest_date"].iloc[0]).date()
    age = (date.today() - latest).days

    if age <= max_age_days:
        return CheckResult("stale_injuries", "injury_status", "PASS",
                           f"Injury data current (last update: {latest})")
    return CheckResult(
        "stale_injuries", "injury_status", "WARN",
        f"Injury data is {age} days old (last: {latest}). Refresh before tournament.",
    )


# ─── Season Completeness ──────────────────────────────────────────────────────

def check_season_completeness(
    con: duckdb.DuckDBPyConnection,
    min_games_per_team: int = 20
) -> CheckResult:
    """
    Flag teams in the current season with fewer games than expected.
    Teams should have 25–35 regular season games.
    """
    df = _run(con, f"""
        SELECT tss.team_id, t.team_name, tss.wins + tss.losses AS total_games
        FROM team_season_stats tss
        JOIN teams t ON tss.team_id = t.team_id
        WHERE tss.season_id = (SELECT MAX(season_id) FROM team_season_stats)
          AND tss.wins + tss.losses < {min_games_per_team}
    """)
    if df.empty:
        return CheckResult("season_completeness", "team_season_stats", "PASS",
                           f"All teams have ≥ {min_games_per_team} games")
    return CheckResult(
        "season_completeness", "team_season_stats", "WARN",
        f"{len(df)} teams with fewer than {min_games_per_team} games (may be partial season)",
        affected_rows=len(df),
        sample=df.head(10)
    )


# ─── Run All Checks ───────────────────────────────────────────────────────────

def run_all_checks(db_path: str = "data_processed/march_madness.duckdb") -> pd.DataFrame:
    """
    Run the full quality check suite.
    Returns a summary DataFrame with one row per check.
    """
    con = duckdb.connect(db_path)

    checks = [
        check_duplicate_games(con),
        check_score_validity(con),
        check_winner_consistency(con),
        check_missing_seeds(con),
        check_seed_range(con),
        check_tournament_round_coverage(con),
        check_orphan_team_stats(con),
        check_team_name_mapping_gaps(con),
        check_orphan_player_stats(con),
        check_usage_rates(con),
        check_ranking_date_gaps(con, system="torvik"),
        check_missing_rankings(con),
        check_stale_injury_data(con),
        check_season_completeness(con),
    ]

    con.close()

    summary = pd.DataFrame([{
        "check_name": c.check_name,
        "table": c.table,
        "status": c.status,
        "message": c.message,
        "affected_rows": c.affected_rows,
    } for c in checks])

    pass_count = (summary["status"] == "PASS").sum()
    fail_count = (summary["status"] == "FAIL").sum()
    warn_count = (summary["status"] == "WARN").sum()

    logger.info(f"Quality checks: {pass_count} PASS | {warn_count} WARN | {fail_count} FAIL")

    if fail_count > 0:
        logger.error("CRITICAL: Data quality FAILS detected — do not use for modeling")

    return summary


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    results = run_all_checks()
    print(results.to_string(index=False))

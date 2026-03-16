"""
FILE: pipelines/generate_features.py
Advanced Analytics Feature Generator

Computes derived metrics from raw game and season data.
Input: DuckDB database with populated raw tables
Output: Writes to team_season_stats advanced columns
"""

import logging
from typing import Optional

import duckdb
import pandas as pd
import numpy as np

logger = logging.getLogger(__name__)


# ─── Possession Estimation ────────────────────────────────────────────────────

def estimate_possessions(fga: float, fta: float, tov: float, oreb: float) -> float:
    """
    Estimate number of possessions using Dean Oliver formula.
    poss ≈ FGA - OREB + TOV + 0.44 * FTA
    """
    return fga - oreb + tov + 0.44 * fta


def compute_possessions_series(df: pd.DataFrame) -> pd.Series:
    """
    Compute possessions for each row in a DataFrame.
    Requires columns: fga_pg, fta_pg, tov_pg, oreb_pg
    """
    return (
        df["fga_pg"]
        - df["oreb_pg"]
        + df["tov_pg"]
        + 0.44 * df["fta_pg"]
    )


# ─── Efficiency Metrics ───────────────────────────────────────────────────────

def compute_raw_offensive_efficiency(pts: float, poss: float) -> Optional[float]:
    """Points scored per 100 possessions."""
    if poss and poss > 0:
        return round(100.0 * pts / poss, 2)
    return None


def compute_raw_defensive_efficiency(opp_pts: float, opp_poss: float) -> Optional[float]:
    """Points allowed per 100 opponent possessions."""
    if opp_poss and opp_poss > 0:
        return round(100.0 * opp_pts / opp_poss, 2)
    return None


def compute_net_rating(off_eff: float, def_eff: float) -> float:
    """Offensive efficiency minus defensive efficiency."""
    return round(off_eff - def_eff, 2)


# ─── Four Factors ─────────────────────────────────────────────────────────────

def compute_efg_pct(fgm: float, fg3m: float, fga: float) -> Optional[float]:
    """
    Effective Field Goal Percentage.
    eFG% = (FGM + 0.5 * FG3M) / FGA
    Adjusts for three-pointers being worth 50% more than two-pointers.
    """
    if fga and fga > 0:
        return round((fgm + 0.5 * fg3m) / fga, 4)
    return None


def compute_tov_rate(tov: float, fga: float, fta: float) -> Optional[float]:
    """
    Turnover Rate: turnovers per 100 possessions.
    TOV% = TOV / (FGA + 0.44 * FTA + TOV)
    """
    denom = fga + 0.44 * fta + tov
    if denom and denom > 0:
        return round(100.0 * tov / denom, 2)
    return None


def compute_orb_rate(oreb: float, opp_dreb: float) -> Optional[float]:
    """
    Offensive Rebound Rate.
    ORB% = OREB / (OREB + opponent DREB)
    Requires opponent defensive rebound count.
    """
    denom = oreb + opp_dreb
    if denom and denom > 0:
        return round(oreb / denom, 4)
    return None


def compute_ft_rate(fta: float, fga: float) -> Optional[float]:
    """
    Free Throw Rate: FTA per FGA.
    FTR = FTA / FGA
    """
    if fga and fga > 0:
        return round(fta / fga, 4)
    return None


def compute_ts_pct(pts: float, fga: float, fta: float) -> Optional[float]:
    """
    True Shooting Percentage.
    TS% = PTS / (2 * (FGA + 0.44 * FTA))
    """
    denom = 2.0 * (fga + 0.44 * fta)
    if denom and denom > 0:
        return round(pts / denom, 4)
    return None


# ─── Team Season Feature Computation ──────────────────────────────────────────

def compute_four_factors(df: pd.DataFrame) -> pd.DataFrame:
    """
    Add four factor columns to a team season stats DataFrame.
    Expects per-game average columns.
    """
    df = df.copy()

    # eFG%
    if all(c in df.columns for c in ["fgm_pg", "fg3m_pg", "fga_pg"]):
        df["efg_pct"] = df.apply(
            lambda r: compute_efg_pct(r["fgm_pg"], r["fg3m_pg"], r["fga_pg"]), axis=1
        )

    # Turnover rate
    if all(c in df.columns for c in ["tov_pg", "fga_pg", "fta_pg"]):
        df["tov_rate"] = df.apply(
            lambda r: compute_tov_rate(r["tov_pg"], r["fga_pg"], r["fta_pg"]), axis=1
        )

    # Free throw rate
    if all(c in df.columns for c in ["fta_pg", "fga_pg"]):
        df["ft_rate"] = df.apply(
            lambda r: compute_ft_rate(r["fta_pg"], r["fga_pg"]), axis=1
        )

    # True shooting %
    if all(c in df.columns for c in ["pts_pg", "fga_pg", "fta_pg"]):
        df["ts_pct"] = df.apply(
            lambda r: compute_ts_pct(r["pts_pg"], r["fga_pg"], r["fta_pg"]), axis=1
        )

    return df


def compute_tempo(df: pd.DataFrame) -> pd.DataFrame:
    """
    Estimate tempo (possessions per 40 minutes) from per-game stats.
    Note: Without opponent data, this is a raw approximation.
    Torvik/KenPom adjusted tempo is preferred when available.
    """
    df = df.copy()
    if all(c in df.columns for c in ["fga_pg", "fta_pg", "tov_pg", "oreb_pg"]):
        df["raw_tempo_est"] = compute_possessions_series(df)
    return df


def compute_efficiency_margins(df: pd.DataFrame) -> pd.DataFrame:
    """
    Compute raw (unadjusted) offensive and defensive efficiency.
    Note: These are raw, not adjusted for opponent quality.
    Use Torvik's adj_off_eff / adj_def_eff for adjusted versions.
    """
    df = df.copy()

    if all(c in df.columns for c in ["pts_pg", "fga_pg", "fta_pg", "tov_pg", "oreb_pg"]):
        df["raw_poss_est"] = compute_possessions_series(df)
        df["raw_off_eff"] = df.apply(
            lambda r: compute_raw_offensive_efficiency(r["pts_pg"], r["raw_poss_est"]),
            axis=1
        )

    if all(c in df.columns for c in ["opp_pts_pg", "raw_poss_est"]):
        df["raw_def_eff"] = df.apply(
            lambda r: compute_raw_defensive_efficiency(r["opp_pts_pg"], r["raw_poss_est"]),
            axis=1
        )
        df["raw_net_eff"] = df["raw_off_eff"] - df["raw_def_eff"]

    return df


# ─── Recent Form Features ─────────────────────────────────────────────────────

def compute_recent_form(
    game_results: pd.DataFrame,
    team_id_col: str = "team_id",
    result_col: str = "is_winner",
    date_col: str = "game_date",
    windows: list = [5, 10]
) -> pd.DataFrame:
    """
    Compute win percentage over last N games for each team-season.
    Requires a game-level DataFrame with results.

    Returns DataFrame with team_id, season_id, last5_wins, last10_wins columns.
    """
    if game_results.empty:
        return pd.DataFrame()

    game_results = game_results.copy()
    game_results[date_col] = pd.to_datetime(game_results[date_col])
    game_results = game_results.sort_values([team_id_col, date_col])

    results = []
    for team_id, group in game_results.groupby(team_id_col):
        row = {"team_id": team_id}
        for w in windows:
            recent = group.tail(w)
            row[f"last{w}_wins"] = int(recent[result_col].sum())
            row[f"last{w}_losses"] = int((~recent[result_col]).sum())
            row[f"last{w}_win_pct"] = round(recent[result_col].mean(), 4) if len(recent) > 0 else None
        results.append(row)

    return pd.DataFrame(results)


# ─── Strength of Schedule Approximation ──────────────────────────────────────

def compute_sos_from_opponent_ratings(
    schedule_df: pd.DataFrame,
    team_ratings: pd.DataFrame,
    team_id_col: str = "team_id",
    opp_id_col: str = "opponent_id",
    rating_col: str = "torvik_rating"
) -> pd.DataFrame:
    """
    Approximate strength of schedule as the average opponent rating.
    Uses a team's season schedule and opponent T-Rank/NET ratings.

    Returns DataFrame with team_id and sos_approx column.
    """
    if schedule_df.empty or team_ratings.empty:
        return pd.DataFrame()

    merged = schedule_df.merge(
        team_ratings[[team_id_col, rating_col]].rename(
            columns={team_id_col: opp_id_col, rating_col: "opp_rating"}
        ),
        on=opp_id_col,
        how="left"
    )

    sos = (
        merged.groupby(team_id_col)["opp_rating"]
        .mean()
        .reset_index()
        .rename(columns={"opp_rating": "sos_approx"})
    )
    return sos


# ─── Seed / Historical Advantage Features ────────────────────────────────────

def compute_seed_performance_history(
    tournament_results: pd.DataFrame,
    tournament_seeds: pd.DataFrame
) -> pd.DataFrame:
    """
    Compute historical performance metrics by seed.
    Returns win rates, average round reached, upset frequency by seed number.
    """
    if tournament_results.empty or tournament_seeds.empty:
        return pd.DataFrame()

    # Join seeds onto results
    winner_seeds = tournament_seeds.rename(columns={"team_id": "winner_id", "seed_number": "winner_seed"})
    loser_seeds = tournament_seeds.rename(columns={"team_id": "loser_id", "seed_number": "loser_seed"})

    results = tournament_results.copy()
    results = results.merge(
        winner_seeds[["season_id", "winner_id", "winner_seed"]], on=["season_id", "winner_id"], how="left"
    )
    results = results.merge(
        loser_seeds[["season_id", "loser_id", "loser_seed"]], on=["season_id", "loser_id"], how="left"
    )

    # Per-seed round reached aggregate
    seed_rounds = pd.concat([
        results[["season_id", "winner_id", "winner_seed", "tournament_round"]].rename(
            columns={"winner_id": "team_id", "winner_seed": "seed"}
        ),
        results[["season_id", "loser_id", "loser_seed", "tournament_round"]].rename(
            columns={"loser_id": "team_id", "loser_seed": "seed"}
        )
    ])

    # Max round reached per team-season
    max_round = seed_rounds.groupby(["season_id", "team_id", "seed"])["tournament_round"].max().reset_index()

    # Aggregate by seed
    seed_stats = (
        max_round.groupby("seed")["tournament_round"]
        .agg(["mean", "median", "std", "count"])
        .reset_index()
        .rename(columns={
            "mean": "avg_round_reached",
            "median": "median_round_reached",
            "std": "std_round_reached",
            "count": "tournament_appearances"
        })
    )

    return seed_stats


# ─── Main Pipeline Entry ──────────────────────────────────────────────────────

def run_feature_generation(db_path: str = "data_processed/march_madness.duckdb") -> None:
    """
    Main entry point: load from DuckDB, compute features, write back.
    """
    con = duckdb.connect(db_path)

    logger.info("Loading team season stats...")
    tss = con.execute("SELECT * FROM team_season_stats").df()

    if tss.empty:
        logger.warning("No team season stats found — skipping feature generation")
        con.close()
        return

    logger.info("Computing four factors...")
    tss = compute_four_factors(tss)

    logger.info("Computing tempo estimates...")
    tss = compute_tempo(tss)

    logger.info("Computing efficiency margins...")
    tss = compute_efficiency_margins(tss)

    # Write updated features back
    # Note: In DuckDB, easiest is to drop and recreate or use UPDATE statements
    logger.info("Writing features to team_season_stats_features view...")
    con.execute("DROP VIEW IF EXISTS v_team_features")
    con.register("tss_features_df", tss)
    con.execute("""
        CREATE VIEW v_team_features AS
        SELECT * FROM tss_features_df
    """)

    logger.info(f"Feature generation complete: {len(tss)} team-seasons processed")
    con.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_feature_generation()

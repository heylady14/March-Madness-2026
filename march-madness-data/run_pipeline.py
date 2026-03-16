"""
FILE: run_pipeline.py
March Madness Data Pipeline — Main Orchestration Script

Pipeline stages:
  1. ingest_sources       — Download/scrape raw data
  2. normalize_entities   — Resolve team/player/coach names
  3. generate_team_stats  — Populate team tables
  4. generate_player_stats— Populate player tables
  5. compute_features     — Compute advanced metrics
  6. run_quality_checks   — Validate before output
  7. write_processed      — Write final tables

Usage:
  python run_pipeline.py --season 2025
  python run_pipeline.py --season 2025 --stages ingest,normalize,stats
  python run_pipeline.py --season 2025 --skip-scraping  # use cached data only
"""

import argparse
import logging
import uuid
import sys
from datetime import datetime
from pathlib import Path

import duckdb
import pandas as pd

# ─── Logging Setup ────────────────────────────────────────────────────────────
LOG_DIR = Path("logs")
LOG_DIR.mkdir(exist_ok=True)
log_file = LOG_DIR / f"pipeline_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    handlers=[
        logging.FileHandler(log_file),
        logging.StreamHandler(sys.stdout),
    ]
)
logger = logging.getLogger("pipeline")

# ─── Paths ────────────────────────────────────────────────────────────────────
DB_PATH = "data_processed/march_madness.duckdb"
SCHEMA_PATH = "schemas/march_madness_schema.sql"
KAGGLE_DIR = Path("data_raw/kaggle")
RAW_DIR = Path("data_raw")
PROCESSED_DIR = Path("data_processed")
PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

# ─── Pipeline Run ID ─────────────────────────────────────────────────────────
RUN_ID = str(uuid.uuid4())[:8]


# ─── Database Init ────────────────────────────────────────────────────────────

def init_database(db_path: str = DB_PATH) -> duckdb.DuckDBPyConnection:
    """Initialize DuckDB and load schema."""
    con = duckdb.connect(db_path)
    logger.info(f"Initializing database: {db_path}")

    schema_sql = Path(SCHEMA_PATH).read_text()
    con.execute(schema_sql)
    logger.info("Schema loaded successfully")
    return con


# ─── Audit Logger ────────────────────────────────────────────────────────────

def log_audit(
    con: duckdb.DuckDBPyConnection,
    source_id: str,
    target_table: str,
    rows_inserted: int,
    rows_updated: int = 0,
    rows_rejected: int = 0,
    season_id: int = None,
    status: str = "success",
    error_message: str = None,
) -> None:
    con.execute("""
        INSERT INTO source_audit_log
            (audit_id, source_id, ingest_timestamp, target_table, rows_inserted,
             rows_updated, rows_rejected, season_id, status, error_message, run_id)
        VALUES (?, ?, now(), ?, ?, ?, ?, ?, ?, ?, ?)
    """, [
        str(uuid.uuid4()), source_id, target_table,
        rows_inserted, rows_updated, rows_rejected,
        season_id, status, error_message, RUN_ID
    ])


# ─── Stage 1: Ingest Sources ──────────────────────────────────────────────────

def stage_ingest_sources(con: duckdb.DuckDBPyConnection, season: int, skip_scraping: bool = False) -> None:
    """Download and cache all raw data sources."""
    logger.info(f"=== Stage 1: Ingest Sources (season={season}) ===")

    # 1a. Kaggle
    if not skip_scraping:
        from sources.kaggle_loader import download_kaggle_dataset
        success = download_kaggle_dataset()
        if not success:
            logger.warning("Kaggle download failed — check API credentials or use manual download")
    else:
        logger.info("Skipping Kaggle download (--skip-scraping)")

    # 1b. Sports Reference — team season stats
    if not skip_scraping:
        from sources.sports_reference_scraper import get_team_season_stats, get_team_advanced_stats

        logger.info(f"Scraping Sports Reference team stats for {season}")
        sr_basic = get_team_season_stats(season)
        sr_basic.to_csv(RAW_DIR / f"sr_team_basic_{season}.csv", index=False)

        sr_adv = get_team_advanced_stats(season)
        sr_adv.to_csv(RAW_DIR / f"sr_team_advanced_{season}.csv", index=False)

    # 1c. Torvik T-Rank
    if not skip_scraping:
        from sources.bart_torvik_scraper import get_trank_ratings

        logger.info(f"Fetching Torvik T-Rank for {season}")
        torvik_df = get_trank_ratings(season)
        torvik_df.to_csv(RAW_DIR / f"torvik_trank_{season}.csv", index=False)

    logger.info("Stage 1 complete")


# ─── Stage 2: Normalize Entities ─────────────────────────────────────────────

def stage_normalize_entities(con: duckdb.DuckDBPyConnection, season: int) -> None:
    """Populate teams, seasons, conferences from Kaggle canonical IDs."""
    logger.info("=== Stage 2: Normalize Entities ===")

    from sources.kaggle_loader import load_teams, load_seasons, load_team_conferences

    # Load canonical teams from Kaggle
    teams_df = load_teams(KAGGLE_DIR)
    if teams_df.empty:
        logger.error("No team data from Kaggle — aborting entity normalization")
        return

    # Load team name mapping for SR slug enrichment
    mapping_path = Path("configs/team_name_mapping.csv")
    if mapping_path.exists():
        mapping = pd.read_csv(mapping_path)
        teams_df = teams_df.merge(
            mapping[["canonical_team_name", "sports_reference_name", "team_id"]].rename(
                columns={"sports_reference_name": "team_slug"}
            ),
            on="team_id",
            how="left"
        )
    else:
        logger.warning("team_name_mapping.csv not found — team slugs will be NULL")
        teams_df["team_slug"] = None

    # Upsert teams
    con.register("teams_staged", teams_df)
    con.execute("""
        INSERT OR IGNORE INTO teams (team_id, team_name, team_slug, first_d1_season, source_id)
        SELECT
            team_id,
            kaggle_name AS team_name,
            team_slug,
            first_d1_season,
            'kaggle_march_madness'
        FROM teams_staged
        WHERE team_id IS NOT NULL
    """)
    rows = len(teams_df)
    log_audit(con, "kaggle_march_madness", "teams", rows, season_id=season)
    logger.info(f"Teams upserted: {rows}")

    # Load seasons
    seasons_df = load_seasons(KAGGLE_DIR)
    if not seasons_df.empty:
        con.register("seasons_staged", seasons_df)
        con.execute("""
            INSERT OR IGNORE INTO seasons (season_id, year_end, year_start, season_label, tournament_year)
            SELECT
                season_id,
                season_id AS year_end,
                season_id - 1 AS year_start,
                CAST(season_id - 1 AS VARCHAR) || '-' || CAST(season_id % 100 AS VARCHAR) AS season_label,
                season_id AS tournament_year
            FROM seasons_staged
        """)
        log_audit(con, "kaggle_march_madness", "seasons", len(seasons_df), season_id=season)

    # Conference assignments
    conf_df = load_team_conferences(KAGGLE_DIR)
    if not conf_df.empty:
        con.register("conf_staged", conf_df)
        # Insert new conferences
        con.execute("""
            INSERT OR IGNORE INTO conferences (conference_id, conference_name, conference_abbrev)
            SELECT DISTINCT
                LOWER(REPLACE(conference_abbrev, ' ', '_')) AS conference_id,
                conference_abbrev AS conference_name,
                conference_abbrev
            FROM conf_staged
        """)
        log_audit(con, "kaggle_march_madness", "conferences", conf_df["conference_abbrev"].nunique())

    logger.info("Stage 2 complete")


# ─── Stage 3: Generate Team Stats ─────────────────────────────────────────────

def stage_generate_team_stats(con: duckdb.DuckDBPyConnection, season: int) -> None:
    """Populate team_season_stats from raw sources."""
    logger.info("=== Stage 3: Generate Team Stats ===")

    # Load raw CSVs
    sr_basic_path = RAW_DIR / f"sr_team_basic_{season}.csv"
    torvik_path = RAW_DIR / f"torvik_trank_{season}.csv"
    mapping_path = Path("configs/team_name_mapping.csv")

    if not sr_basic_path.exists():
        logger.warning(f"SR basic stats not found for {season}")
        return

    sr_df = pd.read_csv(sr_basic_path)
    torvik_df = pd.read_csv(torvik_path) if torvik_path.exists() else pd.DataFrame()
    mapping = pd.read_csv(mapping_path) if mapping_path.exists() else pd.DataFrame()

    # Map SR names to Kaggle team_ids via mapping table
    if not mapping.empty:
        sr_df = sr_df.merge(
            mapping[["sports_reference_name", "team_id"]],
            left_on="sr_team_name",
            right_on="sports_reference_name",
            how="left"
        )
    else:
        sr_df["team_id"] = None
        logger.warning("No team name mapping — team_ids will be NULL in team stats")

    sr_df["season_id"] = season
    sr_df["source_primary"] = "sports_reference_cbb"

    # Merge Torvik advanced metrics if available
    if not torvik_df.empty and not mapping.empty:
        torvik_df = torvik_df.merge(
            mapping[["canonical_team_name", "team_id"]],
            left_on="torvik_team_name",
            right_on="canonical_team_name",
            how="left"
        )
        sr_df = sr_df.merge(
            torvik_df[[
                "team_id", "adj_off_eff", "adj_def_eff", "adj_net_eff",
                "adj_tempo", "efg_pct", "opp_efg_pct", "tov_rate", "opp_tov_rate",
                "orb_rate", "ft_rate", "barthag", "torvik_rank", "wins_above_bubble",
                "sos_torvik"
            ]],
            on="team_id",
            how="left",
            suffixes=("", "_torvik")
        )
        sr_df["source_advanced"] = "bart_torvik"

    # Filter to rows with valid team_ids
    valid = sr_df[sr_df["team_id"].notna()].copy()
    logger.info(f"Team stats with valid IDs: {len(valid)} / {len(sr_df)}")

    if valid.empty:
        logger.warning("No valid team stats to insert")
        return

    valid["tss_id"] = valid["team_id"].astype(int).astype(str) + "_" + str(season)

    # Build column list dynamically against schema
    schema_cols = [
        "tss_id", "team_id", "season_id", "wins", "losses", "win_pct",
        "pts_pg", "opp_pts_pg", "pts_margin",
        "fgm_pg", "fga_pg", "fg_pct", "fg3m_pg", "fg3a_pg", "fg3_pct",
        "ftm_pg", "fta_pg", "ft_pct", "oreb_pg", "treb_pg", "ast_pg",
        "stl_pg", "blk_pg", "tov_pg", "pf_pg",
        "adj_off_eff", "adj_def_eff", "adj_net_eff", "adj_tempo",
        "efg_pct", "tov_rate", "orb_rate", "ft_rate",
        "torvik_rank", "sos_torvik",
        "source_primary", "source_advanced"
    ]

    # Add win_pct and pts_margin if possible
    if "wins" in valid.columns and "losses" in valid.columns:
        valid["win_pct"] = valid["wins"] / (valid["wins"] + valid["losses"])
    if "pts_pg" in valid.columns and "opp_pts_pg" in valid.columns:
        valid["pts_margin"] = valid["pts_pg"] - valid["opp_pts_pg"]

    available_cols = [c for c in schema_cols if c in valid.columns]
    insert_df = valid[available_cols].copy()

    con.register("tss_staged", insert_df)
    placeholders = ", ".join([f"staged.{c}" for c in available_cols])
    cols_str = ", ".join(available_cols)

    con.execute(f"""
        INSERT OR REPLACE INTO team_season_stats ({cols_str})
        SELECT {placeholders}
        FROM tss_staged staged
        WHERE staged.team_id IS NOT NULL
    """)

    log_audit(con, "sports_reference_cbb", "team_season_stats", len(insert_df), season_id=season)
    logger.info(f"Inserted {len(insert_df)} team season stat rows for {season}")
    logger.info("Stage 3 complete")


# ─── Stage 4: Generate Player Stats ──────────────────────────────────────────

def stage_generate_player_stats(con: duckdb.DuckDBPyConnection, season: int) -> None:
    """Populate player_season_stats from Sports Reference."""
    logger.info("=== Stage 4: Generate Player Stats ===")

    from sources.sports_reference_scraper import get_player_season_stats

    sr_players = get_player_season_stats(season)
    if sr_players.empty:
        logger.warning(f"No player stats for {season}")
        return

    mapping_path = Path("configs/team_name_mapping.csv")
    if mapping_path.exists():
        mapping = pd.read_csv(mapping_path)
        sr_players = sr_players.merge(
            mapping[["sports_reference_name", "team_id"]],
            left_on="sr_team_name",
            right_on="sports_reference_name",
            how="left"
        )

    # Generate player_id from name slug
    import re
    sr_players["player_id"] = sr_players["player_name"].apply(
        lambda n: re.sub(r"[^a-z0-9]", "-", n.lower().strip()) if pd.notna(n) else None
    )
    sr_players["pss_id"] = sr_players["player_id"] + "_" + str(season)
    sr_players["season_id"] = season

    # Upsert players first
    player_insert = sr_players[["player_id", "player_name"]].drop_duplicates("player_id")
    player_insert["full_name"] = player_insert["player_name"]
    con.register("players_staged", player_insert)
    con.execute("""
        INSERT OR IGNORE INTO players (player_id, full_name)
        SELECT player_id, full_name FROM players_staged WHERE player_id IS NOT NULL
    """)

    # Insert player season stats
    pss_cols = [
        "pss_id", "player_id", "team_id", "season_id",
        "games_played", "games_started", "minutes_pg",
        "pts_pg", "reb_pg", "ast_pg", "stl_pg", "blk_pg", "tov_pg",
        "fg_pct", "fg3_pct", "ft_pct", "fga_pg", "fg3a_pg", "fta_pg",
    ]
    # Map treb_pg → reb_pg if needed
    if "treb_pg" in sr_players.columns and "reb_pg" not in sr_players.columns:
        sr_players["reb_pg"] = sr_players["treb_pg"]

    available = [c for c in pss_cols if c in sr_players.columns]
    con.register("pss_staged", sr_players[available].drop_duplicates("pss_id"))
    cols_str = ", ".join(available)
    vals_str = ", ".join([f"staged.{c}" for c in available])

    con.execute(f"""
        INSERT OR REPLACE INTO player_season_stats ({cols_str})
        SELECT {vals_str}
        FROM pss_staged staged
        WHERE staged.pss_id IS NOT NULL AND staged.player_id IS NOT NULL
    """)

    log_audit(con, "sports_reference_cbb", "player_season_stats", len(sr_players), season_id=season)
    logger.info(f"Inserted {len(sr_players)} player season stat rows")
    logger.info("Stage 4 complete")


# ─── Stage 5: Tournament and Seeds ────────────────────────────────────────────

def stage_tournament_data(con: duckdb.DuckDBPyConnection, season: int) -> None:
    """Load tournament seeds and results from Kaggle."""
    logger.info("=== Stage 5: Tournament Data ===")

    from sources.kaggle_loader import load_tournament_seeds, load_tournament_results

    # Seeds
    seeds_df = load_tournament_seeds(KAGGLE_DIR)
    if not seeds_df.empty:
        seeds_df = seeds_df[seeds_df["season_id"] == season] if season else seeds_df
        seeds_df["seed_id"] = seeds_df["season_id"].astype(str) + "_" + seeds_df["team_id"].astype(str)
        con.register("seeds_staged", seeds_df)
        con.execute("""
            INSERT OR REPLACE INTO tournament_seeds
                (seed_id, season_id, team_id, seed_number, region, playin_flag, kaggle_seed_str)
            SELECT seed_id, season_id, team_id, seed_number, region, playin_flag, kaggle_seed_str
            FROM seeds_staged
        """)
        log_audit(con, "kaggle_march_madness", "tournament_seeds", len(seeds_df), season_id=season)

    # Results
    results_df = load_tournament_results(KAGGLE_DIR, detailed=True)
    if not results_df.empty:
        results_df = results_df[results_df["season_id"] == season] if season else results_df
        results_df["tr_id"] = (
            results_df["season_id"].astype(str) + "_"
            + results_df["day_num"].astype(str) + "_"
            + results_df["winner_id"].astype(str) + "_"
            + results_df["loser_id"].astype(str)
        )
        con.register("tourney_staged", results_df)
        con.execute("""
            INSERT OR REPLACE INTO tournament_results
                (tr_id, season_id, tournament_round, round_label, winner_id, loser_id,
                 winner_score, loser_score, source_id)
            SELECT tr_id, season_id, tournament_round, round_label, winner_id, loser_id,
                   winner_score, loser_score, source_id
            FROM tourney_staged
        """)
        log_audit(con, "kaggle_march_madness", "tournament_results", len(results_df), season_id=season)

    logger.info("Stage 5 complete")


# ─── Stage 6: Features ────────────────────────────────────────────────────────

def stage_compute_features(con: duckdb.DuckDBPyConnection, season: int) -> None:
    """Compute derived advanced metrics."""
    logger.info("=== Stage 6: Compute Features ===")
    from pipelines.generate_features import run_feature_generation
    run_feature_generation(DB_PATH)
    logger.info("Stage 6 complete")


# ─── Stage 7: Quality Checks ──────────────────────────────────────────────────

def stage_quality_checks(con: duckdb.DuckDBPyConnection, season: int) -> bool:
    """Run data quality validation. Returns True if no FAILs."""
    logger.info("=== Stage 7: Data Quality Checks ===")
    from pipelines.data_quality_checks import run_all_checks
    results = run_all_checks(DB_PATH)

    # Write check results to log
    results_path = LOG_DIR / f"quality_{RUN_ID}.csv"
    results.to_csv(results_path, index=False)
    logger.info(f"Quality check results written to {results_path}")

    print("\n" + results.to_string(index=False) + "\n")

    fail_count = (results["status"] == "FAIL").sum()
    if fail_count > 0:
        logger.error(f"Data quality FAILED: {fail_count} checks failed")
        return False

    logger.info("Stage 7 complete — all checks passed")
    return True


# ─── Main ─────────────────────────────────────────────────────────────────────

def parse_args():
    parser = argparse.ArgumentParser(description="March Madness Data Pipeline")
    parser.add_argument("--season", type=int, default=2025, help="Season year (e.g. 2025)")
    parser.add_argument("--stages", type=str, default="all",
                        help="Comma-separated stages: ingest,normalize,stats,players,tournament,features,checks")
    parser.add_argument("--skip-scraping", action="store_true",
                        help="Use cached raw data; skip live scraping")
    parser.add_argument("--db-path", type=str, default=DB_PATH)
    return parser.parse_args()


def main():
    args = parse_args()
    season = args.season
    db_path = args.db_path

    all_stages = ["ingest", "normalize", "stats", "players", "tournament", "features", "checks"]
    if args.stages == "all":
        stages = all_stages
    else:
        stages = [s.strip() for s in args.stages.split(",")]

    logger.info(f"Pipeline run {RUN_ID} | season={season} | stages={stages}")

    con = init_database(db_path)

    try:
        if "ingest" in stages:
            stage_ingest_sources(con, season, skip_scraping=args.skip_scraping)

        if "normalize" in stages:
            stage_normalize_entities(con, season)

        if "stats" in stages:
            stage_generate_team_stats(con, season)

        if "players" in stages:
            stage_generate_player_stats(con, season)

        if "tournament" in stages:
            stage_tournament_data(con, season)

        if "features" in stages:
            stage_compute_features(con, season)

        if "checks" in stages:
            passed = stage_quality_checks(con, season)
            if not passed:
                logger.warning("Pipeline completed with quality check failures — review before modeling")

        logger.info(f"Pipeline run {RUN_ID} COMPLETE")

    except Exception as e:
        logger.exception(f"Pipeline run {RUN_ID} FAILED: {e}")
        raise
    finally:
        con.close()


if __name__ == "__main__":
    main()

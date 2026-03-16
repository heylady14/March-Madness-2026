-- ============================================================
-- FILE: schemas/march_madness_schema.sql
-- March Madness Analytics — DuckDB Schema
-- Target: DuckDB 0.9+
-- Grain annotations indicate the level of one row per table
-- ============================================================

-- ─────────────────────────────────────────────
-- REFERENCE / DIMENSION TABLES
-- ─────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS seasons (
    season_id         INTEGER PRIMARY KEY,   -- e.g. 2024 = season ending in 2024
    year_start        INTEGER NOT NULL,       -- calendar year season begins
    year_end          INTEGER NOT NULL,       -- calendar year of tournament
    season_label      VARCHAR NOT NULL,       -- e.g. '2023-24'
    tournament_year   INTEGER NOT NULL,       -- March/April tournament year
    num_teams_field   INTEGER,                -- 64/65/68
    notes             VARCHAR,
    created_at        TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS conferences (
    conference_id     VARCHAR PRIMARY KEY,    -- slug e.g. 'big-ten'
    conference_name   VARCHAR NOT NULL,
    conference_abbrev VARCHAR,                -- e.g. 'B10'
    division          VARCHAR DEFAULT 'D1',
    created_at        TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS teams (
    -- GRAIN: one row per unique program
    team_id           INTEGER PRIMARY KEY,    -- Kaggle canonical ID (MTeams.csv)
    team_name         VARCHAR NOT NULL,       -- canonical display name
    team_slug         VARCHAR,                -- sports-reference slug
    ncaa_team_id      INTEGER,                -- NCAA.com internal ID
    espn_team_id      INTEGER,                -- ESPN internal ID
    short_name        VARCHAR,                -- e.g. 'Duke', 'UNC'
    mascot            VARCHAR,
    primary_conference VARCHAR,               -- current conference slug
    state             VARCHAR,
    city              VARCHAR,
    first_d1_season   INTEGER,
    created_at        TIMESTAMP DEFAULT now(),
    updated_at        TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS team_seasons (
    -- GRAIN: one row per team per season
    team_season_id    VARCHAR PRIMARY KEY,    -- '{team_id}_{season_id}'
    team_id           INTEGER NOT NULL REFERENCES teams(team_id),
    season_id         INTEGER NOT NULL REFERENCES seasons(season_id),
    conference_id     VARCHAR REFERENCES conferences(conference_id),
    head_coach_id     VARCHAR,                -- FK to coaches.coach_id
    created_at        TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS coaches (
    -- GRAIN: one row per unique coach
    coach_id          VARCHAR PRIMARY KEY,    -- sports-reference slug
    first_name        VARCHAR NOT NULL,
    last_name         VARCHAR NOT NULL,
    full_name         VARCHAR NOT NULL,
    birth_year        INTEGER,
    created_at        TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS players (
    -- GRAIN: one row per unique player
    player_id         VARCHAR PRIMARY KEY,    -- sports-reference slug
    first_name        VARCHAR,
    last_name         VARCHAR,
    full_name         VARCHAR NOT NULL,
    position          VARCHAR,                -- G, F, C, G/F, etc.
    height_inches     INTEGER,
    weight_lbs        INTEGER,
    hometown          VARCHAR,
    home_state        VARCHAR,
    home_country      VARCHAR,
    birth_year        INTEGER,
    created_at        TIMESTAMP DEFAULT now()
);

-- ─────────────────────────────────────────────
-- GAME / SCHEDULE TABLES
-- ─────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS games (
    -- GRAIN: one row per game (not per team per game)
    game_id           VARCHAR PRIMARY KEY,    -- '{season_id}_{date}_{team_a_id}_{team_b_id}'
    season_id         INTEGER NOT NULL REFERENCES seasons(season_id),
    game_date         DATE NOT NULL,
    day_of_season     INTEGER,                -- days since season start
    week_of_season    INTEGER,
    team_a_id         INTEGER NOT NULL REFERENCES teams(team_id),   -- "home" or winner
    team_b_id         INTEGER NOT NULL REFERENCES teams(team_id),   -- "away" or loser
    team_a_score      INTEGER,
    team_b_score      INTEGER,
    winner_id         INTEGER REFERENCES teams(team_id),
    location_type     VARCHAR CHECK (location_type IN ('home','away','neutral')),
    neutral_site      BOOLEAN DEFAULT FALSE,
    arena_name        VARCHAR,
    arena_city        VARCHAR,
    arena_state       VARCHAR,
    game_type         VARCHAR CHECK (game_type IN ('regular','conference_tourney','ncaa_tourney','nit','other')),
    overtime_periods  INTEGER DEFAULT 0,
    source_id         VARCHAR,                -- which source provided this record
    kaggle_game_id    VARCHAR,                -- cross-reference to Kaggle format
    sr_game_id        VARCHAR,                -- sports-reference box score ID
    created_at        TIMESTAMP DEFAULT now(),
    updated_at        TIMESTAMP DEFAULT now()
);

-- ─────────────────────────────────────────────
-- TEAM STATISTICS TABLES
-- ─────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS team_game_stats (
    -- GRAIN: one row per team per game
    tgs_id            VARCHAR PRIMARY KEY,    -- '{game_id}_{team_id}'
    game_id           VARCHAR NOT NULL REFERENCES games(game_id),
    team_id           INTEGER NOT NULL REFERENCES teams(team_id),
    season_id         INTEGER NOT NULL REFERENCES seasons(season_id),
    is_winner         BOOLEAN,
    score             INTEGER,
    opponent_score    INTEGER,
    location_type     VARCHAR CHECK (location_type IN ('home','away','neutral')),
    -- Basic counting stats
    fgm               INTEGER,   -- field goals made
    fga               INTEGER,   -- field goals attempted
    fg_pct            DOUBLE,
    fg3m              INTEGER,
    fg3a              INTEGER,
    fg3_pct           DOUBLE,
    ftm               INTEGER,
    fta               INTEGER,
    ft_pct            DOUBLE,
    oreb              INTEGER,   -- offensive rebounds
    dreb              INTEGER,   -- defensive rebounds
    treb              INTEGER,   -- total rebounds
    ast               INTEGER,
    stl               INTEGER,
    blk               INTEGER,
    tov               INTEGER,
    pf                INTEGER,   -- personal fouls
    -- Derived / advanced (may be NULL if not directly available)
    possessions       DOUBLE,    -- estimated possessions
    off_eff           DOUBLE,    -- points per 100 possessions
    def_eff           DOUBLE,    -- opponent points per 100 possessions (from opponent row)
    efg_pct           DOUBLE,    -- effective FG% = (FGM + 0.5*FG3M) / FGA
    tov_rate          DOUBLE,    -- TO per 100 possessions
    orb_rate          DOUBLE,    -- offensive rebound rate
    ft_rate           DOUBLE,    -- FTA/FGA
    pace              DOUBLE,
    source_id         VARCHAR,
    created_at        TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS team_season_stats (
    -- GRAIN: one row per team per season (aggregated)
    tss_id            VARCHAR PRIMARY KEY,    -- '{team_id}_{season_id}'
    team_id           INTEGER NOT NULL REFERENCES teams(team_id),
    season_id         INTEGER NOT NULL REFERENCES seasons(season_id),
    -- Record
    wins              INTEGER,
    losses            INTEGER,
    conf_wins         INTEGER,
    conf_losses        INTEGER,
    win_pct           DOUBLE,
    -- Basic per-game averages
    pts_pg            DOUBLE,
    opp_pts_pg        DOUBLE,
    pts_margin        DOUBLE,
    fgm_pg            DOUBLE,
    fga_pg            DOUBLE,
    fg_pct            DOUBLE,
    fg3m_pg           DOUBLE,
    fg3a_pg           DOUBLE,
    fg3_pct           DOUBLE,
    ftm_pg            DOUBLE,
    fta_pg            DOUBLE,
    ft_pct            DOUBLE,
    oreb_pg           DOUBLE,
    dreb_pg           DOUBLE,
    treb_pg           DOUBLE,
    ast_pg            DOUBLE,
    stl_pg            DOUBLE,
    blk_pg            DOUBLE,
    tov_pg            DOUBLE,
    pf_pg             DOUBLE,
    -- Advanced (Torvik/KenPom style)
    adj_off_eff       DOUBLE,    -- adjusted offensive efficiency
    adj_def_eff       DOUBLE,    -- adjusted defensive efficiency
    adj_net_eff       DOUBLE,    -- adj_off - adj_def
    raw_tempo         DOUBLE,    -- raw possessions per 40 min
    adj_tempo         DOUBLE,    -- adjusted tempo
    efg_pct           DOUBLE,
    opp_efg_pct       DOUBLE,
    tov_rate          DOUBLE,
    opp_tov_rate      DOUBLE,
    orb_rate          DOUBLE,
    opp_orb_rate      DOUBLE,   -- = team defensive rebound rate
    ft_rate           DOUBLE,   -- FTA/FGA
    opp_ft_rate       DOUBLE,
    sos               DOUBLE,    -- strength of schedule
    sos_rank          INTEGER,
    -- Ratings from external systems
    torvik_rank       INTEGER,
    torvik_rating     DOUBLE,
    net_rank          INTEGER,   -- NCAA NET
    ap_rank           INTEGER,   -- AP Poll (if ranked)
    -- Home/Away/Neutral splits
    home_wins         INTEGER,
    home_losses       INTEGER,
    away_wins         INTEGER,
    away_losses       INTEGER,
    neutral_wins      INTEGER,
    neutral_losses    INTEGER,
    -- Last N games form
    last5_wins        INTEGER,
    last10_wins       INTEGER,
    source_primary    VARCHAR,
    source_advanced   VARCHAR,
    created_at        TIMESTAMP DEFAULT now(),
    updated_at        TIMESTAMP DEFAULT now()
);

-- ─────────────────────────────────────────────
-- PLAYER STATISTICS TABLES
-- ─────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS player_season_stats (
    -- GRAIN: one row per player per season
    pss_id            VARCHAR PRIMARY KEY,    -- '{player_id}_{season_id}'
    player_id         VARCHAR NOT NULL REFERENCES players(player_id),
    team_id           INTEGER NOT NULL REFERENCES teams(team_id),
    season_id         INTEGER NOT NULL REFERENCES seasons(season_id),
    jersey_number     VARCHAR,
    year_eligibility  VARCHAR,                -- Fr, So, Jr, Sr, Gr
    games_played      INTEGER,
    games_started     INTEGER,
    minutes_pg        DOUBLE,
    pts_pg            DOUBLE,
    reb_pg            DOUBLE,
    ast_pg            DOUBLE,
    stl_pg            DOUBLE,
    blk_pg            DOUBLE,
    tov_pg            DOUBLE,
    fg_pct            DOUBLE,
    fg3_pct           DOUBLE,
    ft_pct            DOUBLE,
    fga_pg            DOUBLE,
    fg3a_pg           DOUBLE,
    fta_pg            DOUBLE,
    -- Advanced
    usage_rate        DOUBLE,    -- % of team possessions used
    per               DOUBLE,    -- player efficiency rating
    ts_pct            DOUBLE,    -- true shooting %
    bpm               DOUBLE,    -- box plus/minus (if available)
    win_shares        DOUBLE,
    obpm              DOUBLE,
    dbpm              DOUBLE,
    source_id         VARCHAR,
    created_at        TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS player_game_stats (
    -- GRAIN: one row per player per game
    pgs_id            VARCHAR PRIMARY KEY,    -- '{game_id}_{player_id}'
    game_id           VARCHAR NOT NULL REFERENCES games(game_id),
    player_id         VARCHAR NOT NULL REFERENCES players(player_id),
    team_id           INTEGER NOT NULL REFERENCES teams(team_id),
    season_id         INTEGER NOT NULL REFERENCES seasons(season_id),
    did_not_play      BOOLEAN DEFAULT FALSE,
    minutes           DOUBLE,
    pts               INTEGER,
    reb               INTEGER,
    ast               INTEGER,
    stl               INTEGER,
    blk               INTEGER,
    tov               INTEGER,
    pf                INTEGER,
    fgm               INTEGER,
    fga               INTEGER,
    fg3m              INTEGER,
    fg3a              INTEGER,
    ftm               INTEGER,
    fta               INTEGER,
    plus_minus        INTEGER,
    source_id         VARCHAR,
    created_at        TIMESTAMP DEFAULT now()
);

-- ─────────────────────────────────────────────
-- TOURNAMENT TABLES
-- ─────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS tournament_seeds (
    -- GRAIN: one row per team per tournament year
    seed_id           VARCHAR PRIMARY KEY,    -- '{season_id}_{team_id}'
    season_id         INTEGER NOT NULL REFERENCES seasons(season_id),
    team_id           INTEGER NOT NULL REFERENCES teams(team_id),
    seed_number       INTEGER NOT NULL,       -- 1–16
    region            VARCHAR,                -- East, West, South, Midwest; NULL for play-in
    playin_flag       BOOLEAN DEFAULT FALSE,
    kaggle_seed_str   VARCHAR,                -- raw Kaggle seed string e.g. 'W01'
    source_id         VARCHAR DEFAULT 'kaggle_march_madness',
    created_at        TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS tournament_results (
    -- GRAIN: one row per tournament game
    tr_id             VARCHAR PRIMARY KEY,    -- '{season_id}_{slot}' or game_id ref
    season_id         INTEGER NOT NULL REFERENCES seasons(season_id),
    game_id           VARCHAR REFERENCES games(game_id),
    tournament_round  INTEGER NOT NULL,       -- 0=play-in,1=R64,2=R32,3=S16,4=E8,5=F4,6=NCG
    round_label       VARCHAR,                -- 'Round of 64', 'Elite Eight', etc.
    region            VARCHAR,
    winner_id         INTEGER REFERENCES teams(team_id),
    loser_id          INTEGER REFERENCES teams(team_id),
    winner_score      INTEGER,
    loser_score       INTEGER,
    winner_seed       INTEGER,
    loser_seed        INTEGER,
    upset_flag        BOOLEAN,               -- winner seed > loser seed
    kaggle_slot       VARCHAR,               -- e.g. 'R1W1'
    source_id         VARCHAR DEFAULT 'kaggle_march_madness',
    created_at        TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS conference_tourney_results (
    -- GRAIN: one row per conference tournament game
    ctr_id            VARCHAR PRIMARY KEY,
    season_id         INTEGER NOT NULL REFERENCES seasons(season_id),
    conference_id     VARCHAR REFERENCES conferences(conference_id),
    game_date         DATE,
    winner_id         INTEGER REFERENCES teams(team_id),
    loser_id          INTEGER REFERENCES teams(team_id),
    winner_score      INTEGER,
    loser_score       INTEGER,
    is_championship   BOOLEAN DEFAULT FALSE,
    source_id         VARCHAR,
    created_at        TIMESTAMP DEFAULT now()
);

-- ─────────────────────────────────────────────
-- RANKINGS TABLE
-- ─────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS rankings_by_date (
    -- GRAIN: one row per team per ranking system per date snapshot
    rank_id           VARCHAR PRIMARY KEY,    -- '{system_id}_{team_id}_{rank_date}'
    team_id           INTEGER NOT NULL REFERENCES teams(team_id),
    season_id         INTEGER NOT NULL REFERENCES seasons(season_id),
    rank_date         DATE NOT NULL,
    ranking_system    VARCHAR NOT NULL,       -- 'kenpom','torvik','sagarin','NET','MOR','DOL',etc.
    rank_value        INTEGER,                -- ordinal rank (1=best)
    rating_value      DOUBLE,                 -- raw rating score if available
    source_id         VARCHAR,
    kaggle_system_name VARCHAR,               -- raw system name from Kaggle MasseyOrdinals
    created_at        TIMESTAMP DEFAULT now()
);

-- ─────────────────────────────────────────────
-- COACH TABLES
-- ─────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS coach_season (
    -- GRAIN: one row per coach per team per season
    cs_id             VARCHAR PRIMARY KEY,    -- '{coach_id}_{team_id}_{season_id}'
    coach_id          VARCHAR NOT NULL REFERENCES coaches(coach_id),
    team_id           INTEGER NOT NULL REFERENCES teams(team_id),
    season_id         INTEGER NOT NULL REFERENCES seasons(season_id),
    season_wins       INTEGER,
    season_losses     INTEGER,
    tournament_appearance BOOLEAN DEFAULT FALSE,
    source_id         VARCHAR,
    created_at        TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS coach_tournament_history (
    -- GRAIN: one row per coach per tournament year
    cth_id            VARCHAR PRIMARY KEY,    -- '{coach_id}_{season_id}'
    coach_id          VARCHAR NOT NULL REFERENCES coaches(coach_id),
    team_id           INTEGER NOT NULL REFERENCES teams(team_id),
    season_id         INTEGER NOT NULL REFERENCES seasons(season_id),
    seed              INTEGER,
    round_reached     INTEGER,               -- same scale as tournament_results.tournament_round
    round_label       VARCHAR,
    wins              INTEGER,
    losses            INTEGER,
    champion          BOOLEAN DEFAULT FALSE,
    runner_up         BOOLEAN DEFAULT FALSE,
    final_four        BOOLEAN DEFAULT FALSE,
    source_id         VARCHAR DEFAULT 'sports_reference_coaches',
    created_at        TIMESTAMP DEFAULT now()
);

-- ─────────────────────────────────────────────
-- INJURY / AVAILABILITY TABLE
-- ─────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS injury_status (
    -- GRAIN: one row per player per date (point-in-time status)
    injury_id         VARCHAR PRIMARY KEY,    -- '{player_id}_{status_date}'
    player_id         VARCHAR REFERENCES players(player_id),
    team_id           INTEGER REFERENCES teams(team_id),
    season_id         INTEGER REFERENCES seasons(season_id),
    status_date       DATE NOT NULL,
    status            VARCHAR NOT NULL,       -- 'out','questionable','day-to-day','available'
    injury_type       VARCHAR,                -- 'ankle','knee','illness', etc.
    games_missed      INTEGER,               -- games missed as of status_date
    notes             VARCHAR,
    source_id         VARCHAR,               -- 'espn','team_news', etc.
    source_url        VARCHAR,
    created_at        TIMESTAMP DEFAULT now()
);

-- ─────────────────────────────────────────────
-- AUDIT / PROVENANCE TABLE
-- ─────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS source_audit_log (
    -- GRAIN: one row per ingestion run per source
    audit_id          VARCHAR PRIMARY KEY,    -- UUID
    source_id         VARCHAR NOT NULL,
    ingest_timestamp  TIMESTAMP NOT NULL DEFAULT now(),
    target_table      VARCHAR NOT NULL,
    rows_inserted     INTEGER,
    rows_updated      INTEGER,
    rows_rejected     INTEGER,
    season_id         INTEGER,
    status            VARCHAR CHECK (status IN ('success','partial','failed')),
    error_message     VARCHAR,
    script_version    VARCHAR,
    run_id            VARCHAR,               -- pipeline run identifier
    created_at        TIMESTAMP DEFAULT now()
);

-- ─────────────────────────────────────────────
-- USEFUL VIEWS
-- ─────────────────────────────────────────────

CREATE OR REPLACE VIEW v_tournament_bracket AS
SELECT
    tr.season_id,
    s.season_label,
    tr.tournament_round,
    tr.round_label,
    tr.region,
    w.team_name    AS winner_name,
    tr.winner_seed,
    tr.winner_score,
    l.team_name    AS loser_name,
    tr.loser_seed,
    tr.loser_score,
    tr.upset_flag
FROM tournament_results tr
JOIN seasons s ON tr.season_id = s.season_id
JOIN teams w   ON tr.winner_id = w.team_id
JOIN teams l   ON tr.loser_id  = l.team_id;

CREATE OR REPLACE VIEW v_team_season_full AS
SELECT
    tss.*,
    t.team_name,
    t.team_slug,
    c.conference_name,
    s.season_label
FROM team_season_stats tss
JOIN teams t ON tss.team_id = t.team_id
JOIN seasons s ON tss.season_id = s.season_id
LEFT JOIN team_seasons ts ON tss.team_id = ts.team_id AND tss.season_id = ts.season_id
LEFT JOIN conferences c ON ts.conference_id = c.conference_id;

CREATE OR REPLACE VIEW v_seed_history AS
SELECT
    t.team_name,
    ts_seed.season_id,
    s.season_label,
    ts_seed.seed_number,
    ts_seed.region,
    tr_best.round_reached_max
FROM tournament_seeds ts_seed
JOIN teams t ON ts_seed.team_id = t.team_id
JOIN seasons s ON ts_seed.season_id = s.season_id
LEFT JOIN (
    SELECT winner_id AS team_id, season_id, MAX(tournament_round) AS round_reached_max
    FROM tournament_results GROUP BY 1, 2
) tr_best ON ts_seed.team_id = tr_best.team_id AND ts_seed.season_id = tr_best.season_id;

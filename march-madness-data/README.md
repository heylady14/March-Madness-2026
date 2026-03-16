# March Madness Data Pipeline

Analytics engineering system for NCAA Men's Basketball / March Madness prediction.

## Architecture

```
/march-madness-data
    /configs
        data_sources.yaml       ← Source registry with metadata for all scrapers
        team_name_mapping.csv   ← Canonical name resolution across all sources
    /schemas
        march_madness_schema.sql ← DuckDB schema (tables, views, constraints)
    /sources
        sports_reference_scraper.py  ← Team/game/player/coach data from SR
        kaggle_loader.py             ← Tournament history, seeds, Massey Ordinals
        bart_torvik_scraper.py       ← Adjusted efficiency, four factors, T-Rank
        injury_news_scraper.py       ← ESPN injury status (enrichment only)
    /pipelines
        generate_features.py    ← Derived metrics: eFG%, pace, efficiency, etc.
        data_quality_checks.py  ← Validation suite (14 checks)
    /data_raw/                  ← Cached raw CSVs and HTML (not committed to git)
    /data_processed/            ← DuckDB database output
    /logs/                      ← Pipeline run logs and quality check results
    /notebooks/                 ← EDA and modeling notebooks
    run_pipeline.py             ← Main orchestration script
    requirements.txt
```

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Set up Kaggle credentials
#    Place kaggle.json at ~/.kaggle/kaggle.json
#    OR: manually download CSVs from https://www.kaggle.com/competitions/march-machine-learning-mania-2025/data
#    and place them in data_raw/kaggle/

# 3. Run the full pipeline for current season
python run_pipeline.py --season 2025

# 4. Run with cached data only (no live scraping)
python run_pipeline.py --season 2025 --skip-scraping

# 5. Run specific stages only
python run_pipeline.py --season 2025 --stages normalize,stats,checks
```

## Source Stack (Recommended)

| Priority | Source | Use | Status |
|----------|--------|-----|--------|
| PRIMARY | Kaggle March Madness | Team IDs, tournament history, seeds, Massey Ordinals | ✅ Free |
| PRIMARY | Sports Reference CBB | Game logs, team stats, player stats, coaches | ✅ Free (scrape slowly) |
| PRIMARY | Bart Torvik | Adjusted efficiency, four factors, T-Rank | ✅ Free |
| SECONDARY | Massey Ratings | Current composite rankings, SOS | ✅ Free |
| ENRICHMENT | ESPN API (undocumented) | Injury status, roster availability | ⚠️ Unstable |
| OPTIONAL | KenPom | Adjusted metrics | 💰 Paywalled |

## Data Model

Core tables:
- `teams` — canonical program registry (Kaggle IDs as primary key)
- `seasons` — one row per season
- `games` — one row per game
- `team_game_stats` — one row per team per game
- `team_season_stats` — aggregated season stats + Torvik advanced metrics
- `player_season_stats` — player averages per season
- `tournament_seeds` — seed and region per team per year
- `tournament_results` — every tournament game 1985–present
- `rankings_by_date` — Massey Ordinals (30+ systems) by day
- `coach_tournament_history` — career tournament records per coach
- `injury_status` — point-in-time player availability
- `source_audit_log` — ingestion provenance tracking

## Entity Resolution

Team name normalization is handled by `configs/team_name_mapping.csv`.
The Kaggle `team_id` (integer) is the canonical key across all tables.
Sports Reference slugs are mapped in the `teams.team_slug` column.

## Minimum Viable Dataset (1–2 days)

**Must-have:**
1. Kaggle March Madness CSVs (download in minutes)
2. Torvik T-Rank ratings (JSON endpoint, ~10 min per season)

**Nice-to-have:**
3. Sports Reference team season stats + game logs
4. Massey Ordinals from Kaggle (already included in dataset)

**Skip for MVP:**
- Player game logs (time-consuming scrape)
- Injury data (unstable source)
- Coach tournament history (can approximate from team results)

## Legal Notes

- Sports Reference: Permitted for personal/research use. Throttle to 3–5s between requests.
- Kaggle: Dataset is redistributed under competition rules. Do not redistribute raw CSVs.
- Bart Torvik: Public website; scrape respectfully.
- ESPN API: Undocumented; no official terms. Use at your own risk. Do not hammer endpoints.
- All scraped data is for personal research/modeling only.

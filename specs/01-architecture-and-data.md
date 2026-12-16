# Architecture and Data

## Stack
Python, Streamlit, pandas, Altair, SQLite, apify-client, yfinance, anthropic, python-dotenv, pytest.

## Layout
| Path | Role |
|---|---|
| `app.py` | Streamlit entry point and navigation |
| `stocktracker/config.py` | Paths, `.env` settings, India time |
| `stocktracker/handles.py`, `sources.py` | `handles.md`; source registry (only `x` today) |
| `stocktracker/setup_symbols.py` | Build `data/nse_symbols.json`; `--classify` adds `isin`, `cap` (AMFI list, matched by ISIN then symbol), `sector` and `industry` (Yahoo Finance). Rebuilds keep them |
| `stocktracker/storage/` | All persisted data: `schema`, `base`, `handles`, `tweets`, `prices`, `analysis`, `raw` |
| `stocktracker/fetching/` | `apify` (queries, Actor calls, normalisation, threads, coverage), `fetcher` (orchestration, CLI), `daily` (handles due, gaps, retries), `jobs` (background fetches) |
| `stocktracker/market/` | `symbols` (matching), `prices` (Yahoo closes, trading calendar), `board_prices` (Stock Board prices, screener links) |
| `stocktracker/analysis/` | `leaderboard`, `backtest` (calls, returns, scorecards), `evaluation` (approval hint, onboarding stage) |
| `stocktracker/stock_agent/` | `indicators`, `fundamentals` (Yahoo), `agent` (collect, compute, judge), `llm/` (model providers) |
| `ui/` | Pages and views; `ui/tables/` read-only tables |
| `tests/` | `python -m pytest -q` |
| `data/` | `tracker.db`, `nse_symbols.json`, `raw/`, `backups/` |

Flow: Apify -> `fetching` -> `storage` -> `analysis` / `market` -> UI. Viewing code never calls Apify.

## Configuration (`.env`; see `.env.example`)
| Key | Default | Meaning |
|---|---|---|
| `APIFY_TOKEN` | empty | Empty disables fetching |
| `APIFY_ACTOR_ID` | `kaitoeasyapi/twitter-x-data-tweet-scraper-pay-per-result-cheapest` | Tweet-search Actor |
| `APIFY_MAX_ITEMS` | 500 (min 20) | Cap per run |
| `APIFY_PLAN_ITEM_CAP` | 50 (0 = none) | Where the plan silently stops a run |
| `APIFY_FETCH_THREAD_PARENTS` | on | Look up missing thread parts (not listed in `.env.example`) |
| `DEFAULT_LOOKBACK_DAYS` | 7 | Stock Board and fetch default |
| `EVAL_HORIZON_DAYS`, `EVAL_MIN_CALLS`, `EVAL_MIN_WIN_RATE`, `EVAL_MIN_AVG_RETURN` | 30, 30, 50, 0 | Approval hint |
| `YOUTUBE_LOOKBACK_DAYS` | 7 | YouTube fetch and board default ([08](08-youtube.md)) |
| `YOUTUBE_PAUSE_SCALE` | 1 (min 0.25) | Multiplies the pauses between YouTube requests and channels |
| `HISTORY_LOOKBACK_DAYS` | 365 | Backtest fetch depth |
| `HISTORY_MAX_TWEETS_PER_HANDLE` | 300 | Backtest credit guard |
| `BACKTEST_HORIZONS` | 7,14,30,90,180,365 | Return horizons (days) |
| `DAILY_FETCH_GAP_MINUTES` | 3 (1-30) | Wait between handles in the daily fetch |
| `ANALYSIS_PROVIDER`, `ANALYSIS_MODEL`, `ANTHROPIC_API_KEY` | `claude_code`, empty, empty | Stock analysis ([07](07-stock-analysis.md)); the key only for the `claude` route |

## SQLite: `data/tracker.db` (WAL mode)
| Table | Content |
|---|---|
| `handles` | id, source, handle (case-insensitive unique per source), active, status, added/removed, dashboard coverage |
| `handle_decisions` | Each approve / pause / reject with hint, metrics and note |
| `tweets`, `comment_ids`, `fetch_runs` | Dashboard scope |
| `bt_tweets`, `bt_comment_ids`, `bt_coverage`, `bt_fetch_runs` | Backtest scope |
| `prices`, `price_fetches` | Cached daily closes and fetched ranges |
| `board_stocks` | Each board stock's first-mention and when-added date and price |
| `master_stocks` | Each Master Board stock once: the day it became common (later of its first X mention and first video), entry price, when recorded, handles / channels / rank then. Returns are not stored: read from `prices` |
| `stock_analysis` | Saved analyses: figures sent, answer, model, tokens, cost |
| `meta` | Data version and timestamps |
| `yt_*` | YouTube channels, videos, captions, analyses ([08](08-youtube.md)) |

- `store.backtest()` returns the backtest view; handles and prices are shared.
- `save_tweets` replaces the whole set for its scope; callers pass the full set.
- Removing a handle marks it inactive. Its id and tweets are kept.
- Handles, tweets, comment ids and coverage are limited to one source (`store.for_source`). Tweet ids are assumed unique across sources; fetch logs are not split by source yet.

## What is stored, and what is not
- Raw Actor output: `data/raw/` (Stock Board) and `data/raw/backtest/` (analysis), deleted after 7 days (after each fetch, and when the app is used).
- Not stored: the leaderboard (Download JSON is built on click) and any demo data.
- `data/backups/`: copies made before earlier upgrades and the old JSON store. Nothing reads them. A database copy from before 7 Dec 2026 needs the code in `before-restructure.zip`.

## Adding a source
Add an entry to `sources.SOURCES` (list file, parser, profile URL) and write its fetcher; `stocktracker/fetching/` is X-specific. Page titles saying "XSource" and "tweets" would need generalising.

## Post record
`id, handle, text, created_at (ISO UTC), url, source, kind (post|thread_reply), thread_id, in_reply_to_id, parent_missing`

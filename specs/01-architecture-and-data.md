# Architecture and Data

## Stack
Python, Streamlit, pandas, Altair, SQLite, apify-client, yfinance, python-dotenv, pytest.

## Modules
| Module | Role |
|---|---|
| `app.py` | Streamlit entry point and navigation |
| `fetcher.py` | Fetch orchestration and CLI |
| `apify_fetcher.py` | Queries, Actor calls, normalisation, threads, coverage |
| `tracker.py` | Handles, symbol matching, aggregation, demo data (no network) |
| `backtest.py` | Calls, prices, returns, scorecards |
| `storage.py` | All persisted data |
| `setup_symbols.py` | One-time build of `nse_symbols.json` |
| `ui/` | Pages |

Flow: Apify -> `fetcher` -> `storage` -> `tracker` / `backtest` -> UI.

## Configuration (`.env`; see `.env.example`)
| Key | Default | Meaning |
|---|---|---|
| `APIFY_TOKEN` | empty | Empty disables fetching |
| `APIFY_ACTOR_ID` | `kaitoeasyapi/twitter-x-data-tweet-scraper-pay-per-result-cheapest` | Tweet-search Actor |
| `APIFY_MAX_ITEMS` | 500 (min 20) | Cap per run |
| `APIFY_PLAN_ITEM_CAP` | 50 (0 = none) | Where the plan silently stops a run |
| `APIFY_FETCH_THREAD_PARENTS` | on | Look up missing thread parts (not listed in `.env.example`) |
| `DEFAULT_LOOKBACK_DAYS` | 7 | Dashboard and fetch default |
| `HISTORY_LOOKBACK_DAYS` | 365 | Backtest fetch depth |
| `HISTORY_MAX_TWEETS_PER_HANDLE` | 300 | Backtest credit guard |
| `BACKTEST_HORIZONS` | 7,14,30,90,180,365 | Return horizons (days) |

## SQLite: `data/tracker.db` (WAL mode)
| Table | Content |
|---|---|
| `handles` | id, handle (case-insensitive unique), active, added/removed, dashboard coverage |
| `tweets`, `comment_ids`, `fetch_runs` | Dashboard scope |
| `bt_tweets`, `bt_comment_ids`, `bt_coverage`, `bt_fetch_runs` | Backtest scope |
| `snapshot_posts` | Frozen demo dataset |
| `prices`, `price_fetches` | Cached daily closes and fetched ranges |
| `meta` | Data version, timestamps, snapshot info, last summary |

- `store.backtest()` returns the backtest view; handles, prices, snapshot and summary are shared.
- `save_tweets` replaces the whole set for its scope; callers pass the full set. `stored_at` is therefore the last save time, not first seen.
- Removing a handle marks it inactive. Its id and tweets are kept.
- Raw Actor output: `data/apify_raw_*.json`, backtest in `data/backtest_raw/`.
- The legacy JSON store is imported into SQLite once.

## Post record
`id, handle, text, created_at (ISO UTC), url, source, kind (post|thread_reply), thread_id, in_reply_to_id, parent_missing`

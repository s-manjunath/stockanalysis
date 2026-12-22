# Fetching

## CLI
`python -m stocktracker.fetching.fetcher status | fetch | backtest | rebuild`. `fetch` and `backtest` accept `--days`, `--handles` and `--dry-run`. Without `--dry-run` they spend credits with no confirmation prompt.

## Queries
`from:<handle> since:<day> until:<day> -filter:retweets` (`until` is exclusive).

| Kind | When | Range |
|---|---|---|
| `window` | Handle never fetched | Whole lookback |
| `new` | Fetched before | Day before last fetch to now |
| `backfill` | Window starts before stored data | Only the older days |

## Coverage (`since`, `fetched_at` per handle, per scope)
- Means every tweet from `since` up to `fetched_at` is stored, as one contiguous range.
- `complete`: the whole queried range is counted.
- `partial` (item cap hit, or range wider than 35 days): counted only from the oldest returned tweet.
- A run whose tweets can't be read, or all fall outside the queried dates, fails and counts nothing (a changed Actor must not look like a quiet period).

## Posts, threads, comments
- Original post: kept. Author replying to own post: kept as `thread_reply`.
- Reply to someone else, and anything under it: dropped; only the id is remembered.
- Pure retweets are dropped; quote tweets are kept.
- Missing earlier thread parts can be looked up by id (up to 3 rounds).

## Dashboard fetch
- One Actor run per handle and date range.
- Tweets are de-duplicated by id; the newer copy wins.
- Saved after every run. A failed run is recorded and the rest continue.

## Backtest fetch
- Goes back newest first in 30-day slices (a wide X search can silently return only recent weeks).
- Per handle, stops when the window is stored, the tweet cap or run limit is reached, a run fails, or no older days are gained.
- Quiet months do not stop it. Days already stored are not fetched again.

## Usage limit
A run can report success with 0 items when the plan limit is hit. A status message matching the limit pattern raises `PlanLimitError`: the fetch stops, marks nothing further as fetched, and reports skipped handles.

## Busy queue
A status message saying the search queue is "at capacity" raises `BusyError`, a normal failed run (it also says "0 items billed" but is not a usage limit).

## Daily fetch (`fetching/daily.py`)
- Started by a button, or by the scheduler (below).
- Takes approved handles not yet fetched today (IST) and fetches them one at a time, since the previous fetch, with a gap between handles. Each handle is saved and logged as its own run.
- Busy queue: wait 5 minutes and retry the handle, twice. Usage limit: stop the whole run. Other errors: go on to the next handle.
- Two fetches into the same tables never overlap (a lock in `run_fetch`).

## Cost
Estimate only: USD 0.14 per 1,000 tweets. Minimum 20 items per run.

## Offline maintenance
- `rebuild`: re-classify the saved raw files (Stock Board, last 7 days) and add or update those tweets; others stay. Credits only with `--fill-threads`.

## Stock Board fetch: since the previous fetch
Used by Data Procurement and `fetcher fetch`. Replaces the window and backfill ranges above for handles fetched before; the history fetch is unchanged.
- From the previous fetch day (UTC) to today, one run per handle, 30 days at a time for longer gaps. No backfill, no lookback limit.
- A run cut short is followed by another for the older part, until a returned tweet is at or before the previous fetch time. At most 10 runs per handle per click.
- The previous-fetch mark moves only when that gap is closed; otherwise tweets are kept and the next fetch covers the gap again.
- A never-fetched handle gets the last N days.

## Scheduled fetch (`stocktracker/scheduler.py`)
- `python -m stocktracker.scheduler run [--slot morning|evening] [--dry-run]` and `status`.
- Windows Task Scheduler runs it once a day, at 8:00 AM (computer time) from the **main** checkout, installed by `scripts/install_schedule.ps1` (`-Remove` deletes the task; installing also deletes the old 9:00 PM "StockTracker Evening" task). A missed run starts when the PC is next on.
- Tweets: every approved handle (not only those unfetched today) since its previous fetch, through `daily.run`. Then YouTube: every channel, through `youtube.fetch.run_fetch`. One part failing does not skip the other.
- Spends Apify credits on every run. Exit code 0 ok, 1 a problem (limit, block, error), 2 skipped because another scheduled run holds `data/scheduler.lock`. The lock holds the run's process id and stays valid while that process lives, even if the PC slept and the run sat in a wait for hours; it is dropped only when the process is gone (or the id is on a lock over 24 hours old, a reused id, or the file is unreadable and over 6 hours old). A run removes the lock on exit only if it is still its own. The lock does not see a fetch started from the app, which has its own lock.
- Log: `data/logs/scheduler.log`.

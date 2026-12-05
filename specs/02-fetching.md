# Fetching

## CLI
`python fetcher.py status | fetch | backtest | rebuild | snapshot`. `fetch` and `backtest` accept `--days`, `--handles` and `--dry-run`. Without `--dry-run` they spend credits with no confirmation prompt.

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
- `unknown` (no results in a multi-handle run that may be cut short): unchanged.

## Posts, threads, comments
- Original post: kept. Author replying to own post: kept as `thread_reply`.
- Reply to someone else, and anything under it: dropped; only the id is remembered.
- Pure retweets are dropped; quote tweets are kept.
- Missing earlier thread parts can be looked up by id (up to 3 rounds).

## Dashboard fetch
- Default is one Actor run per handle and date range; `--batched` uses one run.
- Tweets are de-duplicated by id; the newer copy wins.
- Saved after every run. A failed run is recorded and the rest continue.

## Backtest fetch
- Goes back newest first in 30-day slices (a wide X search can silently return only recent weeks).
- Per handle, stops when the window is stored, the tweet cap or run limit is reached, a run fails, or no older days are gained.
- Quiet months do not stop it. Days already stored are not fetched again.

## Usage limit
A run can report success with 0 items when the plan limit is hit. A status message matching the limit pattern raises `PlanLimitError`: the fetch stops, marks nothing further as fetched, and reports skipped handles.

## Cost
Estimate only: USD 0.14 per 1,000 tweets. Minimum 20 items per search term.

## Offline maintenance
- `rebuild`: re-classify saved raw files (dashboard scope); credits only with `--fill-threads`.
- `snapshot`: freeze stored tweets as the demo dataset.

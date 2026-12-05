# Mentions and Leaderboard

## Handles
One per line in `handles.md`: x.com or twitter.com URL, `@user`, or `user`, with optional list bullet. Headings, quotes and prose are ignored; duplicates are dropped case-insensitively.

## Symbol extraction
Symbols must exist in `nse_symbols.json`. Matched by:
1. `$TICKER` or `#TICKER`
2. Bare uppercase ticker
3. Multi-word company alias, case-insensitive (matched span is masked so shorter aliases don't also match)
4. Single-word alias of 3+ characters, exact case

Trading jargon (IPO, RSI, NIFTY, BUY and similar) is excluded.

## Aggregation
- Window: `now - days <= created_at <= now`.
- Comments and untracked handles are excluded.
- A thread is one mention unit; a stock named in several parts counts once.
- Sort: unique handles, then total mentions, then latest post (all descending), then symbol.

## Summary output
Window, dataset, freshness, handles without data, counts and `leaderboard[]` (`rank, symbol, company, unique_handles, total_mentions, quoting_handles, latest_post_at, posts[]`). Saved to storage and downloadable as JSON.

## Datasets
- **Fetched:** stored tweets with real dates.
- **Demo:** the snapshot shifted so it looks recent, plus generated posts for handles it doesn't cover.
- Default is fetched when any tweets exist.

CLI: `python tracker.py [days] [--demo]`

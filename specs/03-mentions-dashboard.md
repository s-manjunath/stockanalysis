# Mentions and Leaderboard

## Handles
One per line in `handles.md`: x.com or twitter.com URL, `@user`, or `user`, with optional list bullet. Headings, quotes and prose are ignored; duplicates are dropped case-insensitively.

## Symbol extraction
Symbols must exist in `data/nse_symbols.json`. Matched by:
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
- A mention is bullish if any of its in-window parts has a bullish or actionable word (same word list as the back test; negation is not detected; the words are not tied to a particular stock).
- "Bullish only" counts and ranks bullish mentions alone; posts scanned is unchanged.

## Summary output
Window, freshness, handles without data, counts and `leaderboard[]` (`rank, symbol, company, unique_handles, total_mentions, bullish_mentions, quoting_handles, latest_post_at, posts[]`). Downloadable as JSON; not saved.

## Prices (`market/board_prices.py`)
- Updated when the Stock Board is opened, from Yahoo Finance (no Apify). A symbol is downloaded at most once after each close (4 PM IST on weekdays; holidays not known).
- Every stock an approved handle has mentioned in stored Stock Board tweets is recorded in `board_stocks` and stays tracked after it leaves the board.
- First-mention price: close on the IST day of the earliest post naming it, or the next session (same rule as the back test). It moves only if an earlier post is later fetched.
- When-added price: latest close available when the stock was first recorded; filled later if the download failed then.
- Recorded prices are not rewritten. The board shows the series value on the same day (adjusted for splits and dividends) and the change to the latest close.
- Daily closes in `prices` are the time series for later analysis.
- Symbol and company link to `https://www.screener.in/company/<SYMBOL>/`.

## Onboarding and approval
1. Add the handle to `handles.md`; it appears as `pending`.
2. Fetch its past year (XSource Analysis > Onboarding; spends credits).
3. Review its record and approve, reject or pause (manual, logged).

- Stage for pending handles: Awaiting data, Partial history (not back the full `HISTORY_LOOKBACK_DAYS`), Ready for review.
- Hint, over completed calls at the evaluation horizon: Not enough data (fewer than the minimum calls), Meets bar (win rate at least the minimum and average return above the minimum), otherwise Below bar. It never changes a status.
- Only approved handles are aggregated on the Stock Board and fetched by the recent-tweet fetch (UI and CLI). Other handles' tweets are kept.
- Removing and re-adding a handle keeps its status.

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
- Updated when the Stock Board is opened, from Yahoo Finance (no Apify), but only when the stored data or the last close changed since the last update, or on Refresh view: the page saves a note (`meta` key `mark_prices_<board>`) of what the last successful update covered, so a new browser session skips it. A failed update saves no note and is tried again. A symbol is downloaded at most once after each close (4 PM IST on weekdays; holidays not known).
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

## Creator type (added on branch x-content-analysis; YouTube channels added on x-n-youtube-content-analysis)
Each handle gets a creator type stored in `handles` (`creator_type`, `creator_confidence`, `creator_scores`, `creator_analysed_at`). It is worked out free, from every stored tweet (board and analysis tweets, each id once), by `stocktracker/analysis/creator_type.py`: each cue family (momentum/swing, intraday/options, long-term, educator, news/macro) scores the share of the handle's tweets that match it. The top family names the type; a close runner-up gives "Mixed", a weak top gives "Unclear", under 10 tweets gives "Too few tweets". Run `python -m stocktracker.analysis.creator_type [--dry-run]`. Shown in Tables > X Handles. No model is called. `BaseStore` adds the columns to an older database on open.

## Sectors, industries and themes (added on branch x-content-analysis)
`stocktracker/analysis/topics.py` reads every stored tweet (board and analysis tweets, each id once) and writes `tweet_topics` (tweet, handle, time, kind sector / industry / theme, label, via symbol / keyword, stock). A named stock adds its sector and industry from `data/nse_symbols.json`; a tweet naming more than 8 stocks adds none (a list says nothing about one sector). Themes come from the keyword patterns in `stocktracker/analysis/themes.py`, which can be edited. The table is derived and rebuilt in full: `python -m stocktracker.analysis.topics [--dry-run]`. Free; no model, no network.

YouTube channels get the same four columns in `yt_channels` and the same cue families, judged on each video's title, description and captions: a video matches a family when it has at least 3 cue hits and at least 3 per 1000 words, and a channel's score is the share of its videos that match (under 3 videos gives "Too few posts"; the top family must reach 15%). Run `python -m stocktracker.analysis.creator_type [--source x|youtube|all] [--dry-run]`. Shown in Tables > YouTube Channels. Free; no model.
`tweet_topics.bullish` is 1 when the tweet has a bullish or actionable word; the Sector and Themes page can limit the counts to those.
For a board stock, **themes** are the themes of the tweets (thread parts included) and videos that name it in the window, most discussed theme first; **sector buzz** is the number of unique tweets / videos discussing its sector in the window, and **theme buzz** the same for its most discussed theme (`stocktracker/analysis/stock_topics.py`). The sector rank and theme rank behind the "Hot sector" / "Hot theme" filters are the positions in the window's sector and theme lists.

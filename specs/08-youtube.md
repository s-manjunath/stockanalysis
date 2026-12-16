# YouTube

Recent videos of chosen channels: what was said, classified and summarised, and the stocks ranked on their own board. There is no approval step. Nothing is shared with the X data except the price tables; the Master Board only reads both boards.

```
youtube.md -> Fetch (yt-dlp, free): new videos + captions
           -> Analyse (model, after a usage warning): summary, key points, categories, stocks
           -> YouTube Board and YouTube Videos pages (stored data only)
```

## Code
| File | Does |
|---|---|
| `youtube.md` | Channel list, one link or `@name` per line. A removed channel is marked inactive; its videos are kept but not shown |
| `stocktracker/youtube/source.py` | The only code that uses yt-dlp. Needs `yt-dlp` and Deno |
| `stocktracker/youtube/fetch.py`, `jobs.py` | Fetch and the background job (one at a time, fetch or analysis) |
| `stocktracker/youtube/analyse.py` | The only code that calls a model for videos |
| `stocktracker/youtube/board.py` | Ranking and prices |
| `stocktracker/storage/youtube.py` | Tables |

## Fetch
- Reads the newest 40 entries of each channel's Videos and Live tabs; a tab ends after 3 older videos in a row. Shorts, and streams still live or upcoming, are skipped.
- Look back `YOUTUBE_LOOKBACK_DAYS` (default 7); 1-30 on the page.
- Captions: the creator's own English or Hindi, else YouTube's captions in the spoken language. Auto-translated captions are never used. No video or audio is downloaded.
- A stored video with captions is not asked for again. One without (`no_captions`, `error`) is retried while still inside the window.
- Random pauses so YouTube does not block this computer: 3-6 s after every request (channel listing, video, captions) and 20-40 s before each channel after the first. `YOUTUBE_PAUSE_SCALE` multiplies both (default 1, minimum 0.25). **Stop** ends a pause at once. A full first fetch of 10 channels takes about 12-15 minutes.
- Members-only videos have nothing to read: they are not counted as errors, and a channel ends after 3 in a row with a note saying so. A failed request is followed by a pause like any other.
- A YouTube rate limit or bot check stops the whole fetch; wait about an hour before trying again.
- Commands:

```powershell
python -m stocktracker.youtube.fetch status
```
```powershell
python -m stocktracker.youtube.fetch fetch --dry-run
```
```powershell
python -m stocktracker.youtube.fetch fetch --days 7
```

## Analysis
- One call per video through the provider of [07](07-stock-analysis.md) (`ANALYSIS_PROVIDER`), with the title, channel, date, description and captions in 30-second lines.
- At most 20 videos per run, behind a usage warning and confirmation. A run stops after 2 failures in a row. **Analyse again** keeps the earlier analysis and shows the newest.
- Captions over 200,000 characters are `too_long` and never cut.
- The answer is in English: main category and all categories, summary, key points with timestamps, and stocks with type, action, horizon, entry, target, stop loss, reason and quote.
- Video categories: stock recommendation, momentum stocks, trading strategy, investment strategy, market outlook, sector theme, results and news, IPO, education, other.
- Stock types: recommendation, momentum, analysis, news, passing. Actions: buy, sell, hold, avoid, watch, none (buy and the rest only when the speaker says so).
- A symbol must exist in `nse_symbols.json`: the model's symbol, then the company name. Otherwise it is kept as said and listed as not matched.

## Board
- Counts `recommendation`, `momentum` and `analysis`; one video counts a stock once. Ranked by unique channels, then videos, then newest.
- **Buy calls only** counts only videos that said to buy.
- Each stock carries the categories of the videos it appeared in, most frequent first; the **Video category** filter keeps stocks that appeared in a video of that category. A video's category describes the video, not the stock; the stock's own type is in the video's stock table.
- Price columns as on the Stock Board, kept separately (`board_stocks.source = 'youtube'`).

## Tables
| Table | Content |
|---|---|
| `yt_channels` | handle, channel id, title, url, active, added / removed / last fetched |
| `yt_videos` | video id (key), channel, title, description, published, duration, kind, transcript status and note |
| `yt_transcripts` | language, manual or auto, `[[second, text], ...]` |
| `yt_analyses` | one row per run: categories, summary, full answer, model, tokens, cost |
| `yt_points` | an analysis's key points: category, text, second |
| `yt_stock_calls` | an analysis's stocks: symbol (may be empty), name as said, type, action, horizon, levels, reason, quote, second |
| `yt_fetch_runs` | fetch log |

## Limits
- Auto captions can mishear names and numbers; check the video before acting.
- Charts and on-screen text are not seen.
- Videos in other languages are marked `unsupported_language`.

Ideas set aside are in [09-later.md](09-later.md).

## Channel type and topics (added on x-n-youtube-content-analysis)
Free analyses over stored videos (title, description, captions; no model, no network):
- **Creator type** per channel: `yt_channels.creator_type / creator_confidence / creator_scores / creator_analysed_at` (added to an older database on open). See `specs/03-mentions-dashboard.md`.
- **Topics** per video: `yt_video_topics` (video, channel, published, kind sector / industry / theme, label, via symbol / keyword, stock), rebuilt in full by `python -m stocktracker.analysis.topics [--source x|youtube|all] [--dry-run]`. A stock adds its sector and industry only when the video names it in at least 2 places (the text is cut into 400-character pieces and the pieces naming it are counted), and only the 8 most named stocks are used. A theme needs at least 3 keyword hits. Videos without captions are read on title and description alone. English captions only.
- **Bullish flag:** each topic row carries `bullish` (also on `tweet_topics`, added to an older database on open; rebuild topics after). A tweet is bullish when it has a word from the Stock Board's bullish list (`leaderboard.is_bullish`). A video is bullish when that list's words appear at least 5 times and at least 4 per 1000 words in its title, description and captions. Free; the model's buy calls are not used.

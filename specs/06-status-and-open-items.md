# Status and Open Items (7 Dec 2026)

## Tests
126 passed (`python -m pytest -q`).

## Analysis history (read from the database, 7 Dec 2026)
| Handle | Stored tweets | Stored back to |
|---|---|---|
| thebigbulldeals | 1597 | 3 Jan 2026 |
| SWINGSTOCKSWALA | 437 | 23 Nov 2026 |
| Abhi4Research | 422 | 5 Dec 2025 |
| mystockedge | 193 | 12 Nov 2026 |

The other six handles have none. Last history fetch: 5 Dec 2026.

## Known limitations
- A mention is treated as a buy call, including sell, avoid or news tweets.
- The bullish filter does not understand negation.
- With a 1-year lookback, 1Y results stay pending.
- Small samples (under about 30 scored calls) say little about a handle.
- The git repository is local only (no remote).
- About 360 stocks have no sector or industry (Yahoo rate limit); run `python -m stocktracker.setup_symbols --classify` again.

## Approval state
All 10 handles are approved.

## Possible next work (not agreed)
- Fetch the missing and partial analysis histories.
- Classify buy, sell and neutral intent.
- Add `APIFY_FETCH_THREAD_PARENTS` to `.env.example`.

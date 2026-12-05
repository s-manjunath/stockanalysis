# Status and Open Items (5 Dec 2026)

## Tests
70 passed (`python -m pytest -q`).

## Backtest data
As reported in the earlier session "Indian Stock Mentions Tracker MVP"; not re-checked against the database.

| Handle | Stored tweets | State |
|---|---|---|
| Abhi4Research | 422 | Complete, 7 Dec 2025 to 5 Dec 2026 |
| SWINGSTOCKSWALA | 437 | Partial; coverage marked back to 23 Nov 2026 |
| mystockedge | 193 | Partial; coverage marked back to 12 Nov 2026 |

The Apify Free plan fair-use limit stopped that backfill. A re-run for the two partial handles was proposed (at most about USD 0.28) and, as far as the transcript shows, not run.

## Known limitations
- A mention is treated as a buy call, including sell, avoid or news tweets.
- The bullish filter does not understand negation.
- With a 1-year lookback, 1Y results stay pending.
- Small samples (under about 30 scored calls) say little about a handle.
- The git repository is local only (no remote).

## Possible next work (not agreed)
- Finish the two partial backfills.
- Classify buy, sell and neutral intent.
- Add `APIFY_FETCH_THREAD_PARENTS` to `.env.example`.

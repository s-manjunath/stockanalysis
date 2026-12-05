# Backtest and Track Record

## Calls
- Every stock mention by a tracked handle is a call, treated as a buy.
- Same handle and stock within 7 days of the call: a follow-up, not a new call.
- Optional filter: only tweets with bullish or actionable words (word match; negation is not detected).

## Prices
- yfinance, `<SYMBOL>.NS`, split and bonus adjusted daily closes, cached in SQLite.
- Re-downloaded when the cache does not reach back far enough, or is behind today and older than 12 hours, or on Refresh.
- A download error is reported and the cache is used.

## Entry and returns
- Tweet day is the IST calendar day.
- Entry: that day's close, else the next session within 7 days.
- Horizon: close on the first session on or after entry + N days, searching 5 days forward.
- Return: `(exit - entry) / entry * 100`. No brokerage, tax or stop-loss.
- Status: `ok`, `pending` (not reached or close not out), `no_data`.

## Scorecard (per handle, per horizon; completed calls only)
Calls, win rate (share with return > 0), average, median, best, worst, pending.
- Short run: mean of the average returns of horizons up to 30 days. Long run: the same for longer ones.
- Edge: whichever of the two is higher.

## Datasets
- **Fetched:** backtest tables only.
- **Demo history:** generated tweets, real prices; never stored.

CLI: `python backtest.py [--handle NAME] [--days 365] [--demo] [--bullish] [--horizons 7,14,30]`

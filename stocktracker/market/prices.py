"""NSE daily closes: Yahoo Finance downloads, the cache and trading-calendar lookups."""
from __future__ import annotations

import bisect
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Iterable

from stocktracker import config

ENTRY_SEARCH_DAYS = 7     # tweet on a long holiday / suspension: give up after a week
FORWARD_SEARCH_DAYS = 5   # target on a weekend/holiday: next session within 5 days
PRICE_LEAD_DAYS = 7       # download a little before the first tweet
PRICE_STALE_HOURS = 12    # re-download a symbol's prices after this long


class Closes:
    """A symbol's daily closes; the dates present are its trading calendar."""

    def __init__(self, closes: dict[str, float]):
        items = sorted((date.fromisoformat(d), float(c)) for d, c in closes.items())
        self.dates = [d for d, _ in items]
        self.values = [c for _, c in items]

    def on_or_after(self, day: date, within_days: int) -> tuple[date, float] | None:
        i = bisect.bisect_left(self.dates, day)
        if i < len(self.dates) and self.dates[i] <= day + timedelta(days=within_days):
            return self.dates[i], self.values[i]
        return None

    @property
    def last(self) -> date | None:
        return self.dates[-1] if self.dates else None


def entry_point(closes: Closes, tweet_day: date, today: date) -> tuple[str, date | None, float | None]:
    """Entry = close of the tweet's day if NSE traded that day, else the next session's.

    Returns (status, date, price); status is "ok", "pending" (the session hasn't
    closed / isn't in the data yet) or "no_data".
    """
    hit = closes.on_or_after(tweet_day, ENTRY_SEARCH_DAYS)
    if hit and hit[0] <= today:
        return "ok", hit[0], hit[1]
    recent = (today - tweet_day).days <= ENTRY_SEARCH_DAYS
    if closes.last is not None and closes.last < tweet_day and recent:
        return "pending", None, None  # no session closed since the tweet yet
    return "no_data", None, None


def forward_point(closes: Closes, entry_day: date, offset_days: int,
                  today: date) -> tuple[str, date | None, float | None]:
    """Close on the first session on/after entry + offset (searching 5 days forward).

    "pending" if that date hasn't come yet (or its close isn't in the data yet).
    """
    target = entry_day + timedelta(days=offset_days)
    if target > today:
        return "pending", None, None
    hit = closes.on_or_after(target, FORWARD_SEARCH_DAYS)
    if hit and hit[0] <= today:
        return "ok", hit[0], hit[1]
    if target + timedelta(days=FORWARD_SEARCH_DAYS) >= today:
        return "pending", None, None  # sessions after the target may not have closed yet
    return "no_data", None, None


def pct_return(entry: float, exit_: float) -> float:
    return (exit_ - entry) / entry * 100.0


def yahoo_ticker(symbol: str) -> str:
    return f"{symbol}.NS"


def download_closes(symbols: list[str], start: date, end: date) -> dict[str, dict[str, float]]:
    """Adjusted daily closes from Yahoo Finance for NSE symbols, in batches."""
    import yfinance as yf  # imported here so the rest works without it

    out: dict[str, dict[str, float]] = {}
    for i in range(0, len(symbols), 100):
        chunk = symbols[i:i + 100]
        tickers = [yahoo_ticker(s) for s in chunk]
        df = yf.download(tickers, start=start.isoformat(), end=(end + timedelta(days=1)).isoformat(),
                         auto_adjust=True, progress=False, threads=True, group_by="column")
        if df is None or df.empty or "Close" not in df:
            continue
        close = df["Close"]
        if not hasattr(close, "columns"):  # one ticker on an older yfinance
            close = close.to_frame(tickers[0])
        for sym, ticker in zip(chunk, tickers):
            if ticker in close.columns:
                series = close[ticker].dropna()
                out[sym] = {d.strftime("%Y-%m-%d"): float(v) for d, v in series.items()}
    return out


def ensure_prices(store, symbols: Iterable[str], start: date, today: date,
                  downloader: Callable | None = None, force: bool = False,
                  stale_hours: int = PRICE_STALE_HOURS) -> dict:
    """Download closes only for symbols whose cache doesn't cover start..today."""
    symbols = sorted(set(symbols))
    fetches = store.price_fetches()
    from_day = start - timedelta(days=PRICE_LEAD_DAYS)
    stale_before = datetime.now(timezone.utc) - timedelta(hours=stale_hours)
    need = []
    for s in symbols:
        f = fetches.get(s)
        if force or not f or f["start"] > from_day.isoformat():
            need.append(s)
        elif f["end"] < today.isoformat() and config.parse_dt(f["fetched_at"]) < stale_before:
            need.append(s)
    report = {"requested": len(need), "cached": len(symbols) - len(need), "missing": [], "error": None}
    if not need:
        return report
    try:
        data = (downloader or download_closes)(need, from_day, today)
    except Exception as exc:  # network down, Yahoo throttling, yfinance missing...
        report["error"] = f"{type(exc).__name__}: {exc}"
        return report
    for s in need:
        store.save_prices(s, data.get(s, {}), from_day.isoformat(), today.isoformat())
        if not data.get(s):
            report["missing"].append(s)
    return report

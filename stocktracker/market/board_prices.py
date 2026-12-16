"""Prices of the Stock Board's stocks, from Yahoo Finance (free; no Apify).

Every stock an approved handle has mentioned is recorded once, with the close at
its first mention and the latest close available when it was added. Daily closes
go to the shared `prices` table, which is the series for later analysis. A stock
stays tracked after it drops off the board.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Callable

from stocktracker import config
from stocktracker.analysis import leaderboard
from stocktracker.handles import sync_handles
from stocktracker.market import prices as market_prices
from stocktracker.market.symbols import load_symbols

CLOSE_TIME = time(16, 0)  # IST; the day's close is taken as available from here
ALL_DAYS = 36500
SCREENER_URL = "https://www.screener.in/company/{symbol}/"


def screener_url(symbol: str, label: str | None = None) -> str:
    """The stock's screener.in page. `label` is carried after '#' as the link text."""
    url = SCREENER_URL.format(symbol=symbol)
    return f"{url}#{label}" if label else url


def last_close_day(now: datetime | None = None) -> date:
    """The newest weekday whose session has closed (exchange holidays not known)."""
    local = (now or datetime.now(timezone.utc)).astimezone(config.IST)
    day = local.date() if local.time() >= CLOSE_TIME else local.date() - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def first_mentions(store, handles: list[str], symbols: dict, now: datetime) -> dict[str, str]:
    """symbol -> time of the earliest stored post by these handles that names it."""
    board = leaderboard.aggregate(store.load_tweets()["posts"], symbols, handles, days=ALL_DAYS, now=now)
    return earliest(board["leaderboard"])


def earliest(rows: list[dict]) -> dict[str, str]:
    """symbol -> time of the earliest post (or thread part) naming it, from board rows."""
    out = {}
    for row in rows:
        times = []
        for unit in row["posts"]:
            parts = [p["created_at"] for p in unit.get("thread_parts", []) if row["symbol"] in p["symbols"]]
            times += parts or [unit["created_at"]]
        out[row["symbol"]] = min(times, key=config.parse_dt)
    return out


def _download(store, wanted: dict[str, date], end: date, downloader, report: dict) -> None:
    """Closes for symbols not downloaded since `end` closed. wanted: symbol -> first day needed."""
    fetches = store.price_fetches()
    closed_at = datetime.combine(end, CLOSE_TIME, config.IST)
    need = sorted(
        s for s, start in wanted.items()
        if (f := fetches.get(s)) is None or f["start"] > start.isoformat()
        or config.parse_dt(f["fetched_at"]) < closed_at)
    if not need:
        return
    start = min(wanted[s] for s in need)
    try:
        data = (downloader or market_prices.download_closes)(need, start, end)
    except Exception as exc:  # network down, Yahoo throttling, yfinance missing...
        report["error"] = f"{type(exc).__name__}: {exc}"
        return
    if len(need) > 3 and not any(data.values()):  # unreachable, not "no such stocks"
        report["error"] = "Yahoo Finance returned nothing"
        return
    for symbol in need:
        store.save_prices(symbol, data.get(symbol, {}), start.isoformat(), end.isoformat())
    report["downloaded"] = len(need)


def update(store, handles_path, symbols_path=None, now: datetime | None = None,
           downloader: Callable | None = None) -> dict:
    """Download missing closes and record the board's stocks. Safe to call often."""
    now = now or datetime.now(timezone.utc).replace(microsecond=0)
    handles = store.approved_handles(sync_handles(store, handles_path))
    symbols = load_symbols(symbols_path or config.SYMBOLS_PATH)
    return record(store, first_mentions(store, handles, symbols, now), now, downloader)


def record(store, mentions: dict[str, str], now: datetime | None = None,
           downloader: Callable | None = None) -> dict:
    """Track a board's stocks: `mentions` is symbol -> time of the earliest mention.

    Rows go to board_stocks under the store's source."""
    now = now or datetime.now(timezone.utc).replace(microsecond=0)
    report = {"added": 0, "downloaded": 0, "error": None}
    mentions = dict(mentions)
    known = store.board_stocks()
    for symbol, row in known.items():  # keep the earliest mention ever seen
        seen = mentions.get(symbol)
        if not seen or config.parse_dt(row["first_mention_at"]) <= config.parse_dt(seen):
            mentions[symbol] = row["first_mention_at"]
    if not mentions:
        return report

    end = last_close_day(now)
    lead = timedelta(days=market_prices.PRICE_LEAD_DAYS)
    wanted = {s: min(config.ist_day(at), end) - lead for s, at in mentions.items()}
    _download(store, wanted, end, downloader, report)

    prices = store.load_prices(mentions)
    changed = []
    for symbol, mentioned_at in mentions.items():
        old = known.get(symbol)
        row = dict(old) if old else {"symbol": symbol, "added_at": now.isoformat()}
        if row.get("first_mention_at") != mentioned_at:  # new, or an earlier post turned up
            row.update(first_mention_at=mentioned_at, mention_price=None, mention_price_date=None)
        closes = {d: c for d, c in prices[symbol].items() if d <= end.isoformat()}
        if row.get("mention_price") is None:
            status, day, price = market_prices.entry_point(
                market_prices.Closes(closes), config.ist_day(mentioned_at), end)
            if status == "ok":
                row.update(mention_price=price, mention_price_date=day.isoformat())
        if row.get("added_price") is None:
            then = last_close_day(config.parse_dt(row["added_at"])).isoformat()
            if day_then := max((d for d in closes if d <= then), default=None):
                row.update(added_price=closes[day_then], added_price_date=day_then)
        if row != old:
            changed.append(row)
        report["added"] += old is None
    store.save_board_stocks(changed)
    return report


def figures(store, now: datetime | None = None) -> dict[str, dict]:
    """Per recorded stock: latest close, the two starting prices and the change since.

    Starting prices are read from the stored series on their day, so a later split
    or bonus does not show as a loss; the table keeps them as first recorded."""
    rows = store.board_stocks()
    prices = store.load_prices(rows)
    end = last_close_day(now).isoformat()
    out = {}
    for symbol, row in rows.items():
        closes = {d: c for d, c in prices[symbol].items() if d <= end}
        latest_day = max(closes, default=None)
        latest = closes.get(latest_day)
        item = {**row, "latest": latest, "latest_date": latest_day}
        for name in ("mention", "added"):
            price = closes.get(row[f"{name}_price_date"], row[f"{name}_price"])
            item[f"{name}_price"] = price
            item[f"{name}_change"] = market_prices.pct_return(price, latest) if price and latest else None
        out[symbol] = item
    return out

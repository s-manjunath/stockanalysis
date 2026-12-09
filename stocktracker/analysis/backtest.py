"""Historical handle performance: how did each handle's stock calls do afterwards?

Pipeline (each step is a plain function, so it can be tested on its own):

  stored analysis tweets                 -> extract_calls()    one call per handle+stock,
                                                               repeats within the cooldown
                                                               are follow-ups, not new calls
  NSE daily closes (yfinance, cached)    -> market_prices.ensure_prices()    batch download, SQLite cache
  calls + closes                         -> evaluate_calls()   entry = close of the tweet's
                                                               trading day (or the next one),
                                                               forward closes at 7D..1Y
  evaluated calls                        -> scorecard()        win rate, avg/median, best/worst

Prices are split/bonus adjusted (yfinance auto_adjust=True). Fetching tweets is
not done here: backtest tweets are fetched by fetching.fetcher.run_backtest_fetch (the
only code that calls Apify) into their own tables (bt_tweets, bt_coverage,
bt_fetch_runs), separate from the Stock Board's, from the Data Procurement page or
`python -m stocktracker.fetching.fetcher backtest`.

Horizons are configurable: BACKTEST_HORIZONS in .env (e.g. 7,14,30,90,180,365)
or the horizon picker on the Performance view.
"""
from __future__ import annotations

import os
import statistics
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable

from stocktracker import config
from stocktracker import storage as storage_mod
from stocktracker.analysis.leaderboard import is_bullish
from stocktracker.handles import sync_handles
from stocktracker.market import prices as market_prices
from stocktracker.market.symbols import SymbolMatcher, load_symbols


DEFAULT_HORIZON_DAYS = (7, 14, 30, 90, 180, 365)
HORIZON_CHOICES = (1, 3, 5, 7, 14, 21, 30, 45, 60, 90, 120, 180, 270, 365, 730)
SHORT_RUN_MAX_DAYS = 30   # horizons up to this many days are "short run", longer are "long run"
_NAMED = {30: "1M", 60: "2M", 90: "3M", 120: "4M", 180: "6M", 270: "9M", 365: "1Y", 730: "2Y"}
COOLDOWN_DAYS = 7


def horizon_label(days: int) -> str:
    """7 -> '7D', 30 -> '1M', 365 -> '1Y', 45 -> '45D'."""
    return _NAMED.get(int(days), f"{int(days)}D")


def parse_horizons(value) -> tuple[int, ...]:
    """'7, 14,30' or [7, '14', 30] -> (7, 14, 30): positive whole days, sorted, unique."""
    parts = value.replace(";", ",").split(",") if isinstance(value, str) else list(value or [])
    days = set()
    for p in parts:
        p = str(p).strip().upper()
        if not p:
            continue
        for label, d in ((v, k) for k, v in _NAMED.items()):   # also accept '1M', '1Y'
            if p == label:
                p = str(d)
        p = p.rstrip("D")
        if not p.isdigit() or int(p) < 1:
            raise ValueError(f"Horizon {p!r} is not a positive number of days")
        days.add(int(p))
    if not days:
        raise ValueError("At least one horizon is needed")
    return tuple(sorted(days))


def configured_horizon_days() -> tuple[int, ...]:
    """BACKTEST_HORIZONS from .env (e.g. 7,14,30,90,180,365); defaults if unset or invalid."""
    try:
        return parse_horizons(os.getenv("BACKTEST_HORIZONS") or DEFAULT_HORIZON_DAYS)
    except ValueError:
        return DEFAULT_HORIZON_DAYS


def make_horizons(days: Iterable[int] | None = None) -> tuple[tuple[str, int], ...]:
    """[(label, days), ...] for the given days (default: BACKTEST_HORIZONS)."""
    return tuple((horizon_label(d), d) for d in parse_horizons(days or configured_horizon_days()))


def split_runs(horizons) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Short-run labels (<= SHORT_RUN_MAX_DAYS) and long-run labels."""
    return (tuple(lb for lb, d in horizons if d <= SHORT_RUN_MAX_DAYS),
            tuple(lb for lb, d in horizons if d > SHORT_RUN_MAX_DAYS))


HORIZONS = make_horizons(DEFAULT_HORIZON_DAYS)
SHORT_RUN, LONG_RUN = split_runs(HORIZONS)


# ---------------------------------------------------------------------------
# Calls
# ---------------------------------------------------------------------------


def extract_calls(posts: Iterable[dict], symbols: dict[str, dict], handles: list[str],
                  since: datetime | None = None, bullish_only: bool = False,
                  cooldown_days: int = COOLDOWN_DAYS, matcher=None) -> list[dict]:
    """One call per (handle, stock) mention, de-duplicated by a cooldown.

    A handle mentioning the same stock again within `cooldown_days` of its last
    *call* on it adds a follow-up to that call instead of a new call, so a run of
    hype tweets counts once. After the cooldown a new call starts.
    """
    matcher = matcher or SymbolMatcher(symbols)
    tracked = {h.lower(): h for h in handles}
    mentions = []
    for p in posts:
        handle = tracked.get(p["handle"].lower())
        if not handle:
            continue
        created = config.parse_dt(p["created_at"])
        if since and created < since:
            continue
        if bullish_only and not is_bullish(p["text"]):
            continue
        for sym in matcher.extract(p["text"]):
            mentions.append((created, p["id"], handle, sym, p))
    mentions.sort(key=lambda m: (m[0], m[1]))

    calls: list[dict] = []
    open_calls: dict[tuple[str, str], tuple[datetime, dict]] = {}
    for created, _, handle, sym, p in mentions:
        key = (handle.lower(), sym)
        prev = open_calls.get(key)
        mention = {"tweet_id": p["id"], "created_at": p["created_at"], "text": p["text"],
                   "url": p.get("url")}
        if prev and created - prev[0] < timedelta(days=cooldown_days):
            prev[1]["follow_ups"].append(mention)
            continue
        call = {"handle": handle, "symbol": sym, "company": symbols.get(sym, {}).get("name", sym),
                **mention, "tweet_day": config.ist_day(p["created_at"]).isoformat(),
                "source": p.get("source"), "follow_ups": []}
        calls.append(call)
        open_calls[key] = (created, call)
    return calls


def evaluate_calls(calls: list[dict], prices: dict[str, dict[str, float]], today: date,
                   horizons=None) -> list[dict]:
    """Add entry and forward prices/returns at every horizon to each call.

    horizons: [(label, days), ...] (default: the standard 7D..1Y set).
    """
    horizons = horizons or HORIZONS
    cache: dict[str, market_prices.Closes] = {}
    rows = []
    for call in calls:
        closes = cache.setdefault(call["symbol"], market_prices.Closes(prices.get(call["symbol"], {})))
        status, e_day, e_price = market_prices.entry_point(closes, date.fromisoformat(call["tweet_day"]), today)
        row = {**call, "entry_status": status,
               "entry_date": e_day.isoformat() if e_day else None, "entry_price": e_price}
        for label, offset in horizons:
            if status != "ok":
                h_status, h_day, h_price = ("pending" if status == "pending" else "no_data"), None, None
            else:
                h_status, h_day, h_price = market_prices.forward_point(closes, e_day, offset, today)
            row[f"{label}_status"] = h_status
            row[f"{label}_date"] = h_day.isoformat() if h_day else None
            row[f"{label}_price"] = h_price
            row[f"{label}_return"] = market_prices.pct_return(e_price, h_price) if h_status == "ok" else None
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------
# Scorecards
# ---------------------------------------------------------------------------
def horizon_stats(rows: list[dict], label: str) -> dict:
    done = [r for r in rows if r.get(f"{label}_return") is not None]
    rets = [r[f"{label}_return"] for r in done]
    if not rets:
        return {"calls": 0, "win_rate": None, "avg": None, "median": None, "best": None,
                "worst": None, "pending": sum(r.get(f"{label}_status") == "pending" for r in rows)}
    best = max(done, key=lambda r: r[f"{label}_return"])
    worst = min(done, key=lambda r: r[f"{label}_return"])
    return {
        "calls": len(rets),
        "win_rate": sum(x > 0 for x in rets) / len(rets) * 100.0,
        "avg": statistics.fmean(rets),
        "median": statistics.median(rets),
        "best": {"symbol": best["symbol"], "return": best[f"{label}_return"], "tweet_day": best["tweet_day"]},
        "worst": {"symbol": worst["symbol"], "return": worst[f"{label}_return"], "tweet_day": worst["tweet_day"]},
        "pending": sum(r.get(f"{label}_status") == "pending" for r in rows),
    }


def _run_avg(stats: dict, labels: tuple[str, ...]) -> float | None:
    """Short/long-run edge: the mean of the horizons' average returns (each horizon weighs the same)."""
    avgs = [stats[lb]["avg"] for lb in labels if stats[lb]["avg"] is not None]
    return statistics.fmean(avgs) if avgs else None


def scorecard(rows: list[dict], horizons=None) -> dict:
    """Per-handle stats for every horizon, plus short-run vs long-run averages."""
    horizons = horizons or HORIZONS
    short_labels, long_labels = split_runs(horizons)
    out = {}
    for handle in dict.fromkeys(r["handle"] for r in rows):
        mine = [r for r in rows if r["handle"] == handle]
        stats = {label: horizon_stats(mine, label) for label, _ in horizons}
        short, long_ = _run_avg(stats, short_labels), _run_avg(stats, long_labels)
        edge = None
        if short is not None and long_ is not None:
            edge = "long run" if long_ > short else "short run"
        out[handle] = {"calls": len(mine), "priced": sum(r["entry_status"] == "ok" for r in mine),
                       "horizons": stats, "short_run_avg": short, "long_run_avg": long_, "edge": edge}
    return out


def comparison(card: dict, horizons=None) -> list[dict]:
    """One row per handle for the side-by-side leaderboard: average return and win
    rate at every horizon."""
    horizons = horizons or HORIZONS
    rows = []
    for handle, c in card.items():
        h = c["horizons"]
        rows.append({"handle": handle, "calls": c["calls"], "priced": c["priced"],
                     **{f"{lb}_avg": h[lb]["avg"] for lb, _ in horizons},
                     **{f"{lb}_win_rate": h[lb]["win_rate"] for lb, _ in horizons},
                     "short_run_avg": c["short_run_avg"], "long_run_avg": c["long_run_avg"]})
    return rows


# ---------------------------------------------------------------------------
# End to end
# ---------------------------------------------------------------------------
def _bt_store(store):
    """The backtest-scoped view of a store (its own tweet/coverage/run tables)."""
    return store if getattr(store, "scope", None) == "backtest" else store.backtest()


def run_backtest(handle: str | None = None, days: int = 365,
                 bullish_only: bool = False, store=None,
                 handles_path: Path | str = config.HANDLES_PATH,
                 symbols_path: Path | str | None = None, now: datetime | None = None,
                 downloader: Callable | None = None, fetch_prices: bool = True,
                 force_prices: bool = False, cooldown_days: int = COOLDOWN_DAYS,
                 horizons=None) -> dict:
    """Calls -> prices -> returns -> scorecards for one handle (or all of them).

    Reads the backtest tweet tables (filled by `fetcher backtest` / the Data
    Procurement page), never the Stock Board tweets.
    horizons: day offsets or (label, days) pairs; default BACKTEST_HORIZONS.
    Never fetches tweets. Prices are downloaded only when the cache is missing
    or stale (fetch_prices=False uses the cache as it is).
    """
    store = store or storage_mod.get_storage()
    if horizons and not isinstance(next(iter(horizons)), tuple):
        horizons = make_horizons(horizons)
    horizons = horizons or make_horizons()
    bt_store = _bt_store(store)
    now = now or datetime.now(timezone.utc)
    today = config.today_ist(now)
    handles = sync_handles(store, handles_path)
    selected = [h for h in handles if not handle or h.lower() == handle.lower()]
    posts = bt_store.load_tweets()["posts"]

    symbols = load_symbols(symbols_path)
    calls = extract_calls(posts, symbols, selected, since=now - timedelta(days=days),
                          bullish_only=bullish_only, cooldown_days=cooldown_days)
    tickers = sorted({c["symbol"] for c in calls})
    price_report = {"requested": 0, "cached": len(tickers), "missing": [], "error": None}
    if fetch_prices and calls:
        first = min(date.fromisoformat(c["tweet_day"]) for c in calls)
        price_report = market_prices.ensure_prices(store, tickers, first, today, downloader=downloader,
                                     force=force_prices)
    rows = evaluate_calls(calls, store.load_prices(tickers), today, horizons)
    card = scorecard(rows, horizons)
    coverage = bt_store.load_tweets()["coverage"]
    return {
        "generated_at": now.replace(microsecond=0).isoformat(),
        "today": today.isoformat(),
        "days": days,
        "bullish_only": bullish_only,
        "cooldown_days": cooldown_days,
        "horizons": [list(h) for h in horizons],
        "short_run": split_runs(horizons)[0],
        "long_run": split_runs(horizons)[1],
        "handles": selected,
        "history_since": {h: (coverage.get(h.lower()) or {}).get("since") for h in selected},
        "tweets_scanned": sum(1 for p in posts if p["handle"].lower() in {h.lower() for h in selected}
                              and config.parse_dt(p["created_at"]) >= now - timedelta(days=days)),
        "prices": price_report,
        "calls": rows,
        "scorecard": card,
        "comparison": comparison(card, horizons),
    }

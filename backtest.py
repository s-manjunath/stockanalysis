"""Historical handle performance: how did each handle's stock calls do afterwards?

Pipeline (each step is a plain function, so it can be tested on its own):

  tweets (stored, or demo history)       -> extract_calls()    one call per handle+stock,
                                                               repeats within the cooldown
                                                               are follow-ups, not new calls
  NSE daily closes (yfinance, cached)    -> ensure_prices()    batch download, SQLite cache
  calls + closes                         -> evaluate_calls()   entry = close of the tweet's
                                                               trading day (or the next one),
                                                               forward closes at 7D..1Y
  evaluated calls                        -> scorecard()        win rate, avg/median, best/worst

Prices are split/bonus adjusted (yfinance auto_adjust=True). Fetching tweets is
not done here: backtest tweets are fetched by fetcher.run_backtest_fetch (the
only code that calls Apify) into their own tables (bt_tweets, bt_coverage,
bt_fetch_runs), separate from the dashboard's, from the Fetch data page or
`python fetcher.py backtest`.

Horizons are configurable: BACKTEST_HORIZONS in .env (e.g. 7,14,30,90,180,365),
--horizons here, or the horizon picker on the Backtest page.

    python backtest.py [--handle NAME] [--days 365] [--demo] [--bullish] [--horizons 7,14,30]
"""
from __future__ import annotations

import bisect
import os
import random
import re
import statistics
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable
from zoneinfo import ZoneInfo

import storage as storage_mod
import tracker

IST = ZoneInfo("Asia/Kolkata")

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
ENTRY_SEARCH_DAYS = 7     # tweet on a long holiday / suspension: give up after a week
FORWARD_SEARCH_DAYS = 5   # target on a weekend/holiday: next session within 5 days
PRICE_LEAD_DAYS = 7       # download a little before the first tweet
PRICE_STALE_HOURS = 12    # re-download a symbol's prices after this long

BULLISH_RE = re.compile(
    r"\b(buy|buying|bought|breakout|break\s?out|target|tgt|cmp|accumulat\w*|chart|entry|"
    r"bullish|add(?:ed|ing)?|long|upside|stop\s?loss|sl)\b", re.IGNORECASE)

DATASETS = {"fetched": "Backtest tweets","demo": "Demo history (generated tweets, real prices)"}


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------
def ist_day(iso: str) -> date:
    """Calendar day of a tweet in India (a 10pm UTC tweet is already the next day in IST)."""
    return tracker._parse_dt(iso).astimezone(IST).date()


def today_ist(now: datetime | None = None) -> date:
    return (now or datetime.now(timezone.utc)).astimezone(IST).date()


# ---------------------------------------------------------------------------
# Calls
# ---------------------------------------------------------------------------
def is_bullish(text: str) -> bool:
    return bool(BULLISH_RE.search(text or ""))


def extract_calls(posts: Iterable[dict], symbols: dict[str, dict], handles: list[str],
                  since: datetime | None = None, bullish_only: bool = False,
                  cooldown_days: int = COOLDOWN_DAYS, matcher=None) -> list[dict]:
    """One call per (handle, stock) mention, de-duplicated by a cooldown.

    A handle mentioning the same stock again within `cooldown_days` of its last
    *call* on it adds a follow-up to that call instead of a new call, so a run of
    hype tweets counts once. After the cooldown a new call starts.
    """
    matcher = matcher or tracker.SymbolMatcher(symbols)
    tracked = {h.lower(): h for h in handles}
    mentions = []
    for p in posts:
        handle = tracked.get(p["handle"].lower())
        if not handle:
            continue
        created = tracker._parse_dt(p["created_at"])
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
                **mention, "tweet_day": ist_day(p["created_at"]).isoformat(),
                "source": p.get("source"), "follow_ups": []}
        calls.append(call)
        open_calls[key] = (created, call)
    return calls


# ---------------------------------------------------------------------------
# Price lookups on the trading calendar
# ---------------------------------------------------------------------------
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


def evaluate_calls(calls: list[dict], prices: dict[str, dict[str, float]], today: date,
                   horizons=None) -> list[dict]:
    """Add entry and forward prices/returns at every horizon to each call.

    horizons: [(label, days), ...] (default: the standard 7D..1Y set).
    """
    horizons = horizons or HORIZONS
    cache: dict[str, Closes] = {}
    rows = []
    for call in calls:
        closes = cache.setdefault(call["symbol"], Closes(prices.get(call["symbol"], {})))
        status, e_day, e_price = entry_point(closes, date.fromisoformat(call["tweet_day"]), today)
        row = {**call, "entry_status": status,
               "entry_date": e_day.isoformat() if e_day else None, "entry_price": e_price}
        for label, offset in horizons:
            if status != "ok":
                h_status, h_day, h_price = ("pending" if status == "pending" else "no_data"), None, None
            else:
                h_status, h_day, h_price = forward_point(closes, e_day, offset, today)
            row[f"{label}_status"] = h_status
            row[f"{label}_date"] = h_day.isoformat() if h_day else None
            row[f"{label}_price"] = h_price
            row[f"{label}_return"] = pct_return(e_price, h_price) if h_status == "ok" else None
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
# Prices (yfinance, cached in SQLite)
# ---------------------------------------------------------------------------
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
        elif f["end"] < today.isoformat() and tracker._parse_dt(f["fetched_at"]) < stale_before:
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


# ---------------------------------------------------------------------------
# Demo history (no Apify token needed)
# ---------------------------------------------------------------------------
def generate_history_posts(handles: list[str], now: datetime, days: int = 365,
                           per_week: float = 1.5, seed: int = 2026) -> list[dict]:
    """Deterministic, generated stock-call tweets spread over `days` (for demos only).

    Uses the same names and phrasing as the dashboard's demo posts; prices are
    still real, so the scorecard shows what those (made-up) calls would have done.
    """
    posts = []
    n = max(4, int(days / 7 * per_week))
    for handle in handles:
        rng = random.Random(f"history:{seed}:{handle.lower()}")
        for i in range(n):
            sym, alias = rng.choice(tracker._SEED_STOCKS)
            sym2, alias2 = rng.choice([s for s in tracker._SEED_STOCKS if s[0] != sym])
            created = now - timedelta(days=rng.uniform(0.5, days))
            cmp = rng.randint(80, 3500)
            text = rng.choice(tracker._TEMPLATES).format(
                sym=sym, alias=alias, sym2=sym2, alias2=alias2, cmp=cmp,
                lvl=int(cmp * 0.98), sl=int(cmp * 0.93), tgt=int(cmp * 1.12))
            posts.append({"id": f"hist-{handle.lower()}-{i:03d}", "handle": handle, "text": text,
                          "created_at": tracker._iso(created), "url": f"https://x.com/{handle}",
                          "source": "demo_history"})
    return posts


# ---------------------------------------------------------------------------
# End to end
# ---------------------------------------------------------------------------
def _bt_store(store):
    """The backtest-scoped view of a store (its own tweet/coverage/run tables)."""
    return store if getattr(store, "scope", None) == "backtest" else store.backtest()


def default_dataset(store) -> str:
    return "fetched" if _bt_store(store).load_tweets()["posts"] else "demo"


def run_backtest(dataset: str | None = None, handle: str | None = None, days: int = 365,
                 bullish_only: bool = False, store=None,
                 handles_path: Path | str = tracker.HANDLES_PATH,
                 symbols_path: Path | str = tracker.SYMBOLS_PATH, now: datetime | None = None,
                 downloader: Callable | None = None, fetch_prices: bool = True,
                 force_prices: bool = False, cooldown_days: int = COOLDOWN_DAYS,
                 horizons=None) -> dict:
    """Calls -> prices -> returns -> scorecards for one handle (or all of them).

    The "fetched" dataset reads the backtest tweet tables (filled by
    `fetcher.py backtest` / the Fetch data page), never the dashboard tweets.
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
    today = today_ist(now)
    handles = tracker.sync_handles(store, handles_path)
    selected = [h for h in handles if not handle or h.lower() == handle.lower()]
    dataset = dataset or default_dataset(store)
    if dataset == "demo":
        posts = generate_history_posts(selected, now, days)
    elif dataset == "fetched":
        posts = bt_store.load_tweets()["posts"]
    else:
        raise ValueError(f"Unknown dataset {dataset!r}; expected one of {sorted(DATASETS)}")

    symbols = tracker.load_symbols(symbols_path)
    calls = extract_calls(posts, symbols, selected, since=now - timedelta(days=days),
                          bullish_only=bullish_only, cooldown_days=cooldown_days)
    tickers = sorted({c["symbol"] for c in calls})
    price_report = {"requested": 0, "cached": len(tickers), "missing": [], "error": None}
    if fetch_prices and calls:
        first = min(date.fromisoformat(c["tweet_day"]) for c in calls)
        price_report = ensure_prices(store, tickers, first, today, downloader=downloader,
                                     force=force_prices)
    rows = evaluate_calls(calls, store.load_prices(tickers), today, horizons)
    card = scorecard(rows, horizons)
    coverage = bt_store.load_tweets()["coverage"] if dataset == "fetched" else {}
    return {
        "generated_at": now.replace(microsecond=0).isoformat(),
        "today": today.isoformat(),
        "dataset": dataset,
        "dataset_label": DATASETS[dataset],
        "days": days,
        "bullish_only": bullish_only,
        "cooldown_days": cooldown_days,
        "horizons": [list(h) for h in horizons],
        "short_run": split_runs(horizons)[0],
        "long_run": split_runs(horizons)[1],
        "handles": selected,
        "history_since": {h: (coverage.get(h.lower()) or {}).get("since") for h in selected},
        "tweets_scanned": sum(1 for p in posts if p["handle"].lower() in {h.lower() for h in selected}
                              and tracker._parse_dt(p["created_at"]) >= now - timedelta(days=days)),
        "prices": price_report,
        "calls": rows,
        "scorecard": card,
        "comparison": comparison(card, horizons),
    }


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Handle backtest (no Apify calls)")
    ap.add_argument("--handle")
    ap.add_argument("--days", type=int, default=365)
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--bullish", action="store_true")
    ap.add_argument("--horizons", help="e.g. 7,14,30,90 or 1M,6M,1Y (default BACKTEST_HORIZONS)")
    a = ap.parse_args()
    hz = make_horizons(parse_horizons(a.horizons)) if a.horizons else make_horizons()
    res = run_backtest("demo" if a.demo else None, a.handle, a.days, a.bullish, horizons=hz)
    pr = res["prices"]
    print(f"{res['dataset_label']} · {a.days}d · {len(res['calls'])} calls · prices: "
          f"{pr['requested']} downloaded, {pr['cached']} cached, {len(pr['missing'])} not on Yahoo"
          + (f" · ERROR {pr['error']}" if pr["error"] else ""))
    labels = [lb for lb, _ in hz]
    print(f"{'handle':<18} {'calls':>5} " + " ".join(f"{lb + ' avg':>9}" for lb in labels))
    for row in res["comparison"]:
        print(f"@{row['handle']:<17} {row['calls']:>5} " + " ".join(
            f"{row[f'{lb}_avg']:>+8.1f}%" if row[f"{lb}_avg"] is not None else f"{'—':>9}"
            for lb in labels))

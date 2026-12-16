"""The Master Board: the stocks that both an approved X handle and a tracked YouTube
channel looked at, one row each.

Pure merging of the two boards' summaries; never calls the network.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Callable

from stocktracker import config
from stocktracker.analysis import leaderboard
from stocktracker.market import board_prices
from stocktracker.market import prices as market_prices
from stocktracker.youtube import board as youtube_board

ALL_DAYS = 36500
WINDOW_DAYS = 30            # a stock is recorded once it is on the board for this widest window
HORIZONS = (7, 30, 90)      # days after the entry day


def merge(x_rows: list[dict], youtube_rows: list[dict]) -> list[dict]:
    """Stocks present on both boards, ranked by unique handles + channels, then by
    total mentions + videos, then newest, then symbol."""
    youtube = {r["symbol"]: r for r in youtube_rows}
    rows = []
    for x in x_rows:
        y = youtube.get(x["symbol"])
        if not y:
            continue
        rows.append({
            "symbol": x["symbol"],
            "company": x["company"],
            **{f: x[f] or y[f] for f in ("cap", "sector", "industry")},
            "unique_sources": x["unique_handles"] + y["unique_channels"],
            "unique_handles": x["unique_handles"],
            "unique_channels": y["unique_channels"],
            "total_mentions": x["total_mentions"],
            "total_videos": y["total_videos"],
            "bullish_mentions": x["bullish_mentions"],
            "buy_videos": y["buy_videos"],
            "quoting_handles": x["quoting_handles"],
            "channels": y["channels"],
            "categories": y["categories"],
            "latest_at": max(x["latest_post_at"], y["latest_video_at"], key=config.parse_dt),
            "posts": x["posts"],
            "videos": y["videos"],
        })
    rows.sort(key=lambda r: (-r["unique_sources"], -(r["total_mentions"] + r["total_videos"]),
                             -config.parse_dt(r["latest_at"]).timestamp(), r["symbol"]))
    return [{"rank": i, **r} for i, r in enumerate(rows, start=1)]


def merge_prices(x: dict[str, dict], youtube: dict[str, dict]) -> dict[str, dict]:
    """Per symbol, the price figures of the source that mentioned it first (and the one
    that added it first); the latest close is the same for both."""
    out = {}
    for symbol in x.keys() | youtube.keys():
        a, b = x.get(symbol), youtube.get(symbol)
        if not (a and b):
            out[symbol] = a or b
            continue
        first = min((a, b), key=lambda p: config.parse_dt(p["first_mention_at"]))
        added = min((a, b), key=lambda p: config.parse_dt(p["added_at"]))
        out[symbol] = {
            **first,
            "added_at": added["added_at"],
            "added_price": added["added_price"],
            "added_price_date": added["added_price_date"],
            "added_change": added["added_change"],
            "latest": a["latest"] if a["latest"] is not None else b["latest"],
            "latest_date": a["latest_date"] or b["latest_date"],
        }
    return out


def record(x_store, handles_path, y_store, symbols: dict, now: datetime | None = None,
           ranked: list[dict] | None = None, downloader: Callable | None = None) -> dict:
    """Add every stock now on the Master Board (30 days, no filters) that is not recorded yet.

    became_common_at is the later of its first X mention and first counted video, so
    stocks already on the board get their real entry day. A recorded stock stays recorded.
    `ranked` is the board the user sees; its rank is kept as rank_then where the stock is on it."""
    now = now or datetime.now(timezone.utc).replace(microsecond=0)
    report = {"added": 0, "downloaded": 0, "error": None}
    x_rows = lambda days: leaderboard.build_summary(  # noqa: E731
        days=days, store=x_store, handles_path=handles_path, now=now)["leaderboard"]
    y_rows = lambda days: youtube_board.build(y_store, symbols, days, now)["leaderboard"]
    recent = {r["symbol"] for r in merge(x_rows(WINDOW_DAYS), y_rows(WINDOW_DAYS))}
    known = y_store.master_stocks()
    new = recent - known.keys()
    if not new:
        return report

    x_all, y_all = x_rows(ALL_DAYS), y_rows(ALL_DAYS)
    x_first = board_prices.earliest([r for r in x_all if r["symbol"] in new])
    y_first = {r["symbol"]: min((v["published_at"] for v in r["videos"]), key=config.parse_dt)
               for r in y_all if r["symbol"] in new}
    became = {s: max(x_first[s], y_first[s], key=config.parse_dt) for s in new}
    counts = {r["symbol"]: r["unique_handles"] for r in x_all}
    channels = {r["symbol"]: r["unique_channels"] for r in y_all}
    ranks = {r["symbol"]: r["rank"] for r in ranked or []}

    end = board_prices.last_close_day(now)
    lead = timedelta(days=market_prices.PRICE_LEAD_DAYS)
    wanted = {s: min(config.ist_day(at), end) - lead for s, at in became.items()}
    board_prices._download(y_store, wanted, end, downloader, report)
    closes = y_store.load_prices(new)
    rows = []
    for symbol in sorted(new):
        _, day, price = market_prices.entry_point(
            market_prices.Closes({d: c for d, c in closes[symbol].items() if d <= end.isoformat()}),
            config.ist_day(became[symbol]), end)
        rows.append({"symbol": symbol, "became_common_at": became[symbol], "entry_price": price,
                     "entry_price_date": day.isoformat() if day else None,
                     "recorded_at": now.isoformat(), "handles_then": counts[symbol],
                     "channels_then": channels[symbol], "rank_then": ranks.get(symbol)})
    y_store.save_master_stocks(rows)
    report["added"] = len(rows)
    return report


def settle(y_store, now: datetime | None = None) -> int:
    """Fill the entry price of recorded stocks whose entry session had not closed when
    they were recorded. Returns how many were filled."""
    end = board_prices.last_close_day(now)
    waiting = [r for r in y_store.master_stocks().values() if r["entry_price"] is None]
    closes = y_store.load_prices([r["symbol"] for r in waiting])
    fixed = []
    for r in waiting:
        _, day, price = market_prices.entry_point(
            market_prices.Closes({d: c for d, c in closes[r["symbol"]].items() if d <= end.isoformat()}),
            config.ist_day(r["became_common_at"]), end)
        if price is not None:
            fixed.append({**r, "entry_price": price, "entry_price_date": day.isoformat()})
    y_store.save_master_stocks(fixed)
    return len(fixed)


def performance(y_store, on_board: set[str] | None = None, now: datetime | None = None) -> list[dict]:
    """Each recorded stock with its latest close and returns since entry (from `prices`).

    The entry price is read from the stored series on its day, so a later split does not
    show as a loss. A horizon is None until that many days have passed."""
    rows = y_store.master_stocks()
    closes = y_store.load_prices(rows)
    end = board_prices.last_close_day(now)
    out = []
    for symbol, r in rows.items():
        series = {d: c for d, c in closes[symbol].items() if d <= end.isoformat()}
        latest_day = max(series, default=None)
        latest = series.get(latest_day)
        entry = series.get(r["entry_price_date"], r["entry_price"])
        item = {**r, "entry_price": entry, "latest": latest, "latest_date": latest_day,
                "since_entry": market_prices.pct_return(entry, latest) if entry and latest else None,
                "on_board": None if on_board is None else symbol in on_board}
        for days in HORIZONS:
            item[f"after_{days}d"] = None
            if entry and r["entry_price_date"]:
                status, _, price = market_prices.forward_point(
                    market_prices.Closes(series), date.fromisoformat(r["entry_price_date"]), days, end)
                if status == "ok":
                    item[f"after_{days}d"] = market_prices.pct_return(entry, price)
        out.append(item)
    return sorted(out, key=lambda i: i["became_common_at"], reverse=True)

"""The Master Board: the stocks that both an approved X handle and a tracked YouTube
channel looked at, one row each.

Pure merging of the two boards' summaries; never calls the network.
"""
from __future__ import annotations

from stocktracker import config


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

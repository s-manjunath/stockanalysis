"""The YouTube Stock Board: stored stock calls -> lookback window -> unique-channel ranking.

Only the price update touches the network (Yahoo Finance, free).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Callable

from stocktracker import config
from stocktracker.market import board_prices

SOURCE = "youtube"  # board_stocks rows of this board
# A stock counts when the video actually looks at it; news and passing names do not.
COUNTED = ("recommendation", "momentum", "analysis")
ALL_DAYS = 36500


def _window(days: int, now: datetime) -> str:
    return config.iso(now - timedelta(days=days))


def counted(call: dict, buy_only: bool = False) -> bool:
    return bool(call["symbol"]) and call["category"] in COUNTED and (
        not buy_only or call["action"] == "buy")


def build(store, symbols: dict, days: int, now: datetime | None = None,
          buy_only: bool = False) -> dict:
    """Rank stocks by the channels that looked at them in the last `days`.

    A stock named several times in one video counts that video once."""
    now = now or datetime.now(timezone.utc)
    since = _window(days, now)
    calls = store.yt_calls(since=since)
    videos = store.yt_videos(since=since)
    kinds = {v["video_id"]: v["categories"] for v in videos}

    stats: dict[str, dict] = {}
    unmatched: dict[str, int] = {}
    for call in calls:
        if not call["symbol"] and call["category"] in COUNTED:
            unmatched[call["name_as_said"]] = unmatched.get(call["name_as_said"], 0) + 1
        if not counted(call, buy_only):
            continue
        s = stats.setdefault(call["symbol"], {"channels": set(), "videos": {}})
        s["channels"].add(call["channel"])
        video = s["videos"].setdefault(call["video_id"], {
            "video_id": call["video_id"], "title": call["video_title"], "url": call["video_url"],
            "channel": call["channel"], "published_at": call["published_at"],
            "categories": kinds.get(call["video_id"], []), "calls": []})
        video["calls"].append(call)

    rows = []
    for symbol, s in stats.items():
        info = symbols.get(symbol, {})
        found = sorted(s["videos"].values(), key=lambda v: v["published_at"], reverse=True)
        seen: dict[str, int] = {}
        for v in found:
            for kind in v["categories"]:
                seen[kind] = seen.get(kind, 0) + 1
        rows.append({
            "symbol": symbol,
            "company": info.get("name", symbol),
            **{f: info.get(f) or None for f in ("cap", "sector", "industry")},
            "unique_channels": len(s["channels"]),
            "total_videos": len(found),
            "buy_videos": sum(any(c["action"] == "buy" for c in v["calls"]) for v in found),
            "channels": sorted(s["channels"], key=str.lower),
            # The kinds of video it appeared in, the most frequent first.
            "categories": sorted(seen, key=lambda k: (-seen[k], k)),
            "latest_video_at": found[0]["published_at"],
            "videos": found,
        })
    rows.sort(key=lambda r: (-r["unique_channels"], -r["total_videos"],
                             -config.parse_dt(r["latest_video_at"]).timestamp(), r["symbol"]))
    for rank, row in enumerate(rows, start=1):
        row["rank"] = rank

    return {
        "lookback_days": days,
        "generated_at": config.iso(now),
        "window_start": since,
        "videos": len(videos),
        "analysed": sum(v["analysis_id"] is not None for v in videos),
        "awaiting_analysis": sum(v["analysis_id"] is None and v["transcript_status"] == "ok"
                                 for v in videos),
        "leaderboard": rows,
        "unmatched": dict(sorted(unmatched.items())),
    }


def update_prices(store, now: datetime | None = None, downloader: Callable | None = None) -> dict:
    """Record every stock a video has looked at and download missing closes."""
    now = now or datetime.now(timezone.utc).replace(microsecond=0)
    mentions: dict[str, str] = {}
    for call in store.yt_calls(since=_window(ALL_DAYS, now)):
        if not counted(call):
            continue
        first = mentions.get(call["symbol"])
        if not first or config.parse_dt(call["published_at"]) < config.parse_dt(first):
            mentions[call["symbol"]] = call["published_at"]
    return board_prices.record(store.for_source(SOURCE), mentions, now, downloader)

"""The Stock Board: stored tweets -> symbols -> lookback window -> unique-handle ranking.

Never calls the network.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from stocktracker import config
from stocktracker import storage as storage_mod
from stocktracker.handles import sync_handles
from stocktracker.market.symbols import SymbolMatcher, load_symbols

def filter_posts_by_window(posts: list[dict], days: int = config.DEFAULT_DAYS,
                           now: datetime | None = None) -> list[dict]:
    """Keep posts with now - timedelta(days=days) <= created_at <= now."""
    if int(days) < 1:
        raise ValueError("days must be >= 1")
    now = now or datetime.now(timezone.utc)
    start = now - timedelta(days=int(days))
    return [p for p in posts if start <= config.parse_dt(p["created_at"]) <= now]


BULLISH_RE = re.compile(
    r"\b(buy|buying|bought|breakout|break\s?out|target|tgt|cmp|accumulat\w*|chart|entry|"
    r"bullish|add(?:ed|ing)?|long|upside|stop\s?loss|sl)\b", re.IGNORECASE)


def is_bullish(text: str) -> bool:
    """Has a bullish or actionable word. A word match: negation is not detected."""
    return bool(BULLISH_RE.search(text or ""))


def aggregate(posts: list[dict], symbols: dict[str, dict], handles: list[str],
              days: int = config.DEFAULT_DAYS, now: datetime | None = None,
              bullish_only: bool = False) -> dict:
    """Rank stocks by unique handles in the window.

    A thread (the author's post plus their own replies, sharing a thread_id)
    counts as ONE mention unit: its in-window parts are scanned together, and a
    stock named in several parts of the same thread is counted once. Comments
    (replies to other people) are never counted.

    A mention is bullish if any of its in-window parts has a bullish word.
    `bullish_only` counts and ranks the bullish mentions alone.
    """
    now = now or datetime.now(timezone.utc)
    tracked = {h.lower(): h for h in handles}
    usable = [p for p in posts
              if p.get("kind") != "comment" and p.get("handle", "").lower() in tracked]
    in_window = filter_posts_by_window(usable, days, now)
    matcher = SymbolMatcher(symbols)

    def unit_key(p: dict) -> tuple[str, str]:
        return p["handle"].lower(), p.get("thread_id") or p["id"]

    whole_threads: dict[tuple, list] = {}
    for p in usable:
        whole_threads.setdefault(unit_key(p), []).append(p)
    units: dict[tuple, list] = {}
    for p in in_window:
        units.setdefault(unit_key(p), []).append(p)
    window_ids = {p["id"] for p in in_window}

    stats: dict[str, dict] = {}
    for key, parts in units.items():
        parts.sort(key=lambda p: p["created_at"])
        handle = tracked[key[0]]
        part_syms = {p["id"]: matcher.extract(p["text"]) for p in parts}
        syms = set().union(*part_syms.values())
        bullish = any(is_bullish(p["text"]) for p in parts)
        if not syms or (bullish_only and not bullish):
            continue
        unit = {**parts[0], "handle": handle, "latest_at": parts[-1]["created_at"], "bullish": bullish}
        context = sorted(whole_threads[key], key=lambda p: p["created_at"])
        if len(context) > 1:
            unit["thread_size"] = len(context)
            unit["thread_parts"] = [{
                "id": p["id"], "text": p["text"], "created_at": p["created_at"], "url": p.get("url"),
                "in_window": p["id"] in window_ids,
                "symbols": sorted(part_syms.get(p["id"], set())),
            } for p in context]
        for sym in syms:
            s = stats.setdefault(sym, {"handles": set(), "posts": []})
            s["handles"].add(handle)
            s["posts"].append(unit)

    leaderboard = []
    for sym, s in stats.items():
        quoting = sorted(s["handles"], key=str.lower)
        s["posts"].sort(key=lambda u: u["latest_at"], reverse=True)
        leaderboard.append({
            "symbol": sym,
            "company": symbols.get(sym, {}).get("name", sym),
            # From `setup_symbols --classify`; None where unknown.
            **{f: symbols.get(sym, {}).get(f) or None for f in ("cap", "sector", "industry")},
            "unique_handles": len(quoting),
            "total_mentions": len(s["posts"]),
            "bullish_mentions": sum(u["bullish"] for u in s["posts"]),
            "quoting_handles": quoting,
            "latest_post_at": s["posts"][0]["latest_at"],
            "posts": s["posts"],
        })
    leaderboard.sort(key=lambda r: (-r["unique_handles"], -r["total_mentions"],
                                    -config.parse_dt(r["latest_post_at"]).timestamp(), r["symbol"]))
    for i, row in enumerate(leaderboard, start=1):
        row["rank"] = i
    leaderboard = [{"rank": r.pop("rank"), **r} for r in leaderboard]

    return {
        "lookback_days": int(days),
        "generated_at": config.iso(now),
        "window_start": config.iso(now - timedelta(days=int(days))),
        "window_end": config.iso(now),
        "tracked_handles": handles,
        "tracked_handles_count": len(handles),
        "posts_scanned": len(in_window),
        "unique_stocks": len(leaderboard),
        "leaderboard": leaderboard,
    }


def build_summary(days: int = config.DEFAULT_DAYS, handles_path: Path | str = config.HANDLES_PATH,
                  symbols_path: Path | str | None = None, store=None, now: datetime | None = None,
                  bullish_only: bool = False) -> dict:
    """Re-read handles.md and the stored tweets, and aggregate them for `days`.

    Only approved handles are aggregated.

    Pure view work: no fetching, no network, nothing stored but the handle list.
    """
    store = store or storage_mod.get_storage()
    now = now or datetime.now(timezone.utc)
    handles = store.approved_handles(sync_handles(store, handles_path))
    data = store.load_tweets()
    have = {p["handle"].lower() for p in data["posts"]}
    summary = aggregate(data["posts"], load_symbols(symbols_path), handles, days=days, now=now,
                        bullish_only=bullish_only)
    runs = store.list_runs()
    head = ("lookback_days", "generated_at", "window_start", "window_end")
    return {
        **{k: summary[k] for k in head},
        "bullish_only": bullish_only,
        "data_updated_at": data["updated_at"],
        "last_fetch_run_at": runs[-1].get("finished_at") if runs else None,
        "handles_without_data": [h for h in handles if h.lower() not in have],
        **{k: v for k, v in summary.items() if k not in head},
    }

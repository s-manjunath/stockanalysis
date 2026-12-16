"""Numbers for the Sector and Themes page, from stored tweet and video topic rows.

Pure functions: they take the rows the store returns and never read or fetch anything.

Rows are first made alike (`from_x`, `from_youtube`): {post_id, author, source, created_at,
kind, label, symbol, bullish}. A "post" is a tweet or a video; each counts once per label.
"""
from __future__ import annotations

from collections import Counter, defaultdict

import pandas as pd

KINDS = ("sector", "industry", "theme")
KIND_NAMES = {"sector": "Sectors", "industry": "Industries", "theme": "Themes"}
SOURCES = ("X", "YouTube", "Both")
X, YOUTUBE = "X", "YouTube"
IST = "Asia/Kolkata"
POST_NAMES = {X: "tweets", YOUTUBE: "videos", "Both": "posts"}


def from_x(topics: list[dict]) -> list[dict]:
    """`store.topics()` rows in the common shape."""
    return [{"post_id": "x:" + t["tweet_id"], "author": "@" + t["handle"], "source": X,
             "created_at": t["created_at"], "kind": t["kind"], "label": t["label"],
             "symbol": t["symbol"], "bullish": bool(t["bullish"])} for t in topics]


def from_youtube(topics: list[dict]) -> list[dict]:
    """`store.video_topics()` rows in the common shape (the author is the channel)."""
    return [{"post_id": "yt:" + t["video_id"], "author": t["channel"], "source": YOUTUBE,
             "created_at": t["published_at"], "kind": t["kind"], "label": t["label"],
             "symbol": t["symbol"], "bullish": bool(t["bullish"])} for t in topics]


def pick(topics: list[dict], kind: str, authors: set[str] | None = None) -> list[dict]:
    """Rows of one kind, limited to `authors` when given (an empty set means none)."""
    return [t for t in topics if t["kind"] == kind and (authors is None or t["author"] in authors)]


def summarise(rows: list[dict]) -> list[dict]:
    """One entry per label: unique posts (and how many were tweets / videos), unique authors,
    top stocks, newest post. Most-discussed first (ties: more authors, then name)."""
    posts: dict[str, dict[str, str]] = defaultdict(dict)   # label -> post_id -> source
    authors: dict[str, set] = defaultdict(set)
    stocks: dict[str, Counter] = defaultdict(Counter)
    latest: dict[str, str] = {}
    for r in rows:
        label = r["label"]
        posts[label][r["post_id"]] = r["source"]
        authors[label].add(r["author"])
        if r["symbol"]:
            stocks[label][r["symbol"]] += 1
        latest[label] = max(latest.get(label, ""), r["created_at"])
    out = []
    for label, by_id in posts.items():
        kinds = Counter(by_id.values())
        out.append({"label": label, "posts": len(by_id), "x": kinds[X], "youtube": kinds[YOUTUBE],
                    "authors": len(authors[label]),
                    "stocks": [s for s, _ in stocks[label].most_common(3)], "latest": latest[label]})
    return sorted(out, key=lambda e: (-e["posts"], -e["authors"], e["label"]))


def weekly(rows: list[dict], label: str) -> pd.DataFrame:
    """Unique posts per week (weeks start Monday) for one label, split by source; empty weeks
    are 0. Columns: week, X, YouTube."""
    mine = {r["post_id"]: (r["created_at"], r["source"]) for r in rows if r["label"] == label}
    if not mine:
        return pd.DataFrame({"week": [], X: [], YOUTUBE: []})
    days = pd.to_datetime([d for d, _ in mine.values()], utc=True).tz_localize(None)
    frame = pd.DataFrame({X: [s == X for _, s in mine.values()],
                          YOUTUBE: [s == YOUTUBE for _, s in mine.values()]}, index=days).astype(int)
    counts = frame.resample("W-MON", label="left", closed="left").sum()
    return pd.DataFrame({"week": counts.index.date, X: counts[X].values, YOUTUBE: counts[YOUTUBE].values})


def by_author(rows: list[dict], labels: list[str]) -> pd.DataFrame:
    """Unique posts per author (rows: handles and channels) and label (columns)."""
    seen = {(r["author"], r["label"], r["post_id"]) for r in rows if r["label"] in labels}
    counts = Counter((a, l) for a, l, _ in seen)
    return pd.DataFrame([{"Author": a, **{l: counts.get((a, l), 0) for l in labels}}
                         for a in sorted({a for a, _, _ in seen}, key=str.lower)])


def months(rows: list[dict]) -> list[str]:
    """The calendar months (IST, "YYYY-MM") that have any post, newest first."""
    if not rows:
        return []
    days = pd.to_datetime([r["created_at"] for r in rows], utc=True).tz_convert(IST)
    return sorted({f"{d.year}-{d.month:02}" for d in days}, reverse=True)


def month_window(month: str) -> tuple[str, str]:
    """(since, until) as UTC ISO text for an IST calendar month "YYYY-MM"; until is exclusive."""
    start = pd.Timestamp(f"{month}-01", tz=IST)
    end = start + pd.offsets.MonthBegin(1)
    return (start.tz_convert("UTC").isoformat(), end.tz_convert("UTC").isoformat())


def by_month(rows: list[dict], labels: list[str]) -> pd.DataFrame:
    """Unique posts per label (rows) and IST month (columns, oldest first), zeros filled."""
    seen = {(r["label"], r["post_id"]): r["created_at"] for r in rows if r["label"] in labels}
    if not seen:
        return pd.DataFrame()
    stamp = pd.to_datetime(list(seen.values()), utc=True).tz_convert(IST)
    counts = Counter((label, f"{d.year}-{d.month:02}") for (label, _), d in zip(seen, stamp))
    cols = sorted({m for _, m in counts})
    return pd.DataFrame([{"Label": label, **{m: counts.get((label, m), 0) for m in cols}}
                         for label in labels if any((label, m) in counts for m in cols)])

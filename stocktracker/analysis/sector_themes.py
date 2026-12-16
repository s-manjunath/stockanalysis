"""Numbers for the Sector and Themes page, from stored `tweet_topics` rows.

Pure functions: they take the rows `store.topics()` returns and never read or fetch anything.
"""
from __future__ import annotations

from collections import Counter, defaultdict

import pandas as pd

KINDS = ("sector", "industry", "theme")
KIND_NAMES = {"sector": "Sectors", "industry": "Industries", "theme": "Themes"}


def pick(topics: list[dict], kind: str, handles: set[str] | None = None) -> list[dict]:
    """Rows of one kind, limited to `handles` when given (an empty set means none)."""
    return [t for t in topics if t["kind"] == kind and (handles is None or t["handle"] in handles)]


def summarise(rows: list[dict]) -> list[dict]:
    """One entry per label: unique tweets, unique handles, top stocks, newest tweet.
    Most-discussed first (ties: more handles, then name)."""
    tweets: dict[str, set] = defaultdict(set)
    handles: dict[str, set] = defaultdict(set)
    stocks: dict[str, Counter] = defaultdict(Counter)
    latest: dict[str, str] = {}
    for r in rows:
        label = r["label"]
        tweets[label].add(r["tweet_id"])
        handles[label].add(r["handle"])
        if r["symbol"]:
            stocks[label][r["symbol"]] += 1
        latest[label] = max(latest.get(label, ""), r["created_at"])
    out = [{"label": label, "tweets": len(tweets[label]), "handles": len(handles[label]),
            "stocks": [s for s, _ in stocks[label].most_common(3)], "latest": latest[label]}
           for label in tweets]
    return sorted(out, key=lambda e: (-e["tweets"], -e["handles"], e["label"]))


def weekly(rows: list[dict], label: str) -> pd.DataFrame:
    """Unique tweets per week (weeks start Monday) for one label; empty weeks are 0."""
    mine = {r["tweet_id"]: r["created_at"] for r in rows if r["label"] == label}
    if not mine:
        return pd.DataFrame({"week": [], "tweets": []})
    days = pd.to_datetime(list(mine.values()), utc=True).tz_localize(None)
    counts = pd.Series(1, index=days).resample("W-MON", label="left", closed="left").sum()
    return pd.DataFrame({"week": counts.index.date, "tweets": counts.values})


def by_handle(rows: list[dict], labels: list[str]) -> pd.DataFrame:
    """Unique tweets per handle (rows) and label (columns)."""
    seen = {(r["handle"], r["label"], r["tweet_id"]) for r in rows if r["label"] in labels}
    counts = Counter((h, l) for h, l, _ in seen)
    frame = pd.DataFrame([{"Handle": "@" + h, **{l: counts.get((h, l), 0) for l in labels}}
                          for h in sorted({h for h, _, _ in seen}, key=str.lower)])
    return frame

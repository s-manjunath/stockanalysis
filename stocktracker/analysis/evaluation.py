"""Helps decide whether a handle belongs on the Stock Board. Pure functions.

The hint is advice only: approval is always a manual decision. Thresholds come
from .env (EVAL_*).
"""
from __future__ import annotations

import os
from datetime import datetime

from stocktracker.analysis import backtest
from stocktracker.fetching import fetcher


NOT_ENOUGH, MEETS, BELOW = "Not enough data", "Meets bar", "Below bar"

AWAITING, PARTIAL, READY = "Awaiting data", "Partial history", "Ready for review"
STATUS_LABELS = {"pending": "Pending", "approved": "Approved", "paused": "Paused",
                 "rejected": "Rejected"}


def _number(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


def thresholds() -> dict:
    return {
        "horizon_days": max(1, int(_number("EVAL_HORIZON_DAYS", 30))),
        "min_calls": int(_number("EVAL_MIN_CALLS", 30)),
        "min_win_rate": _number("EVAL_MIN_WIN_RATE", 50),
        "min_avg_return": _number("EVAL_MIN_AVG_RETURN", 0),
    }


def assess(card: dict | None, bar: dict | None = None) -> dict:
    """Hint for one handle's scorecard entry (backtest.scorecard()[handle])."""
    bar = bar or thresholds()
    label = backtest.horizon_label(bar["horizon_days"])
    stats = ((card or {}).get("horizons") or {}).get(label) or {}
    metrics = {"horizon": label, "calls": stats.get("calls") or 0, "win_rate": stats.get("win_rate"),
               "avg": stats.get("avg"), "median": stats.get("median"),
               "total_calls": (card or {}).get("calls", 0)}
    if metrics["calls"] < bar["min_calls"] or metrics["avg"] is None:
        return {"hint": NOT_ENOUGH, "metrics": metrics, "reasons": [
            f"{metrics['calls']} completed calls at {label}; at least {bar['min_calls']} needed"]}
    checks = [
        (metrics["win_rate"] >= bar["min_win_rate"],
         f"Win rate {metrics['win_rate']:.0f}% (bar: {bar['min_win_rate']:.0f}% or more)"),
        (metrics["avg"] > bar["min_avg_return"],
         f"Average return {metrics['avg']:+.1f}% (bar: above {bar['min_avg_return']:+.1f}%)"),
    ]
    return {"hint": MEETS if all(ok for ok, _ in checks) else BELOW, "metrics": metrics,
            "reasons": [("✓ " if ok else "✗ ") + text for ok, text in checks]}


def history_state(row: dict, now: datetime | None = None, days: int | None = None) -> str:
    """How complete a handle's analysis history is. `row` comes from the
    backtest store's list_handles()."""
    if not row.get("last_fetched_at"):
        return AWAITING
    cov = {"since": row.get("coverage_since"), "fetched_at": row["last_fetched_at"]}
    missing = fetcher._missing_days(cov, days or fetcher.history_days(), now or fetcher._now())
    return PARTIAL if missing else READY


def stage(row: dict, now: datetime | None = None, days: int | None = None) -> str:
    """Where a handle is in onboarding: its decision, or what it is waiting for."""
    if row["status"] != "pending":
        return STATUS_LABELS[row["status"]]
    return history_state(row, now, days)

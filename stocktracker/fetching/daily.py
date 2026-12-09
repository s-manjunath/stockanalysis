"""Daily fetch of Stock Board tweets: every approved handle not yet fetched today,
one at a time with a gap between them, so Apify is less likely to refuse.

No UI code: a button starts it today, and a timer could call run() later.
"""
from __future__ import annotations

import os
import threading
from datetime import datetime
from typing import Callable

from stocktracker import config
from stocktracker.fetching import fetcher
from stocktracker.handles import sync_handles

BUSY_WAIT_SECONDS = 300
BUSY_RETRIES = 2


def gap_minutes() -> int:
    """DAILY_FETCH_GAP_MINUTES: default wait between two handles."""
    try:
        return max(1, min(30, int(os.getenv("DAILY_FETCH_GAP_MINUTES", 3))))
    except ValueError:
        return 3


def due_handles(store, handles_path, now: datetime | None = None) -> tuple[list[str], list[str]]:
    """(approved handles not fetched today in India, all approved handles)."""
    approved = store.approved_handles(sync_handles(store, handles_path))
    coverage = store.load_tweets()["coverage"]
    today = (now or fetcher._now()).astimezone(config.IST).date()

    def fetched_today(handle: str) -> bool:
        at = (coverage.get(handle.lower()) or {}).get("fetched_at")
        return bool(at) and datetime.fromisoformat(at).astimezone(config.IST).date() == today

    return [h for h in approved if not fetched_today(h)], approved


def options(handles: list[str]) -> fetcher.FetchOptions:
    """Each handle back to its previous fetch (a new one: the default lookback)."""
    return fetcher.FetchOptions(days=config.default_lookback_days(), handles=handles, since_last=True)


def _busy(report: dict) -> bool:
    return any((g.get("error") or "").startswith("BusyError") for g in report["groups"])


def _explain(report: dict, new: int) -> tuple[bool, str]:
    """(fetched in full, what happened) for one handle's fetch."""
    if report["errors"]:
        failed = next((g["error"] for g in report["groups"] if g.get("error")), None)
        return False, report.get("error") or failed or "the fetch failed"
    short = next((w for g in report["groups"] for w in g.get("warnings", [])
                  if "not fetched all the way back" in w), None)
    return (False, short) if short else (True, f"{new} new tweets")


def run(handles: list[str], store, handles_path, gap_seconds: float,
        progress: Callable[[str], None] | None = None, stop: threading.Event | None = None,
        wait: Callable[[float], object] | None = None, client=None,
        now: datetime | None = None) -> dict:
    """Fetch `handles` one by one. Each is saved and logged as it finishes.

    A busy queue is retried after BUSY_WAIT_SECONDS; a usage limit ends the whole
    run; any other failure moves on to the next handle. Setting `stop` ends it at
    the next wait or handle.
    """
    say = progress or (lambda msg: None)
    stop = stop or threading.Event()
    wait = wait or stop.wait  # returns early when stopped
    report = {"started_at": (now or fetcher._now()).isoformat(), "handles": list(handles),
              "results": [], "new_posts": 0, "stopped": None}

    for n, handle in enumerate(handles):
        if n and not stop.is_set():
            say(f"Waiting {gap_seconds / 60:g} min before @{handle}...")
            wait(gap_seconds)
        if stop.is_set():
            report["stopped"] = "you"
            break
        new = 0
        for attempt in range(BUSY_RETRIES + 1):
            rep = fetcher.run_fetch(options([handle]), store=store, client=client,
                                    handles_path=handles_path, now=now, progress=say)
            new += rep["new_posts"]
            if not _busy(rep) or attempt == BUSY_RETRIES:
                break
            say(f"Apify is busy. Trying @{handle} again in {BUSY_WAIT_SECONDS // 60} min...")
            wait(BUSY_WAIT_SECONDS)
            if stop.is_set():
                break
        ok, message = _explain(rep, new)
        report["results"].append({"handle": handle, "ok": ok, "new_posts": new, "message": message})
        report["new_posts"] += new
        if rep.get("limit_reached"):
            report["stopped"] = "limit"
            break
    return report

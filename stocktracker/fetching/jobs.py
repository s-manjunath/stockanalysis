"""Runs a history or daily fetch in a background thread, so using the page cannot stop it.

Streamlit stops a running page script on any click, view change or refresh; a
fetch made inside the script died with it. The job here belongs to the app
process instead. It still ends if the app itself is stopped.

One job at a time, of either kind: it keeps the load on Apify low.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime

from stocktracker.fetching import apify
from stocktracker.fetching import daily
from stocktracker.fetching import fetcher


@dataclass
class Job:
    handles: list[str]
    days: int
    cap: int
    started_at: datetime
    messages: list[str] = field(default_factory=list)
    report: dict | None = None
    error: str | None = None          # the fetch itself crashed
    finished_at: datetime | None = None
    thread: threading.Thread | None = None
    kind: str = "history"             # or "daily"
    stop: threading.Event = field(default_factory=threading.Event)  # daily only

    @property
    def running(self) -> bool:
        return self.finished_at is None


_lock = threading.Lock()
_job: Job | None = None


def current() -> Job | None:
    """The running job, or the last finished one."""
    return _job


def start(days: int, handles: list[str], cap: int, **fetch_args) -> bool:
    """Start a history fetch in the background. False if a job is already running."""
    job = Job(list(handles), days, cap, fetcher._now())
    return _launch(job, lambda: fetcher.run_backtest_fetch(
        days, job.handles, cap, progress=job.messages.append, **fetch_args))


def start_daily(handles: list[str], **fetch_args) -> bool:
    """Start the daily fetch in the background. False if a job is already running."""
    job = Job(list(handles), 0, 0, fetcher._now(), kind="daily")
    return _launch(job, lambda: daily.run(
        job.handles, progress=job.messages.append, stop=job.stop, **fetch_args))


def _launch(job: Job, fetch) -> bool:
    global _job

    def work() -> None:
        try:
            job.report = fetch()
        except Exception as exc:  # shown on the page; a thread has nowhere else to raise
            job.error = f"{type(exc).__name__}: {exc}"
        finally:
            job.finished_at = fetcher._now()

    with _lock:
        if _job and _job.running:
            return False
        job.thread = threading.Thread(target=work, name=f"{job.kind}-fetch", daemon=True)
        _job = job
        job.thread.start()
    return True


def outcomes(job: Job) -> list[tuple[bool, str]]:
    """Why the fetch ended, per handle: (got everything asked for, explanation)."""
    if job.error:
        return [(False, f"The fetch failed: {job.error}. Tweets saved before this are kept.")]
    report = job.report or {}
    if job.kind == "daily":
        done = {r["handle"]: r for r in report.get("results", [])}
        why = "you stopped it" if report.get("stopped") == "you" else "the usage limit was reached"
        return [(done[h]["ok"], f"@{h}: {done[h]['message']}") if h in done
                else (False, f"@{h}: not fetched, {why}.") for h in job.handles]
    per_handle = report.get("per_handle") or {}
    window_since, _ = apify.window_dates(job.days, job.started_at)
    out = []
    for handle in job.handles:
        info = per_handle.get(handle)
        if not info:
            out.append((False, f"@{handle}: not fetched. {report.get('error') or ''}".strip()))
            continue
        since = info.get("stored_since")
        reached = f"stored back to {since or 'no date'}"
        if since and since <= window_since:
            out.append((True, f"@{handle}: the full {job.days} days are stored."))
        elif report.get("limit_reached"):
            out.append((False, f"@{handle}: {reached}. {report.get('error')}"))
        elif report.get("errors"):
            failed = next((g["error"] for g in report.get("groups", []) if g.get("error")), None)
            out.append((False, f"@{handle}: {reached}. An Apify run failed: {failed or 'see Fetch Runs'}"))
        elif info.get("items", 0) >= job.cap:
            out.append((False, f"@{handle}: {reached}. Stopped at the cap of {job.cap} tweets; "
                               "raise Max tweets per handle and fetch again to go further back."))
        else:
            out.append((False, f"@{handle}: {reached}. The search returned nothing older."))
    return out

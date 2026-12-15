"""Runs a YouTube fetch or analysis in a background thread, so using the page cannot
stop it. One YouTube job at a time; it ends if the app is stopped.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone

from stocktracker.youtube import analyse, fetch


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


@dataclass
class Job:
    kind: str                                  # "fetch" or "analyse"
    started_at: datetime = field(default_factory=_now)
    messages: list[str] = field(default_factory=list)
    report: dict | None = None
    error: str | None = None                   # the job itself crashed
    finished_at: datetime | None = None
    thread: threading.Thread | None = None
    stop: threading.Event = field(default_factory=threading.Event)

    @property
    def running(self) -> bool:
        return self.finished_at is None


_lock = threading.Lock()
_job: Job | None = None


def current() -> Job | None:
    """The running job, or the last finished one."""
    return _job


def running() -> bool:
    return bool(_job and _job.running)


def start_fetch(days: int, **args) -> bool:
    job = Job("fetch")
    return _launch(job, lambda: fetch.run_fetch(days, progress=job.messages.append,
                                                stop=job.stop, **args))


def start_analysis(store, video_ids: list[str], symbols: dict, provider, force: bool = False) -> bool:
    job = Job("analyse")
    return _launch(job, lambda: analyse.run_many(
        store, list(video_ids), symbols, provider, force=force,
        progress=job.messages.append, stop=job.stop))


def _launch(job: Job, task) -> bool:
    """False if a job is already running."""
    global _job

    def work() -> None:
        try:
            job.report = task()
        except Exception as exc:  # shown on the page; a thread has nowhere else to raise
            job.error = f"{type(exc).__name__}: {exc}"
        finally:
            job.finished_at = _now()

    with _lock:
        if _job and _job.running:
            return False
        job.thread = threading.Thread(target=work, name=f"youtube-{job.kind}", daemon=True)
        _job = job
        job.thread.start()
    return True

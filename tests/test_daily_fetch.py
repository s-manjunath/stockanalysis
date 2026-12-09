"""The daily fetch: one handle at a time with gaps, retries, stop. No Apify, no waiting."""
import threading
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from stocktracker.fetching import apify
from stocktracker.fetching import daily
from stocktracker.fetching import fetcher
from stocktracker.fetching import jobs

from test_onboarding import NOW, pages, env  # noqa: F401  (fixtures)

BUSY = "Apify Free plan X search queue is currently at capacity (0 items billed)"


@pytest.fixture
def project(env):  # noqa: F811
    path, db = env
    db.sync_handles(["A", "B"])
    db.set_status("A", "approved")
    db.set_status("B", "approved")
    return path / "handles.md", db


def outcome(new=1, error=None, limit=False):
    report = {"new_posts": new, "errors": int(bool(error)),
              "groups": [{"error": error, "warnings": []}]}
    if limit:
        report.update(limit_reached=True, error="usage limit reached")
    return report


@pytest.fixture
def runs(monkeypatch):
    """Replaces the fetch: records the handle asked for and returns the next outcome."""
    fake = SimpleNamespace(asked=[], replies=[])

    def run_fetch(options, **kw):
        fake.asked.append(options.handles[0])
        assert options.since_last
        return fake.replies.pop(0) if fake.replies else outcome()

    monkeypatch.setattr(fetcher, "run_fetch", run_fetch)
    return fake


def run(project, handles=("A", "B"), **kw):
    path, db = project
    waits = []
    kw.setdefault("wait", waits.append)
    return daily.run(list(handles), db, path, gap_seconds=180, **kw), waits


def test_one_handle_at_a_time_with_a_gap_between(project, runs):
    report, waits = run(project)
    assert runs.asked == ["A", "B"] and waits == [180]
    assert report["new_posts"] == 2 and all(r["ok"] for r in report["results"])


def test_busy_queue_is_retried_then_skipped(project, runs):
    busy = outcome(0, "BusyError: Apify is busy")
    runs.replies = [busy, outcome(3), busy, busy, busy]
    report, waits = run(project)
    assert runs.asked == ["A", "A", "B", "B", "B"]
    assert waits == [300, 180, 300, 300]
    assert [r["ok"] for r in report["results"]] == [True, False]


def test_usage_limit_stops_but_other_errors_move_on(project, runs):
    runs.replies = [outcome(0, "RuntimeError: boom")]
    report, _ = run(project)
    assert runs.asked == ["A", "B"] and report["stopped"] is None

    runs.asked.clear()
    runs.replies = [outcome(0, "PlanLimitError: x", limit=True)]
    report, _ = run(project)
    assert runs.asked == ["A"] and report["stopped"] == "limit"


def test_stop_during_the_gap(project, runs):
    stop = threading.Event()
    report, _ = run(project, stop=stop, wait=lambda seconds: stop.set())
    assert runs.asked == ["A"] and report["stopped"] == "you"
    job = jobs.Job(["A", "B"], 0, 0, NOW, kind="daily", report=report)
    assert [ok for ok, _ in jobs.outcomes(job)] == [True, False]
    assert "you stopped it" in jobs.outcomes(job)[1][1]


def test_handles_fetched_today_are_not_due(project):
    path, db = project
    today = datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc).isoformat()  # 5 Dec in India
    yesterday = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc).isoformat()
    db.save_tweets([], [], {"a": {"since": "2026-12-01", "fetched_at": today},
                            "b": {"since": "2026-12-01", "fetched_at": yesterday}})
    assert daily.due_handles(db, path, NOW) == (["B"], ["A", "B"])


class Client:
    """An Actor run that succeeds with a status message and no items."""

    def __init__(self, message):
        self.message = message

    def actor(self, _):
        return SimpleNamespace(call=lambda **kw: {"status": "SUCCEEDED", "statusMessage": self.message,
                                                  "defaultDatasetId": "d"})


def test_busy_queue_is_not_called_a_usage_limit():
    with pytest.raises(apify.BusyError):
        apify._run_actor(Client(BUSY), {}, 50)
    with pytest.raises(apify.PlanLimitError):
        apify._run_actor(Client("Fair-use limit reached (0 items billed)"), {}, 50)


def test_box_needs_the_tick_then_starts_a_background_job(pages, monkeypatch):  # noqa: F811
    open_page, _ = pages
    monkeypatch.setattr(jobs, "_job", None)
    monkeypatch.setenv("APIFY_TOKEN", "test-token")
    started = []
    monkeypatch.setattr(jobs, "start_daily",
                        lambda handles, **kw: started.append((handles, kw["gap_seconds"])) or True)
    board = open_page("ui/stock_board.py")
    assert not any(b.key == "daily_run" for b in board.button)  # the board never fetches
    at = open_page("ui/data_procurement.py")
    assert at.button(key="daily_run").disabled
    at.checkbox(key="daily_confirm").check().run()
    at.button(key="daily_run").click().run()
    assert not at.exception and started == [(["A"], 180)]


def test_pages_show_a_running_daily_fetch(pages, monkeypatch):  # noqa: F811
    open_page, _ = pages
    job = jobs.Job(["A"], 0, 0, NOW, messages=["Run 1/1..."], kind="daily")
    monkeypatch.setattr(jobs, "_job", job)
    monkeypatch.setenv("APIFY_TOKEN", "test-token")
    at = open_page("ui/data_procurement.py")
    assert at.button(key="dash_run").disabled and not any(b.key == "daily_run" for b in at.button)
    at.button(key="daily_stop").click().run()
    assert job.stop.is_set()
    open_page("ui/data_procurement.py", procurement_view="Analysis history")


def test_start_daily_runs_in_the_background(project, runs, monkeypatch):
    path, db = project
    monkeypatch.setattr(jobs, "_job", None)
    assert jobs.start_daily(["A"], store=db, handles_path=path, gap_seconds=1)
    job = jobs.current()
    job.thread.join(timeout=10)
    assert not job.running and job.error is None and runs.asked == ["A"]
    assert jobs.outcomes(job) == [(True, "@A: 1 new tweets")]

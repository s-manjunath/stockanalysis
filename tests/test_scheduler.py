"""The scheduled run: tweets then videos, lock, failures. No Apify, no YouTube, no waiting."""
import os
import time

import pytest

from stocktracker import scheduler
from stocktracker.fetching import daily
from stocktracker.youtube import fetch as yt_fetch


@pytest.fixture
def fakes(monkeypatch, tmp_path):
    monkeypatch.setattr(scheduler, "LOCK_PATH", tmp_path / "scheduler.lock")
    calls = {"tweets": None, "videos": 0}
    tweet_report = {"results": [], "stopped": None, "new_posts": 0}
    video_report = {"new_videos": 1, "transcripts": 1, "errors": 0, "error": None}

    monkeypatch.setattr(daily, "due_handles", lambda store, path: (["B"], ["A", "B"]))

    def fake_daily(handles, *a, **k):
        calls["tweets"] = list(handles)
        return tweet_report

    def fake_videos(**k):
        calls["videos"] += 1
        return video_report

    monkeypatch.setattr(daily, "run", fake_daily)
    monkeypatch.setattr(yt_fetch, "run_fetch", fake_videos)
    calls.update(tweet_report=tweet_report, video_report=video_report)
    return calls


def test_fetches_all_approved_handles_then_videos(fakes):
    assert scheduler.run("morning", store=object()) == 0
    assert fakes["tweets"] == ["A", "B"]  # not only those not fetched today
    assert fakes["videos"] == 1


def test_usage_limit_still_runs_videos_but_reports_problem(fakes):
    fakes["tweet_report"]["stopped"] = "limit"
    assert scheduler.run("evening", store=object()) == 1
    assert fakes["videos"] == 1


def test_crash_in_tweets_does_not_skip_videos(fakes, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(daily, "run", boom)
    assert scheduler.run(store=object()) == 1
    assert fakes["videos"] == 1


def test_youtube_block_is_a_problem(fakes):
    fakes["video_report"]["error"] = "blocked"
    assert scheduler.run(store=object()) == 1


def test_dry_run_fetches_nothing(fakes):
    assert scheduler.run("morning", dry_run=True, store=object()) == 0
    assert fakes["tweets"] is None and fakes["videos"] == 0


def test_second_run_is_skipped_while_locked(fakes, tmp_path):
    with scheduler.lock(tmp_path / "other.lock"):
        with pytest.raises(scheduler.AlreadyRunning):
            with scheduler.lock(tmp_path / "other.lock"):
                pass
    assert not (tmp_path / "other.lock").exists()


def _aged(path, pid, seconds):
    path.write_text(str(pid))
    old = time.time() - seconds
    os.utime(path, (old, old))


def test_lock_of_dead_process_is_replaced(tmp_path):
    path = tmp_path / "x.lock"
    _aged(path, 99999999, 60)
    with scheduler.lock(path, alive=lambda pid: False):
        assert path.read_text() == str(os.getpid())
    assert not path.exists()


def test_old_lock_of_live_process_is_kept(tmp_path):
    """A run asleep in a wait for hours still owns its lock."""
    path = tmp_path / "x.lock"
    _aged(path, 4242, scheduler.STALE_LOCK_SECONDS + 3600)
    with pytest.raises(scheduler.AlreadyRunning):
        with scheduler.lock(path, alive=lambda pid: True):
            pass
    assert path.read_text() == "4242"


def test_live_pid_on_a_day_old_lock_is_a_reused_id(tmp_path):
    path = tmp_path / "x.lock"
    _aged(path, 4242, scheduler.REUSED_PID_SECONDS + 10)
    with scheduler.lock(path, alive=lambda pid: True):
        pass


def test_unreadable_old_lock_is_replaced(tmp_path):
    path = tmp_path / "x.lock"
    path.write_text("")
    old = time.time() - scheduler.STALE_LOCK_SECONDS - 10
    os.utime(path, (old, old))
    with scheduler.lock(path):
        pass


def test_lock_taken_over_is_not_deleted_by_the_old_owner(tmp_path):
    path = tmp_path / "x.lock"
    with scheduler.lock(path):
        path.write_text("4242")  # someone else took it over
    assert path.read_text() == "4242"


def test_pid_alive():
    assert scheduler.pid_alive(os.getpid())
    assert not scheduler.pid_alive(0)

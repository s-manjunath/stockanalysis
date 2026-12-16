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


def test_old_lock_is_replaced(tmp_path):
    path = tmp_path / "x.lock"
    path.write_text("1")
    old = time.time() - scheduler.STALE_LOCK_SECONDS - 10
    os.utime(path, (old, old))
    with scheduler.lock(path):
        assert path.exists()
    assert not path.exists()

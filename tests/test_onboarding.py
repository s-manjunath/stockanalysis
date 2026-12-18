"""Onboarding, approval, the evaluation hint and page smoke tests."""
import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

from stocktracker.setup_symbols import FALLBACK_SYMBOLS, build_symbols

from stocktracker import config
from stocktracker import sources
from stocktracker import storage
from stocktracker.analysis import evaluation
from stocktracker.analysis import leaderboard
from stocktracker.fetching import fetcher
from stocktracker.fetching import jobs
from stocktracker.handles import parse_handles
from ui import common, onboarding

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
ROOT = Path(__file__).parent.parent


def post(pid, handle, text):
    return {"id": pid, "handle": handle, "text": text, "source": "apify", "kind": "post",
            "thread_id": pid, "created_at": "2026-12-04T10:00:00+00:00", "url": "u"}


@pytest.fixture
def env(tmp_path):
    (tmp_path / "handles.md").write_text("- @A\n- @B\n", encoding="utf-8")
    (tmp_path / "nse_symbols.json").write_text(json.dumps(build_symbols(FALLBACK_SYMBOLS)),
                                               encoding="utf-8")
    return tmp_path, storage.SqliteStorage(tmp_path / "tracker.db")


def board(path, db):
    return leaderboard.build_summary(days=7, store=db, handles_path=path / "handles.md",
                                 symbols_path=path / "nse_symbols.json", now=NOW)


def planned(path, db):
    return fetcher.plan(fetcher.FetchOptions(), handles_path=path / "handles.md", store=db,
                        now=NOW)["handles"]


def test_new_handle_is_pending_until_approved(env):
    path, db = env
    db.save_tweets([post("1", "A", "$RELIANCE"), post("2", "B", "#BEL")], [], {})
    assert board(path, db)["leaderboard"] == []
    assert {h["status"] for h in db.list_handles()} == {"pending"}
    assert planned(path, db) == []
    # The history (analysis) fetch is how a pending handle gets onboarded.
    plan = fetcher.backtest_plan(days=365, handles_path=path / "handles.md", store=db, now=NOW)
    assert [r["handle"] for r in plan["handles"]] == ["A", "B"]

    db.set_status("A", "approved", note=" good ", hint="Meets bar", metrics={"calls": 31})
    assert [r["symbol"] for r in board(path, db)["leaderboard"]] == ["RELIANCE"]
    assert planned(path, db) == ["A"]

    db.set_status("A", "paused")
    assert board(path, db)["leaderboard"] == [] and planned(path, db) == []
    assert len(db.load_tweets()["posts"]) == 2  # kept
    newest, first = db.list_decisions("A")
    assert (newest["from_status"], newest["to_status"]) == ("approved", "paused")
    assert first["note"] == "good" and first["metrics"] == {"calls": 31}
    with pytest.raises(ValueError):
        db.set_status("nobody", "approved")


def test_readding_a_handle_keeps_its_decision(env):
    _, db = env
    db.sync_handles(["A", "B"])
    db.set_status("B", "rejected")
    db.sync_handles(["A"])
    db.sync_handles(["A", "B"])
    assert {h["handle"]: h["status"] for h in db.list_handles()} == {"A": "pending", "B": "rejected"}


def test_sources_do_not_affect_each_other(env):
    _, db = env
    other = db.for_source("other")
    db.sync_handles(["A"])
    db.save_tweets([post("1", "A", "x")], ["c1"], {"a": {"since": "2026-12-01", "fetched_at": "t"}})
    other.sync_handles(["A"])
    other.save_tweets([post("2", "A", "y")], ["c2"], {})
    other.sync_handles([])
    data = db.load_tweets()
    assert [p["id"] for p in data["posts"]] == ["1"] and data["comment_ids"] == ["c1"]
    assert data["coverage"]["a"]["since"] == "2026-12-01"
    assert [h["active"] for h in db.list_handles()] == [1]
    assert [p["id"] for p in other.load_tweets()["posts"]] == ["2"]
    assert [p["id"] for p in other.backtest().query_tweets()] == []


def card(calls, win, avg):
    return {"calls": calls, "horizons": {"1M": {"calls": calls, "win_rate": win, "avg": avg,
                                                "median": avg}}}


@pytest.mark.parametrize("scorecard, hint", [
    (None, evaluation.NOT_ENOUGH),
    (card(29, 90.0, 8.0), evaluation.NOT_ENOUGH),
    (card(30, 50.0, 0.1), evaluation.MEETS),
    (card(60, 49.0, 5.0), evaluation.BELOW),
    (card(60, 80.0, 0.0), evaluation.BELOW),
])
def test_hint(scorecard, hint):
    bar = {"horizon_days": 30, "min_calls": 30, "min_win_rate": 50, "min_avg_return": 0}
    assert evaluation.assess(scorecard, bar)["hint"] == hint


def test_stage():
    row = {"status": "pending", "coverage_since": None, "last_fetched_at": None}
    assert evaluation.stage(row, NOW, 365) == evaluation.AWAITING
    row.update(coverage_since="2026-11-01", last_fetched_at="t")
    assert evaluation.stage(row, NOW, 365) == evaluation.PARTIAL
    row.update(coverage_since="2025-12-01")
    assert evaluation.stage(row, NOW, 365) == evaluation.READY
    assert evaluation.stage({**row, "status": "paused"}, NOW, 365) == "Paused"


# --- pages ------------------------------------------------------------------------
@pytest.fixture
def pages(env, monkeypatch):
    """Run page scripts against a temporary database, handle list and symbols."""
    path, db = env
    monkeypatch.setattr(config, "DATA_DIR", path)
    monkeypatch.setattr(sources, "SOURCES", {"x": sources.Source(
        "x", "X (Twitter)", path / "handles.md", parse_handles, "https://x.com/{handle}")})
    monkeypatch.setattr(config, "SYMBOLS_PATH", path / "nse_symbols.json")
    db.sync_handles(["A", "B"])
    db.set_status("A", "approved")
    # Pages read the real clock, so this post is dated to stay inside the board's window.
    recent = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    db.save_tweets([{**post("1", "A", "$RELIANCE"), "created_at": recent}], [], {})

    def run(script, **state):
        # Through app.py, so links between pages resolve.
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
        for key, value in state.items():
            at.session_state[key] = value
        if script != "app.py":
            at.switch_page(script)
        at.run()
        assert not at.exception, [e.value for e in at.exception]
        return at

    return run, db


@pytest.mark.parametrize("script", [
    "app.py", "ui/stock_board.py", "ui/source_analysis.py", "ui/data_procurement.py",
    "ui/tables/tweets.py", "ui/tables/handles.py", "ui/tables/approvals.py",
    "ui/tables/fetch_runs.py", "ui/tables/prices.py",
])
def test_page_loads(pages, script):
    pages[0](script)


@pytest.mark.parametrize("view", ["Review", "Performance"])
def test_analysis_views_load_without_history(pages, view):
    pages[0]("ui/source_analysis.py", analysis_view=view)


def test_history_view_loads(pages):
    pages[0]("ui/data_procurement.py", procurement_view="Analysis history")


def test_approving_from_the_review_view(pages):
    run, db = pages
    at = run("ui/source_analysis.py", analysis_view="Review", review_handle="B")
    at.button(key="approve").click().run()
    assert not at.exception
    assert db.approved_handles(["A", "B"]) == ["A", "B"]
    assert db.list_decisions("B")[0]["hint"] == evaluation.NOT_ENOUGH


def test_onboarding_fetches_one_selected_handle(pages, monkeypatch):
    run, _ = pages
    monkeypatch.setattr(jobs, "_job", None)
    monkeypatch.setenv("APIFY_TOKEN", "test-token")
    asked = []

    def fake(days, handles, cap, **kw):
        asked.append(handles)
        return {"started_at": NOW.isoformat(), "new_posts": 0, "raw_items": 0, "errors": 0,
                "groups": [], "per_handle": {}}

    monkeypatch.setattr(fetcher, "run_backtest_fetch", fake)
    at = run("ui/source_analysis.py")
    assert at.button(key="onboard_run").disabled
    monkeypatch.setattr(onboarding, "selected_handle", lambda event, names: "B")  # tick B's row
    at.run()
    assert at.button(key="onboard_run").label == "Fetch history for @B"
    assert at.button(key="onboard_run").disabled  # still needs the credit confirmation
    at.checkbox(key="onboard_confirm_B").check().run()
    at.button(key="onboard_run").click().run()
    jobs.current().thread.join(10)
    assert not at.exception and asked == [["B"]]
    assert not at.checkbox(key="onboard_confirm_B").value  # confirm again for another fetch


def test_selected_handle_follows_the_ticked_row():
    event = lambda rows: SimpleNamespace(selection=SimpleNamespace(rows=rows))
    assert onboarding.selected_handle(event([1]), ["A", "B"]) == "B"
    assert onboarding.selected_handle(event([]), ["A", "B"]) is None


def test_background_fetch_runs_one_at_a_time_and_reports_errors(monkeypatch):
    monkeypatch.setattr(jobs, "_job", None)
    release = threading.Event()

    def slow(days, handles, cap, progress=None, **kw):
        progress("working")
        release.wait(10)
        raise RuntimeError("boom")

    monkeypatch.setattr(fetcher, "run_backtest_fetch", slow)
    assert jobs.start(365, ["A"], 300)
    job = jobs.current()
    assert job.running and not jobs.start(365, ["B"], 300)
    release.set()
    job.thread.join(10)
    assert not job.running and job.messages == ["working"]
    (complete, text), = jobs.outcomes(job)
    assert not complete and "boom" in text


@pytest.mark.parametrize("since, items, extra, expected", [
    ("2025-12-01", 120, {}, "full 365 days"),
    ("2026-10-13", 300, {}, "cap of 300"),
    ("2026-10-13", 200, {"limit_reached": True, "error": "plan usage limit"}, "plan usage limit"),
    ("2026-10-13", 200, {}, "nothing older"),
])
def test_fetch_outcome_says_why_it_ended(since, items, extra, expected):
    job = jobs.Job(["A"], 365, 300, NOW, report={
        "per_handle": {"A": {"stored_since": since, "items": items}}, "errors": 0, **extra})
    (complete, text), = jobs.outcomes(job)
    assert expected in text and complete == (expected == "full 365 days")


def test_page_shows_a_running_fetch_and_blocks_a_second_one(pages, monkeypatch):
    run, _ = pages
    monkeypatch.setattr(jobs, "_job", jobs.Job(["B"], 365, 300, NOW, messages=["Run 1..."]))
    monkeypatch.setenv("APIFY_TOKEN", "test-token")
    monkeypatch.setattr(onboarding, "selected_handle", lambda event, names: "B")
    at = run("ui/source_analysis.py")
    at.checkbox(key="onboard_confirm_B").check().run()
    assert at.button(key="onboard_run").disabled
    assert any("@B" in s.label for s in at.status)


def test_board_fetch_uses_the_ticked_handles(pages, monkeypatch):
    run, db = pages
    db.set_status("B", "approved")
    monkeypatch.setenv("APIFY_TOKEN", "test-token")
    asked = []

    def fake(opts, **kw):
        asked.append(opts.handles)
        return {"started_at": NOW.isoformat(), "new_posts": 0, "raw_items": 0, "errors": 0, "groups": []}

    monkeypatch.setattr(fetcher, "run_fetch", fake)
    at = run("ui/data_procurement.py")
    at.checkbox(key="dash_confirm").check().run()
    assert at.button(key="dash_run").disabled and not at.multiselect  # nothing ticked, no drop-down
    monkeypatch.setattr(common, "selected_rows", lambda event, names: ["B"])  # tick B's row
    at.run()
    at.button(key="dash_run").click().run()
    assert not at.exception and asked == [["B"]]


def test_bullish_mentions_and_bullish_only(env):
    path, db = env
    db.save_tweets([post("1", "A", "Buy $RELIANCE, target 3000"), post("2", "B", "$RELIANCE results"),
                    post("3", "B", "#BEL AGM today")], [], {})
    board(path, db)  # reads handles.md
    db.set_status("A", "approved")
    db.set_status("B", "approved")

    rows = {r["symbol"]: r for r in board(path, db)["leaderboard"]}
    assert (rows["RELIANCE"]["total_mentions"], rows["RELIANCE"]["bullish_mentions"]) == (2, 1)
    assert rows["BEL"]["bullish_mentions"] == 0

    summary = leaderboard.build_summary(days=7, store=db, handles_path=path / "handles.md",
                                    symbols_path=path / "nse_symbols.json", now=NOW, bullish_only=True)
    [row] = summary["leaderboard"]
    assert (row["symbol"], row["unique_handles"], row["total_mentions"]) == ("RELIANCE", 1, 1)
    assert row["quoting_handles"] == ["A"] and summary["posts_scanned"] == 3


def test_stock_board_bullish_switch(pages):
    run, _ = pages
    at = run("ui/stock_board.py")
    assert at.session_state["board_summary"]["bullish_only"] is False
    at.toggle(key="board_bullish").set_value(True).run()
    assert not at.exception and at.session_state["board_summary"]["bullish_only"] is True


def test_selected_rows_follows_the_ticked_boxes():
    event = SimpleNamespace(selection=SimpleNamespace(rows=[2, 0]))
    assert common.selected_rows(event, ["A", "B", "C"]) == ["A", "C"]
    assert common.selected_rows(None, ["A"]) == []

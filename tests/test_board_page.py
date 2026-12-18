"""The XStock, YouTube and Master boards are one page (ui/board_page.py): they offer the
same controls and the same leading table columns, whatever each counts."""
import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from stocktracker.market import prices as market_prices
from tests.test_youtube import FakeModel, FakeYouTube, SYMBOLS, project, video  # noqa: F401
from stocktracker import config
from stocktracker.youtube import analyse, fetch

ROOT = Path(__file__).resolve().parents[1]
LEAD = ["Rank", "Symbol", "Company", "Cap", "Industry", "Sector"]


@pytest.fixture
def youtube_project(project, monkeypatch):  # noqa: F811
    from datetime import datetime, timedelta, timezone
    path, db = project
    clip = {**video("a"), "published_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()}
    fetch.run_fetch(7, store=db, client=FakeYouTube([clip]), path=path, pause=lambda s: None)
    analyse.run(db, "a", SYMBOLS, FakeModel())
    (path.parent / "nse_symbols.json").write_text(json.dumps(SYMBOLS), encoding="utf-8")
    monkeypatch.setattr(config, "DATA_DIR", path.parent)
    monkeypatch.setattr(config, "SYMBOLS_PATH", path.parent / "nse_symbols.json")
    monkeypatch.setattr(config, "YOUTUBE_PATH", path)
    monkeypatch.setattr(market_prices, "download_closes", lambda *a: {})
    return db


def test_youtube_board_has_the_shared_controls(youtube_project):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    at.switch_page("ui/youtube_board.py")
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert list(at.dataframe[0].value.columns[:6]) == LEAD
    for key in ("yt_cap", "yt_sector", "yt_industry", "yt_kinds"):
        assert at.multiselect(key=key)
    assert at.selectbox(key="yt_page_size").value == 20
    assert at.text_input(key="yt_search") is not None
    # A search with the X-style prefix still finds the symbol.
    at.text_input(key="yt_search").set_value("$bel").run()
    assert not at.exception and len(at.dataframe[0].value) == 1


# --- the price update and summary are not repeated for nothing --------------------------
from datetime import datetime, timedelta, timezone  # noqa: E402

from stocktracker.analysis import leaderboard  # noqa: E402
from stocktracker.market import board_prices  # noqa: E402
from tests.test_onboarding import env, pages  # noqa: E402,F401  (fixtures)


def test_price_update_and_summary_are_reused_until_the_data_changes(pages, monkeypatch):  # noqa: F811
    open_page, db = pages
    updates, builds = [], []
    real_build = leaderboard.build_summary
    monkeypatch.setattr(board_prices, "update", lambda *a, **k: updates.append(1) or {"error": None})
    monkeypatch.setattr(leaderboard, "build_summary",
                        lambda **k: builds.append(1) or real_build(**k))

    open_page("ui/stock_board.py")
    assert (len(updates), len(builds)) == (1, 1)
    open_page("ui/stock_board.py")  # a new browser session, same stored data
    assert (len(updates), len(builds)) == (1, 1)

    at = open_page("ui/stock_board.py")
    next(b for b in at.button if b.label == "Refresh view").click().run()  # forces both again
    assert (len(updates), len(builds)) == (2, 2)

    recent = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    db.save_tweets([{"id": "9", "handle": "A", "text": "$RELIANCE buy", "source": "apify",
                     "kind": "post", "thread_id": "9", "created_at": recent, "url": "u"}], [], {})
    open_page("ui/stock_board.py")  # new tweets: both run again
    assert (len(updates), len(builds)) == (3, 3)


def test_a_failed_price_update_is_tried_again_in_a_new_session(pages, monkeypatch):  # noqa: F811
    open_page, _ = pages
    updates = []
    monkeypatch.setattr(board_prices, "update",
                        lambda *a, **k: updates.append(1) or {"error": "OSError: offline"})
    at = open_page("ui/stock_board.py")
    assert any("Could not download prices" in w.value for w in at.warning)
    open_page("ui/stock_board.py")
    assert len(updates) == 2  # nothing was marked as done

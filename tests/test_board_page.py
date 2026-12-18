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

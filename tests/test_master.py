"""Master Board: stocks both X and YouTube looked at. Pure merging, no network."""
import json
from pathlib import Path

from streamlit.testing.v1 import AppTest

from stocktracker import config, storage
from stocktracker.analysis import master

ROOT = Path(__file__).resolve().parent.parent
LATE, EARLY = "2026-12-14T10:00:00+00:00", "2026-12-10T10:00:00+00:00"


def x_row(symbol, handles=1, mentions=1, at=EARLY):
    return {"symbol": symbol, "company": symbol + " Ltd", "cap": None, "sector": "Power",
            "industry": None, "unique_handles": handles, "total_mentions": mentions,
            "bullish_mentions": 1, "quoting_handles": ["a"] * handles, "latest_post_at": at,
            "posts": [{"id": symbol}]}


def yt_row(symbol, channels=1, videos=1, at=EARLY):
    return {"symbol": symbol, "company": symbol + " Ltd", "cap": "Large Cap", "sector": None,
            "industry": "Defence", "unique_channels": channels, "total_videos": videos,
            "buy_videos": 1, "channels": ["c"] * channels, "categories": ["analysis"],
            "latest_video_at": at, "videos": [{"video_id": symbol}]}


def test_only_stocks_on_both_boards_are_kept():
    rows = master.merge([x_row("BEL"), x_row("INFY")], [yt_row("BEL"), yt_row("IRCTC")])
    assert [r["symbol"] for r in rows] == ["BEL"]
    row = rows[0]
    assert row["rank"] == 1 and row["posts"] == [{"id": "BEL"}] and row["videos"] == [{"video_id": "BEL"}]
    # a field one board does not know is taken from the other
    assert (row["cap"], row["sector"], row["industry"]) == ("Large Cap", "Power", "Defence")
    json.dumps(rows)


def test_ranked_by_handles_plus_channels_then_mentions_then_newest():
    x = [x_row("A", 1, 1), x_row("B", 2, 1), x_row("C", 1, 3), x_row("D", 1, 1, LATE)]
    y = [yt_row("A", 1, 1), yt_row("B", 1, 1), yt_row("C", 1, 1), yt_row("D", 1, 1)]
    rows = master.merge(x, y)
    assert [(r["symbol"], r["unique_sources"]) for r in rows] == [
        ("B", 3), ("C", 2), ("D", 2), ("A", 2)]
    assert rows[2]["latest_at"] == LATE


def price(first, added, latest=110.0, mention=100.0, change=10.0, added_price=105.0):
    return {"first_mention_at": first, "added_at": added, "mention_price": mention,
            "mention_change": change, "added_price": added_price, "added_price_date": "d",
            "added_change": 4.0, "latest": latest, "latest_date": "2026-12-12"}


def test_prices_take_the_earlier_mention_and_the_earlier_addition():
    x = {"BEL": price(EARLY, LATE, mention=90.0), "ONLYX": price(EARLY, EARLY)}
    y = {"BEL": price(LATE, EARLY, mention=99.0, added_price=101.0), "ONLYY": price(LATE, LATE)}
    out = master.merge_prices(x, y)
    assert out["BEL"]["mention_price"] == 90.0 and out["BEL"]["first_mention_at"] == EARLY
    assert out["BEL"]["added_at"] == EARLY and out["BEL"]["added_price"] == 101.0
    assert out["ONLYX"] == x["ONLYX"] and out["ONLYY"] == y["ONLYY"]


def test_page_asks_for_both_sources_and_never_fetches(tmp_path, monkeypatch):
    """conftest blocks Apify and YouTube, so a fetch would fail the page."""
    storage.get_storage(tmp_path)
    (tmp_path / "nse_symbols.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "SYMBOLS_PATH", tmp_path / "nse_symbols.json")
    monkeypatch.setattr(config, "HANDLES_PATH", tmp_path / "handles.md")
    monkeypatch.setattr(config, "YOUTUBE_PATH", tmp_path / "youtube.md")
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    at.switch_page("ui/master_board.py")
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert "needs both" in at.info[0].value


def test_page_lists_a_stock_both_sources_named(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from stocktracker import sources
    from stocktracker.handles import parse_handles
    from stocktracker.market import prices as market_prices
    from stocktracker.youtube import analyse, fetch
    from tests.test_youtube import FakeModel, FakeYouTube, SYMBOLS, video

    db = storage.get_storage(tmp_path)
    (tmp_path / "nse_symbols.json").write_text(json.dumps(SYMBOLS), encoding="utf-8")
    (tmp_path / "handles.md").write_text("- A\n", encoding="utf-8")
    (tmp_path / "youtube.md").write_text("- https://www.youtube.com/@Groww\n", encoding="utf-8")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "SYMBOLS_PATH", tmp_path / "nse_symbols.json")
    monkeypatch.setattr(config, "YOUTUBE_PATH", tmp_path / "youtube.md")
    monkeypatch.setattr(sources, "SOURCES", {"x": sources.Source(
        "x", "X (Twitter)", tmp_path / "handles.md", parse_handles, "https://x.com/{handle}")})
    monkeypatch.setattr(market_prices, "download_closes", lambda *a: {})

    recent = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    x = db.for_source("x")
    x.sync_handles(["A"])
    x.set_status("A", "approved")
    x.save_tweets([{"id": "1", "handle": "A", "text": "$BEL buy", "source": "apify",
                    "kind": "post", "thread_id": "1", "created_at": recent,
                    "url": "https://x.com/A/status/1"}], [], {})
    clip = {**video("a"), "published_at": recent}
    fetch.run_fetch(7, store=db, client=FakeYouTube([clip]), path=tmp_path / "youtube.md",
                    pause=lambda s: None)
    analyse.run(db, "a", SYMBOLS, FakeModel())

    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    at.switch_page("ui/master_board.py")
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert [m.value for m in at.metric][:1] == ["1"] and len(at.dataframe) == 1
    assert at.dataframe[0].value["Symbol"].tolist()[0].endswith("#BEL")


# --- history -----------------------------------------------------------------------
def history_project(tmp_path):
    """BEL: tweeted 9 days ago, in a video 2 days ago -> common since 2 days ago."""
    from datetime import datetime, timedelta, timezone
    from stocktracker.youtube import analyse, fetch
    from tests.test_youtube import FakeModel, FakeYouTube, SYMBOLS, video
    now = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
    db = storage.get_storage(tmp_path)
    handles = tmp_path / "handles.md"
    handles.write_text("- A\n", encoding="utf-8")
    (tmp_path / "youtube.md").write_text("- https://www.youtube.com/@Groww\n", encoding="utf-8")
    x = db.for_source("x")
    x.sync_handles(["A"])
    x.set_status("A", "approved")
    x.save_tweets([{"id": "1", "handle": "A", "text": "$BEL buy", "source": "apify", "kind": "post",
                    "thread_id": "1", "created_at": (now - timedelta(days=9)).isoformat(),
                    "url": "u"}], [], {})
    clip = {**video("a", days=2)}
    fetch.run_fetch(7, store=db, client=FakeYouTube([clip]), path=tmp_path / "youtube.md",
                    now=now, pause=lambda s: None)
    analyse.run(db, "a", SYMBOLS, FakeModel())
    return db, x, handles, SYMBOLS, now


def yahoo(symbols, start, end):
    return {s: {"2026-12-11": 100.0, "2026-12-12": 101.0, "2026-12-14": 110.0} for s in symbols}


def test_a_stock_is_recorded_from_the_day_it_became_common(tmp_path, monkeypatch):
    from stocktracker import sources
    db, x, handles, symbols, now = history_project(tmp_path)
    monkeypatch.setattr(config, "HANDLES_PATH", handles)
    report = master.record(x, handles, db, symbols, now, downloader=yahoo)
    assert report["added"] == 1
    row = db.master_stocks()["BEL"]
    assert row["became_common_at"].startswith("2026-12-12")  # the video, not the earlier tweet
    assert (row["entry_price"], row["entry_price_date"]) == (101.0, "2026-12-12")
    assert (row["handles_then"], row["channels_then"]) == (1, 1)

    again = master.record(x, handles, db, symbols, now, downloader=yahoo)
    assert again["added"] == 0 and len(db.master_stocks()) == 1  # recorded once
    assert db.board_stocks() == {}  # the per-source tables are not touched


def test_performance_is_read_from_stored_prices(tmp_path):
    db, x, handles, symbols, now = history_project(tmp_path)
    master.record(x, handles, db, symbols, now, downloader=yahoo)
    [row] = master.performance(db, {"BEL"}, now)
    assert row["entry_price"] == 101.0 and row["latest"] == 110.0
    assert round(row["since_entry"], 2) == round(9 / 101 * 100, 2) and row["on_board"] is True
    assert (row["after_7d"], row["after_30d"], row["after_90d"]) == (None, None, None)  # too soon
    assert master.performance(db, set(), now)[0]["on_board"] is False


def test_entry_price_is_filled_once_the_session_has_closed(tmp_path):
    db, x, handles, symbols, now = history_project(tmp_path)
    master.record(x, handles, db, symbols, now, downloader=lambda s, a, b: {k: {} for k in s})
    assert db.master_stocks()["BEL"]["entry_price"] is None
    db.save_prices("BEL", {"2026-12-12": 101.0}, "2026-12-01", "2026-12-14")
    assert master.settle(db, now) == 1
    assert db.master_stocks()["BEL"]["entry_price"] == 101.0


def test_history_page_says_nothing_is_recorded_yet(tmp_path, monkeypatch):
    storage.get_storage(tmp_path)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "SYMBOLS_PATH", tmp_path / "nse_symbols.json")
    (tmp_path / "nse_symbols.json").write_text("{}", encoding="utf-8")
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    at.switch_page("ui/master_history.py")
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert "Nothing recorded yet" in at.info[0].value

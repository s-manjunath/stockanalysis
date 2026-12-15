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

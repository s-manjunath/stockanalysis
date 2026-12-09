"""Stock Board prices and screener.in links, with fake closes (no network)."""
from datetime import datetime, timezone

import pytest

from stocktracker import config
from stocktracker.market import board_prices

from test_onboarding import env, pages  # noqa: F401  (fixtures)


def at(day, hour=10):
    """A time in India, as UTC (December 2026 unless a full date is given)."""
    y, m, d = (2026, 12, day) if isinstance(day, int) else day
    return datetime(y, m, d, hour, tzinfo=config.IST).astimezone(timezone.utc)


# 30 Nov is a Monday; 5-6 Dec a weekend.
CLOSES = {"2026-11-30": 100.0, "2026-12-01": 110.0, "2026-12-02": 120.0, "2026-12-03": 130.0,
          "2026-12-04": 150.0, "2026-12-07": 165.0}


def post(pid, text, when, thread=None):
    return {"id": pid, "handle": "A", "text": text, "source": "apify", "kind": "post",
            "thread_id": thread or pid, "created_at": when.isoformat(), "url": "u"}


class Yahoo:
    def __init__(self, closes=CLOSES):
        self.closes, self.calls = closes, []

    def __call__(self, symbols, start, end):
        self.calls.append(sorted(symbols))
        return {s: {d: c for d, c in self.closes.items() if start.isoformat() <= d <= end.isoformat()}
                for s in symbols}


@pytest.fixture
def project(env):  # noqa: F811
    path, db = env
    db.sync_handles(["A", "B"])
    db.set_status("A", "approved")

    def update(now, yahoo):
        return board_prices.update(db, path / "handles.md", path / "nse_symbols.json", now, yahoo)

    return db, update


def test_last_close_day():
    assert str(board_prices.last_close_day(at(7, 15))) == "2026-12-04"  # Monday before the close
    assert str(board_prices.last_close_day(at(7, 16))) == "2026-12-07"
    assert str(board_prices.last_close_day(at(6, 20))) == "2026-12-04"  # Sunday


def test_first_mention_and_added_prices(project):
    db, update = project
    db.save_tweets([post("1", "$RELIANCE", at(1)), post("2", "$RELIANCE again", at(3))], [], {})
    assert update(at(3, 20), Yahoo())["added"] == 1
    row = board_prices.figures(db, at(3, 20))["RELIANCE"]
    assert (row["mention_price"], row["mention_price_date"]) == (110.0, "2026-12-01")
    assert (row["added_price"], row["latest"]) == (130.0, 130.0)
    assert row["mention_change"] == pytest.approx(18.1818, abs=1e-3) and row["added_change"] == 0


def test_weekend_mention_waits_for_the_next_session(project):
    db, update = project
    db.save_tweets([post("1", "$RELIANCE", at(5))], [], {})  # Saturday
    update(at(5, 20), Yahoo())
    row = board_prices.figures(db, at(5, 20))["RELIANCE"]
    assert row["mention_price"] is None and row["added_price"] == 150.0  # Friday's close
    update(at((2027, 1, 4), 20), Yahoo())  # a later day: Monday 7 Dec's close is there
    row = board_prices.figures(db, at((2027, 1, 4), 20))["RELIANCE"]
    assert (row["mention_price"], row["mention_price_date"]) == (165.0, "2026-12-07")
    assert row["added_price"] == 150.0  # as recorded


def test_recorded_values_stay_and_the_mention_only_moves_earlier(project):
    db, update = project
    db.save_tweets([post("1", "$RELIANCE", at(2))], [], {})
    update(at(2, 20), Yahoo())
    first = db.board_stocks()["RELIANCE"]
    db.save_tweets([], [], {})  # the post is gone: the stock stays tracked
    update(at(4, 20), Yahoo())
    assert db.board_stocks()["RELIANCE"] == first
    db.save_tweets([post("0", "$RELIANCE", at((2026, 11, 30)))], [], {})  # an older post turns up
    update(at(4, 20), Yahoo())
    row = db.board_stocks()["RELIANCE"]
    assert (row["mention_price"], row["added_price"], row["added_at"]) == (100.0, 120.0, first["added_at"])


def test_a_stock_named_later_in_a_thread_counts_from_that_post(project):
    db, update = project
    db.save_tweets([post("1", "a thread", at(1), "t"), post("2", "$RELIANCE", at(3), "t")], [], {})
    update(at(4, 20), Yahoo())
    assert db.board_stocks()["RELIANCE"]["mention_price_date"] == "2026-12-03"


def test_downloads_once_per_close(project):
    db, update = project
    db.save_tweets([post("1", "$RELIANCE", at(1))], [], {})
    yahoo = Yahoo()
    update(at(3, 20), yahoo)
    update(at(3, 21), yahoo)
    assert len(yahoo.calls) == 1
    update(at((2027, 1, 4), 20), yahoo)  # a newer close than the last download
    assert len(yahoo.calls) == 2


def test_yahoo_failure_still_records_and_fills_later(project):
    db, update = project
    db.save_tweets([post("1", "$RELIANCE", at(1))], [], {})

    def down(*args):
        raise ConnectionError("offline")

    assert "offline" in update(at(2, 20), down)["error"]
    assert db.board_stocks()["RELIANCE"]["added_price"] is None
    update(at(4, 20), Yahoo())
    row = db.board_stocks()["RELIANCE"]
    assert (row["added_price"], row["added_price_date"]) == (120.0, "2026-12-02")  # as of when added


def test_screener_links():
    assert board_prices.screener_url("M&M") == "https://www.screener.in/company/M&M/"
    assert board_prices.screener_url("BEL", "Bharat Electronics Limited") == (
        "https://www.screener.in/company/BEL/#Bharat Electronics Limited")


def test_board_page_records_the_stocks_without_network(pages):  # noqa: F811
    open_page, db = pages
    at_page = open_page("ui/stock_board.py")  # conftest blocks Yahoo: shows the warning
    assert any("Could not download prices" in w.value for w in at_page.warning)
    assert list(db.board_stocks()) == ["RELIANCE"]
    open_page("ui/tables/prices.py")

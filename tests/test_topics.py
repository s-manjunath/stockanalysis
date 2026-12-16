"""Topics: sectors and industries from named stocks, themes from keywords."""
from stocktracker import storage
from stocktracker.analysis import themes, topics
from stocktracker.market.symbols import SymbolMatcher

SYMBOLS = {
    "HAL": {"name": "Hindustan Aeronautics", "aliases": ["Hindustan Aeronautics"],
            "sector": "Industrials", "industry": "Aerospace & Defense"},
    "SBIN": {"name": "State Bank of India", "aliases": ["State Bank of India"],
             "sector": "Financial Services", "industry": "Banks - Regional"},
    "NOSECTOR": {"name": "No Sector Ltd", "aliases": ["No Sector Ltd"]},
}


def rows(text: str, symbols=SYMBOLS):
    return topics.topics_for(text, SymbolMatcher(symbols), symbols)


def test_named_stock_gives_sector_and_industry():
    got = {(k, l) for k, l, _, _ in rows("$HAL looks strong")}
    assert ("sector", "Industrials") in got and ("industry", "Aerospace & Defense") in got


def test_theme_by_keyword():
    assert "Defence" in themes.find_themes("Defence stocks rally on missile order")
    assert themes.find_themes("good morning") == []


def test_stock_without_sector_adds_nothing():
    assert rows("$NOSECTOR is up") == []


def test_each_label_once_per_tweet():
    got = rows("$HAL and Hindustan Aeronautics order win, order book strong")
    assert len({(k, l) for k, l, _, _ in got}) == len(got)


def test_list_tweet_adds_no_sector(monkeypatch):
    monkeypatch.setattr(topics, "MAX_STOCKS", 1)
    got = rows("$HAL $SBIN gained. Defence is hot")
    assert {k for k, *_ in got} == {"theme"}


def test_rebuild_is_idempotent(tmp_path):
    db = storage.get_storage(tmp_path)
    x = db.dashboard()
    x.sync_handles(["A"])
    x.save_tweets([{"id": "1", "handle": "A", "text": "$HAL defence order win", "source": "apify",
                    "kind": "post", "created_at": "2026-01-01T00:00:00+00:00", "url": "u"}], [], {})
    built = topics.build(db.all_tweets(), SYMBOLS)
    db.replace_topics(built)
    db.replace_topics(built)
    stored = db.topics()
    assert len(stored) == len(built) > 0
    assert {r["handle"] for r in stored} == {"A"} and db.topics_built_at()

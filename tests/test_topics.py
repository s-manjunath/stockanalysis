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


def test_video_counts_a_stock_only_when_named_twice():
    once = "Today we look at Hindustan Aeronautics for a minute."
    twice = once + " " * 500 + "Hindustan Aeronautics has strong orders, said the host."
    matcher = SymbolMatcher(SYMBOLS)
    assert topics.video_topics_for(once, matcher, SYMBOLS) == []
    got = {(k, l) for k, l, _, _ in topics.video_topics_for(twice, matcher, SYMBOLS)}
    assert ("sector", "Industrials") in got


def test_video_theme_needs_three_hits():
    matcher = SymbolMatcher(SYMBOLS)
    assert topics.video_topics_for("one mention of defence", matcher, SYMBOLS) == []
    labels = {l for _, l, _, _ in topics.video_topics_for(
        "defence order, defence budget, more defence news", matcher, SYMBOLS)}
    assert "Defence" in labels


def test_video_names_at_most_eight_stocks():
    symbols = {f"S{i}AAA": {"aliases": [f"Company{i}x"], "sector": f"Sec{i}"} for i in range(12)}
    text = " ".join(f"Company{i}x" for i in range(12)) * 1
    text = (text + " " * 450) * 2
    got = topics.named_often(text, SymbolMatcher(symbols))
    assert len(got) == 8


def test_build_videos_and_storage(tmp_path):
    store = storage.get_storage(tmp_path)
    store.yt_sync_channels([("@chan", "https://www.youtube.com/@chan")])
    chan = store.yt_channels()[0]["id"]
    store.yt_save_video({"video_id": "v1", "channel_ref": chan, "title": "Defence stocks",
                         "url": "https://youtu.be/v1", "description": "", "kind": "video",
                         "published_at": "2026-12-01T05:00:00+00:00", "transcript_status": "ok"},
                        {"language": "en", "kind": "manual",
                         "segments": [[0, "defence order"], [5, "defence budget"], [9, "defence"]]})
    videos = store.yt_texts()
    assert "defence budget" in videos[0]["captions"]
    rows = topics.build_videos(videos, SYMBOLS)
    assert {r["label"] for r in rows} == {"Defence"} and rows[0]["video_id"] == "v1"
    store.replace_video_topics(rows)
    got = store.video_topics()
    assert got[0]["channel"] == "@chan" and got[0]["url"] == "https://youtu.be/v1"
    assert store.video_topics(since="2027-01-01T00:00:00+00:00") == []
    assert store.video_topics_built_at()


def test_tweet_topics_carry_a_bullish_flag():
    tweets = [{"id": "1", "handle_id": 1, "created_at": "2026-12-01T00:00:00+00:00",
               "text": "Buy $HAL, target 5000"},
              {"id": "2", "handle_id": 1, "created_at": "2026-12-01T00:00:00+00:00",
               "text": "$HAL results out today"}]
    flags = {r["tweet_id"]: r["bullish"] for r in topics.build(tweets, SYMBOLS)}
    assert flags == {"1": 1, "2": 0}


def test_video_is_bullish_only_when_cues_are_frequent():
    cues = "buy target breakout entry stop loss " * 3
    assert topics.video_is_bullish(cues + "word " * 100)
    assert not topics.video_is_bullish("one buy " + "word " * 100)
    assert not topics.video_is_bullish(cues + "word " * 5000)   # a long talk with a few cues


def test_old_topic_tables_gain_the_bullish_column(tmp_path):
    import sqlite3
    storage.get_storage(tmp_path)
    db = tmp_path / "tracker.db"
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE tweet_topics DROP COLUMN bullish")
    storage.get_storage(tmp_path)
    with sqlite3.connect(db) as conn:
        assert "bullish" in {r[1] for r in conn.execute("PRAGMA table_info(tweet_topics)")}


def test_video_topics_window_is_since_inclusive_until_exclusive(tmp_path):
    store = storage.get_storage(tmp_path)
    store.yt_sync_channels([("@chan", "https://www.youtube.com/@chan")])
    chan = store.yt_channels()[0]["id"]
    rows = []
    for vid, day in (("a", "2026-11-10"), ("b", "2026-12-01")):
        store.yt_save_video({"video_id": vid, "channel_ref": chan, "title": "t", "url": "u",
                             "description": "", "kind": "video", "transcript_status": "no_captions",
                             "published_at": f"{day}T05:00:00+00:00"})
        rows.append({"video_id": vid, "channel_ref": chan, "published_at": f"{day}T05:00:00+00:00",
                     "kind": "theme", "label": "Defence", "via": "keyword", "symbol": None, "bullish": 0})
    store.replace_video_topics(rows)
    got = store.video_topics(since="2026-11-01T00:00:00+00:00", until="2026-12-01T05:00:00+00:00")
    assert [r["video_id"] for r in got] == ["a"]

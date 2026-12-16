"""Creator type: cue-word scoring, storage and the added handles columns."""
import sqlite3

from stocktracker import storage
from stocktracker.analysis import creator_type as ct


def many(text: str, n: int = 20) -> list[str]:
    return [text] * n


def test_momentum_handle():
    out = ct.classify(many("RELIANCE breakout above 1300, SL 1250, target 1400") + many("good morning", 5))
    assert out["creator_type"] == "momentum_swing"
    assert out["confidence"] > 0


def test_long_term_handle():
    out = ct.classify(many("A long term compounder, accumulate for 5 years via SIP"))
    assert out["creator_type"] == "long_term"


def test_educator_handle():
    out = ct.classify(many("Thread: how to avoid the 3 biggest mistakes, a lesson for beginners"))
    assert out["creator_type"] == "educator"


def test_too_few_tweets():
    assert ct.classify(["breakout"])["creator_type"] == "too_few"


def test_unclear_when_nothing_matches():
    assert ct.classify(many("good morning everyone"))["creator_type"] == "unclear"


def test_mixed_when_two_families_tie():
    out = ct.classify(many("breakout setup") + many("long term compounder"))
    assert out["creator_type"] == "mixed"


def test_store_roundtrip_and_dedup(tmp_path):
    db = storage.get_storage(tmp_path)
    x = db.dashboard()
    x.sync_handles(["A"])
    post = {"id": "1", "handle": "A", "text": "breakout, SL and target", "source": "apify",
            "kind": "post", "created_at": "2026-01-01T00:00:00+00:00", "url": "u"}
    posts = [{**post, "id": str(i)} for i in range(12)]
    x.save_tweets(posts, [], {})
    db.backtest().save_tweets([posts[0]], [], {})        # same id again: counted once
    assert len(db.all_tweets()) == 12
    results = ct.analyse_handles(db)
    db.set_creator_types(results)
    row = db.list_handles()[0]
    assert row["creator_type"] == "momentum_swing" and row["creator_analysed_at"]


def test_old_database_gets_the_new_columns(tmp_path):
    path = tmp_path / "tracker.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE handles (id INTEGER PRIMARY KEY AUTOINCREMENT, handle TEXT NOT NULL "
                 "COLLATE NOCASE, active INTEGER NOT NULL DEFAULT 1, added_at TEXT NOT NULL, "
                 "removed_at TEXT, coverage_since TEXT, last_fetched_at TEXT, "
                 "source TEXT NOT NULL DEFAULT 'x', status TEXT NOT NULL DEFAULT 'pending', "
                 "status_changed_at TEXT, UNIQUE (source, handle))")
    conn.execute("INSERT INTO handles(handle, added_at) VALUES('A', 'now')")
    conn.commit(); conn.close()
    db = storage.get_storage(tmp_path)
    assert db.list_handles()[0]["creator_type"] is None


def test_video_channel_needs_cues_to_repeat_inside_a_video():
    swing = "breakout above resistance, stop loss below, target next, swing setup, volume rising"
    chatter = "welcome back everyone, like and subscribe, one breakout today " + "word " * 400
    out = ct.classify_videos([swing] * 6 + [chatter] * 4)
    assert out["creator_type"] == "momentum_swing" and out["videos"] == 10
    assert ct.classify_videos([chatter] * 8)["creator_type"] == "unclear"


def test_too_few_videos():
    assert ct.classify_videos(["breakout"] * 2)["creator_type"] == "too_few"


def test_channel_creator_type_is_stored_and_old_databases_gain_the_columns(tmp_path):
    db = tmp_path / "tracker.db"
    store = storage.get_storage(tmp_path)
    store.yt_sync_channels([("@chan", "https://www.youtube.com/@chan")])
    channel = store.yt_channels()[0]["id"]
    for i in range(6):
        store.yt_save_video({"video_id": f"v{i}", "channel_ref": channel, "title": "t", "url": "u",
                             "description": "long term compounder, accumulate, valuation, dividend",
                             "kind": "video", "published_at": "2026-12-01T05:00:00+00:00",
                             "transcript_status": "no_captions"})
    results = ct.analyse_channels(store)
    assert results[channel]["creator_type"] == "long_term"
    store.yt_set_creator_types(results)
    assert store.yt_channels()[0]["creator_type"] == "long_term"
    with sqlite3.connect(db) as conn:   # an old database without the columns
        conn.execute("ALTER TABLE yt_channels DROP COLUMN creator_type")
    storage.get_storage(tmp_path)
    with sqlite3.connect(db) as conn:
        assert "creator_type" in {r[1] for r in conn.execute("PRAGMA table_info(yt_channels)")}

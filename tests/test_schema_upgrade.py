"""An older database (without this branch's tables and columns) is upgraded when opened."""
import sqlite3

from stocktracker import storage


def shape(db) -> tuple[dict, set]:
    with sqlite3.connect(db) as conn:
        tables = {t: {r[1] for r in conn.execute(f"PRAGMA table_info({t})")}
                  for (t,) in conn.execute(
                      "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        indexes = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'")}
    return tables, indexes


def test_old_database_gets_every_new_table_and_column(tmp_path):
    fresh = tmp_path / "fresh"
    old = tmp_path / "old"
    storage.get_storage(fresh)
    storage.get_storage(old)
    with sqlite3.connect(old / "tracker.db") as conn:      # make it look like the main branch's
        conn.execute("DROP TABLE tweet_topics")
        conn.execute("DROP TABLE yt_video_topics")
        for table in ("handles", "yt_channels"):
            for column in ("creator_type", "creator_confidence", "creator_scores",
                           "creator_analysed_at"):
                conn.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
    storage.get_storage(old)                                # opening upgrades it
    assert shape(old / "tracker.db") == shape(fresh / "tracker.db")


def test_first_version_of_topic_tables_gets_the_bullish_column(tmp_path):
    storage.get_storage(tmp_path)
    with sqlite3.connect(tmp_path / "tracker.db") as conn:
        conn.execute("ALTER TABLE tweet_topics DROP COLUMN bullish")
        conn.execute("ALTER TABLE yt_video_topics DROP COLUMN bullish")
    storage.get_storage(tmp_path)
    tables, _ = shape(tmp_path / "tracker.db")
    assert "bullish" in tables["tweet_topics"] and "bullish" in tables["yt_video_topics"]

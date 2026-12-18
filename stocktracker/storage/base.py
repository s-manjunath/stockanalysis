"""Connection handling shared by the storage parts."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from stocktracker.storage.schema import (CHANNELS_ADDED_COLUMNS, DEFAULT_SOURCE,
                                         HANDLES_ADDED_COLUMNS, SCHEMA, SCOPES, TABLES,
                                         TOPIC_ADDED_COLUMNS)

def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class BaseStore:
    """The connection, the scope (which tweet tables) and the source."""

    def __init__(self, db_path: Path | str, scope: str = "dashboard", source: str = DEFAULT_SOURCE):
        if scope not in SCOPES:
            raise ValueError(f"Unknown scope {scope!r}; expected one of {sorted(SCOPES)}")
        self.db_path = Path(db_path)
        self.scope = scope
        self.source = source
        self.t_tweets, self.t_comments, self.t_runs, self._meta_prefix, raw_sub = SCOPES[scope]
        self.data_dir = self.db_path.parent
        self.raw_dir = self.data_dir / raw_sub
        self.data_dir.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)
            for table, added in (("handles", HANDLES_ADDED_COLUMNS),
                                 ("yt_channels", CHANNELS_ADDED_COLUMNS),
                                 ("tweet_topics", TOPIC_ADDED_COLUMNS),
                                 ("yt_video_topics", TOPIC_ADDED_COLUMNS)):
                have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
                for name, kind in added:
                    if name not in have:
                        conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
            conn.commit()

    def backtest(self):
        """The same database, using the Backtest & Track Record tweet tables."""
        return type(self)(self.db_path, scope="backtest", source=self.source)

    def dashboard(self):
        return type(self)(self.db_path, scope="dashboard", source=self.source)

    def for_source(self, source: str):
        return type(self)(self.db_path, scope=self.scope, source=source)

    def _key(self, name: str) -> str:
        return self._meta_prefix + name

    @contextmanager
    def _tx(self):
        """A connection with one transaction: committed on success, rolled back on error."""
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def _set_meta(conn, key: str, value) -> None:
        conn.execute("INSERT INTO meta(key, value) VALUES(?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                     (key, json.dumps(value, ensure_ascii=False, default=str)))

    @staticmethod
    def _get_meta(conn, key: str, default=None):
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def mark(self, name: str):
        """A small saved note for this source (e.g. what the last price update covered)."""
        with self._tx() as conn:
            return self._get_meta(conn, self._key("mark_" + name))

    def set_mark(self, name: str, value) -> None:
        with self._tx() as conn:
            self._set_meta(conn, self._key("mark_" + name), value)

    def _bump(self, conn) -> None:
        key = self._key("data_version")
        self._set_meta(conn, key, self._get_meta(conn, key, 0) + 1)

    def _handle_id(self, conn, handle: str) -> int:
        """Id for a handle, adding an inactive row if handles.md never listed it."""
        row = conn.execute("SELECT id FROM handles WHERE source = ? AND handle = ?",
                           (self.source, handle)).fetchone()
        if row:
            return row[0]
        return conn.execute("INSERT INTO handles(source, handle, active, added_at) VALUES(?, ?, 0, ?)",
                            (self.source, handle, _now_iso())).lastrowid

    def counts(self) -> dict:
        with self._tx() as conn:
            return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}

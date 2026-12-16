"""Sectors, industries and themes found in tweets (derived; rebuilt in full)."""
from __future__ import annotations

from stocktracker.storage.base import _now_iso


class TopicStore:
    def replace_topics(self, rows: list[dict]) -> None:
        """Replace every stored topic with `rows`
        (tweet_id, handle_id, created_at, kind, label, via, symbol)."""
        with self._tx() as conn:
            conn.execute("DELETE FROM tweet_topics")
            conn.executemany(
                "INSERT OR IGNORE INTO tweet_topics(tweet_id, handle_id, created_at, kind, label, "
                "via, symbol) VALUES(:tweet_id, :handle_id, :created_at, :kind, :label, :via, :symbol)",
                rows)
            self._set_meta(conn, "topics_built_at", _now_iso())

    def topics(self, since: str | None = None) -> list[dict]:
        """Stored topics with the handle's name, newest tweet first."""
        sql = ("SELECT p.*, h.handle FROM tweet_topics p JOIN handles h ON h.id = p.handle_id "
               "WHERE h.source = ?" + (" AND p.created_at >= ?" if since else "")
               + " ORDER BY p.created_at DESC")
        with self._tx() as conn:
            return [dict(r) for r in conn.execute(sql, (self.source, since) if since else (self.source,))]

    def topics_built_at(self) -> str | None:
        with self._tx() as conn:
            return self._get_meta(conn, "topics_built_at")

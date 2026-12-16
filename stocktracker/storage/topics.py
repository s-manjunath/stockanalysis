"""Sectors, industries and themes found in tweets (derived; rebuilt in full)."""
from __future__ import annotations

from stocktracker.storage.base import _now_iso


class TopicStore:
    def replace_topics(self, rows: list[dict]) -> None:
        """Replace every stored topic with `rows`
        (tweet_id, handle_id, created_at, kind, label, via, symbol, bullish)."""
        with self._tx() as conn:
            conn.execute("DELETE FROM tweet_topics")
            conn.executemany(
                "INSERT OR IGNORE INTO tweet_topics(tweet_id, handle_id, created_at, kind, label, "
                "via, symbol, bullish) VALUES(:tweet_id, :handle_id, :created_at, :kind, :label, "
                ":via, :symbol, :bullish)",
                rows)
            self._set_meta(conn, "topics_built_at", _now_iso())

    def topics(self, since: str | None = None, until: str | None = None) -> list[dict]:
        """Stored topics with the handle's name, newest tweet first.
        `since` is inclusive, `until` exclusive."""
        sql = ("SELECT p.*, h.handle FROM tweet_topics p JOIN handles h ON h.id = p.handle_id "
               "WHERE h.source = ?" + (" AND p.created_at >= ?" if since else "")
               + (" AND p.created_at < ?" if until else "") + " ORDER BY p.created_at DESC")
        args = [self.source, *(a for a in (since, until) if a)]
        with self._tx() as conn:
            return [dict(r) for r in conn.execute(sql, args)]

    def topics_built_at(self) -> str | None:
        with self._tx() as conn:
            return self._get_meta(conn, "topics_built_at")

    # --- videos ---------------------------------------------------------------
    def replace_video_topics(self, rows: list[dict]) -> None:
        """Replace every stored video topic with `rows`
        (video_id, channel_ref, published_at, kind, label, via, symbol, bullish)."""
        with self._tx() as conn:
            conn.execute("DELETE FROM yt_video_topics")
            conn.executemany(
                "INSERT OR IGNORE INTO yt_video_topics(video_id, channel_ref, published_at, kind, "
                "label, via, symbol, bullish) VALUES(:video_id, :channel_ref, :published_at, :kind, "
                ":label, :via, :symbol, :bullish)", rows)
            self._set_meta(conn, "video_topics_built_at", _now_iso())

    def video_topics(self, since: str | None = None, until: str | None = None) -> list[dict]:
        """Stored video topics with the channel's name and the video's title and link,
        newest video first. Only active channels. `since` is inclusive, `until` exclusive."""
        sql = ("SELECT p.*, c.handle, COALESCE(c.title, c.handle) AS channel, v.title, v.url "
               "FROM yt_video_topics p JOIN yt_channels c ON c.id = p.channel_ref "
               "JOIN yt_videos v ON v.video_id = p.video_id WHERE c.active = 1"
               + (" AND p.published_at >= ?" if since else "")
               + (" AND p.published_at < ?" if until else "") + " ORDER BY p.published_at DESC")
        with self._tx() as conn:
            return [dict(r) for r in conn.execute(sql, [a for a in (since, until) if a])]

    def video_topics_built_at(self) -> str | None:
        with self._tx() as conn:
            return self._get_meta(conn, "video_topics_built_at")

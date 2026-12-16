"""YouTube channels, videos, captions, analyses and the fetch log (the yt_* tables)."""
from __future__ import annotations

import json

from stocktracker.storage.base import _now_iso

VERSION_KEY = "yt_data_version"
VIDEO_COLUMNS = ("video_id", "channel_ref", "title", "url", "description", "published_at",
                 "duration_seconds", "kind", "transcript_status", "transcript_note", "fetched_at")
ANALYSIS_COLUMNS = ("video_id", "created_at", "primary_category", "categories", "summary",
                    "result", "provider", "model", "prompt_version", "input_tokens",
                    "output_tokens", "cost_usd")
POINT_COLUMNS = ("position", "category", "text", "start_seconds")
CALL_COLUMNS = ("symbol", "name_as_said", "category", "action", "horizon", "entry", "target",
                "stop_loss", "reason", "quote", "start_seconds")

_LATEST = "SELECT MAX(id) FROM yt_analyses GROUP BY video_id"


def _insert(conn, table: str, columns: tuple, row: dict) -> int:
    return conn.execute(
        f"INSERT INTO {table}({', '.join(columns)}) VALUES({', '.join('?' * len(columns))})",
        [row.get(c) for c in columns]).lastrowid


class YouTubeStore:
    def _yt_bump(self, conn) -> None:
        self._set_meta(conn, VERSION_KEY, self._get_meta(conn, VERSION_KEY, 0) + 1)

    def yt_version(self) -> int:
        """Changes whenever stored YouTube data changes (for UI caching)."""
        with self._tx() as conn:
            return self._get_meta(conn, VERSION_KEY, 0)

    # --- channels ---------------------------------------------------------------
    def yt_sync_channels(self, channels: list[tuple[str, str]]) -> list[dict]:
        """Add new channels, re-activate returning ones, mark missing ones inactive."""
        now = _now_iso()
        wanted = {h.lower() for h, _ in channels}
        with self._tx() as conn:
            rows = {r["handle"].lower(): r for r in conn.execute("SELECT * FROM yt_channels")}
            changed = False
            for handle, url in channels:
                row = rows.get(handle.lower())
                if row is None:
                    conn.execute("INSERT INTO yt_channels(handle, url, added_at) VALUES(?, ?, ?)",
                                 (handle, url, now))
                    changed = True
                elif not row["active"]:
                    conn.execute("UPDATE yt_channels SET active = 1, removed_at = NULL WHERE id = ?",
                                 (row["id"],))
                    changed = True
            for key, row in rows.items():
                if key not in wanted and row["active"]:
                    conn.execute("UPDATE yt_channels SET active = 0, removed_at = ? WHERE id = ?",
                                 (now, row["id"]))
                    changed = True
            if changed:
                self._yt_bump(conn)
        return self.yt_channels(include_inactive=False)

    def yt_channels(self, include_inactive: bool = True) -> list[dict]:
        sql = ("SELECT c.*, COUNT(v.video_id) AS videos, "
               "COALESCE(SUM(v.transcript_status = 'ok'), 0) AS transcripts "
               "FROM yt_channels c LEFT JOIN yt_videos v ON v.channel_ref = c.id "
               + ("" if include_inactive else "WHERE c.active = 1 ")
               + "GROUP BY c.id ORDER BY c.id")
        with self._tx() as conn:
            return [dict(r) for r in conn.execute(sql)]

    def yt_update_channel(self, channel: int, **values) -> None:
        """Set channel_id, title or last_fetched_at; empty values are left alone."""
        names = [k for k in ("channel_id", "title", "last_fetched_at") if values.get(k)]
        if not names:
            return
        with self._tx() as conn:
            conn.execute(f"UPDATE yt_channels SET {', '.join(k + ' = ?' for k in names)} "
                         "WHERE id = ?", [*(values[k] for k in names), channel])
            self._yt_bump(conn)

    def yt_set_creator_types(self, results: dict[int, dict]) -> None:
        """Store creator-type results by channel id: {creator_type, confidence, scores}."""
        now = _now_iso()
        with self._tx() as conn:
            for channel_id, r in results.items():
                conn.execute(
                    "UPDATE yt_channels SET creator_type = ?, creator_confidence = ?, "
                    "creator_scores = ?, creator_analysed_at = ? WHERE id = ?",
                    (r["creator_type"], r["confidence"], json.dumps(r["scores"]), now, channel_id))
            self._yt_bump(conn)

    # --- videos and captions ----------------------------------------------------
    def yt_known_videos(self, channel: int) -> dict[str, dict]:
        with self._tx() as conn:
            return {r["video_id"]: dict(r) for r in conn.execute(
                "SELECT video_id, published_at, transcript_status FROM yt_videos "
                "WHERE channel_ref = ?", (channel,))}

    def yt_save_video(self, video: dict, transcript: dict | None = None) -> None:
        """Add or update one video. A stored transcript is only ever replaced, not removed."""
        row = {**video, "fetched_at": video.get("fetched_at") or _now_iso()}
        updates = ", ".join(f"{c} = excluded.{c}" for c in VIDEO_COLUMNS if c != "video_id")
        with self._tx() as conn:
            conn.execute(
                f"INSERT INTO yt_videos({', '.join(VIDEO_COLUMNS)}) "
                f"VALUES({', '.join('?' * len(VIDEO_COLUMNS))}) "
                f"ON CONFLICT(video_id) DO UPDATE SET {updates}",
                [row.get(c) for c in VIDEO_COLUMNS])
            if transcript:
                conn.execute("INSERT OR REPLACE INTO yt_transcripts VALUES(?,?,?,?,?)",
                             (row["video_id"], transcript["language"], transcript["kind"],
                              json.dumps(transcript["segments"], ensure_ascii=False),
                              row["fetched_at"]))
            self._yt_bump(conn)

    def yt_videos(self, since: str | None = None, video_id: str | None = None) -> list[dict]:
        """Videos of active channels, newest first, each with its latest analysis (or None)."""
        where, args = ["c.active = 1"], []
        if since:
            where.append("v.published_at >= ?"); args.append(since)
        if video_id:
            where.append("v.video_id = ?"); args.append(video_id)
        sql = ("SELECT v.*, c.handle, c.title AS channel, a.id AS analysis_id, a.primary_category, "
               "a.categories, a.summary, a.model, a.created_at AS analysed_at, "
               "t.language, t.caption_kind "
               "FROM yt_videos v JOIN yt_channels c ON c.id = v.channel_ref "
               f"LEFT JOIN yt_analyses a ON a.video_id = v.video_id AND a.id IN ({_LATEST}) "
               "LEFT JOIN yt_transcripts t ON t.video_id = v.video_id "
               f"WHERE {' AND '.join(where)} ORDER BY v.published_at DESC, v.video_id")
        with self._tx() as conn:
            rows = [dict(r) for r in conn.execute(sql, args)]
        for r in rows:
            r["channel"] = r["channel"] or r["handle"]
            r["categories"] = json.loads(r["categories"]) if r["categories"] else []
        return rows

    def yt_texts(self) -> list[dict]:
        """Every video of an active channel with its words (title, description, captions),
        newest first. For the free analyses; `text` is empty-captioned videos' title and
        description only."""
        sql = ("SELECT v.video_id, v.channel_ref, v.title, v.url, v.description, v.published_at, "
               "c.handle, c.title AS channel, t.segments "
               "FROM yt_videos v JOIN yt_channels c ON c.id = v.channel_ref "
               "LEFT JOIN yt_transcripts t ON t.video_id = v.video_id "
               "WHERE c.active = 1 ORDER BY v.published_at DESC, v.video_id")
        with self._tx() as conn:
            rows = [dict(r) for r in conn.execute(sql)]
        for r in rows:
            segments = json.loads(r.pop("segments")) if r["segments"] else []
            r["captions"] = " ".join(seg[1] for seg in segments)
            r["channel"] = r["channel"] or r["handle"]
        return rows

    def yt_transcript(self, video_id: str) -> dict | None:
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM yt_transcripts WHERE video_id = ?",
                               (video_id,)).fetchone()
        return {**dict(row), "segments": json.loads(row["segments"])} if row else None

    # --- analyses ---------------------------------------------------------------
    def yt_save_analysis(self, record: dict, points: list[dict], calls: list[dict]) -> None:
        row = {**record, "categories": json.dumps(record["categories"]),
               "result": json.dumps(record["result"], ensure_ascii=False)}
        with self._tx() as conn:
            analysis = _insert(conn, "yt_analyses", ANALYSIS_COLUMNS, row)
            for point in points:
                _insert(conn, "yt_points", ("analysis_id", *POINT_COLUMNS),
                        {**point, "analysis_id": analysis})
            for call in calls:
                _insert(conn, "yt_stock_calls", ("analysis_id", "video_id", *CALL_COLUMNS),
                        {**call, "analysis_id": analysis, "video_id": record["video_id"]})
            self._yt_bump(conn)

    def yt_analysis(self, video_id: str) -> dict | None:
        """The latest analysis of a video, with its points and stock calls."""
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM yt_analyses WHERE video_id = ? "
                               "ORDER BY id DESC LIMIT 1", (video_id,)).fetchone()
            if not row:
                return None
            points = [dict(r) for r in conn.execute(
                "SELECT * FROM yt_points WHERE analysis_id = ? ORDER BY position", (row["id"],))]
            calls = [dict(r) for r in conn.execute(
                "SELECT * FROM yt_stock_calls WHERE analysis_id = ? ORDER BY id", (row["id"],))]
        return {**dict(row), "categories": json.loads(row["categories"]),
                "result": json.loads(row["result"]), "points": points, "calls": calls}

    def yt_calls(self, since: str | None = None) -> list[dict]:
        """Stock calls in the latest analysis of each video of an active channel."""
        sql = ("SELECT k.*, v.title AS video_title, v.url AS video_url, v.published_at, "
               "c.handle, c.title AS channel "
               "FROM yt_stock_calls k JOIN yt_videos v ON v.video_id = k.video_id "
               "JOIN yt_channels c ON c.id = v.channel_ref "
               f"WHERE c.active = 1 AND k.analysis_id IN ({_LATEST})"
               + (" AND v.published_at >= ?" if since else "") + " ORDER BY k.id")
        with self._tx() as conn:
            return [{**dict(r), "channel": r["channel"] or r["handle"]}
                    for r in conn.execute(sql, (since,) if since else ())]

    # --- fetch log --------------------------------------------------------------
    def yt_append_run(self, report: dict) -> None:
        columns = ("started_at", "finished_at", "days", "new_videos", "transcripts", "errors",
                   "error", "report")
        with self._tx() as conn:
            _insert(conn, "yt_fetch_runs", columns,
                    {**report, "report": json.dumps(report, ensure_ascii=False, default=str)})

    def yt_runs(self) -> list[dict]:
        with self._tx() as conn:
            return [json.loads(r["report"])
                    for r in conn.execute("SELECT report FROM yt_fetch_runs ORDER BY id")]

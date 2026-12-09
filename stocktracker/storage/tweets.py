"""Stored tweets, how far back each handle is covered, and the fetch-run log."""
from __future__ import annotations

import json
import sqlite3
from typing import Iterable

from stocktracker.storage.base import _now_iso
from stocktracker.storage.schema import POST_COLUMNS

def _post_values(p: dict) -> tuple:
    """Column values for a post dict; keys without a column go into `extra` (JSON)."""
    extra = {k: v for k, v in p.items() if k not in POST_COLUMNS and k != "handle"}
    pm = p.get("parent_missing")
    return (str(p["id"]), p.get("text") or "", p["created_at"], p.get("url"), p.get("source"),
            p.get("kind"), p.get("thread_id"), p.get("in_reply_to_id"),
            None if pm is None else int(bool(pm)),
            json.dumps(extra, ensure_ascii=False, default=str) if extra else None)


def _row_post(row: sqlite3.Row) -> dict:
    post = {"id": row["id"], "handle": row["handle"], "text": row["text"],
            "created_at": row["created_at"], "url": row["url"], "source": row["source"]}
    for key in ("kind", "thread_id", "in_reply_to_id"):
        if row[key] is not None:
            post[key] = row[key]
    if "in_reply_to_id" not in post and row["kind"]:
        post["in_reply_to_id"] = None
    if row["parent_missing"] is not None:
        post["parent_missing"] = bool(row["parent_missing"])
    if row["extra"]:
        post.update(json.loads(row["extra"]))
    return post


class TweetStore:
    def _load_coverage(self, conn) -> dict:
        if self.scope == "dashboard":
            sql = ("SELECT handle, coverage_since AS since, last_fetched_at AS fetched_at FROM handles "
                   "WHERE source = ? AND (coverage_since IS NOT NULL OR last_fetched_at IS NOT NULL)")
        else:
            sql = ("SELECT h.handle, c.since, c.fetched_at FROM bt_coverage c "
                   "JOIN handles h ON h.id = c.handle_id WHERE h.source = ?")
        return {r["handle"].lower(): {"since": r["since"], "fetched_at": r["fetched_at"]}
                for r in conn.execute(sql, (self.source,))}

    def _save_coverage(self, conn, coverage: dict) -> None:
        if self.scope == "dashboard":
            conn.execute("UPDATE handles SET coverage_since = NULL, last_fetched_at = NULL "
                         "WHERE source = ?", (self.source,))
        else:
            conn.execute("DELETE FROM bt_coverage WHERE handle_id IN "
                         "(SELECT id FROM handles WHERE source = ?)", (self.source,))
        for key, cov in (coverage or {}).items():
            hid = self._handle_id(conn, key)
            if self.scope == "dashboard":
                conn.execute("UPDATE handles SET coverage_since = ?, last_fetched_at = ? WHERE id = ?",
                             (cov.get("since"), cov.get("fetched_at"), hid))
            else:
                conn.execute("INSERT OR REPLACE INTO bt_coverage VALUES(?,?,?)",
                             (hid, cov.get("since"), cov.get("fetched_at")))

    def load_tweets(self) -> dict:
        with self._tx() as conn:
            posts = [_row_post(r) for r in conn.execute(
                f"SELECT t.*, h.handle FROM {self.t_tweets} t JOIN handles h ON h.id = t.handle_id "
                "WHERE h.source = ? ORDER BY t.created_at DESC, t.id", (self.source,))]
            comments = [r[0] for r in conn.execute(
                f"SELECT id FROM {self.t_comments} WHERE source = ? ORDER BY id", (self.source,))]
            coverage = self._load_coverage(conn)
            updated = self._get_meta(conn, self._key("tweets_updated_at"))
        return {"posts": posts, "comment_ids": comments, "coverage": coverage, "updated_at": updated}

    def save_tweets(self, posts: list[dict], comment_ids: Iterable[str], coverage: dict) -> None:
        """Replace the stored set with `posts` (the callers always pass the full set)."""
        now = _now_iso()
        with self._tx() as conn:
            self._save_tweets(conn, posts, comment_ids, coverage, now)

    def _save_tweets(self, conn, posts, comment_ids, coverage, now) -> None:
        conn.execute(f"DELETE FROM {self.t_tweets} WHERE handle_id IN "
                     "(SELECT id FROM handles WHERE source = ?)", (self.source,))
        for p in posts:
            v = _post_values(p)
            conn.execute(f"INSERT OR REPLACE INTO {self.t_tweets} VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                         (v[0], self._handle_id(conn, p["handle"]), *v[1:]))
        conn.execute(f"DELETE FROM {self.t_comments} WHERE source = ?", (self.source,))
        conn.executemany(f"INSERT OR IGNORE INTO {self.t_comments}(id, source) VALUES(?, ?)",
                         [(str(c), self.source) for c in set(comment_ids)])
        self._save_coverage(conn, coverage)
        self._set_meta(conn, self._key("tweets_updated_at"), now)
        self._bump(conn)

    def tweets_version(self) -> str:
        """Changes whenever this scope's stored tweets change (for UI caching)."""
        with self._tx() as conn:
            return str(self._get_meta(conn, self._key("data_version"), 0))

    def query_tweets(self, handles: list[str] | None = None, since: str | None = None,
                     until: str | None = None, text: str | None = None, kind: str | None = None,
                     limit: int | None = None) -> list[dict]:
        """Stored tweets with their handle id, filtered (for the Records page).
        since/until compare against created_at (ISO, UTC); until is exclusive."""
        where, args = ["h.source = ?"], [self.source]
        if handles is not None:
            if not handles:
                return []
            where.append(f"h.handle IN ({','.join('?' * len(handles))})")
            args += list(handles)
        if since:
            where.append("t.created_at >= ?"); args.append(since)
        if until:
            where.append("t.created_at < ?"); args.append(until)
        if text:
            where.append("t.text LIKE ?"); args.append(f"%{text}%")
        if kind:
            where.append("t.kind = ?"); args.append(kind)
        sql = (f"SELECT t.*, h.handle, h.id AS handle_id FROM {self.t_tweets} t "
               "JOIN handles h ON h.id = t.handle_id"
               + " WHERE " + " AND ".join(where)
               + " ORDER BY t.created_at DESC" + (f" LIMIT {int(limit)}" if limit else ""))
        with self._tx() as conn:
            return [{**_row_post(r), "handle_id": r["handle_id"]}
                    for r in conn.execute(sql, args)]

    def append_run(self, record: dict) -> None:
        with self._tx() as conn:
            self._append_run(conn, record)

    def _append_run(self, conn, record: dict) -> None:
        conn.execute(
            f"INSERT INTO {self.t_runs}(started_at, finished_at, days, new_posts, raw_items, errors, "
            "error, report) VALUES(?,?,?,?,?,?,?,?)",
            (record.get("started_at"), record.get("finished_at"),
             (record.get("options") or {}).get("days"), record.get("new_posts"),
             record.get("raw_items"), record.get("errors"), record.get("error"),
             json.dumps(record, ensure_ascii=False, default=str)))

    def list_runs(self) -> list[dict]:
        with self._tx() as conn:
            return [{**json.loads(r["report"]), "run_id": r["id"]}
                    for r in conn.execute(f"SELECT id, report FROM {self.t_runs} ORDER BY id")]

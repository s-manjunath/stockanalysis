"""Handles (mirrored from handles.md) and the approval decisions about them."""
from __future__ import annotations

import json

from stocktracker.storage.base import _now_iso
from stocktracker.storage.schema import STATUSES

class HandleStore:
    def sync_handles(self, handles: list[str]) -> list[dict]:
        """Mirror handles.md: add new handles (new id, status pending), re-activate
        returning ones (same id and status), mark missing ones inactive. Nothing is
        deleted."""
        now = _now_iso()
        wanted = {h.lower() for h in handles}
        with self._tx() as conn:
            rows = {r["handle"].lower(): r for r in conn.execute(
                "SELECT * FROM handles WHERE source = ?", (self.source,))}
            for h in handles:
                r = rows.get(h.lower())
                if r is None:
                    conn.execute("INSERT INTO handles(source, handle, active, added_at) VALUES(?, ?, 1, ?)",
                                 (self.source, h, now))
                elif not r["active"] or r["handle"] != h:
                    conn.execute("UPDATE handles SET handle = ?, active = 1, removed_at = NULL "
                                 "WHERE id = ?", (h, r["id"]))
            for key, r in rows.items():
                if key not in wanted and r["active"]:
                    conn.execute("UPDATE handles SET active = 0, removed_at = ? WHERE id = ?",
                                 (now, r["id"]))
        by_name = {r["handle"].lower(): r for r in self.list_handles(include_inactive=False)}
        return [by_name[h.lower()] for h in handles if h.lower() in by_name]

    def list_handles(self, include_inactive: bool = True) -> list[dict]:
        """Handles with this scope's tweet count and coverage (stored since / last fetched)."""
        if self.scope == "dashboard":
            cov = "h.coverage_since, h.last_fetched_at"
            join = ""
        else:
            cov = "c.since AS coverage_since, c.fetched_at AS last_fetched_at"
            join = "LEFT JOIN bt_coverage c ON c.handle_id = h.id "
        sql = (f"SELECT h.id, h.handle, h.source, h.status, h.status_changed_at, h.active, "
               f"h.added_at, h.removed_at, {cov}, "
               f"(SELECT COUNT(*) FROM {self.t_tweets} t WHERE t.handle_id = h.id) AS tweets "
               f"FROM handles h {join}"
               + "WHERE h.source = ? " + ("" if include_inactive else "AND h.active = 1 ")
               + "ORDER BY h.id")
        with self._tx() as conn:
            return [dict(r) for r in conn.execute(sql, (self.source,))]

    def approved_handles(self, handles: list[str]) -> list[str]:
        """The subset of `handles` approved for the Stock Board, order kept."""
        with self._tx() as conn:
            approved = {r[0].lower() for r in conn.execute(
                "SELECT handle FROM handles WHERE source = ? AND status = 'approved'", (self.source,))}
        return [h for h in handles if h.lower() in approved]

    def set_status(self, handle: str, status: str, note: str = "", hint: str | None = None,
                   metrics: dict | None = None) -> None:
        """Record a manual decision about a known handle."""
        if status not in STATUSES:
            raise ValueError(f"Unknown status {status!r}; expected one of {STATUSES}")
        now = _now_iso()
        with self._tx() as conn:
            row = conn.execute("SELECT id, status FROM handles WHERE source = ? AND handle = ?",
                               (self.source, handle)).fetchone()
            if not row:
                raise ValueError(f"Unknown handle {handle!r}")
            if row["status"] != status:
                conn.execute("UPDATE handles SET status = ?, status_changed_at = ? WHERE id = ?",
                             (status, now, row["id"]))
            conn.execute("INSERT INTO handle_decisions(handle_id, decided_at, from_status, to_status, "
                         "hint, metrics, note) VALUES(?,?,?,?,?,?,?)",
                         (row["id"], now, row["status"], status, hint,
                          json.dumps(metrics, default=str) if metrics else None, note.strip() or None))
            self._bump(conn)

    def list_decisions(self, handle: str | None = None) -> list[dict]:
        """Newest first."""
        sql = ("SELECT d.*, h.handle FROM handle_decisions d JOIN handles h ON h.id = d.handle_id "
               "WHERE h.source = ?" + (" AND h.handle = ?" if handle else "") + " ORDER BY d.id DESC")
        with self._tx() as conn:
            return [{**dict(r), "metrics": json.loads(r["metrics"]) if r["metrics"] else None}
                    for r in conn.execute(sql, (self.source, handle) if handle else (self.source,))]

"""Storage layer: the only module that reads/writes persisted data.

The fetch component and the dashboard only talk to the Storage interface;
get_storage() picks the backend.

SqliteStorage (default): data/tracker.db
  handles          id, handle, active (in handles.md), added/removed, coverage
  tweets           fetched posts + thread replies, linked to handles.id
  comment_ids      ids of excluded comments (to classify later replies)
  fetch_runs       log of every fetch run (full report as JSON)
  snapshot_posts   frozen copy of fetched tweets used by the Demo dataset
  meta             key/value: data version, timestamps, snapshot info, last summary
  prices           daily NSE closes (backtest), price_fetches: what was downloaded
  bt_tweets, bt_comment_ids, bt_coverage, bt_fetch_runs
                   Backtest & Track Record tweets, fetched separately (store.backtest())
  + data/apify_raw_*.json   raw Apify output per run (archive, used by rebuild)
  + data/backtest_raw/      raw Apify output of backtest fetches

JsonStorage (legacy, read for the one-time migration): data/
  posts.json, fetch_runs.json, demo_snapshot.json, mentions_summary.json

    python storage.py info       # table counts
    python storage.py migrate    # import the JSON files (done automatically once)
"""
from __future__ import annotations

import glob
import json
import sqlite3
import sys
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Protocol

BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
DB_FILE = "tracker.db"

TWEETS_FILE = "posts.json"
RUNS_FILE = "fetch_runs.json"
SNAPSHOT_FILE = "demo_snapshot.json"
SUMMARY_FILE = "mentions_summary.json"
RAW_GLOB = "apify_raw_*.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Storage(Protocol):
    """What the fetch component and the dashboard need from storage."""

    def load_tweets(self) -> dict: ...
    def save_tweets(self, posts: list[dict], comment_ids: Iterable[str], coverage: dict) -> None: ...
    def tweets_version(self) -> str: ...
    def save_raw(self, items: list[dict], suffix: str = "") -> str: ...
    def load_raw(self) -> list[dict]: ...
    def append_run(self, record: dict) -> None: ...
    def list_runs(self) -> list[dict]: ...
    def load_snapshot(self) -> dict | None: ...
    def save_snapshot(self, snapshot: dict) -> None: ...
    def write_summary(self, summary: dict) -> None: ...
    def summary_bytes(self) -> bytes | None: ...


class JsonStorage:
    def __init__(self, data_dir: Path | str = DATA_DIR):
        self.data_dir = Path(data_dir)
        self.tweets_path = self.data_dir / TWEETS_FILE
        self.runs_path = self.data_dir / RUNS_FILE
        self.snapshot_path = self.data_dir / SNAPSHOT_FILE
        self.summary_path = self.data_dir / SUMMARY_FILE

    # -- helpers -------------------------------------------------------------
    def _read_json(self, path: Path, default):
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return default

    def _write_json(self, path: Path, data) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        tmp.replace(path)  # atomic on the same volume: readers never see half a file

    # -- fetched tweets ------------------------------------------------------
    def load_tweets(self) -> dict:
        """{"posts": [...], "comment_ids": [...], "coverage": {...}, "updated_at": str|None}

        Older files may also hold generated demo posts (source "seed"); those are
        ignored: demo data is generated on the fly now, never stored.
        """
        data = self._read_json(self.tweets_path, {})
        if isinstance(data, list):
            data = {"posts": data}
        posts = [p for p in data.get("posts", []) if p.get("source") != "seed"]
        return {
            "posts": posts,
            "comment_ids": list(data.get("comment_ids") or []),
            "coverage": dict(data.get("coverage") or data.get("live_coverage") or {}),
            "updated_at": data.get("updated_at"),
        }

    def save_tweets(self, posts: list[dict], comment_ids: Iterable[str], coverage: dict) -> None:
        posts = sorted((p for p in posts if p.get("source") != "seed"),
                       key=lambda p: p["created_at"], reverse=True)
        self._write_json(self.tweets_path, {
            "updated_at": _now_iso(),
            "coverage": coverage,
            "comment_ids": sorted(set(comment_ids)),
            "posts": posts,
        })

    def tweets_version(self) -> str:
        """Changes whenever stored tweets or the snapshot change (for UI caching)."""
        parts = []
        for path in (self.tweets_path, self.snapshot_path):
            parts.append(str(path.stat().st_mtime_ns) if path.exists() else "-")
        return ":".join(parts)

    # -- raw archive ---------------------------------------------------------
    def save_raw(self, items: list[dict], suffix: str = "") -> str:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        path = self.data_dir / f"apify_raw_{stamp}{suffix}.json"
        self._write_json(path, items)
        return path.name

    def load_raw(self) -> list[dict]:
        items: list[dict] = []
        for f in sorted(glob.glob(str(self.data_dir / RAW_GLOB))):
            items += self._read_json(Path(f), [])
        return items

    # -- fetch run log -------------------------------------------------------
    def append_run(self, record: dict) -> None:
        runs = self.list_runs()
        runs.append(record)
        self._write_json(self.runs_path, runs)

    def list_runs(self) -> list[dict]:
        return list(self._read_json(self.runs_path, []))

    # -- demo snapshot -------------------------------------------------------
    def load_snapshot(self) -> dict | None:
        data = self._read_json(self.snapshot_path, None)
        if not isinstance(data, dict) or "posts" not in data or "fetched_at" not in data:
            return None
        data.setdefault("handles", sorted({p["handle"] for p in data["posts"]}))
        return data

    def save_snapshot(self, snapshot: dict) -> None:
        self._write_json(self.snapshot_path, snapshot)

    # -- summary -------------------------------------------------------------
    def write_summary(self, summary: dict) -> None:
        self._write_json(self.summary_path, summary)

    def summary_bytes(self) -> bytes | None:
        return self.summary_path.read_bytes() if self.summary_path.exists() else None


# ---------------------------------------------------------------------------
# SQLite
# ---------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS handles (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    handle          TEXT NOT NULL UNIQUE COLLATE NOCASE,
    active          INTEGER NOT NULL DEFAULT 1,
    added_at        TEXT NOT NULL,
    removed_at      TEXT,
    coverage_since  TEXT,
    last_fetched_at TEXT
);
CREATE TABLE IF NOT EXISTS tweets (
    id              TEXT PRIMARY KEY,
    handle_id       INTEGER NOT NULL REFERENCES handles(id),
    text            TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    url             TEXT,
    source          TEXT,
    kind            TEXT,
    thread_id       TEXT,
    in_reply_to_id  TEXT,
    parent_missing  INTEGER,
    extra           TEXT,
    stored_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS tweets_handle_created ON tweets(handle_id, created_at);
CREATE INDEX IF NOT EXISTS tweets_thread ON tweets(thread_id);
CREATE TABLE IF NOT EXISTS comment_ids (id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS fetch_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT,
    finished_at TEXT,
    days        INTEGER,
    new_posts   INTEGER,
    raw_items   INTEGER,
    errors      INTEGER,
    error       TEXT,
    report      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS snapshot_posts (
    id              TEXT PRIMARY KEY,
    handle          TEXT NOT NULL,
    text            TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    url             TEXT,
    source          TEXT,
    kind            TEXT,
    thread_id       TEXT,
    in_reply_to_id  TEXT,
    parent_missing  INTEGER,
    extra           TEXT
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS prices (
    symbol  TEXT NOT NULL,          -- NSE symbol, without the .NS suffix
    date    TEXT NOT NULL,          -- trading day, YYYY-MM-DD
    close   REAL NOT NULL,          -- split/bonus-adjusted close
    PRIMARY KEY (symbol, date)
);
CREATE TABLE IF NOT EXISTS price_fetches (
    symbol      TEXT PRIMARY KEY,
    start       TEXT,               -- first day requested
    end         TEXT,               -- last day requested
    fetched_at  TEXT NOT NULL,
    status      TEXT NOT NULL,      -- ok / no_data
    rows        INTEGER
);

-- Backtest & Track Record: its own tweets, fetched separately from the dashboard's.
-- Same layout as tweets / comment_ids / fetch_runs; handles (and ids) are shared.
CREATE TABLE IF NOT EXISTS bt_tweets (
    id              TEXT PRIMARY KEY,
    handle_id       INTEGER NOT NULL REFERENCES handles(id),
    text            TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    url             TEXT,
    source          TEXT,
    kind            TEXT,
    thread_id       TEXT,
    in_reply_to_id  TEXT,
    parent_missing  INTEGER,
    extra           TEXT,
    stored_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS bt_tweets_handle_created ON bt_tweets(handle_id, created_at);
CREATE TABLE IF NOT EXISTS bt_comment_ids (id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS bt_coverage (
    handle_id   INTEGER PRIMARY KEY REFERENCES handles(id),
    since       TEXT,               -- every tweet from this day ...
    fetched_at  TEXT                -- ... up to this time is stored
);
CREATE TABLE IF NOT EXISTS bt_fetch_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT,
    finished_at TEXT,
    days        INTEGER,
    new_posts   INTEGER,
    raw_items   INTEGER,
    errors      INTEGER,
    error       TEXT,
    report      TEXT NOT NULL
);
"""

POST_COLUMNS = ("id", "text", "created_at", "url", "source", "kind", "thread_id",
                "in_reply_to_id", "parent_missing")
TABLES = ("handles", "tweets", "comment_ids", "fetch_runs", "snapshot_posts", "prices",
          "bt_tweets", "bt_comment_ids", "bt_fetch_runs")
SCOPES = {
    # scope: (tweets table, comment ids table, fetch-run table, meta key prefix, raw sub-folder)
    "dashboard": ("tweets", "comment_ids", "fetch_runs", "", ""),
    "backtest": ("bt_tweets", "bt_comment_ids", "bt_fetch_runs", "bt_", "backtest_raw"),
}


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


class SqliteStorage:
    """Same interface as JsonStorage, plus handles and record queries.

    `scope` picks which set of tweet tables the tweet / coverage / run-log methods
    use: "dashboard" (tweets, ...) or "backtest" (bt_tweets, ...). Handles,
    prices, snapshot and summary are shared. store.backtest() gives the backtest view.
    """

    def __init__(self, db_path: Path | str, scope: str = "dashboard"):
        if scope not in SCOPES:
            raise ValueError(f"Unknown scope {scope!r}; expected one of {sorted(SCOPES)}")
        self.db_path = Path(db_path)
        self.scope = scope
        self.t_tweets, self.t_comments, self.t_runs, self._meta_prefix, raw_sub = SCOPES[scope]
        self.data_dir = self.db_path.parent
        self.raw_dir = self.data_dir / raw_sub if raw_sub else self.data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)

    def backtest(self) -> "SqliteStorage":
        """The same database, using the Backtest & Track Record tweet tables."""
        return SqliteStorage(self.db_path, scope="backtest")

    def dashboard(self) -> "SqliteStorage":
        return SqliteStorage(self.db_path, scope="dashboard")

    def _key(self, name: str) -> str:
        return self._meta_prefix + name

    # -- helpers -------------------------------------------------------------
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

    def _bump(self, conn) -> None:
        key = self._key("data_version")
        self._set_meta(conn, key, self._get_meta(conn, key, 0) + 1)

    def _load_coverage(self, conn) -> dict:
        if self.scope == "dashboard":
            sql = ("SELECT handle, coverage_since AS since, last_fetched_at AS fetched_at FROM handles "
                   "WHERE coverage_since IS NOT NULL OR last_fetched_at IS NOT NULL")
        else:
            sql = ("SELECT h.handle, c.since, c.fetched_at FROM bt_coverage c "
                   "JOIN handles h ON h.id = c.handle_id")
        return {r["handle"].lower(): {"since": r["since"], "fetched_at": r["fetched_at"]}
                for r in conn.execute(sql)}

    def _save_coverage(self, conn, coverage: dict) -> None:
        if self.scope == "dashboard":
            conn.execute("UPDATE handles SET coverage_since = NULL, last_fetched_at = NULL")
        else:
            conn.execute("DELETE FROM bt_coverage")
        for key, cov in (coverage or {}).items():
            hid = self._handle_id(conn, key)
            if self.scope == "dashboard":
                conn.execute("UPDATE handles SET coverage_since = ?, last_fetched_at = ? WHERE id = ?",
                             (cov.get("since"), cov.get("fetched_at"), hid))
            else:
                conn.execute("INSERT OR REPLACE INTO bt_coverage VALUES(?,?,?)",
                             (hid, cov.get("since"), cov.get("fetched_at")))

    @staticmethod
    def _handle_id(conn, handle: str) -> int:
        """Id for a handle, adding an inactive row if handles.md never listed it."""
        row = conn.execute("SELECT id FROM handles WHERE handle = ?", (handle,)).fetchone()
        if row:
            return row[0]
        return conn.execute("INSERT INTO handles(handle, active, added_at) VALUES(?, 0, ?)",
                            (handle, _now_iso())).lastrowid

    # -- handles -------------------------------------------------------------
    def sync_handles(self, handles: list[str]) -> list[dict]:
        """Mirror handles.md: add new handles (new id), re-activate returning ones
        (same id), mark missing ones inactive. Nothing is deleted."""
        now = _now_iso()
        wanted = {h.lower() for h in handles}
        with self._tx() as conn:
            rows = {r["handle"].lower(): r for r in conn.execute("SELECT * FROM handles")}
            for h in handles:
                r = rows.get(h.lower())
                if r is None:
                    conn.execute("INSERT INTO handles(handle, active, added_at) VALUES(?, 1, ?)", (h, now))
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
        sql = (f"SELECT h.id, h.handle, h.active, h.added_at, h.removed_at, {cov}, "
               f"(SELECT COUNT(*) FROM {self.t_tweets} t WHERE t.handle_id = h.id) AS tweets "
               f"FROM handles h {join}"
               + ("" if include_inactive else "WHERE h.active = 1 ") + "ORDER BY h.id")
        with self._tx() as conn:
            return [dict(r) for r in conn.execute(sql)]

    # -- fetched tweets ------------------------------------------------------
    def load_tweets(self) -> dict:
        with self._tx() as conn:
            posts = [_row_post(r) for r in conn.execute(
                f"SELECT t.*, h.handle FROM {self.t_tweets} t JOIN handles h ON h.id = t.handle_id "
                "ORDER BY t.created_at DESC, t.id")]
            comments = [r[0] for r in conn.execute(f"SELECT id FROM {self.t_comments} ORDER BY id")]
            coverage = self._load_coverage(conn)
            updated = self._get_meta(conn, self._key("tweets_updated_at"))
        return {"posts": posts, "comment_ids": comments, "coverage": coverage, "updated_at": updated}

    def save_tweets(self, posts: list[dict], comment_ids: Iterable[str], coverage: dict) -> None:
        """Replace the stored set with `posts` (the callers always pass the full set)."""
        now = _now_iso()
        with self._tx() as conn:
            self._save_tweets(conn, posts, comment_ids, coverage, now)

    def _save_tweets(self, conn, posts, comment_ids, coverage, now) -> None:
        conn.execute(f"DELETE FROM {self.t_tweets}")
        for p in posts:
            if p.get("source") == "seed":
                continue
            v = _post_values(p)
            conn.execute(f"INSERT OR REPLACE INTO {self.t_tweets} VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                         (v[0], self._handle_id(conn, p["handle"]), *v[1:], now))
        conn.execute(f"DELETE FROM {self.t_comments}")
        conn.executemany(f"INSERT OR IGNORE INTO {self.t_comments} VALUES(?)",
                         [(str(c),) for c in set(comment_ids)])
        self._save_coverage(conn, coverage)
        self._set_meta(conn, self._key("tweets_updated_at"), now)
        self._bump(conn)

    def tweets_version(self) -> str:
        """Changes whenever this scope's stored tweets (or the snapshot) change (for UI caching)."""
        with self._tx() as conn:
            return str(self._get_meta(conn, self._key("data_version"), 0))

    def query_tweets(self, handles: list[str] | None = None, since: str | None = None,
                     until: str | None = None, text: str | None = None, kind: str | None = None,
                     limit: int | None = None) -> list[dict]:
        """Stored tweets with their handle id, filtered (for the Records page).
        since/until compare against created_at (ISO, UTC); until is exclusive."""
        where, args = [], []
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
               + (" WHERE " + " AND ".join(where) if where else "")
               + " ORDER BY t.created_at DESC" + (f" LIMIT {int(limit)}" if limit else ""))
        with self._tx() as conn:
            return [{**_row_post(r), "handle_id": r["handle_id"], "stored_at": r["stored_at"]}
                    for r in conn.execute(sql, args)]

    def counts(self) -> dict:
        with self._tx() as conn:
            return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}

    # -- raw archive (files) -------------------------------------------------
    def save_raw(self, items: list[dict], suffix: str = "") -> str:
        """Raw Apify output: data/ for the dashboard, data/backtest_raw/ for the backtest."""
        return JsonStorage(self.raw_dir).save_raw(items, suffix)

    def load_raw(self) -> list[dict]:
        return JsonStorage(self.raw_dir).load_raw()

    # -- fetch run log -------------------------------------------------------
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

    # -- demo snapshot -------------------------------------------------------
    def load_snapshot(self) -> dict | None:
        with self._tx() as conn:
            info = self._get_meta(conn, "snapshot")
            if not info:
                return None
            posts = [_row_post(r) for r in conn.execute(
                "SELECT * FROM snapshot_posts ORDER BY created_at DESC, id")]
        info.setdefault("handles", sorted({p["handle"] for p in posts}))
        return {**info, "posts": posts}

    def save_snapshot(self, snapshot: dict) -> None:
        with self._tx() as conn:
            self._save_snapshot(conn, snapshot)

    def _save_snapshot(self, conn, snapshot: dict) -> None:
        conn.execute("DELETE FROM snapshot_posts")
        for p in snapshot["posts"]:
            v = _post_values(p)
            conn.execute("INSERT OR REPLACE INTO snapshot_posts VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                         (v[0], p["handle"], *v[1:]))
        self._set_meta(conn, "snapshot", {k: v for k, v in snapshot.items() if k != "posts"})
        self._bump(conn)

    # -- price cache (daily closes for the backtest) -------------------------
    def save_prices(self, symbol: str, closes: dict[str, float], start: str, end: str) -> None:
        """Store daily closes for one symbol and remember what range was requested."""
        with self._tx() as conn:
            conn.executemany("INSERT OR REPLACE INTO prices(symbol, date, close) VALUES(?,?,?)",
                             [(symbol, d, float(c)) for d, c in closes.items()])
            old = conn.execute("SELECT start, end FROM price_fetches WHERE symbol = ?",
                               (symbol,)).fetchone()
            if old and old["start"] and old["end"]:
                start, end = min(start, old["start"]), max(end, old["end"])
            n = conn.execute("SELECT COUNT(*) FROM prices WHERE symbol = ?", (symbol,)).fetchone()[0]
            conn.execute("INSERT OR REPLACE INTO price_fetches VALUES(?,?,?,?,?,?)",
                         (symbol, start, end, _now_iso(), "ok" if n else "no_data", n))

    def load_prices(self, symbols: Iterable[str]) -> dict[str, dict[str, float]]:
        symbols = list(symbols)
        out: dict[str, dict[str, float]] = {s: {} for s in symbols}
        with self._tx() as conn:
            for i in range(0, len(symbols), 500):
                chunk = symbols[i:i + 500]
                for r in conn.execute(f"SELECT symbol, date, close FROM prices WHERE symbol IN "
                                      f"({','.join('?' * len(chunk))}) ORDER BY date", chunk):
                    out[r["symbol"]][r["date"]] = r["close"]
        return out

    def price_fetches(self) -> dict[str, dict]:
        with self._tx() as conn:
            return {r["symbol"]: dict(r) for r in conn.execute("SELECT * FROM price_fetches")}

    # -- summary -------------------------------------------------------------
    def write_summary(self, summary: dict) -> None:
        with self._tx() as conn:
            self._set_meta(conn, "last_summary", summary)

    def summary_bytes(self) -> bytes | None:
        with self._tx() as conn:
            summary = self._get_meta(conn, "last_summary")
        return json.dumps(summary, indent=2, ensure_ascii=False).encode() if summary else None

    # -- migration -----------------------------------------------------------
    def is_empty(self) -> bool:
        with self._tx() as conn:
            if self._get_meta(conn, "migrated_from_json"):
                return False
            return not any(conn.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone()
                           for t in ("handles", "tweets", "fetch_runs"))

    def migrate_from_json(self, src: JsonStorage, handles: list[str] | None = None) -> dict:
        """Import the JSON files in one transaction. The files are left as a backup."""
        data = src.load_tweets()
        runs = src.list_runs()
        snap = src.load_snapshot()
        now = _now_iso()
        with self._tx() as conn:
            for h in handles or []:  # handles.md order -> ids
                conn.execute("INSERT OR IGNORE INTO handles(handle, active, added_at) VALUES(?, 1, ?)",
                             (h, now))
            self._save_tweets(conn, data["posts"], data["comment_ids"], data["coverage"], now)
            if data["updated_at"]:
                self._set_meta(conn, "tweets_updated_at", data["updated_at"])
            for r in runs:
                self._append_run(conn, r)
            if snap:
                self._save_snapshot(conn, snap)
            if src.summary_path.exists():
                self._set_meta(conn, "last_summary", json.loads(src.summary_path.read_text("utf-8")))
            self._set_meta(conn, "migrated_from_json", now)
        return {"tweets": len(data["posts"]), "comment_ids": len(data["comment_ids"]),
                "coverage": len(data["coverage"]), "fetch_runs": len(runs),
                "snapshot_posts": len(snap["posts"]) if snap else 0}


def _md_handles() -> list[str]:
    try:
        from tracker import HANDLES_PATH, parse_handles  # lazy: tracker imports storage
        return parse_handles(HANDLES_PATH)
    except Exception:  # pragma: no cover - migration still works without handles.md
        return []


def get_storage(data_dir: Path | str | None = None) -> SqliteStorage:
    """Single place that picks the backend: SQLite at <data_dir>/tracker.db.

    The first time, an existing JSON store in the same folder is imported.
    """
    data_dir = Path(data_dir or DATA_DIR)
    store = SqliteStorage(data_dir / DB_FILE)
    legacy = JsonStorage(data_dir)
    if legacy.tweets_path.exists() and store.is_empty():
        store.migrate_from_json(legacy, _md_handles())
    return store


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "info"
    if cmd == "migrate":
        target = SqliteStorage(DATA_DIR / DB_FILE)
        if not target.is_empty():
            print(f"{target.db_path} already has data; nothing imported.")
        else:
            print(target.migrate_from_json(JsonStorage(DATA_DIR), _md_handles()))
    s = get_storage()
    print(f"{s.db_path} ({s.db_path.stat().st_size // 1024} KB)")
    for table, n in s.counts().items():
        print(f"  {table:<15} {n}")
    for h in s.list_handles():
        print(f"  #{h['id']:<3} @{h['handle']:<18} {'active  ' if h['active'] else 'inactive'} "
              f"{h['tweets']:>4} tweets  since {h['coverage_since'] or '-'}  "
              f"last fetched {(h['last_fetched_at'] or 'never')[:16]}")

"""Tables of data/tracker.db."""
from __future__ import annotations

DEFAULT_SOURCE = "x"
STATUSES = ("pending", "approved", "paused", "rejected")

HANDLES_COLUMNS = """(
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    handle          TEXT NOT NULL COLLATE NOCASE,
    active          INTEGER NOT NULL DEFAULT 1,
    added_at        TEXT NOT NULL,
    removed_at      TEXT,
    coverage_since  TEXT,
    last_fetched_at TEXT,
    source          TEXT NOT NULL DEFAULT 'x',
    status          TEXT NOT NULL DEFAULT 'pending',   -- pending / approved / paused / rejected
    status_changed_at TEXT,
    UNIQUE (source, handle)
)"""

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS handles {HANDLES_COLUMNS};
CREATE TABLE IF NOT EXISTS handle_decisions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    handle_id   INTEGER NOT NULL REFERENCES handles(id),
    decided_at  TEXT NOT NULL,
    from_status TEXT NOT NULL,
    to_status   TEXT NOT NULL,
    hint        TEXT,
    metrics     TEXT,
    note        TEXT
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
    extra           TEXT
);
CREATE INDEX IF NOT EXISTS tweets_handle_created ON tweets(handle_id, created_at);
CREATE INDEX IF NOT EXISTS tweets_thread ON tweets(thread_id);
CREATE TABLE IF NOT EXISTS comment_ids (id TEXT PRIMARY KEY, source TEXT NOT NULL DEFAULT 'x');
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
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS prices (
    symbol  TEXT NOT NULL,          -- NSE symbol, without the .NS suffix
    date    TEXT NOT NULL,          -- trading day, YYYY-MM-DD
    close   REAL NOT NULL,          -- split/bonus-adjusted close
    PRIMARY KEY (symbol, date)
);
-- Stock Board stocks and the prices they started at. Prices are kept as recorded.
CREATE TABLE IF NOT EXISTS board_stocks (
    source             TEXT NOT NULL,
    symbol             TEXT NOT NULL,
    first_mention_at   TEXT NOT NULL,   -- earliest stored post naming it
    mention_price      REAL,            -- close that day, or the next session
    mention_price_date TEXT,
    added_at           TEXT NOT NULL,   -- when the app first recorded it
    added_price        REAL,            -- latest close available then
    added_price_date   TEXT,
    PRIMARY KEY (source, symbol)
);
CREATE TABLE IF NOT EXISTS price_fetches (
    symbol      TEXT PRIMARY KEY,
    start       TEXT,               -- first day requested
    end         TEXT,               -- last day requested
    fetched_at  TEXT NOT NULL,
    status      TEXT NOT NULL,      -- ok / no_data
    rows        INTEGER
);

CREATE TABLE IF NOT EXISTS stock_analysis (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol        TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    close_day     TEXT NOT NULL,        -- the latest NSE close when it ran
    price_date    TEXT,
    provider      TEXT NOT NULL,
    model         TEXT NOT NULL,
    rating        TEXT NOT NULL,
    result        TEXT NOT NULL,        -- the model's answer (JSON)
    data          TEXT NOT NULL,        -- the figures sent to it (JSON)
    input_tokens  INTEGER,
    output_tokens INTEGER,
    cost_usd      REAL
);
CREATE INDEX IF NOT EXISTS stock_analysis_symbol ON stock_analysis(symbol, id);

-- Analysis (backtest) tweets, fetched separately from the Stock Board's.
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
    extra           TEXT
);
CREATE INDEX IF NOT EXISTS bt_tweets_handle_created ON bt_tweets(handle_id, created_at);
CREATE TABLE IF NOT EXISTS bt_comment_ids (id TEXT PRIMARY KEY, source TEXT NOT NULL DEFAULT 'x');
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

TABLES = ("handles", "tweets", "comment_ids", "fetch_runs", "prices",
          "bt_tweets", "bt_comment_ids", "bt_fetch_runs", "handle_decisions", "board_stocks",
          "stock_analysis")

SCOPES = {
    # scope: (tweets table, comment ids table, fetch-run table, meta key prefix, raw folder)
    "dashboard": ("tweets", "comment_ids", "fetch_runs", "", "raw"),
    "backtest": ("bt_tweets", "bt_comment_ids", "bt_fetch_runs", "bt_", "raw/backtest"),
}

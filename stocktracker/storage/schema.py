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
    creator_type    TEXT,              -- see analysis/creator_type.py; NULL until analysed
    creator_confidence REAL,           -- 0..1
    creator_scores  TEXT,              -- JSON: share of tweets per cue family
    creator_analysed_at TEXT,
    UNIQUE (source, handle)
)"""

# Columns added to `handles` after the first release: (name, type).
# BaseStore adds any that an older database lacks.
HANDLES_ADDED_COLUMNS = (("creator_type", "TEXT"), ("creator_confidence", "REAL"),
                         ("creator_scores", "TEXT"), ("creator_analysed_at", "TEXT"))
# The same columns for `yt_channels`.
CHANNELS_ADDED_COLUMNS = HANDLES_ADDED_COLUMNS
# `bullish` on the two derived topic tables (rebuild them after adding it).
TOPIC_ADDED_COLUMNS = (("bullish", "INTEGER NOT NULL DEFAULT 0"),)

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
-- Master Board history: each stock the first time X and YouTube both named it.
-- Performance is not stored; it is read from `prices` when viewed.
CREATE TABLE IF NOT EXISTS master_stocks (
    symbol            TEXT PRIMARY KEY,
    became_common_at  TEXT NOT NULL,   -- the later of its first X mention and first video
    entry_price       REAL,            -- close that day, or the next session
    entry_price_date  TEXT,
    recorded_at       TEXT NOT NULL,   -- when the app first noticed it
    handles_then      INTEGER NOT NULL,  -- unique X handles that had named it by then
    channels_then     INTEGER NOT NULL,  -- unique channels
    rank_then         INTEGER            -- Master Board rank (30 days) when recorded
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
-- Sectors, industries and themes found in tweets (board and analysis tweets, each id once).
-- Derived: rebuilt in full by `python -m stocktracker.analysis.topics`.
CREATE TABLE IF NOT EXISTS tweet_topics (
    tweet_id   TEXT NOT NULL,
    handle_id  INTEGER NOT NULL REFERENCES handles(id),
    created_at TEXT NOT NULL,       -- the tweet's time (ISO, UTC)
    kind       TEXT NOT NULL,       -- sector / industry / theme
    label      TEXT NOT NULL,
    via        TEXT NOT NULL,       -- symbol (from a named stock) / keyword
    symbol     TEXT,                -- the stock, when via = symbol
    bullish    INTEGER NOT NULL DEFAULT 0,   -- 1 when the tweet has a bullish or actionable word
    PRIMARY KEY (tweet_id, kind, label)
);
CREATE INDEX IF NOT EXISTS tweet_topics_label ON tweet_topics(kind, label, created_at);
-- Sectors, industries and themes found in videos (title, description, captions).
-- Derived: rebuilt in full by `python -m stocktracker.analysis.topics`.
CREATE TABLE IF NOT EXISTS yt_video_topics (
    video_id     TEXT NOT NULL REFERENCES yt_videos(video_id),
    channel_ref  INTEGER NOT NULL REFERENCES yt_channels(id),
    published_at TEXT NOT NULL,     -- the video's time (ISO, UTC)
    kind         TEXT NOT NULL,     -- sector / industry / theme
    label        TEXT NOT NULL,
    via          TEXT NOT NULL,     -- symbol (from a named stock) / keyword
    symbol       TEXT,              -- the stock, when via = symbol
    bullish      INTEGER NOT NULL DEFAULT 0,   -- 1 when the video's words are dense with bullish cues
    PRIMARY KEY (video_id, kind, label)
);
CREATE INDEX IF NOT EXISTS yt_video_topics_label ON yt_video_topics(kind, label, published_at);
-- YouTube: channels from youtube.md, their videos, captions and model analyses.
CREATE TABLE IF NOT EXISTS yt_channels (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    handle          TEXT NOT NULL UNIQUE COLLATE NOCASE,  -- "@name" or "channel/UC..."
    channel_id      TEXT,                                 -- YouTube's UC... id
    title           TEXT,
    url             TEXT NOT NULL,
    active          INTEGER NOT NULL DEFAULT 1,           -- 0 once removed from youtube.md
    added_at        TEXT NOT NULL,
    removed_at      TEXT,
    last_fetched_at TEXT,
    creator_type    TEXT,              -- see analysis/creator_type.py; NULL until analysed
    creator_confidence REAL,           -- 0..1
    creator_scores  TEXT,              -- JSON: share of videos per cue family
    creator_analysed_at TEXT
);
CREATE TABLE IF NOT EXISTS yt_videos (
    video_id          TEXT PRIMARY KEY,
    channel_ref       INTEGER NOT NULL REFERENCES yt_channels(id),
    title             TEXT NOT NULL,
    url               TEXT NOT NULL,
    description       TEXT,
    published_at      TEXT NOT NULL,        -- ISO, UTC
    duration_seconds  INTEGER,
    kind              TEXT NOT NULL,        -- video / live (a finished stream)
    transcript_status TEXT NOT NULL,        -- ok / no_captions / unsupported_language / too_long / error
    transcript_note   TEXT,
    fetched_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS yt_videos_published ON yt_videos(published_at);
CREATE TABLE IF NOT EXISTS yt_transcripts (
    video_id     TEXT PRIMARY KEY REFERENCES yt_videos(video_id),
    language     TEXT NOT NULL,             -- en / hi
    caption_kind TEXT NOT NULL,             -- manual / auto
    segments     TEXT NOT NULL,             -- JSON [[start_seconds, text], ...]
    fetched_at   TEXT NOT NULL
);
-- Every analysis run is kept; the latest one per video is shown.
CREATE TABLE IF NOT EXISTS yt_analyses (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id         TEXT NOT NULL REFERENCES yt_videos(video_id),
    created_at       TEXT NOT NULL,
    primary_category TEXT NOT NULL,
    categories       TEXT NOT NULL,         -- JSON list
    summary          TEXT NOT NULL,
    result           TEXT NOT NULL,         -- the model's answer (JSON)
    provider         TEXT NOT NULL,
    model            TEXT NOT NULL,
    prompt_version   TEXT NOT NULL,
    input_tokens     INTEGER,
    output_tokens    INTEGER,
    cost_usd         REAL
);
CREATE INDEX IF NOT EXISTS yt_analyses_video ON yt_analyses(video_id, id);
CREATE TABLE IF NOT EXISTS yt_points (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    analysis_id   INTEGER NOT NULL REFERENCES yt_analyses(id),
    position      INTEGER NOT NULL,
    category      TEXT NOT NULL,
    text          TEXT NOT NULL,
    start_seconds INTEGER
);
CREATE INDEX IF NOT EXISTS yt_points_analysis ON yt_points(analysis_id);
CREATE TABLE IF NOT EXISTS yt_stock_calls (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    analysis_id   INTEGER NOT NULL REFERENCES yt_analyses(id),
    video_id      TEXT NOT NULL REFERENCES yt_videos(video_id),
    symbol        TEXT,                     -- NSE symbol; NULL when not matched
    name_as_said  TEXT NOT NULL,
    category      TEXT NOT NULL,
    action        TEXT NOT NULL,
    horizon       TEXT NOT NULL,
    entry         TEXT,                     -- levels as spoken
    target        TEXT,
    stop_loss     TEXT,
    reason        TEXT,
    quote         TEXT,
    start_seconds INTEGER
);
CREATE INDEX IF NOT EXISTS yt_stock_calls_analysis ON yt_stock_calls(analysis_id);
CREATE TABLE IF NOT EXISTS yt_fetch_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT,
    finished_at TEXT,
    days        INTEGER,
    new_videos  INTEGER,
    transcripts INTEGER,
    errors      INTEGER,
    error       TEXT,
    report      TEXT NOT NULL
);
"""

POST_COLUMNS = ("id", "text", "created_at", "url", "source", "kind", "thread_id",
                "in_reply_to_id", "parent_missing")

TABLES = ("handles", "tweets", "comment_ids", "fetch_runs", "prices",
          "bt_tweets", "bt_comment_ids", "bt_fetch_runs", "handle_decisions", "board_stocks", "master_stocks",
          "stock_analysis", "tweet_topics", "yt_video_topics",
          "yt_channels", "yt_videos", "yt_transcripts", "yt_analyses", "yt_points",
          "yt_stock_calls", "yt_fetch_runs")

SCOPES = {
    # scope: (tweets table, comment ids table, fetch-run table, meta key prefix, raw folder)
    "dashboard": ("tweets", "comment_ids", "fetch_runs", "", "raw"),
    "backtest": ("bt_tweets", "bt_comment_ids", "bt_fetch_runs", "bt_", "raw/backtest"),
}

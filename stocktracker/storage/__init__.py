"""Storage: the only code that reads or writes persisted data (data/tracker.db).

  handles          id, source, handle, active (in handles.md), status, added/removed, coverage
  handle_decisions every approve / pause / reject, with the numbers seen at the time
  tweets           fetched posts + thread replies, linked to handles.id
  comment_ids      ids of excluded comments (to classify later replies)
  fetch_runs       log of every fetch run (full report as JSON)
  meta             key/value: data version and timestamps
  prices           daily NSE closes, price_fetches: what was downloaded
  board_stocks     Stock Board stocks and the prices they started at
  master_stocks    Master Board history: when each stock became common, entry price
  tweet_topics     sectors, industries and themes found in tweets (derived, rebuilt in full)
  stock_analysis   saved analyses: the figures sent, the answer, tokens and cost
  bt_tweets, bt_comment_ids, bt_coverage, bt_fetch_runs
                   analysis tweets, fetched separately (store.backtest())
  yt_*             YouTube channels, videos, captions, analyses and fetch log
  + data/raw/, data/raw/backtest/   raw Apify output of the last 7 days

    python -m stocktracker.storage      # table counts
"""
from __future__ import annotations

from pathlib import Path

from stocktracker import config
from stocktracker.storage.analysis import AnalysisStore
from stocktracker.storage.base import BaseStore
from stocktracker.storage.handles import HandleStore
from stocktracker.storage.prices import PriceStore
from stocktracker.storage.raw import RawStore
from stocktracker.storage.schema import DEFAULT_SOURCE, STATUSES
from stocktracker.storage.topics import TopicStore
from stocktracker.storage.tweets import TweetStore
from stocktracker.storage.youtube import YouTubeStore

DB_FILE = "tracker.db"


class SqliteStorage(HandleStore, TweetStore, PriceStore, AnalysisStore, YouTubeStore, RawStore,
                    TopicStore, BaseStore):
    """`scope` picks which set of tweet tables the tweet / coverage / run-log methods
    use: "dashboard" (tweets, ...) or "backtest" (bt_tweets, ...). Handles and
    prices are shared. store.backtest() gives the backtest view.

    `source` limits handles, tweets, comment ids and coverage to one source (X by
    default), so saving one source never touches another's rows.
    """


def get_storage(data_dir: Path | str | None = None) -> SqliteStorage:
    """SQLite at <data_dir>/tracker.db (default: the project's data folder)."""
    return SqliteStorage(Path(data_dir or config.DATA_DIR) / DB_FILE)

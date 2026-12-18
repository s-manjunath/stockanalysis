"""Theme and buzz columns and filters shared by the board page (XStock, YouTube and Master boards) and Master History.

Reads stored topic rows only (`python -m stocktracker.analysis.topics` builds them); never
fetches anything. XStock Board uses X topics, YouTube Board YouTube topics, the other two use both."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import streamlit as st

from stocktracker import config, storage
from stocktracker.analysis import sector_themes as agg, stock_topics

TOP_OPTIONS = (None, *stock_topics.TOPS)
BUILD = "python -m stocktracker.analysis.topics"


def annotate(rows: list[dict], days: int, youtube: bool, x: bool = True) -> list[dict]:
    """The rows with themes and buzz, for posts in the last `days` days. Without built
    topics the rows come back with empty theme fields and a note says how to build them."""
    store = storage.get_storage()
    use_x = x and bool(store.topics_built_at())
    use_yt = youtube and bool(store.video_topics_built_at())
    if not (use_x or use_yt):
        st.caption(f"No themes yet: build the topics (free) with `{BUILD}`.")
    since = config.iso(datetime.now(timezone.utc) - timedelta(days=days))
    topics = (agg.from_x(store.topics(since=since)) if use_x else []) + \
             (agg.from_youtube(store.video_topics(since=since)) if use_yt else [])
    return stock_topics.annotate(rows, topics)


def cells(row: dict) -> dict:
    """The three table columns for an annotated row."""
    return {"Themes": stock_topics.shown(row), "Sector Buzz": row["sector_buzz"],
            "Theme Buzz": row["theme_buzz"]}


CONFIG = {"Sector Buzz": st.column_config.NumberColumn(
              help="Posts (tweets / videos) about this stock's sector in the window"),
          "Theme Buzz": st.column_config.NumberColumn(
              help="Posts about this stock's most discussed theme in the window")}


def controls(rows: list[dict], key: str):
    """Theme, Hot sector and Hot theme filters. Returns (predicate over a row, the values picked,
    for a page's 'filters changed' check)."""
    all_themes = sorted({t for r in rows for t in r["themes"]})
    c_theme, c_sector, c_hot = st.columns([2, 1, 1])
    themes = c_theme.multiselect("Theme", all_themes, key=f"{key}_themes", placeholder="All",
                                 help="Stocks named in tweets or videos about any picked theme.")
    top = lambda n: "Any" if n is None else f"Top {n}"
    hot_sector = c_sector.selectbox("Hot sector", TOP_OPTIONS, key=f"{key}_hot_sector",
                                    format_func=top, help="Sector among the most discussed.")
    hot_theme = c_hot.selectbox("Hot theme", TOP_OPTIONS, key=f"{key}_hot_theme",
                                format_func=top, help="One of the stock's themes is among the most discussed.")
    return (lambda r: stock_topics.keep(r, themes, hot_sector, hot_theme),
            (tuple(themes), hot_sector, hot_theme))

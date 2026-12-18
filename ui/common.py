"""Helpers shared by the pages."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from stocktracker import sources
from stocktracker import storage


IST = "Asia/Kolkata"

# The boards a stock's analysis page can come from: `from=` value -> (page, name).
# A missing or unknown value means the XStock Board, the original board.
BOARD_PAGES = {"x": ("ui/stock_board.py", "XStock Board"),
               "youtube": ("ui/youtube_board.py", "YouTube Board"),
               "master": ("ui/master_board.py", "Master Board")}


def ist(iso: str | None, fmt: str = "%d %b %Y %H:%M") -> str:
    return pd.Timestamp(iso).tz_convert(IST).strftime(fmt) if iso else "—"


def to_ist(iso: str) -> pd.Timestamp:
    return pd.Timestamp(iso).tz_convert(IST)


def header(title: str, caption: str) -> None:
    st.title(title)
    st.caption(caption)


def selected_rows(event, names: list[str]) -> list[str]:
    """The names ticked in a selectable table. `names` is in table row order."""
    rows = event.selection.rows if event and event.selection else []
    return [names[i] for i in sorted(rows) if i < len(names)]


def merge_ticks(ticked: list[str], page: list[str], selected: list[str]) -> list[str]:
    """The ticked names after one page of a paged table reported its selection.
    Names on other pages stay ticked."""
    kept = [n for n in ticked if n not in page or n in selected]
    return kept + [n for n in selected if n not in kept]


def page_context() -> tuple[sources.Source, storage.SqliteStorage]:
    """The chosen source and its store. The picker appears once there are two."""
    keys = list(sources.SOURCES)
    key = keys[0]
    if len(keys) > 1:
        key = st.sidebar.selectbox("Source", keys, key="source",
                                   format_func=lambda k: sources.get(k).label)
    return sources.get(key), storage.get_storage().for_source(key)


def fetch_report(report: dict, title: str) -> None:
    with st.container(border=True):
        st.markdown(f"**{title}** · {ist(report['started_at'])} IST · "
                    f"{report['new_posts']} new tweets · {report['raw_items']} items returned")
        if report.get("error"):
            st.error(report["error"])
        if report.get("per_handle"):
            st.dataframe(pd.DataFrame([{
                "Handle": "@" + h, "Apify runs": v["rounds"], "Items": v["items"],
                "New tweets": v["new_posts"], "Stored back to": v["stored_since"] or "—",
            } for h, v in report["per_handle"].items()]), hide_index=True, width="stretch")
        elif report["groups"]:
            st.dataframe(pd.DataFrame([{
                "Handles": ", ".join("@" + h for h in g["handles"]),
                "Range": "; ".join(g.get("ranges", [])),
                "Items": g["raw_items"], "Kept": g["kept"], "New": g["new_posts"],
                "Thread parts looked up": g["thread_parents_fetched"],
                "Result": g["error"] or ("; ".join(g["warnings"]) or "OK"),
            } for g in report["groups"]]), hide_index=True, width="stretch")

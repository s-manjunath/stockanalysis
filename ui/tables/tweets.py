"""Tables > Tweets (read-only)."""
from __future__ import annotations

from datetime import datetime, time, timedelta

import pandas as pd
import streamlit as st

from stocktracker.handles import sync_handles

from ui import common

IST = common.IST
source, store = common.page_context()
sync_handles(store, source.handles_path)


def utc_iso(day, end: bool = False) -> str:
    """Start (or end, exclusive) of an IST calendar day as a UTC ISO string."""
    ts = pd.Timestamp(datetime.combine(day + timedelta(days=1) if end else day, time()), tz=IST)
    return ts.tz_convert("UTC").isoformat()


common.header("Tweets", "Stored tweets. Read-only.")
SETS = ["Stock Board tweets", "Analysis history"]
chosen_set = st.segmented_control("Data set", SETS, default=SETS[0], required=True)
analysis = chosen_set == SETS[1]
if analysis:
    store = store.backtest()

names = [h["handle"] for h in store.list_handles()]
f1, f2 = st.columns([2, 1])
chosen = f1.multiselect("Handles", names, placeholder="All handles", format_func=lambda h: f"@{h}")
kind = f2.selectbox("Kind", ["All", "post", "thread_reply"],
                    format_func=lambda k: {"All": "All", "post": "Posts",
                                           "thread_reply": "Thread replies"}[k])
f3, f4 = st.columns([1, 2])
today = pd.Timestamp.now(tz=IST).date()
period = f3.date_input("Posted between (IST)",
                       value=(today - timedelta(days=365 if analysis else 30), today), max_value=today)
text = f4.text_input("Text contains", placeholder="e.g. PARAS, breakout")
since = until = None
if isinstance(period, tuple) and len(period) == 2:
    since, until = utc_iso(period[0]), utc_iso(period[1], end=True)

rows = store.query_tweets(handles=chosen or None, since=since, until=until,
                          text=text.strip() or None, kind=None if kind == "All" else kind)
st.caption(f"{len(rows)} tweet(s)")
if rows:
    df = pd.DataFrame([{
        "Handle": "@" + r["handle"],
        "Posted (IST)": pd.Timestamp(r["created_at"]).tz_convert(IST).tz_localize(None),
        "Text": r["text"],
        "Kind": r.get("kind") or "post",
        "Link": r.get("url"),
        "Tweet ID": r["id"],
        "Thread ID": r.get("thread_id"),
        "Handle ID": r["handle_id"],
    } for r in rows])
    st.dataframe(df, hide_index=True, width="stretch", column_config={
        "Posted (IST)": st.column_config.DatetimeColumn(format="DD MMM YYYY, HH:mm"),
        "Text": st.column_config.TextColumn(width="large"),
        "Link": st.column_config.LinkColumn(display_text="open"),
    })
    st.download_button("Download CSV", df.to_csv(index=False).encode("utf-8"), icon=":material/download:",
                       file_name=("analysis_" if analysis else "") + "tweets.csv", mime="text/csv")

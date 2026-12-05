"""Records page: browse what is stored in the SQLite database. Read-only."""
from __future__ import annotations

import json
from datetime import datetime, time, timedelta

import pandas as pd
import streamlit as st

import storage
import tracker

IST = "Asia/Kolkata"
store = storage.get_storage()
tracker.sync_handles(store)


def ist(iso: str | None, fmt: str = "%d %b %Y %H:%M") -> str:
    return pd.Timestamp(iso).tz_convert(IST).strftime(fmt) if iso else "—"


def utc_iso(day, end: bool = False) -> str:
    """Start (or end, exclusive) of an IST calendar day as a UTC ISO string."""
    ts = pd.Timestamp(datetime.combine(day + timedelta(days=1) if end else day, time()), tz=IST)
    return ts.tz_convert("UTC").isoformat()


st.title("🗄️ Records")
st.caption(f"What is stored in the database (`{store.db_path.name}`). Read-only: fetching happens on "
           "the Fetch data page, and `handles.md` decides which handles are active.")

counts = store.counts()
size_kb = store.db_path.stat().st_size // 1024 if store.db_path.exists() else 0
scope = st.segmented_control(
    "Data set", ["dashboard", "backtest"], default="dashboard", required=True,
    format_func={"dashboard": "📈 Dashboard tweets", "backtest": "🎯 Backtest tweets"}.get,
    help="The Dashboard and the Backtest keep their tweets, coverage and fetch runs in "
         "separate tables; handles are shared.")
bt = scope == "backtest"
store = store.backtest() if bt else store
pre = "bt_" if bt else ""
c = st.columns(5)
c[0].metric("Handles", counts["handles"])
c[1].metric("Tweets", counts[pre + "tweets"])
c[2].metric("Comments excluded", counts[pre + "comment_ids"])
c[3].metric("Fetch runs", counts[pre + "fetch_runs"])
if bt:
    c[4].metric("Cached prices", counts["prices"])
else:
    c[4].metric("Demo snapshot", counts["snapshot_posts"])
st.caption(f"Database file: `{store.db_path}` · {size_kb} KB")

t_tweets, t_handles, t_runs = st.tabs(["Tweets", "Handles", "Fetch runs"])

# --- Tweets -----------------------------------------------------------------------
with t_tweets:
    handles = store.list_handles()
    names = [h["handle"] for h in handles]
    f1, f2 = st.columns([2, 1])
    chosen = f1.multiselect("Handles", names, placeholder="All handles",
                            format_func=lambda h: f"@{h}")
    kind = f2.selectbox("Kind", ["All", "post", "thread_reply"],
                        format_func=lambda k: {"All": "All", "post": "Posts",
                                               "thread_reply": "Thread replies"}[k])
    f3, f4 = st.columns([1, 2])
    today = pd.Timestamp.now(tz=IST).date()
    period = f3.date_input("Posted between (IST)",
                           value=(today - timedelta(days=365 if bt else 30), today),
                           max_value=today)
    text = f4.text_input("Text contains", placeholder="e.g. PARAS, breakout")
    since = until = None
    if isinstance(period, tuple) and len(period) == 2:
        since, until = utc_iso(period[0]), utc_iso(period[1], end=True)

    rows = store.query_tweets(handles=chosen or None, since=since, until=until,
                              text=text.strip() or None, kind=None if kind == "All" else kind)
    st.caption(f"{len(rows)} tweet(s)")
    if rows:
        df = pd.DataFrame([{
            "Tweet ID": r["id"],
            "Handle ID": r["handle_id"],
            "Handle": "@" + r["handle"],
            "Posted (IST)": pd.Timestamp(r["created_at"]).tz_convert(IST).tz_localize(None),
            "Kind": r.get("kind") or "post",
            "Thread ID": r.get("thread_id"),
            "Text": r["text"],
            "Link": r.get("url"),
        } for r in rows])
        st.dataframe(df, hide_index=True, width="stretch", column_config={
            "Posted (IST)": st.column_config.DatetimeColumn(format="DD MMM YYYY, HH:mm"),
            "Text": st.column_config.TextColumn(width="large"),
            "Link": st.column_config.LinkColumn(display_text="open"),
        })
        st.download_button("⬇️ Download CSV", df.to_csv(index=False).encode("utf-8"),
                           file_name=f"{pre}tweets.csv", mime="text/csv")

# --- Handles ----------------------------------------------------------------------
with t_handles:
    st.caption("Mirrors handles.md: a handle removed from the file becomes inactive "
               "(its id and tweets are kept); adding it back re-activates the same id.")
    st.dataframe(pd.DataFrame([{
        "ID": h["id"],
        "Handle": "@" + h["handle"],
        "Active": bool(h["active"]),
        "Tweets": h["tweets"],
        "Stored since": h["coverage_since"] or "—",
        "Last fetched (IST)": ist(h["last_fetched_at"]),
        "Added (IST)": ist(h["added_at"]),
        "Removed (IST)": ist(h["removed_at"]),
    } for h in handles]), hide_index=True, width="stretch")

# --- Fetch runs -------------------------------------------------------------------
with t_runs:
    runs = list(reversed(store.list_runs()))
    if not runs:
        st.caption("No fetch runs logged yet.")
    else:
        st.dataframe(pd.DataFrame([{
            "Run": r.get("run_id"),
            "Started (IST)": ist(r.get("started_at")),
            "Days": (r.get("options") or {}).get("days"),
            "Handles": ", ".join("@" + h for h in r.get("handles", [])),
            "Apify runs": len(r.get("groups", [])),
            "Items": r.get("raw_items"),
            "New tweets": r.get("new_posts"),
            "Failed": r.get("errors"),
        } for r in runs]), hide_index=True, width="stretch")
        pick = st.selectbox("Show full report for run", [r.get("run_id") for r in runs])
        report = next(r for r in runs if r.get("run_id") == pick)
        with st.expander(f"Run {pick} report", expanded=False):
            st.code(json.dumps(report, indent=2, ensure_ascii=False), language="json")

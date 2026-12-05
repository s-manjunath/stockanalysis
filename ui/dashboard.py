"""Dashboard page: views stored data. Never fetches anything."""
from __future__ import annotations

import json

import pandas as pd
import streamlit as st

import storage
import tracker

IST = "Asia/Kolkata"
store = storage.get_storage()


def to_ist(iso: str) -> pd.Timestamp:
    return pd.Timestamp(iso).tz_convert(IST)


if not tracker.SYMBOLS_PATH.exists():
    st.error("`nse_symbols.json` is missing. Run `python setup_symbols.py` once, then reload.")
    st.stop()

# --- Sidebar: dataset + handles -------------------------------------------------
file_handles = tracker.sync_handles(store)
handle_ids = {r["handle"].lower(): r["id"] for r in store.list_handles(include_inactive=False)}
has_fetched = bool(store.load_tweets()["posts"])
with st.sidebar:
    st.header("Dataset")
    dataset = st.radio(
        "Show", list(tracker.DATASETS), index=0 if has_fetched else 1,
        format_func=tracker.DATASETS.get, label_visibility="collapsed",
        help="Fetched tweets: what the Fetch data page has stored, with real dates.  \n"
             "Demo dataset: a frozen snapshot shifted to today, for building features.")
    st.header("Tracked handles")
    with st.expander(f"handles.md · {len(file_handles)} handles", expanded=False):
        st.markdown("\n".join(f"- #{handle_ids.get(h.lower(), '?')} [`@{h}`](https://x.com/{h})"
                              for h in file_handles)
                    or "_No handles found in handles.md._")

# --- Header & view controls -----------------------------------------------------
st.title("📈 Indian Stock Mentions Tracker")
st.caption("NSE stocks mentioned by tracked FinTwit handles, ranked by unique handles.")
badge_slot = st.empty()

days = int(st.slider("Lookback Days", min_value=1, max_value=30,
                     value=min(max(tracker.default_lookback_days(), 1), 30)))
c_refresh, c_download = st.columns(2)
with c_refresh:
    refresh = st.button("🔄 Refresh view", width="stretch",
                        help="Re-read handles.md and the stored data and recalculate. "
                             "Does not fetch anything; use the Fetch data page for that.")

handles_mtime = tracker.HANDLES_PATH.stat().st_mtime_ns if tracker.HANDLES_PATH.exists() else 0
view_key = (days, dataset, store.tweets_version(), handles_mtime)
if refresh or st.session_state.get("view_key") != view_key:
    try:
        st.session_state["summary"] = tracker.build_summary(days=days, dataset=dataset, store=store)
        st.session_state["view_key"] = view_key
    except Exception as exc:
        st.error(f"Could not build the view: {exc}")
        st.stop()
    if refresh:
        st.toast("View refreshed from stored data (nothing fetched)", icon="✅")
summary: dict = st.session_state["summary"]

with c_download:
    st.download_button("⬇️ Download JSON", data=store.summary_bytes() or json.dumps(summary).encode(),
                       file_name="mentions_summary.json", mime="application/json", width="stretch")

badge_slot.badge(summary["dataset_label"],
                 icon=":material/cloud_done:" if dataset == "fetched" else ":material/science:",
                 color="green" if dataset == "fetched" else "orange")

# --- Data status notes ------------------------------------------------------------
notes = []
if dataset == "fetched":
    if summary["data_updated_at"]:
        notes.append(f"Stored tweets last updated {to_ist(summary['data_updated_at']):%d %b %Y %H:%M} IST")
    if summary["last_fetch_run_at"]:
        notes.append(f"last fetch run {to_ist(summary['last_fetch_run_at']):%d %b %H:%M} IST")
elif summary.get("snapshot"):
    snap = summary["snapshot"]
    notes.append(f"{snap['posts']} real tweets captured {to_ist(snap['fetched_at']):%d %b %Y %H:%M} IST, "
                 "time-shifted so the newest tweet is recent")
if notes:
    st.caption(" · ".join(notes))
if summary["handles_without_data"]:
    st.warning("No fetched tweets yet for "
               + ", ".join("@" + h for h in summary["handles_without_data"])
               + ". Fetch them on the Fetch data page.", icon="📥")
if summary["generated_for"]:
    st.caption("Generated sample posts (not real) for: "
               + ", ".join("@" + h for h in summary["generated_for"]))
if dataset == "fetched" and not has_fetched:
    st.info("Nothing fetched yet. Use the **Fetch data** page, or switch to the Demo dataset.", icon="📥")

# --- KPIs -----------------------------------------------------------------------
board = summary["leaderboard"]
top = board[0] if board else None
k1, k2, k3, k4 = st.columns(4)
k1.metric(f"Unique Stocks ({days}d)", summary["unique_stocks"])
k2.metric("Top Stock by Unique Handles", top["symbol"] if top else "—",
          f"{top['unique_handles']} handles" if top else None, delta_color="off")
k3.metric(f"Posts Scanned ({days}d)", summary["posts_scanned"])
k4.metric("Tracked Handles", summary["tracked_handles_count"])
st.caption(f"Window: {to_ist(summary['window_start']):%d %b %Y %H:%M} → "
           f"{to_ist(summary['window_end']):%d %b %Y %H:%M} IST")

# --- Filters --------------------------------------------------------------------
f_search, f_min = st.columns([3, 1])
query = f_search.text_input("Search", placeholder="Symbol, company or handle (e.g. BEL, Reliance, vsvicky_)")
min_handles = int(f_min.selectbox("Min unique handles", ["1+", "2+", "3+"]).rstrip("+"))
q = query.strip().lower().lstrip("$#@")
rows = [
    r for r in board
    if r["unique_handles"] >= min_handles
    and (not q or q in r["symbol"].lower() or q in r["company"].lower()
         or any(q in h.lower() for h in r["quoting_handles"]))
]

# --- Leaderboard table ----------------------------------------------------------
st.subheader(f"Leaderboard · last {days} days")
if not rows:
    st.info("No stocks match the current window and filters.")
    st.stop()

df = pd.DataFrame([{
    "Rank": r["rank"],
    "Symbol": r["symbol"],
    "Company": r["company"],
    "Unique Handles": r["unique_handles"],
    "Total Mentions": r["total_mentions"],
    "Quoting Handles": ", ".join("@" + h for h in r["quoting_handles"]),
    "Latest Post": to_ist(r["latest_post_at"]).tz_localize(None),
} for r in rows])

event = st.dataframe(
    df, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
    key=f"table_{days}_{dataset}_{min_handles}_{q}",
    column_config={
        "Rank": st.column_config.NumberColumn(width="small"),
        "Unique Handles": st.column_config.ProgressColumn(
            format="%d", min_value=0, max_value=max(summary["tracked_handles_count"], 1)),
        "Latest Post": st.column_config.DatetimeColumn(format="DD MMM YYYY, HH:mm", help="IST"),
    },
)
st.caption("Select a row to see the matching posts. A thread counts as one mention.")

# --- Selected stock's posts -----------------------------------------------------
selected = event.selection.rows if event and event.selection else []
if selected:
    row = rows[selected[0]]
    st.subheader(f"{row['symbol']} · {row['company']}")
    st.write(f"**{row['unique_handles']}** unique handles · **{row['total_mentions']}** "
             f"mentions in the last {days} days")
    for post in row["posts"]:
        with st.container(border=True):
            parts = post.get("thread_parts")
            header = (f"**[@{post['handle']}]({post.get('url') or 'https://x.com/' + post['handle']})**"
                      f" · {to_ist(post['created_at']):%d %b %Y, %H:%M} IST")
            if parts:
                header += f" · 🧵 thread of {post['thread_size']} posts"
            st.markdown(header)
            if not parts:
                st.text(post["text"])
                continue
            for i, part in enumerate(parts, start=1):
                mentions = row["symbol"] in part["symbols"]
                note = " · mentions this stock" if mentions else ""
                note += "" if part["in_window"] else " · outside window"
                st.caption(f"{i}/{len(parts)} · {to_ist(part['created_at']):%d %b, %H:%M}{note}")
                (st.info if mentions else st.text)(part["text"])

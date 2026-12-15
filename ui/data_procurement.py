"""Data Procurement: fetch tweets. Apify is called only when a Run button is clicked.

Two separate fetches, each with its own tables and run log:
  * Stock Board tweets - the recent window, approved handles only (tweets, fetch_runs).
  * Analysis history   - a longer history for XSource Analysis (bt_tweets, bt_fetch_runs).
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from stocktracker import config
from stocktracker.analysis import evaluation
from stocktracker.fetching import apify
from stocktracker.fetching import fetcher
from stocktracker.handles import sync_handles

from ui import common, daily_fetch, history_fetch, youtube_fetch

source, store = common.page_context()
bt_store = store.backtest()
common.header("Data Procurement",
              "Nothing is fetched until you click a fetch button. Tweet fetches spend Apify "
              "credits; YouTube fetches are free.")

VIEWS = ["Stock Board tweets", "Analysis history", "YouTube"]
view = st.segmented_control("Fetch", VIEWS, default=VIEWS[0], required=True,
                            key="procurement_view", label_visibility="collapsed")
if view == VIEWS[2]:
    youtube_fetch.render(store)
    st.stop()
if fetcher.token_configured():
    st.caption(f"Apify token found · Actor `{apify.actor_id()}`")

if view == VIEWS[1]:
    sync_handles(store, source.handles_path)
    status = fetcher.status(bt_store, source.handles_path)
    st.caption("A longer history, stored apart from the Stock Board's tweets.")
    m = st.columns(3)
    m[0].metric("Analysis tweets stored", status["stored_tweets"])
    m[1].metric("Comments excluded", status["comments_excluded"])
    m[2].metric("Fetches logged", status["runs"])
    rows = bt_store.list_handles(include_inactive=False)
    needing = [r["handle"] for r in rows if evaluation.history_state(r) == evaluation.AWAITING]
    history_fetch.render("bt", store, [r["handle"] for r in rows], needing)
    st.page_link("ui/source_analysis.py", label="Open XSource Analysis", icon=":material/arrow_forward:")
    st.stop()

# --- Stock Board tweets (approved handles) -------------------------------------
status = fetcher.status(store, source.handles_path)
approved = [r for r in status["handles"] if r["status"] == "approved"]
token_ok = history_fetch.token_notice()
m = st.columns(3)
m[0].metric("Tweets stored", status["stored_tweets"])
m[1].metric("Comments excluded", status["comments_excluded"])
m[2].metric("Fetch runs logged", status["runs"])
st.caption(f"Last updated {common.ist(status['updated_at'])} IST")
if not approved:
    st.info("No approved handles to fetch. Approve handles on **XSource Analysis** first.")
    st.stop()
daily_fetch.render(store)
st.subheader("Fetch recent tweets")
st.caption("Tick the handles to fetch; the box in the header ticks them all.")
names = [r["handle"] for r in approved]
event = st.dataframe(pd.DataFrame([{
    "Handle": "@" + r["handle"],
    "Last fetched": common.ist(r["last_fetched"]),
    "Tweets": r["tweets"],
    "Thread replies": r["thread_replies"],
    "Oldest": common.ist(r["oldest"], "%d %b %Y"),
    "Newest": common.ist(r["newest"], "%d %b %Y"),
} for r in approved]), hide_index=True, width="stretch", on_select="rerun",
    selection_mode="multi-row",
    # A new key after each fetch (or a changed list) clears the ticks.
    key=f"board_table_{status['runs']}_{hash(tuple(names))}")
chosen = common.selected_rows(event, names)
days = int(st.slider("Days for first-time handles", 1, 30, config.default_lookback_days(),
                     help="Used only for a handle never fetched. Others are fetched from today "
                          "back to their previous fetch."))
with st.expander("Advanced"):
    max_items = int(st.number_input(
        "Max tweets per run", min_value=20, max_value=1000, step=10,
        value=min(apify.max_items(), 50),
        help="Safety cap per Apify run. The Free plan stops at 50 per run anyway."))
    fill_threads = st.checkbox("Look up missing thread parts", value=True)

opts = fetcher.FetchOptions(days=days, handles=chosen, since_last=True,
                            fill_threads=fill_threads, max_items=max_items)
plan = fetcher.plan(opts, handles_path=source.handles_path, store=store)
if plan["ranges"]:
    with st.expander("What will be fetched", expanded=True):
        st.dataframe(pd.DataFrame([{
            "Handle": "@" + r["handle"],
            "From": r["since"],
            "To": apify.shift_day(r["until"], -1),
            "Why": "since previous fetch" if r["kind"] == "new" else "first fetch",
        } for r in plan["ranges"]]), hide_index=True, width="stretch")
st.info(f"At least **{plan['runs']} Apify run(s)** for {len(plan['handles'])} handle(s), plus one "
        f"for every further {plan['cap_per_run']} tweets (up to {fetcher.MAX_RUNS_PER_HANDLE} per "
        f"handle). At most {plan['max_tweets']} tweets, about ${plan['max_cost_usd']:.2f} at "
        "Free-plan pricing; estimate.", icon=":material/calculate:")
confirm = st.checkbox("I understand this spends Apify credits", key="dash_confirm")
if st.button("Fetch tweets", type="primary", key="dash_run", icon=":material/download:",
             disabled=daily_fetch.running() or not (token_ok and confirm and plan["handles"])):
    with st.status("Fetching via Apify...", expanded=True) as box:
        report = fetcher.run_fetch(opts, store=store, handles_path=source.handles_path,
                                   progress=box.write)
        ok = not report["errors"]
        box.update(label=f"Fetch finished: {report['new_posts']} new tweets"
                         + ("" if ok else f", {report['errors']} run(s) failed"),
                   state="complete" if ok else "error", expanded=not ok)
    st.session_state["last_report"] = report
    st.rerun()

if report := st.session_state.get("last_report"):
    common.fetch_report(report, "Last fetch")
    st.page_link("ui/stock_board.py", label="View on the Stock Board", icon=":material/arrow_forward:")

with st.expander("Maintenance"):
    st.markdown("**Rebuild from raw files**  \nRe-classify the saved Apify responses (the last 7 "
                "days) and update the stored tweets. No credits.")
    if st.button("Rebuild stored tweets", disabled=daily_fetch.running()):
        st.write(fetcher.rebuild(store, handles_path=source.handles_path))

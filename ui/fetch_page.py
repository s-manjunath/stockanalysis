"""Fetch data page: the only place in the UI that calls Apify, and only on click.

Two separate fetches, each with its own tables, settings, handle picker and run log:
  * Dashboard tweets - the recent window the Dashboard shows (tweets, fetch_runs).
  * Backtest tweets  - a longer history for Backtest & Track Record
                       (bt_tweets, bt_coverage, bt_fetch_runs).
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

import apify_fetcher
import fetcher
import storage
import tracker

IST = "Asia/Kolkata"
store = storage.get_storage()
bt_store = store.backtest()


def ist(iso: str | None, fmt: str = "%d %b %Y %H:%M") -> str:
    return pd.Timestamp(iso).tz_convert(IST).strftime(fmt) if iso else "—"


def handle_picker(prefix: str, status: dict, label_never: str) -> list[str]:
    """Handles multiselect that starts with the never-fetched handles, plus quick buttons."""
    all_handles = [r["handle"] for r in status["handles"]]
    never = [r["handle"] for r in status["handles"] if not r["last_fetched"]]
    # The key changes when handles.md or the never-fetched set changes, so the
    # default (never-fetched only) is re-applied then.
    key = f"{prefix}_handles_" + str(hash((tuple(all_handles), tuple(never))))
    if key not in st.session_state:
        st.session_state[key] = list(never)

    def _select(which: list[str]) -> None:
        st.session_state[key] = list(which)

    chosen = st.multiselect(
        "Handles", all_handles, key=key,
        format_func=lambda h: "@" + h + (f"  ({label_never})" if h in never else ""),
        placeholder="Every handle has been fetched; pick handles to update",
        help="Starts with only the handles that were never fetched for this purpose.")
    b1, b2, b3 = st.columns(3)
    b1.button("Never fetched", key=f"{prefix}_never", on_click=_select, args=(never,),
              width="stretch", disabled=not never)
    b2.button("All handles", key=f"{prefix}_all", on_click=_select, args=(all_handles,),
              width="stretch")
    b3.button("Clear", key=f"{prefix}_clear", on_click=_select, args=([],), width="stretch")
    return chosen


def report_box(report: dict, title: str) -> None:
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


st.title("📥 Fetch data")
st.caption("Fetching is separate from viewing. Nothing is fetched unless you click a **Run** "
           "button below, and every run spends Apify credits. The Dashboard and the Backtest "
           "only read what is stored here.")

token_ok = fetcher.token_configured()
if token_ok:
    st.success(f"Apify token found · Actor `{apify_fetcher.actor_id()}`", icon="🔑")
else:
    st.warning("No `APIFY_TOKEN` in `.env` (missing or commented out), so fetching is disabled. "
               "Add it and restart the app to enable fetching.", icon="🔒")

tab_dash, tab_bt = st.tabs(["📈 Dashboard tweets", "🎯 Backtest tweets"])

# =============================================================================
# Dashboard tweets
# =============================================================================
with tab_dash:
    status = fetcher.status(store)
    st.subheader("Stored tweets")
    m1, m2, m3 = st.columns(3)
    m1.metric("Tweets stored", status["stored_tweets"])
    m2.metric("Comments excluded", status["comments_excluded"])
    m3.metric("Fetch runs logged", status["runs"])
    st.caption(f"Last updated {ist(status['updated_at'])} IST")
    st.dataframe(pd.DataFrame([{
        "ID": r["id"],
        "Handle": "@" + r["handle"],
        "Tweets": r["tweets"],
        "Thread replies": r["thread_replies"],
        "Oldest": ist(r["oldest"], "%d %b %Y"),
        "Newest": ist(r["newest"], "%d %b %Y"),
        "Last fetched": ist(r["last_fetched"]),
    } for r in status["handles"]]), hide_index=True, width="stretch")

    st.subheader("Run a fetch")
    c1, c2 = st.columns([1, 2])
    with c1:
        days = int(st.slider("Days to fetch", 1, 30, tracker.default_lookback_days(),
                             help="The window to keep filled: new handles get all of it, handles "
                                  "fetched before only get what's new or missing."))
        max_items = int(st.number_input(
            "Max tweets per run", min_value=20, max_value=1000, step=10,
            value=min(apify_fetcher.max_items(), 50),
            help="Safety cap per Apify run. The Free plan stops at 50 per run anyway; "
                 "raise it on a paid plan."))
    with c2:
        chosen = handle_picker("fetch", status, "never fetched")
        per_handle = st.checkbox("One Apify run per handle", value=True,
                                 help="Needed on the Free plan (50 tweets / 5 search terms per run). "
                                      "Turn off on a paid plan to fetch all handles in one run.")
        fill_threads = st.checkbox("Look up missing thread parts", value=True,
                                   help="If a thread's earlier post wasn't returned, fetch it by id "
                                        "(a small extra run).")

    opts = fetcher.FetchOptions(days=days, handles=chosen, per_handle=per_handle,
                                fill_threads=fill_threads, max_items=max_items)
    plan = fetcher.plan(opts, store=store)
    st.markdown("**What will be fetched** · each handle continues from its last fetch; "
                f"a new handle gets the last {days} days")
    if not chosen:
        st.caption("No handles selected, so nothing will be fetched.")
    if plan["ranges"]:
        st.dataframe(pd.DataFrame([{
            "Handle": "@" + r["handle"],
            "From": r["since"],
            "To": apify_fetcher.shift_day(r["until"], -1),
            "Why": apify_fetcher.QUERY_KINDS.get(r["kind"], ""),
        } for r in plan["ranges"]]), hide_index=True, width="stretch")
    st.info(f"This will start **{plan['runs']} Apify run(s)** for {len(plan['handles'])} handle(s), "
            f"returning up to **{plan['max_tweets']} tweets** "
            f"(at most about ${plan['max_cost_usd']:.2f} at Free-plan pricing; estimate). "
            "Tweets already stored are de-duplicated.", icon="🧮")
    confirm = st.checkbox("I understand this spends Apify credits", value=False, key="dash_confirm")
    run = st.button("▶️ Run fetch", type="primary", key="dash_run",
                    disabled=not (token_ok and confirm and plan["handles"]))

    if run:
        with st.status("Fetching via Apify...", expanded=True) as box:
            report = fetcher.run_fetch(opts, store=store, progress=box.write)
            ok = not report["errors"]
            box.update(label=f"Fetch finished: {report['new_posts']} new tweets"
                             + ("" if ok else f", {report['errors']} run(s) failed"),
                       state="complete" if ok else "error", expanded=not ok)
        st.session_state["last_report"] = report
        st.rerun()  # refresh the stored-tweets table above

    report = st.session_state.get("last_report")
    if report:
        report_box(report, "Last fetch")
        st.page_link("ui/dashboard.py", label="View on the Dashboard", icon="📈")

    with st.expander("Maintenance"):
        a, b = st.columns(2)
        with a:
            st.markdown("**Rebuild from raw files**  \nRe-classify every saved Apify response "
                        "(threads, comments). No credits.")
            if st.button("Rebuild stored tweets"):
                st.write(fetcher.rebuild(store))
        with b:
            st.markdown("**Update demo dataset**  \nFreeze the stored tweets as the Dashboard's "
                        "Demo dataset. No credits.")
            if st.button("Save as demo snapshot"):
                st.write(fetcher.freeze_snapshot(store))

    with st.expander(f"Fetch run history ({status['runs']})"):
        runs = store.list_runs()
        if runs:
            st.dataframe(pd.DataFrame([{
                "Started": ist(r.get("started_at")),
                "Days": (r.get("options") or {}).get("days"),
                "Handles": len(r.get("handles", [])),
                "Runs": len(r.get("groups", [])),
                "Items": r.get("raw_items"),
                "New tweets": r.get("new_posts"),
                "Failed": r.get("errors"),
            } for r in reversed(runs)]), hide_index=True, width="stretch")
        else:
            st.caption("No fetch runs logged yet (runs before this page existed aren't listed).")

# =============================================================================
# Backtest tweets (separate tables, separate runs)
# =============================================================================
with tab_bt:
    st.caption("A longer tweet history for **Backtest & Track Record**, stored in its own tables "
               "(`bt_tweets`, `bt_coverage`, `bt_fetch_runs`). It does not change the Dashboard's "
               "tweets, and the Dashboard fetch does not change these.")
    bt_status = fetcher.status(bt_store)
    m1, m2, m3 = st.columns(3)
    m1.metric("Backtest tweets stored", bt_status["stored_tweets"])
    m2.metric("Comments excluded", bt_status["comments_excluded"])
    m3.metric("Backtest fetches logged", bt_status["runs"])
    st.dataframe(pd.DataFrame([{
        "ID": r["id"],
        "Handle": "@" + r["handle"],
        "Tweets": r["tweets"],
        "Stored back to": r["stored_since"] or "—",
        "Oldest tweet": ist(r["oldest"], "%d %b %Y"),
        "Newest tweet": ist(r["newest"], "%d %b %Y"),
        "Last fetched": ist(r["last_fetched"]),
    } for r in bt_status["handles"]]), hide_index=True, width="stretch")

    st.subheader("Run a backtest fetch")
    c1, c2 = st.columns([1, 2])
    lookbacks = [7, 14, 30, 60, 90, 180, 365, 730]
    default_days = fetcher.history_days()
    if default_days not in lookbacks:
        lookbacks = sorted(set(lookbacks) | {default_days})
    with c1:
        bt_days = int(st.select_slider(
            "History to fetch (days)", options=lookbacks, value=default_days,
            format_func=lambda d: f"{d} days",
            help="How far back to fill for each selected handle. Days already stored are never "
                 f"fetched again. Default from HISTORY_LOOKBACK_DAYS ({default_days})."))
        bt_cap = int(st.number_input(
            "Max tweets per handle", min_value=20, max_value=5000, step=20,
            value=fetcher.history_cap(),
            help="Stops fetching a handle once this many tweets came back in this run "
                 "(cost control). Default from HISTORY_MAX_TWEETS_PER_HANDLE."))
    with c2:
        bt_chosen = handle_picker("bt", bt_status, "no backtest history")
        bt_threads = st.checkbox("Look up missing thread parts", value=True, key="bt_threads")

    bt_plan = fetcher.backtest_plan(bt_days, bt_chosen, bt_cap, store=bt_store)
    st.markdown(f"**What will be fetched** · each handle is filled back to {bt_days} days ago, "
                f"at most {bt_plan['cap_per_handle']} tweets per handle "
                f"({bt_plan['per_run']} per Apify run)")
    if not bt_chosen:
        st.caption("No handles selected, so nothing will be fetched.")
    if bt_plan["handles"]:
        st.dataframe(pd.DataFrame([{
            "Handle": "@" + r["handle"],
            "First range(s)": "; ".join(r["ranges"]) or "Already stored",
            "Older days to fill": r["missing_days"],
            "Max Apify runs": r["max_runs"],
            "Max tweets": r["max_tweets"],
        } for r in bt_plan["handles"]]), hide_index=True, width="stretch")
    st.info(f"This will start **up to {bt_plan['runs']} Apify run(s)** for "
            f"{len(bt_plan['handles'])} handle(s), returning up to **{bt_plan['max_tweets']} tweets** "
            f"(at most about ${bt_plan['max_cost_usd']:.2f} at Free-plan pricing; estimate). "
            f"History is fetched {apify_fetcher.SLICE_DAYS} days at a time, newest first (a "
            "months-wide search can silently return only recent weeks); a handle stops early "
            "when its window is filled.", icon="🧮")
    bt_confirm = st.checkbox("I understand this spends Apify credits", value=False, key="bt_confirm")
    bt_run = st.button("▶️ Run backtest fetch", type="primary", key="bt_run",
                       disabled=not (token_ok and bt_confirm and bt_plan["runs"]))

    if bt_run:
        with st.status("Fetching backtest history via Apify...", expanded=True) as box:
            rep = fetcher.run_backtest_fetch(bt_days, bt_chosen, bt_cap, fill_threads=bt_threads,
                                             store=bt_store, progress=box.write)
            ok = not rep["errors"]
            box.update(label=f"Backtest fetch finished: {rep['new_posts']} new tweets"
                             + ("" if ok else f", {rep['errors']} run(s) failed"),
                       state="complete" if ok else "error", expanded=not ok)
        st.session_state["last_bt_report"] = rep
        st.session_state.pop("bt_key", None)  # the Backtest page recomputes with the new tweets
        st.rerun()

    rep = st.session_state.get("last_bt_report")
    if rep:
        report_box(rep, "Last backtest fetch")
        st.page_link("ui/backtest_page.py", label="Open Backtest & Track Record", icon="🎯")

    with st.expander(f"Backtest fetch history ({bt_status['runs']})"):
        bt_runs = bt_store.list_runs()
        if bt_runs:
            st.dataframe(pd.DataFrame([{
                "Started": ist(r.get("started_at")),
                "Days": (r.get("options") or {}).get("days"),
                "Max / handle": (r.get("options") or {}).get("max_tweets_per_handle"),
                "Handles": len(r.get("handles", [])),
                "Apify runs": len(r.get("groups", [])),
                "Items": r.get("raw_items"),
                "New tweets": r.get("new_posts"),
                "Failed": r.get("errors"),
            } for r in reversed(bt_runs)]), hide_index=True, width="stretch")
        else:
            st.caption("No backtest fetches yet.")

"""The history fetch form (analysis tweets), used by XSource Analysis and Data Procurement.

Nothing is fetched unless the Run button is clicked, which needs a token and the
credit confirmation.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from stocktracker import sources
from stocktracker.fetching import apify
from stocktracker.fetching import fetcher
from stocktracker.fetching import jobs

from ui import common


def handle_picker(prefix: str, handles: list[str], preselect: list[str], label_new: str,
                  button_new: str) -> list[str]:
    """Handles multiselect that starts with `preselect`, plus quick buttons."""
    # The key changes when the lists change, so the default is re-applied then.
    key = f"{prefix}_handles_" + str(hash((tuple(handles), tuple(preselect))))
    if key not in st.session_state:
        st.session_state[key] = list(preselect)

    def _select(which: list[str]) -> None:
        st.session_state[key] = list(which)

    chosen = st.multiselect(
        "Handles", handles, key=key,
        format_func=lambda h: "@" + h + (f"  ({label_new})" if h in preselect else ""),
        placeholder="Pick handles to fetch")
    b1, b2, b3 = st.columns(3)
    b1.button(button_new, key=f"{prefix}_never", on_click=_select, args=(preselect,),
              width="stretch", disabled=not preselect)
    b2.button("All handles", key=f"{prefix}_all", on_click=_select, args=(handles,), width="stretch")
    b3.button("Clear", key=f"{prefix}_clear", on_click=_select, args=([],), width="stretch")
    return chosen


def token_notice() -> bool:
    ok = fetcher.token_configured()
    if not ok:
        st.warning("No `APIFY_TOKEN` in `.env`, so fetching is disabled. Add it and restart the app.",
                   icon=":material/lock:")
    return ok


@st.fragment(run_every=3)
def _running_panel() -> None:
    """Refreshes itself while a job runs, then reloads the page once to show the result."""
    job = jobs.current()
    if not job or not job.running:
        st.rerun(scope="app")
    names = ", ".join("@" + h for h in job.handles)
    with st.status(f"Fetching history for {names} (started {common.ist(job.started_at.isoformat(), '%H:%M')} IST)",
                   expanded=True):
        for message in job.messages[-6:]:
            st.write(message)
    st.caption("Runs in the background: you can use the app while it works. Stopping or restarting "
               "the app ends it; tweets already saved are kept.")


def job_status() -> bool:
    """Show the running fetch, or how the last one ended. True while one is running."""
    job = jobs.current()
    if not job:
        return False
    if job.kind == "daily":  # the Daily fetch box shows it
        if job.running:
            st.info("A daily fetch is running. A history fetch can start after it ends.",
                    icon=":material/schedule:")
        return job.running
    if job.running:
        _running_panel()
        return True
    for complete, text in jobs.outcomes(job):
        (st.success if complete else st.warning)(text, icon=":material/check_circle:" if complete
                                                 else ":material/info:")
    if job.report and job.report.get("started_at"):
        common.fetch_report(job.report, "Last history fetch")
    return False


def render(prefix: str, store, handles: list[str], preselect: list[str],
           selected: list[str] | None = None) -> None:
    """`store` is the source's store; tweets go to its analysis (backtest) tables.

    With `selected` (zero or one handle, chosen by the caller) that handle is
    fetched on its own; otherwise any number are picked from `handles`.
    """
    bt_store = store.backtest()
    handles_path = sources.get(store.source).handles_path
    token_ok = token_notice()
    lookbacks = [30, 60, 90, 180, 365, 730]
    default_days = fetcher.history_days()
    lookbacks = sorted(set(lookbacks) | {default_days})
    single = selected is not None
    c1, c2 = st.columns([1, 2])
    if single:
        chosen = selected
    else:
        with c2:
            chosen = handle_picker(prefix, handles, preselect, "needs history", "Needing history")
    with c1:
        days = int(st.select_slider("History to fetch", options=lookbacks, value=default_days,
                                    format_func=lambda d: f"{d} days", key=f"{prefix}_days",
                                    help="Days already stored are never fetched again."))
        cap = int(st.number_input("Max tweets per handle", min_value=20, max_value=5000, step=20,
                                  value=fetcher.history_cap(), key=f"{prefix}_cap",
                                  help="Cost guard. A busy handle may need more than this to reach "
                                       "a full year; it then shows as Partial history."))
        threads = st.checkbox("Look up missing thread parts", value=True, key=f"{prefix}_threads")

    plan = fetcher.backtest_plan(days, chosen, cap, store=bt_store, handles_path=handles_path)
    if plan["handles"]:
        with st.expander("What will be fetched"):
            st.dataframe(pd.DataFrame([{
                "Handle": "@" + r["handle"],
                "First range(s)": "; ".join(r["ranges"]) or "Already stored",
                "Older days to fill": r["missing_days"],
                "Max Apify runs": r["max_runs"],
                "Max tweets": r["max_tweets"],
            } for r in plan["handles"]]), hide_index=True, width="stretch")
            st.caption(f"Fetched {apify.SLICE_DAYS} days at a time, newest first.")
    st.info(f"Up to **{plan['runs']} Apify run(s)** for {len(plan['handles'])} handle(s), "
            f"**{plan['max_tweets']} tweets** at most (about ${plan['max_cost_usd']:.2f} at "
            "Free-plan pricing; estimate).", icon=":material/calculate:")
    label, confirm_key = "Fetch history", f"{prefix}_confirm"
    if single:
        if chosen:
            label = f"Fetch history for @{chosen[0]}"
            confirm_key += f"_{chosen[0]}"  # a new handle needs its own confirmation
        else:
            st.caption("Tick a handle in the table above to enable the fetch button.")
    confirm = st.checkbox("I understand this spends Apify credits", key=confirm_key)

    def _start() -> None:
        if jobs.start(days, chosen, cap, fill_threads=threads, store=bt_store,
                            handles_path=handles_path):
            st.session_state[confirm_key] = False  # the next fetch needs its own confirmation

    busy = bool((job := jobs.current()) and job.running)
    st.button(label, type="primary", key=f"{prefix}_run", icon=":material/download:", on_click=_start,
              disabled=busy or not (token_ok and confirm and plan["runs"]))
    job_status()

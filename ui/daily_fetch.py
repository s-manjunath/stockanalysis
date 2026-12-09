"""The Daily fetch box on Data Procurement.

Nothing is fetched unless Run daily fetch is clicked, which needs a token and the
credit confirmation.
"""
from __future__ import annotations

import streamlit as st

from stocktracker import sources
from stocktracker.fetching import daily
from stocktracker.fetching import fetcher
from stocktracker.fetching import jobs

from ui import common

CONFIRM = "daily_confirm"


@st.fragment(run_every=3)
def _running_panel() -> None:
    """Refreshes itself while the job runs, then reloads the page once."""
    job = jobs.current()
    if not job or not job.running:
        st.rerun(scope="app")
    st.write(f"Fetching {len(job.handles)} handle(s), started "
             f"{common.ist(job.started_at.isoformat(), '%H:%M')} IST")
    for message in job.messages[-5:]:
        st.caption(message)
    if job.stop.is_set():
        st.caption("Stopping after the current run...")
    st.button("Stop", key="daily_stop", icon=":material/stop_circle:", on_click=job.stop.set,
              disabled=job.stop.is_set())
    st.caption("Runs in the background: you can use the app while it works. Stopping or restarting "
               "the app ends it; tweets already saved are kept.")


def _last_result(job: jobs.Job) -> None:
    results = jobs.outcomes(job)
    done = sum(ok for ok, _ in results)
    new = (job.report or {}).get("new_posts", 0)
    st.write(f"Last run {common.ist(job.started_at.isoformat())} IST: {done} of {len(results)} "
             f"handle(s) fetched, {new} new tweets.")
    st.markdown("\n".join(f"- {'✅' if ok else '⚠️'} {text}" for ok, text in results))


def render(store) -> None:
    """`store` is the source's Stock Board store."""
    handles_path = sources.get(store.source).handles_path
    job = jobs.current()
    with st.container(border=True):
        st.markdown("**Daily fetch**")
        if job and job.running:
            if job.kind == "daily":
                _running_panel()
            else:
                st.caption("A history fetch is running. The daily fetch can start after it ends.")
            return
        if job and job.kind == "daily":
            _last_result(job)
        due, approved = daily.due_handles(store, handles_path)
        if not approved:
            st.caption("No approved handles to fetch.")
            return
        if not due:
            st.caption(f"All {len(approved)} approved handles have been fetched today.")
            return
        st.caption(f"{len(due)} of {len(approved)} approved handles not yet fetched today.")
        gap = int(st.number_input("Gap between handles (minutes)", min_value=1, max_value=30,
                                  value=daily.gap_minutes(), key="daily_gap"))
        plan = fetcher.plan(daily.options(due), handles_path=handles_path, store=store)
        st.caption(f"At least {plan['runs']} Apify run(s), at most about "
                   f"${plan['max_cost_usd']:.2f} at Free-plan pricing (estimate). The gaps take about "
                   f"{gap * (len(due) - 1)} minutes.")
        token_ok = fetcher.token_configured()
        if not token_ok:
            st.caption("No `APIFY_TOKEN` in `.env`, so fetching is disabled.")
        confirm = st.checkbox("I understand this spends Apify credits", key=CONFIRM)

        def _start() -> None:
            if jobs.start_daily(due, store=store, handles_path=handles_path,
                                      gap_seconds=gap * 60):
                st.session_state[CONFIRM] = False  # the next run needs its own confirmation

        st.button("Run daily fetch", type="primary", key="daily_run", icon=":material/schedule:",
                  on_click=_start, disabled=not (token_ok and confirm))


def running() -> bool:
    job = jobs.current()
    return bool(job and job.running)

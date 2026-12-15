"""Shared by the YouTube pages: the background job panel and the Analyse button.

A model is only ever called from the dialog's Run button.
"""
from __future__ import annotations

import re

import streamlit as st

from stocktracker.market.symbols import load_symbols
from stocktracker.stock_agent.llm import get_provider
from stocktracker.youtube import analyse, jobs

from ui import common

ICONS = {"done": "✅", "cached": "♻️", "skipped": "⏭️", "error": "⚠️"}
AGREE = "yt_agree"


def label(value: str) -> str:
    """A stored category or action as words."""
    return value.replace("_", " ").capitalize()


def md(text) -> str:
    """Video and model text as plain text inside markdown: nothing in it is formatting."""
    return re.sub(r"([\\`*_{}\[\]()#+\-!|<>~$:])", r"\\\1", " ".join(str(text).split()))


def at(url: str, seconds: int | None) -> str:
    """The video's address, opening at that second."""
    return url if seconds is None else f"{url}&t={seconds}s"


def clock(seconds: int | None) -> str:
    if seconds is None:
        return "▶"
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}"


@st.fragment(run_every=3)
def _running_panel() -> None:
    """Refreshes itself while the job runs, then reloads the page once."""
    job = jobs.current()
    if not job or not job.running:
        st.rerun(scope="app")
    what = "Fetching videos" if job.kind == "fetch" else "Analysing videos"
    st.write(f"{what}, started {common.ist(job.started_at.isoformat(), '%H:%M')} IST")
    for message in job.messages[-5:]:
        st.text(message)
    st.button("Stop", key="yt_stop", icon=":material/stop_circle:", on_click=job.stop.set,
              disabled=job.stop.is_set())
    st.caption("Runs in the background: you can use the app while it works. Stopping or restarting "
               "the app ends it; what is already saved is kept.")


def _last_result(job: jobs.Job) -> None:
    if job.error:
        st.error(f"The last run failed: {job.error}")
        return
    report = job.report or {}
    if job.kind == "fetch":
        st.write(f"Last fetch: {report.get('new_videos', 0)} new videos, "
                 f"{report.get('transcripts', 0)} with captions, {report.get('errors', 0)} errors.")
        if report.get("error"):
            st.error(report["error"])
        for channel in report.get("channels", []):
            if channel["note"] and not report.get("blocked"):
                st.warning(f"{channel['handle']}: {channel['note']}", icon=":material/warning:")
        return
    results = report.get("results", [])
    done = sum(item["status"] == "done" for item in results)
    st.write(f"Last analysis: {done} of {len(results)} videos analysed.")
    for item in results:  # only what needs attention; the rest is in the list of videos
        if item["status"] != "done":
            st.markdown(f"{ICONS[item['status']]} **{md(item['title'])}** · {md(item['message'])}")
    if report.get("stopped") == "errors":
        st.warning("Stopped after two failures in a row.", icon=":material/warning:")


def job_status() -> bool:
    """The running job's progress, or the last one's result. True while running."""
    job = jobs.current()
    if not job:
        return False
    with st.container(border=True):
        if job.running:
            _running_panel()
        else:
            _last_result(job)
    return job.running


def _forget() -> None:
    st.session_state.pop(AGREE, None)


@st.dialog("Analyse videos", on_dismiss=_forget)
def _confirm(store, videos: list[dict], force: bool) -> None:
    try:
        provider = get_provider()
    except ValueError as exc:
        st.error(str(exc))
        return
    chosen = videos[:analyse.MAX_VIDEOS]
    for video in chosen:
        st.markdown(f"- {md(video['title'])}")
    if len(videos) > len(chosen):
        st.caption(f"{analyse.MAX_VIDEOS} at most per run; {len(videos) - len(chosen)} are left "
                   "for the next one.")
    st.warning(provider.notice(len(chosen), "video", analyse.TYPICAL_TOKENS).replace("$", "\\$"),
               icon=":material/paid:")
    if missing := provider.missing():
        st.error(missing)
    agreed = st.checkbox(provider.agreement, key=AGREE)
    if st.button("Run", type="primary", key="yt_run", disabled=bool(missing) or not agreed):
        jobs.start_analysis(store, [v["video_id"] for v in chosen], load_symbols(), provider,
                            force=force)
        _forget()
        st.rerun()


def analyse_button(store, videos: list[dict], text: str, key: str, force: bool = False) -> None:
    if st.button(text, key=key, icon=":material/auto_awesome:",
                 disabled=not videos or jobs.running()):
        _confirm(store, videos, force)

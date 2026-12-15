"""Data Procurement > YouTube: laid out like Stock Board tweets.

Fetching videos and captions is free (no Apify, no model). Analysing them uses plan usage
or credit, so it sits behind its own warning.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import streamlit as st

from stocktracker import config
from stocktracker.youtube import analyse, fetch, jobs, source
from stocktracker.youtube.channels import sync_channels

from ui import common, youtube_common


def render(store) -> None:
    channels = sync_channels(store)
    if not channels:
        st.info("No channels yet. Add YouTube channel links to `youtube.md`.")
        return
    rows = store.yt_channels(include_inactive=False)
    videos = store.yt_videos()
    span: dict[str, list[str]] = {}
    for v in videos:
        span.setdefault(v["channel"], []).append(v["published_at"])
    fetched = [r["last_fetched_at"] for r in rows if r["last_fetched_at"]]

    m = st.columns(3)
    m[0].metric("Videos stored", len(videos))
    m[1].metric("With captions", sum(v["transcript_status"] == "ok" for v in videos))
    m[2].metric("Fetch runs logged", len(store.yt_runs()))
    st.caption(f"Last updated {common.ist(max(fetched) if fetched else None)} IST")

    problem = source.missing()
    if problem:
        st.error(problem)
    busy = jobs.running()
    youtube_common.job_status()

    waiting = analyse.pending(store, 30)
    with st.container(border=True):
        st.markdown("**Analyse videos**")
        st.caption(f"{len(waiting)} video(s) with captions not analysed yet." if waiting
                   else "Every video with captions has been analysed.")
        youtube_common.analyse_button(store, waiting, f"Analyse new videos ({len(waiting)})",
                                      key="yt_analyse_new")

    st.subheader("Fetch recent videos")
    st.caption("Tick the channels to fetch; the box in the header ticks them all. "
               "Nothing ticked fetches every channel.")
    names = [r["handle"] for r in rows]
    event = st.dataframe(pd.DataFrame([{
        "Channel": r["title"] or r["handle"],
        "Last fetched": common.ist(r["last_fetched_at"]),
        "Videos": r["videos"],
        "With captions": r["transcripts"],
        "Oldest": common.ist(min(span[r["title"] or r["handle"]]), "%d %b %Y")
        if span.get(r["title"] or r["handle"]) else "—",
        "Newest": common.ist(max(span[r["title"] or r["handle"]]), "%d %b %Y")
        if span.get(r["title"] or r["handle"]) else "—",
    } for r in rows]), hide_index=True, width="stretch", on_select="rerun",
        selection_mode="multi-row",
        # A new key after each fetch (or a changed list) clears the ticks.
        key=f"yt_channels_{len(store.yt_runs())}_{hash(tuple(names))}")
    chosen = common.selected_rows(event, names)
    days = int(st.slider("Days to look back", 1, 30, min(config.youtube_lookback_days(), 30),
                         key="yt_days",
                         help="Videos already stored with captions are not asked for again."))
    targets = chosen or names
    start = datetime.now(timezone.utc) - timedelta(days=days)
    with st.expander("What will be fetched", expanded=True):
        st.dataframe(pd.DataFrame([{
            "Channel": r["title"] or r["handle"],
            "From": common.ist(start.isoformat(), "%d %b %Y"),
            "To": "today",
            "Why": "new videos and missing captions" if r["videos"] else "first fetch",
        } for r in rows if r["handle"] in targets]), hide_index=True, width="stretch")
    scale = config.youtube_pause_scale()
    low, high = (round(x * scale) for x in fetch.REQUEST_PAUSE)
    c_low, c_high = (round(x * scale) for x in fetch.CHANNEL_PAUSE)
    minimum = round((len(targets) - 1) * c_low / 60 + len(targets) * 2 * low / 60)
    st.info(f"Free: no Apify and no model. Waits {low}-{high} s after every request and "
            f"{c_low}-{c_high} s between channels, so YouTube does not block this computer: "
            f"at least about {max(minimum, 1)} minute(s) for {len(targets)} channel(s), more with "
            "new videos.", icon=":material/timer:")
    if st.button("Fetch videos", type="primary", key="yt_fetch", icon=":material/download:",
                 disabled=bool(problem) or busy):
        jobs.start_fetch(days, store=store, channels=targets)
        st.rerun()
    st.page_link("ui/youtube_videos.py", label="View the videos", icon=":material/arrow_forward:")

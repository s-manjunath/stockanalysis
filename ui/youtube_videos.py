"""YouTube Videos: each video's summary, key points and stocks. Reads stored data only."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import streamlit as st

from stocktracker import config, storage
from stocktracker.youtube import analyse
from stocktracker.youtube.channels import sync_channels

from ui import common, youtube_common
from ui.youtube_common import at, clock, label, md

STATUS = {"no_captions": "No captions", "unsupported_language": "Language not supported",
          "too_long": "Too long", "error": "Captions failed"}


def state(video: dict) -> str:
    if video["analysis_id"] is not None:
        return "Analysed"
    return "Awaiting analysis" if video["transcript_status"] == "ok" else STATUS.get(
        video["transcript_status"], video["transcript_status"])


def stock_rows(calls: list[dict]) -> pd.DataFrame:
    return pd.DataFrame([{
        "Stock": c["symbol"] or "not matched", "Name": c["name_as_said"],
        "Type": label(c["category"]), "Call": label(c["action"]), "Horizon": label(c["horizon"]),
        "Entry": c["entry"], "Target": c["target"], "Stop loss": c["stop_loss"],
        "Reason": c["reason"],
    } for c in calls])


def detail(store, video: dict) -> None:
    st.divider()
    st.subheader(md(video["title"]))
    st.caption(f"{md(video['channel'])} · {common.ist(video['published_at'])} IST · "
               f"{(video['duration_seconds'] or 0) // 60} min")
    record = store.yt_analysis(video["video_id"])
    with st.container(horizontal=True):
        st.link_button("Watch on YouTube", video["url"], icon=":material/open_in_new:")
        if video["transcript_status"] == "ok":
            youtube_common.analyse_button(
                store, [video], "Analyse again" if record else "Analyse this video",
                key="yt_analyse_one", force=bool(record))
    if not record:
        note = video["transcript_note"]
        st.info("Not analysed yet." if video["transcript_status"] == "ok"
                else f"{state(video)}. {note or ''}")
        return

    st.markdown(" ".join(f":blue-badge[{label(c)}]" for c in record["categories"]))
    st.text(record["summary"])
    if record["points"]:
        st.markdown("**Key points**")
        st.markdown("\n".join(
            f"- [{clock(p['start_seconds'])}]({at(video['url'], p['start_seconds'])}) "
            f"{md(p['text'])} :gray[· {label(p['category'])}]" for p in record["points"]))
    st.markdown("**Stocks**")
    if record["calls"]:
        st.dataframe(stock_rows(record["calls"]), hide_index=True, width="stretch",
                     height="content", placeholder="—")
        with st.expander("What was said"):
            for c in record["calls"]:
                st.markdown(f"**{md(c['symbol'] or c['name_as_said'])}** · "
                            f"[{clock(c['start_seconds'])}]({at(video['url'], c['start_seconds'])})")
                if c["quote"]:
                    st.text(c["quote"])
    else:
        st.caption("No stocks were discussed.")
    st.caption(f"`{record['model']}` · made {common.ist(record['created_at'])} IST from "
               f"{video['caption_kind']} {video['language']} captions, which can mishear names "
               "and numbers. Not investment advice.")


store = storage.get_storage()
common.header("YouTube Videos", "What each video said: summary, key points and stocks.")
channels = sync_channels(store)
youtube_common.job_status()
if not channels:
    st.info("No channels yet. Add YouTube channel links to `youtube.md`.")
    st.stop()

f_days, f_channel, f_category = st.columns(3)
days = int(f_days.slider("Lookback days", 1, 30, min(config.youtube_lookback_days(), 30),
                         key="yt_video_days"))
since = config.iso(datetime.now(timezone.utc) - timedelta(days=days))
videos = store.yt_videos(since=since)
chosen_channels = f_channel.multiselect("Channel", sorted({v["channel"] for v in videos}),
                                        placeholder="All")
chosen_categories = f_category.multiselect(
    "Category", [c for c in analyse.VIDEO_CATEGORIES if any(c in v["categories"] for v in videos)],
    format_func=label, placeholder="All")
videos = [v for v in videos
          if (not chosen_channels or v["channel"] in chosen_channels)
          and (not chosen_categories or set(chosen_categories) & set(v["categories"]))]
if not videos:
    st.info("No videos for this window and filters. Fetch them on **Data Procurement > YouTube**.")
    st.page_link("ui/data_procurement.py", label="Open Data Procurement",
                 icon=":material/arrow_forward:")
    st.stop()

waiting = [v for v in videos if v["analysis_id"] is None and v["transcript_status"] == "ok"]
youtube_common.analyse_button(store, waiting, f"Analyse new videos ({len(waiting)})",
                              key="yt_analyse_listed")
# The newest analysed video starts ticked, so a summary is on screen without a click.
newest = next((i for i, v in enumerate(videos) if v["analysis_id"] is not None), None)
event = st.dataframe(pd.DataFrame([{
    "Published": pd.Timestamp(v["published_at"]).tz_convert(common.IST).tz_localize(None),
    "Channel": v["channel"], "Title": v["title"],
    "Type": label(v["primary_category"]) if v["primary_category"] else None,
    "Minutes": (v["duration_seconds"] or 0) // 60, "Status": state(v),
} for v in videos]), hide_index=True, width="stretch", on_select="rerun",
    selection_mode="single-row", placeholder="—", key=f"yt_table_{days}_{len(videos)}",
    selection_default=None if newest is None else {"selection": {"rows": [newest]}},
    column_config={"Published": st.column_config.DatetimeColumn(format="DD MMM YYYY, HH:mm"),
                   "Title": st.column_config.TextColumn(width="large")})
st.caption("Tick a video to read its summary below.")
rows = event.selection.rows if event and event.selection else []
if rows and rows[0] < len(videos):
    detail(store, videos[rows[0]])

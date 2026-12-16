"""Tables > YouTube Fetch Runs (read-only)."""
from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from stocktracker import storage

from ui import common

store = storage.get_storage()
common.header("YouTube Fetch Runs", "Log of every YouTube fetch (free; no credits).")
runs = list(reversed(store.yt_runs()))
if not runs:
    st.info("No YouTube fetch runs logged yet.")
    st.stop()
st.dataframe(pd.DataFrame([{
    "Started (IST)": common.ist(r.get("started_at")),
    "Finished (IST)": common.ist(r.get("finished_at")),
    "Days": r.get("days"),
    "Channels": len(r.get("channels", [])),
    "New videos": r.get("new_videos"),
    "With captions": r.get("transcripts"),
    "Errors": r.get("errors"),
    "Blocked": bool(r.get("blocked")),
    "Error": r.get("error"),
} for r in runs]), hide_index=True, width="stretch", placeholder="—")
pick = st.selectbox("Show full report for run", range(len(runs)),
                    format_func=lambda i: common.ist(runs[i].get("started_at")))
with st.expander("Run report"):
    st.code(json.dumps(runs[pick], indent=2, ensure_ascii=False), language="json")

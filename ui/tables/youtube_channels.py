"""Tables > YouTube Channels (read-only)."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from stocktracker import storage
from stocktracker.analysis import creator_type
from stocktracker.youtube.channels import sync_channels

from ui import common

store = storage.get_storage()
common.header("YouTube Channels", "Mirrors youtube.md. A removed channel becomes inactive and "
                                  "keeps its id and videos.")
sync_channels(store)
st.dataframe(pd.DataFrame([{
    "ID": c["id"],
    "Channel": c["title"] or c["handle"],
    "Handle": c["handle"],
    "Link": c["url"],
    "Creator type": creator_type.label(c["creator_type"]),
    "Confidence": c["creator_confidence"],
    "Active": bool(c["active"]),
    "Videos": c["videos"],
    "With captions": c["transcripts"],
    "Last fetched (IST)": common.ist(c["last_fetched_at"]),
    "Added (IST)": common.ist(c["added_at"]),
    "Removed (IST)": common.ist(c["removed_at"]),
} for c in store.yt_channels()]), hide_index=True, width="stretch",
    column_config={"Link": st.column_config.LinkColumn(display_text="open"),
                   "Confidence": st.column_config.NumberColumn(format="%.2f")})
st.caption("Creator type is worked out from stored video titles, descriptions and captions by cue "
           "words: `python -m stocktracker.analysis.creator_type --source youtube` (free).")

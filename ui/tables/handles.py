"""Tables > X Handles (read-only)."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from stocktracker.analysis import creator_type, evaluation
from stocktracker.handles import sync_handles

from ui import common

source, store = common.page_context()
sync_handles(store, source.handles_path)
common.header("X Handles", f"Mirrors {source.handles_path.name}. A removed handle becomes inactive and "
                         "keeps its id, tweets and decision.")
analysis = {h["id"]: h for h in store.backtest().list_handles()}
st.dataframe(pd.DataFrame([{
    "ID": h["id"],
    "Handle": "@" + h["handle"],
    "Profile": source.url(h["handle"]),
    "Decision": evaluation.STATUS_LABELS[h["status"]],
    "Creator type": creator_type.label(h["creator_type"]),
    "Confidence": h["creator_confidence"],
    "Active": bool(h["active"]),
    "Board tweets": h["tweets"],
    "Analysis tweets": analysis[h["id"]]["tweets"],
    "History since": analysis[h["id"]]["coverage_since"] or "—",
    "Last fetched (IST)": common.ist(h["last_fetched_at"]),
    "Added (IST)": common.ist(h["added_at"]),
    "Removed (IST)": common.ist(h["removed_at"]),
} for h in store.list_handles()]), hide_index=True, width="stretch",
    column_config={"Profile": st.column_config.LinkColumn(display_text="open"),
                   "Confidence": st.column_config.NumberColumn(format="%.2f")})
st.caption("Creator type is worked out from stored tweets by cue words: "
           "`python -m stocktracker.analysis.creator_type` (free).")

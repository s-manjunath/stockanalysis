"""Tables > XFetch Runs (read-only)."""
from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from ui import common

source, store = common.page_context()
common.header("XFetch Runs", "Log of every Apify fetch.")
SETS = ["Stock Board tweets", "Analysis history"]
if st.segmented_control("Data set", SETS, default=SETS[0], required=True) == SETS[1]:
    store = store.backtest()

runs = list(reversed(store.list_runs()))
if not runs:
    st.info("No fetch runs logged yet.")
    st.stop()
st.dataframe(pd.DataFrame([{
    "Run": r.get("run_id"),
    "Started (IST)": common.ist(r.get("started_at")),
    "Days": (r.get("options") or {}).get("days"),
    "Handles": ", ".join("@" + h for h in r.get("handles", [])),
    "Apify runs": len(r.get("groups", [])),
    "Items": r.get("raw_items"),
    "New tweets": r.get("new_posts"),
    "Failed": r.get("errors"),
} for r in runs]), hide_index=True, width="stretch")
pick = st.selectbox("Show full report for run", [r.get("run_id") for r in runs])
report = next(r for r in runs if r.get("run_id") == pick)
with st.expander(f"Run {pick} report"):
    st.code(json.dumps(report, indent=2, ensure_ascii=False), language="json")

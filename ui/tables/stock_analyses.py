"""Tables > Stock Analyses: every saved stock analysis (read-only; never runs one)."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from stocktracker import storage

from ui import common

store = storage.get_storage()
common.header("Stock Analyses", "Every saved stock analysis, newest first. Read-only: running "
                                "one (which uses your Claude plan or credit) is done from a stock.")
rows = store.list_analyses()
if not rows:
    st.info("No stock analysis has been saved yet.")
    st.stop()
st.dataframe(pd.DataFrame([{
    "ID": r["id"], "Stock": r["symbol"], "Rating": r["rating"],
    "Run (IST)": common.ist(r["created_at"]), "Close day": r["close_day"],
    "Provider": r["provider"], "Model": r["model"],
    "Input tokens": r["input_tokens"], "Output tokens": r["output_tokens"],
    "Cost (USD)": r["cost_usd"],
} for r in rows]), hide_index=True, width="stretch", placeholder="—",
    column_config={"Cost (USD)": st.column_config.NumberColumn(format="%.4f")})

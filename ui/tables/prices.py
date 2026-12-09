"""Tables > Prices: the cached NSE daily closes (read-only)."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from ui import common

_, store = common.page_context()
common.header("Prices", "Cached NSE daily closes from Yahoo Finance, used for analysis.")

if board := store.board_stocks():
    st.subheader("Board stocks")
    st.caption("Starting prices as first recorded. Updated when the Stock Board is opened.")
    stocks = pd.DataFrame([{
        "Symbol": s,
        "First Mentioned (IST)": common.ist(r["first_mention_at"]),
        "Price at First Mention": r["mention_price"],
        "Mention Price Date": r["mention_price_date"],
        "Added (IST)": common.ist(r["added_at"]),
        "Price When Added": r["added_price"],
        "Added Price Date": r["added_price_date"],
    } for s, r in board.items()])
    st.dataframe(stocks, hide_index=True, width="stretch", placeholder="—")
    st.download_button("Download CSV", stocks.to_csv(index=False).encode("utf-8"),
                       file_name="board_stocks.csv", mime="text/csv", icon=":material/download:")
    st.subheader("Daily closes")

fetches = store.price_fetches()
if not fetches:
    st.info("No prices cached yet. They are downloaded when XSource Analysis first needs them.")
    st.stop()
st.dataframe(pd.DataFrame([{
    "Symbol": s,
    "From": f["start"],
    "To": f["end"],
    "Days stored": f["rows"],
    "Status": "OK" if f["status"] == "ok" else "No data",
    "Downloaded (IST)": common.ist(f["fetched_at"]),
} for s, f in sorted(fetches.items())]), hide_index=True, width="stretch")

symbol = st.selectbox("Show closes for", sorted(fetches), index=None, placeholder="Pick a symbol")
if symbol:
    closes = store.load_prices([symbol])[symbol]
    st.dataframe(pd.DataFrame([{"Date": d, "Close ₹": c} for d, c in sorted(closes.items(), reverse=True)]),
                 hide_index=True, width="stretch")

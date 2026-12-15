"""Master History: every stock that has been on the Master Board, with its entry price and
how it did since. Read-only: stocks are recorded when the Master Board is opened."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from stocktracker import config, storage
from stocktracker.analysis import leaderboard, master
from stocktracker.handles import sync_handles
from stocktracker.market import board_prices
from stocktracker.market.symbols import load_symbols
from stocktracker.youtube import board

from ui import common

source, x_store = common.page_context()
store = storage.get_storage()
common.header("Master History", "Stocks from the day X and YouTube both had named them, "
                                "and how they did since.")

recorded = store.master_stocks()
if not recorded:
    st.info("Nothing recorded yet. Stocks are recorded when the **Master Board** is opened.")
    st.page_link("ui/master_board.py", label="Open the Master Board", icon=":material/arrow_forward:")
    st.stop()

# Which recorded stocks are on the board now (30 days, no filters): stored data only.
on_board = {r["symbol"] for r in master.merge(
    leaderboard.build_summary(days=master.WINDOW_DAYS, store=x_store,
                              handles_path=source.handles_path)["leaderboard"],
    board.build(store, load_symbols(), master.WINDOW_DAYS)["leaderboard"])}
rows = master.performance(store, on_board)

query = st.text_input("Search", placeholder="Symbol").strip().lower().lstrip("$#")
state = st.segmented_control("Show", ["All", "On the board now", "Dropped off"],
                          default="All", key="mh_state")
rows = [r for r in rows
        if (not query or query in r["symbol"].lower())
        and (state in (None, "All") or (state == "On the board now") == r["on_board"])]

done = [r["since_entry"] for r in rows if r["since_entry"] is not None]
k1, k2, k3 = st.columns(3)
k1.metric("Stocks recorded", len(rows))
k2.metric("Average since entry", f"{sum(done) / len(done):+.1f}%" if done else "—")
k3.metric("Up since entry", f"{sum(x > 0 for x in done)} of {len(done)}" if done else "—")

symbols = load_symbols()
table = pd.DataFrame([{
    "Symbol": board_prices.screener_url(r["symbol"], r["symbol"]),
    "Company": symbols.get(r["symbol"], {}).get("name", r["symbol"]),
    "Became Common": pd.Timestamp(r["became_common_at"]).tz_convert(common.IST).date(),
    "Entry Price": r["entry_price"],
    "Latest Close": r["latest"],
    "Since Entry %": r["since_entry"],
    **{f"After {d}d %": r[f"after_{d}d"] for d in master.HORIZONS},
    "Handles Then": r["handles_then"],
    "Channels Then": r["channels_then"],
    "Rank Then": r["rank_then"],
    "On Board Now": "Yes" if r["on_board"] else "No",
} for r in rows])
st.dataframe(
    table, hide_index=True, width="stretch", placeholder="—", height="content",
    column_config={
        "Symbol": st.column_config.LinkColumn(display_text=r"#(.*)$", help="Opens screener.in"),
        "Became Common": st.column_config.DateColumn(format="DD MMM YYYY"),
        **{n: st.column_config.NumberColumn(format="₹%.2f") for n in ("Entry Price", "Latest Close")},
        **{n: st.column_config.NumberColumn(format="%+.1f%%") for n in table.columns if n.endswith("%")},
    })
st.download_button("Download CSV", table.to_csv(index=False).encode("utf-8"),
                   file_name="master_history.csv", mime="text/csv", icon=":material/download:")
st.caption(f"Entry: the close on the day the stock became common (the later of its first X mention "
           f"and first video), or the next session's. After 7 / 30 / 90 days: the close that many "
           f"days after entry; blank until then. Latest close up to "
           f"{board_prices.last_close_day():%d %b %Y}, adjusted for splits and dividends. "
           "Handles, channels and rank are as of when the stock was recorded. Not investment advice.")

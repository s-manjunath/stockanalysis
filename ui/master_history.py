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

from ui import common, topic_columns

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
symbols = load_symbols()
current = {r["symbol"]: r for r in master.merge(
    leaderboard.build_summary(days=master.WINDOW_DAYS, store=x_store,
                              handles_path=source.handles_path)["leaderboard"],
    board.build(store, symbols, master.WINDOW_DAYS)["leaderboard"])}
on_board = set(current)
rows = master.performance(store, on_board)
# Cap / sector / industry are the company's own; themes come from the posts naming the stock in
# the last 30 days, so a stock that dropped off the board has none. Buzz needs only the sector.
topical = {r["symbol"]: r for r in topic_columns.annotate(
    [{"symbol": r["symbol"],
      **{f: symbols.get(r["symbol"], {}).get(f) or None for f in ("cap", "sector", "industry")},
      "posts": current.get(r["symbol"], {}).get("posts", []),
      "videos": current.get(r["symbol"], {}).get("videos", [])} for r in rows],
    master.WINDOW_DAYS, youtube=True)}
rows = [{**r, **{k: v for k, v in topical[r["symbol"]].items() if k not in ("posts", "videos")}}
        for r in rows]

UNKNOWN = "Not classified"
f_search, f_state = st.columns([2, 3], vertical_alignment="bottom")
query = f_search.text_input("Search", placeholder="Symbol").strip().lower().lstrip("$#")
state = f_state.segmented_control("Show", ["All", "On the board now", "Dropped off"],
                                  default="All", key="mh_state")


def pick(column, title: str, field: str) -> list[str]:
    """Multiselect of the values present; nothing picked means all."""
    values = {r[field] or UNKNOWN for r in rows}
    options = sorted(values - {UNKNOWN}) + ([UNKNOWN] if UNKNOWN in values else [])
    return column.multiselect(title, options, key=f"mh_{field}", placeholder="All")


chosen = {field: pick(column, title, field) for column, title, field in zip(
    st.columns(3), ("Cap", "Sector", "Industry"), ("cap", "sector", "industry"))}
topic_ok, _ = topic_columns.controls(rows, "mh")
rows = [r for r in rows
        if (not query or query in r["symbol"].lower())
        and (state in (None, "All") or (state == "On the board now") == r["on_board"])
        and all(not values or (r[field] or UNKNOWN) in values for field, values in chosen.items())
        and topic_ok(r)]

done = [r["since_entry"] for r in rows if r["since_entry"] is not None]
k1, k2, k3 = st.columns(3)
k1.metric("Stocks recorded", len(rows))
k2.metric("Average since entry", f"{sum(done) / len(done):+.1f}%" if done else "—")
k3.metric("Up since entry", f"{sum(x > 0 for x in done)} of {len(done)}" if done else "—")

table = pd.DataFrame([{
    "Symbol": board_prices.screener_url(r["symbol"], r["symbol"]),
    "Company": symbols.get(r["symbol"], {}).get("name", r["symbol"]),
    "Cap": r["cap"], "Industry": r["industry"], "Sector": r["sector"],
    **topic_columns.cells(r),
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
        **topic_columns.CONFIG,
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

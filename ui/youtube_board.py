"""YouTube Stock Board: stocks the tracked channels' videos looked at. Never fetches
videos; it does download missing closing prices from Yahoo Finance. The fundamental
analysis of ticked stocks runs only after its warning is confirmed."""
from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from stocktracker import config, storage
from stocktracker.market import board_prices
from stocktracker.market.symbols import load_symbols
from stocktracker.youtube import analyse, board
from stocktracker.youtube.channels import sync_channels

from ui import common, run_analysis, topic_columns
from ui.youtube_common import at, clock, label, md

UNKNOWN = "Not classified"


def to_ist(iso: str) -> pd.Timestamp:
    return pd.Timestamp(iso).tz_convert(common.IST)


if not config.SYMBOLS_PATH.exists():
    st.error("`nse_symbols.json` is missing. Run `python -m stocktracker.setup_symbols` once, then reload.")
    st.stop()

store = storage.get_storage()
common.header("YouTube Stock Board",
              "Stocks looked at in the tracked channels' videos, ranked by unique channels.")
channels = sync_channels(store)
if not channels:
    st.info("No channels yet. Add YouTube channel links to `youtube.md`.")
    st.stop()

days = int(st.slider("Lookback days", 1, 30, min(config.youtube_lookback_days(), 30),
                     key="yt_board_days"))
c_refresh, c_download, c_buy = st.columns(3, vertical_alignment="center")
refresh = c_refresh.button("Refresh view", width="stretch", icon=":material/refresh:",
                           help="Re-read the stored data. Does not fetch videos.")
buy_only = c_buy.toggle("Buy calls only", key="yt_buy_only",
                        help="Count only videos where the speaker said to buy.")
symbols = load_symbols()
summary = board.build(store, symbols, days, buy_only=buy_only)
c_download.download_button(
    "Download JSON", icon=":material/download:", width="stretch", mime="application/json",
    data=lambda: json.dumps(summary, indent=2, ensure_ascii=False).encode(),
    file_name="youtube_stocks.json")

if summary["awaiting_analysis"]:
    note, link = st.columns([3, 1], vertical_alignment="center")
    note.info(f"{summary['awaiting_analysis']} video(s) not analysed yet, so their stocks are "
              "not counted.", icon=":material/pending_actions:")
    link.page_link("ui/youtube_videos.py", label="Analyse videos", icon=":material/arrow_forward:")

ranked = topic_columns.annotate(summary["leaderboard"], days, youtube=True, x=False)
k1, k2, k3, k4 = st.columns(4)
k1.metric(f"Unique Stocks ({days}d)", len(ranked))
k2.metric("Top Stock", ranked[0]["symbol"] if ranked else "—",
          f"{ranked[0]['unique_channels']} channels" if ranked else None, delta_color="off")
k3.metric("Videos Analysed", f"{summary['analysed']} of {summary['videos']}")
k4.metric("Channels", len(channels))

price_key = (board_prices.last_close_day(), store.yt_version())
if refresh or st.session_state.get("yt_price_key") != price_key:
    with st.spinner("Saving closing prices from Yahoo Finance..."):
        st.session_state["yt_price_report"] = board.update_prices(store)
    st.session_state["yt_price_key"] = price_key
if error := st.session_state["yt_price_report"]["error"]:
    st.warning(f"Could not download prices ({error}). Showing the saved ones; "
               "Refresh view tries again.", icon=":material/cloud_off:")
prices = board_prices.figures(store.for_source(board.SOURCE))

f_search, f_min = st.columns([3, 1])
query = f_search.text_input("Search", placeholder="Symbol, company or channel").strip().lower()
min_channels = int(f_min.selectbox("Min unique channels", ["1+", "2+", "3+"]).rstrip("+"))


def pick(column, title: str, field: str) -> list[str]:
    """Multiselect of the values present; nothing picked means all."""
    values = {r[field] or UNKNOWN for r in ranked}
    options = sorted(values - {UNKNOWN}) + ([UNKNOWN] if UNKNOWN in values else [])
    return column.multiselect(title, options, key=f"yt_{field}", placeholder="All")


chosen = {field: pick(column, title, field) for column, title, field in zip(
    st.columns(3), ("Cap", "Sector", "Industry"), ("cap", "sector", "industry"))}
kinds = st.multiselect("Video category", [k for k in analyse.VIDEO_CATEGORIES
                                          if any(k in r["categories"] for r in ranked)],
                       format_func=label, placeholder="All", key="yt_kinds",
                       help="Stocks that appeared in a video of this category.")
topic_ok, _ = topic_columns.controls(ranked, "yt_board")
rows = [r for r in ranked
        if r["unique_channels"] >= min_channels and topic_ok(r)
        and (not kinds or set(kinds) & set(r["categories"]))
        and all(not values or (r[field] or UNKNOWN) in values for field, values in chosen.items())
        and (not query or query in r["symbol"].lower() or query in r["company"].lower()
             or any(query in c.lower() for c in r["channels"]))]

st.subheader(f"Leaderboard · last {days} days" + (" · buy calls only" if buy_only else ""))


def unmatched() -> None:
    if summary["unmatched"]:
        with st.expander(f"Not matched to an NSE symbol ({len(summary['unmatched'])})"):
            st.text(", ".join(summary["unmatched"]))


if not rows:
    st.info("No stocks match. Stocks appear here once videos are analysed.")
    unmatched()
    st.stop()


def price_columns(symbol: str) -> dict:
    p = prices.get(symbol, {})
    return {
        "Latest Close": p.get("latest"),
        "Price at First Mention": p.get("mention_price"),
        "Since Mention %": p.get("mention_change"),
        "Price When Added": p.get("added_price"),
        "Since Added %": p.get("added_change"),
        "First Mentioned": to_ist(p["first_mention_at"]).date() if p else None,
        "Added On": to_ist(p["added_at"]).date() if p else None,
    }


table = pd.DataFrame([{
    "Rank": r["rank"],
    "Symbol": board_prices.screener_url(r["symbol"], r["symbol"]),
    "Company": f":material/query_stats: {r['company']}",
    "Cap": r["cap"], "Industry": r["industry"], "Sector": r["sector"],
    **topic_columns.cells(r),
    "Categories": ", ".join(label(k) for k in r["categories"]),
    **price_columns(r["symbol"]),
    "Buy Videos": r["buy_videos"],
    "Unique Channels": r["unique_channels"],
    "Total Videos": r["total_videos"],
    "Channels": ", ".join(r["channels"]),
    "Latest Video": to_ist(r["latest_video_at"]).tz_localize(None),
} for r in rows])
event = st.dataframe(
    table, hide_index=True, width="stretch", on_select="rerun", selection_mode="multi-row",
    key=f"yt_board_{days}_{buy_only}_{hash(tuple(r['symbol'] for r in rows))}",
    placeholder="—",
    column_config={
        "Rank": st.column_config.NumberColumn(width="small"),
        "Symbol": st.column_config.LinkColumn(display_text=r"#(.*)$", help="Opens screener.in"),
        "Company": st.column_config.ButtonColumn(
            "Company · analyse", type="secondary", alignment="left", key="yt_company_click",
            help="Opens the stock's analysis page"),
        **{name: st.column_config.NumberColumn(format="₹%.2f")
           for name in ("Latest Close", "Price at First Mention", "Price When Added")},
        **{name: st.column_config.NumberColumn(format="%+.1f%%")
           for name in ("Since Mention %", "Since Added %")},
        **{name: st.column_config.DateColumn(format="DD MMM YYYY")
           for name in ("First Mentioned", "Added On")},
        **topic_columns.CONFIG,
        "Unique Channels": st.column_config.ProgressColumn(
            format="%d", min_value=0, max_value=max(len(channels), 1)),
        "Latest Video": st.column_config.DatetimeColumn(format="DD MMM YYYY, HH:mm", help="IST"),
    },
)
st.caption("Tick one row to see its videos, or several to analyse them. Click a company for its "
           "analysis page, a symbol for screener.in. One video counts once.")
st.caption(f"Closes up to {board_prices.last_close_day():%d %b %Y} from Yahoo Finance, adjusted "
           "for splits and dividends. Stocks come from auto-generated captions read by a model: "
           "check the video before acting. Not investment advice.")
unmatched()

if click := st.session_state.get("yt_company_click"):
    st.switch_page("ui/stock_analysis.py",
                   query_params={"symbol": rows[click["row"]]["symbol"], "from": "youtube"})

ticked = [rows[i]["symbol"] for i in sorted(event.selection.rows) if i < len(rows)]
run_analysis.run_button(store, ticked, symbols, f"Run fundamental analysis ({len(ticked)})")
run_analysis.report()

if len(ticked) == 1:
    row = next(r for r in rows if r["symbol"] == ticked[0])
    st.subheader(f"{row['symbol']} · {row['company']}")
    st.link_button("Open on screener.in", board_prices.screener_url(row["symbol"]),
                   icon=":material/open_in_new:")
    for video in row["videos"]:
        with st.container(border=True):
            st.markdown(f"**{md(video['channel'])}** · [{md(video['title'])}]({video['url']})"
                        f" · {to_ist(video['published_at']):%d %b %Y}")
            if video["categories"]:
                st.markdown(" ".join(f":blue-badge[{label(k)}]" for k in video["categories"]))
            for c in video["calls"]:
                levels = " · ".join(f"{name} {c[key]}" for name, key in (
                    ("entry", "entry"), ("target", "target"), ("stop", "stop_loss")) if c[key])
                st.markdown(f"[{clock(c['start_seconds'])}]({at(video['url'], c['start_seconds'])}) "
                            f"{label(c['category'])} · {label(c['action'])}"
                            + (f" · {md(levels)}" if levels else ""))
                if c["reason"]:
                    st.text(c["reason"])

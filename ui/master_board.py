"""Master Board: the stocks that both approved X handles and tracked YouTube channels
looked at. Never fetches tweets or videos; it does download missing closing prices from
Yahoo Finance. The fundamental analysis of ticked stocks runs only after its warning is
confirmed."""
from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from stocktracker import config, storage
from stocktracker.analysis import leaderboard, master
from stocktracker.handles import sync_handles
from stocktracker.market import board_prices
from stocktracker.market.symbols import load_symbols
from stocktracker.youtube import analyse, board
from stocktracker.youtube.channels import sync_channels

from ui import common, run_analysis, topic_columns
from ui.youtube_common import at, clock, label, md

PAGE_SIZES = (10, 20, 50)
UNKNOWN = "Not classified"
source, x_store = common.page_context()
store = storage.get_storage()


def to_ist(iso: str) -> pd.Timestamp:
    return pd.Timestamp(iso).tz_convert(common.IST)


if not config.SYMBOLS_PATH.exists():
    st.error("`nse_symbols.json` is missing. Run `python -m stocktracker.setup_symbols` once, then reload.")
    st.stop()

common.header("Master Board", "Stocks that both approved X handles and tracked YouTube channels "
                              "looked at, ranked by unique handles and channels.")
approved = x_store.approved_handles(sync_handles(x_store, source.handles_path))
channels = sync_channels(store)
if not approved or not channels:
    st.info("The Master Board needs both: approved handles (**XSource Analysis**) and "
            "YouTube channels (`youtube.md`).")
    st.stop()

days = int(st.slider("Lookback days", 1, 30, min(max(config.default_lookback_days(), 1), 30),
                     key="master_days"))
c_refresh, c_download, c_bull, c_buy = st.columns(4, vertical_alignment="center")
refresh = c_refresh.button("Refresh view", width="stretch", icon=":material/refresh:",
                           help="Re-read the stored data. Does not fetch anything.")
bullish_only = c_bull.toggle("Bullish tweets only", key="master_bullish",
                             help="Count only X mentions with bullish or actionable words.")
buy_only = c_buy.toggle("Buy calls only", key="master_buy",
                        help="Count only videos where the speaker said to buy.")

symbols = load_symbols()
x_summary = leaderboard.build_summary(days=days, store=x_store, handles_path=source.handles_path,
                                      bullish_only=bullish_only)
yt_summary = board.build(store, symbols, days, buy_only=buy_only)
ranked = topic_columns.annotate(
    master.merge(x_summary["leaderboard"], yt_summary["leaderboard"]), days, youtube=True)
summary = {"lookback_days": days, "leaderboard": ranked}
c_download.download_button(
    "Download JSON", icon=":material/download:", width="stretch", mime="application/json",
    data=lambda: json.dumps(summary, indent=2, ensure_ascii=False).encode(),
    file_name="master_stocks.json")

if yt_summary["awaiting_analysis"]:
    note, link = st.columns([3, 1], vertical_alignment="center")
    note.info(f"{yt_summary['awaiting_analysis']} video(s) not analysed yet, so their stocks are "
              "not counted.", icon=":material/pending_actions:")
    link.page_link("ui/youtube_videos.py", label="Analyse videos", icon=":material/arrow_forward:")

k1, k2, k3, k4 = st.columns(4)
k1.metric(f"Common Stocks ({days}d)", len(ranked))
k2.metric("Top Stock", ranked[0]["symbol"] if ranked else "—",
          f"{ranked[0]['unique_sources']} sources" if ranked else None, delta_color="off")
k3.metric("Approved Handles", len(approved))
k4.metric("Channels", len(channels))

# --- Prices -------------------------------------------------------------------
price_key = (board_prices.last_close_day(), x_store.tweets_version(), store.yt_version(),
             tuple(approved))
if refresh or st.session_state.get("master_price_key") != price_key:
    with st.spinner("Saving closing prices from Yahoo Finance..."):
        reports = [board_prices.update(x_store, source.handles_path), board.update_prices(store)]
        # The history: stocks new to the board are recorded with their entry price.
        reports.append(master.record(x_store, source.handles_path, store, symbols, ranked=ranked))
        master.settle(store)
    st.session_state["master_price_error"] = next((r["error"] for r in reports if r["error"]), None)
    st.session_state["master_price_key"] = price_key
if error := st.session_state["master_price_error"]:
    st.warning(f"Could not download prices ({error}). Showing the saved ones; "
               "Refresh view tries again.", icon=":material/cloud_off:")
prices = master.merge_prices(board_prices.figures(x_store),
                             board_prices.figures(store.for_source(board.SOURCE)))

# --- Filters --------------------------------------------------------------------
f_search, f_min = st.columns([3, 1])
query = f_search.text_input("Search", placeholder="Symbol, company, handle or channel"
                            ).strip().lower().lstrip("$#@")
min_sources = int(f_min.selectbox("Min unique sources", ["2+", "3+", "4+"]).rstrip("+"))


def pick(column, title: str, field: str) -> list[str]:
    """Multiselect of the values present; nothing picked means all."""
    values = {r[field] or UNKNOWN for r in ranked}
    options = sorted(values - {UNKNOWN}) + ([UNKNOWN] if UNKNOWN in values else [])
    return column.multiselect(title, options, key=f"master_{field}", placeholder="All")


chosen = {field: pick(column, title, field) for column, title, field in zip(
    st.columns(3), ("Cap", "Sector", "Industry"), ("cap", "sector", "industry"))}
kinds = st.multiselect("Video category", [k for k in analyse.VIDEO_CATEGORIES
                                          if any(k in r["categories"] for r in ranked)],
                       format_func=label, placeholder="All", key="master_kinds",
                       help="Stocks that appeared in a video of this category.")
topic_ok, topic_state = topic_columns.controls(ranked, "master")
rows = [r for r in ranked
        if r["unique_sources"] >= min_sources and topic_ok(r)
        and (not kinds or set(kinds) & set(r["categories"]))
        and all(not values or (r[field] or UNKNOWN) in values for field, values in chosen.items())
        and (not query or query in r["symbol"].lower() or query in r["company"].lower()
             or any(query in h.lower() for h in r["quoting_handles"])
             or any(query in c.lower() for c in r["channels"]))]

st.subheader(f"Leaderboard · last {days} days"
             + (" · bullish tweets only" if bullish_only else "")
             + (" · buy calls only" if buy_only else ""))
if not rows:
    st.info("No stock is named on both X and YouTube in this window and filters.")
    st.stop()

# --- Paging ---------------------------------------------------------------------
size = st.session_state.get("master_page_size", 20)
filters = (days, min_sources, query, bullish_only, buy_only, tuple(kinds),
           *(tuple(v) for v in chosen.values()), topic_state, size)
pages = (len(rows) - 1) // size + 1
if st.session_state.get("master_filters", filters) != filters:
    st.session_state["master_page"] = st.session_state["master_last_page"] = 1
st.session_state["master_filters"] = filters
if "master_page" not in st.session_state:  # back from another page of the app
    st.session_state["master_page"] = min(st.session_state.get("master_last_page", 1), pages)
page = min(st.session_state["master_page"], pages)
page_rows = rows[(page - 1) * size:page * size]
page_symbols = [r["symbol"] for r in page_rows]

# Ticks are kept by symbol, so they survive a change of page.
on_board = {r["symbol"] for r in ranked}
ticked = [s for s in st.session_state.get("master_ticked", []) if s in on_board]
table_key = f"master_table_{filters}_{page}_{st.session_state.get('master_clears', 0)}"
if table_key not in st.session_state:  # a table not on screen starts with its ticks
    st.session_state["master_default"] = [i for i, s in enumerate(page_symbols) if s in ticked]


def clear_ticks() -> None:
    st.session_state["master_ticked"] = []
    st.session_state["master_clears"] = st.session_state.get("master_clears", 0) + 1


def price_columns(symbol: str) -> dict:
    p = prices.get(symbol)
    p = p or {}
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
    "Bullish Mentions": r["bullish_mentions"],
    "Buy Videos": r["buy_videos"],
    "Unique Sources": r["unique_sources"],
    "Unique Handles": r["unique_handles"],
    "Unique Channels": r["unique_channels"],
    "Total Mentions": r["total_mentions"],
    "Total Videos": r["total_videos"],
    "Quoting Handles": ", ".join("@" + h for h in r["quoting_handles"]),
    "Channels": ", ".join(r["channels"]),
    "Latest": to_ist(r["latest_at"]).tz_localize(None),
} for r in page_rows])

event = st.dataframe(
    table, hide_index=True, width="stretch", on_select="rerun", selection_mode="multi-row",
    key=table_key, selection_default={"selection": {"rows": st.session_state["master_default"]}},
    placeholder="—", height="content",
    column_config={
        "Rank": st.column_config.NumberColumn(width="small"),
        "Symbol": st.column_config.LinkColumn(display_text=r"#(.*)$", help="Opens screener.in"),
        "Company": st.column_config.ButtonColumn(
            "Company · analyse", type="secondary", alignment="left", key="master_company_click",
            help="Opens the stock's analysis page"),
        **{name: st.column_config.NumberColumn(format="₹%.2f")
           for name in ("Latest Close", "Price at First Mention", "Price When Added")},
        **{name: st.column_config.NumberColumn(format="%+.1f%%")
           for name in ("Since Mention %", "Since Added %")},
        **{name: st.column_config.DateColumn(format="DD MMM YYYY")
           for name in ("First Mentioned", "Added On")},
        "Unique Sources": st.column_config.ProgressColumn(
            format="%d", min_value=0, max_value=len(approved) + len(channels)),
        **topic_columns.CONFIG,
        "Latest": st.column_config.DatetimeColumn(format="DD MMM YYYY, HH:mm", help="IST"),
    },
)
c_count, c_size, c_pages = st.columns([2, 1, 3], vertical_alignment="center")
c_count.caption(f"{(page - 1) * size + 1}–{(page - 1) * size + len(page_rows)} of {len(rows)} stocks")
c_size.selectbox("Stocks per page", PAGE_SIZES, index=1, key="master_page_size",
                 label_visibility="collapsed", format_func=lambda n: f"{n} per page")
with c_pages:
    st.pagination(pages, key="master_page")
st.session_state["master_last_page"] = page
st.caption("Only stocks named by both an approved handle and a tracked channel. Tick one row to see "
           "its posts and videos, or several to analyse them. Click a company for its analysis "
           "page, a symbol for screener.in. A thread or a video counts as one mention.")
st.caption(f"Closes up to {board_prices.last_close_day():%d %b %Y} from Yahoo Finance, adjusted "
           "for splits and dividends. First Mention: the earlier of the X and YouTube mentions. "
           "YouTube stocks come from auto-generated captions read by a model: check the video "
           "before acting. Not investment advice.")

# --- Company click: that stock's analysis page ---------------------------------
if click := st.session_state.get("master_company_click"):
    st.switch_page("ui/stock_analysis.py",
                   query_params={"symbol": page_symbols[click["row"]], "from": "master"})

# --- Ticked rows: analysis, and one stock's posts and videos ---------------------
selected = sorted(event.selection.rows) if event and event.selection else []
ticked = common.merge_ticks(ticked, page_symbols,
                            [page_symbols[i] for i in selected if i < len(page_symbols)])
st.session_state["master_ticked"] = ticked
if ticked:
    c_ticked, c_clear = st.columns([5, 1], vertical_alignment="center")
    c_ticked.markdown(f"**Ticked ({len(ticked)}):** {', '.join(ticked)}")
    c_clear.button("Clear", on_click=clear_ticks, key="master_clear", width="stretch")
run_analysis.run_button(store, ticked, symbols, f"Run fundamental analysis ({len(ticked)})")
run_analysis.report()

if len(ticked) == 1:
    row = next(r for r in ranked if r["symbol"] == ticked[0])
    st.subheader(f"{row['symbol']} · {row['company']}")
    st.link_button("Open on screener.in", board_prices.screener_url(row["symbol"]),
                   icon=":material/open_in_new:")
    st.write(f"**{row['unique_handles']}** handles · **{row['total_mentions']}** mentions · "
             f"**{row['unique_channels']}** channels · **{row['total_videos']}** videos "
             f"in the last {days} days")
    x_tab, yt_tab = st.tabs([f"X posts ({len(row['posts'])})", f"Videos ({len(row['videos'])})"])
    with x_tab:
        for post in row["posts"]:
            with st.container(border=True):
                parts = post.get("thread_parts")
                header = (f"**[@{post['handle']}]({post.get('url') or source.url(post['handle'])})**"
                          f" · {to_ist(post['created_at']):%d %b %Y, %H:%M} IST")
                if parts:
                    header += f" · 🧵 thread of {post['thread_size']} posts"
                if post["bullish"]:
                    header += " · :green-badge[bullish]"
                st.markdown(header)
                if not parts:
                    st.text(post["text"])
                    continue
                for i, part in enumerate(parts, start=1):
                    mentions = row["symbol"] in part["symbols"]
                    note = " · mentions this stock" if mentions else ""
                    note += "" if part["in_window"] else " · outside window"
                    st.caption(f"{i}/{len(parts)} · {to_ist(part['created_at']):%d %b, %H:%M}{note}")
                    # Post text comes from X, so it is never rendered as Markdown.
                    with st.container(border=mentions):
                        st.text(part["text"])
    with yt_tab:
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

"""Stock Board: stocks mentioned by approved handles. Never fetches tweets (no Apify);
it does download missing closing prices from Yahoo Finance. The model analysis of
ticked stocks runs only after its warning is confirmed."""
from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from stocktracker import config
from stocktracker.analysis import leaderboard
from stocktracker.handles import sync_handles
from stocktracker.market import board_prices
from stocktracker.market.symbols import load_symbols

from ui import common, run_analysis, topic_columns

IST = "Asia/Kolkata"
PAGE_SIZES = (10, 20, 50)
source, store = common.page_context()


def to_ist(iso: str) -> pd.Timestamp:
    return pd.Timestamp(iso).tz_convert(IST)


if not config.SYMBOLS_PATH.exists():
    st.error("`nse_symbols.json` is missing. Run `python -m stocktracker.setup_symbols` once, then reload.")
    st.stop()

# --- Header & view controls -----------------------------------------------------
common.header("XStock Board", "Stocks mentioned by approved handles, ranked by unique handles.")
file_handles = sync_handles(store, source.handles_path)
approved = store.approved_handles(file_handles)
pending = [r for r in store.list_handles(include_inactive=False) if r["status"] == "pending"]
if pending:
    note, link = st.columns([3, 1], vertical_alignment="center")
    note.info(f"{len(pending)} handle(s) waiting for onboarding or approval.",
              icon=":material/pending_actions:")
    link.page_link("ui/source_analysis.py", label="Review handles", icon=":material/arrow_forward:")
if not approved:
    st.info("No approved handles yet. Approve handles on **XSource Analysis** to fill the board.")
    st.stop()

has_fetched = bool(store.load_tweets()["posts"])
days = int(st.slider("Lookback days", min_value=1, max_value=30,
                     value=min(max(config.default_lookback_days(), 1), 30)))
c_refresh, c_download, c_bull = st.columns(3, vertical_alignment="center")
bullish_only = c_bull.toggle(
    "Bullish only", key="board_bullish",
    help="Count and rank only mentions with bullish or actionable words (buy, breakout, target, "
         "CMP, accumulate, chart, entry…). A word match: \"don't buy\" still counts.")
with c_refresh:
    refresh = st.button("Refresh view", width="stretch", icon=":material/refresh:",
                        help="Re-read the handle list and stored data. Does not fetch anything.")

handles_mtime = source.handles_path.stat().st_mtime_ns if source.handles_path.exists() else 0
view_key = (days, store.tweets_version(), handles_mtime, source.key, tuple(approved),
            bullish_only, config.SYMBOLS_PATH.stat().st_mtime_ns)
if refresh or st.session_state.get("view_key") != view_key:
    try:
        st.session_state["summary"] = leaderboard.build_summary(
            days=days, store=store, handles_path=source.handles_path,
            bullish_only=bullish_only)
        st.session_state["view_key"] = view_key
    except Exception as exc:
        st.error(f"Could not build the view: {exc}")
        st.stop()
    if refresh:
        st.toast("View refreshed from stored data (nothing fetched)", icon=":material/check_circle:")
summary: dict = st.session_state["summary"]

with c_download:
    st.download_button("Download JSON", icon=":material/download:",
                       data=lambda: json.dumps(summary, indent=2, ensure_ascii=False).encode(),
                       file_name="mentions_summary.json", mime="application/json", width="stretch")

# --- Data status notes ------------------------------------------------------------
notes = []
if summary["data_updated_at"]:
    notes.append(f"Stored tweets last updated {to_ist(summary['data_updated_at']):%d %b %Y %H:%M} IST")
if summary["last_fetch_run_at"]:
    notes.append(f"last fetch run {to_ist(summary['last_fetch_run_at']):%d %b %H:%M} IST")
if notes:
    st.caption(" · ".join(notes))
if summary["handles_without_data"]:
    st.warning("No fetched tweets yet for "
               + ", ".join("@" + h for h in summary["handles_without_data"])
               + ". Fetch them on Data Procurement.", icon=":material/cloud_download:")
if not has_fetched:
    st.info("Nothing fetched yet. Use **Data Procurement**.")

# --- KPIs -----------------------------------------------------------------------
board = topic_columns.annotate(summary["leaderboard"], days, youtube=False)
top = board[0] if board else None
k1, k2, k3, k4 = st.columns(4)
k1.metric(f"Unique Stocks ({days}d)", summary["unique_stocks"])
k2.metric("Top Stock by Unique Handles", top["symbol"] if top else "—",
          f"{top['unique_handles']} handles" if top else None, delta_color="off")
k3.metric(f"Posts Scanned ({days}d)", summary["posts_scanned"])
k4.metric("Approved Handles", summary["tracked_handles_count"])
st.caption(f"Window: {to_ist(summary['window_start']):%d %b %Y %H:%M} → "
           f"{to_ist(summary['window_end']):%d %b %Y %H:%M} IST")

with st.expander(f"Approved handles ({len(approved)})"):
    st.markdown(" · ".join(f"[@{h}]({source.url(h)})" for h in approved))

# --- Prices -------------------------------------------------------------------
price_key = (board_prices.last_close_day(), store.tweets_version(), source.key, tuple(approved))
if refresh or st.session_state.get("price_key") != price_key:
    with st.spinner("Saving closing prices from Yahoo Finance..."):
        st.session_state["price_report"] = board_prices.update(store, source.handles_path)
    st.session_state["price_key"] = price_key
if error := st.session_state["price_report"]["error"]:
    st.warning(f"Could not download prices ({error}). Showing the saved ones; "
               "Refresh view tries again.", icon=":material/cloud_off:")
prices = board_prices.figures(store)

# --- Filters --------------------------------------------------------------------
f_search, f_min = st.columns([3, 1])
query = f_search.text_input("Search", placeholder="Symbol, company or handle (e.g. BEL, Reliance, vsvicky_)")
min_handles = int(f_min.selectbox("Min unique handles", ["1+", "2+", "3+"]).rstrip("+"))
q = query.strip().lower().lstrip("$#@")

UNKNOWN = "Not classified"


def pick(column, label: str, field: str, among: list[dict], order=sorted) -> list[str]:
    """Multiselect of the values present; nothing picked means all."""
    values = {r[field] or UNKNOWN for r in among}
    options = order(values - {UNKNOWN}) + ([UNKNOWN] if UNKNOWN in values else [])
    return column.multiselect(label, options, key=f"board_{field}", placeholder="All")


def matches(row: dict, field: str, chosen: list[str]) -> bool:
    return not chosen or (row[field] or UNKNOWN) in chosen


f_cap, f_sector, f_industry = st.columns(3)
caps = pick(f_cap, "Cap", "cap", board,
            order=lambda values: [c for c in ("Large Cap", "Mid Cap", "Small Cap") if c in values])
sectors = pick(f_sector, "Sector", "sector", board)
industries = pick(f_industry, "Industry", "industry",
                  [r for r in board if matches(r, "sector", sectors)])
if board and not any(r["cap"] or r["industry"] for r in board):
    st.caption("No cap or industry data yet: run `python -m stocktracker.setup_symbols --classify`.")
topic_ok, topic_state = topic_columns.controls(board, "board")

rows = [
    r for r in board
    if r["unique_handles"] >= min_handles
    and matches(r, "cap", caps) and matches(r, "sector", sectors)
    and matches(r, "industry", industries) and topic_ok(r)
    and (not q or q in r["symbol"].lower() or q in r["company"].lower()
         or any(q in h.lower() for h in r["quoting_handles"]))
]

# --- Leaderboard table ----------------------------------------------------------
st.subheader(f"Leaderboard · last {days} days" + (" · bullish only" if bullish_only else ""))
if not rows:
    st.info("No stocks match the current window and filters.")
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


# --- Paging ---------------------------------------------------------------------
size = st.session_state.get("board_page_size", 20)
filters = (days, min_handles, q, bullish_only, tuple(caps), tuple(sectors), tuple(industries), topic_state, size)
pages = (len(rows) - 1) // size + 1
if st.session_state.get("board_filters", filters) != filters:
    st.session_state["board_page"] = st.session_state["board_last_page"] = 1
st.session_state["board_filters"] = filters
if "board_page" not in st.session_state:  # back from another page of the app
    st.session_state["board_page"] = min(st.session_state.get("board_last_page", 1), pages)
page = min(st.session_state["board_page"], pages)
page_rows = rows[(page - 1) * size:page * size]
page_symbols = [r["symbol"] for r in page_rows]

# Ticks are kept by symbol, so they survive a change of page.
on_board = {r["symbol"] for r in board}
ticked = [s for s in st.session_state.get("board_ticked", []) if s in on_board]
table_key = f"table_{filters}_{page}_{st.session_state.get('board_clears', 0)}"
if table_key not in st.session_state:  # a table not on screen starts with its ticks
    st.session_state["board_default"] = [i for i, s in enumerate(page_symbols) if s in ticked]


def clear_ticks() -> None:
    st.session_state["board_ticked"] = []
    st.session_state["board_clears"] = st.session_state.get("board_clears", 0) + 1


df = pd.DataFrame([{
    "Rank": r["rank"],
    "Symbol": board_prices.screener_url(r["symbol"], r["symbol"]),
    "Company": f":material/query_stats: {r['company']}",
    "Cap": r["cap"],
    "Industry": r["industry"],
    "Sector": r["sector"],
    **topic_columns.cells(r),
    **price_columns(r["symbol"]),
    "Bullish Mentions": r["bullish_mentions"],
    "Unique Handles": r["unique_handles"],
    "Total Mentions": r["total_mentions"],
    "Quoting Handles": ", ".join("@" + h for h in r["quoting_handles"]),
    "Latest Post": to_ist(r["latest_post_at"]).tz_localize(None),
} for r in page_rows])

event = st.dataframe(
    df, hide_index=True, width="stretch", on_select="rerun", selection_mode="multi-row",
    key=table_key, selection_default={"selection": {"rows": st.session_state["board_default"]}},
    placeholder="—", height="content",
    column_config={
        "Rank": st.column_config.NumberColumn(width="small"),
        "Symbol": st.column_config.LinkColumn(display_text=r"#(.*)$", help="Opens screener.in"),
        "Company": st.column_config.ButtonColumn(
            "Company · analyse", type="secondary", alignment="left", key="board_company_click",
            help="Opens the stock's analysis page"),
        **{name: st.column_config.NumberColumn(format="₹%.2f")
           for name in ("Latest Close", "Price at First Mention", "Price When Added")},
        **{name: st.column_config.NumberColumn(format="%+.1f%%")
           for name in ("Since Mention %", "Since Added %")},
        **{name: st.column_config.DateColumn(format="DD MMM YYYY")
           for name in ("First Mentioned", "Added On")},
        "Unique Handles": st.column_config.ProgressColumn(
            format="%d", min_value=0, max_value=max(summary["tracked_handles_count"], 1)),
        **topic_columns.CONFIG,
        "Latest Post": st.column_config.DatetimeColumn(format="DD MMM YYYY, HH:mm", help="IST"),
    },
)
c_count, c_size, c_pages = st.columns([2, 1, 3], vertical_alignment="center")
c_count.caption(f"{(page - 1) * size + 1}–{(page - 1) * size + len(page_rows)} of {len(rows)} stocks")
c_size.selectbox("Stocks per page", PAGE_SIZES, index=1, key="board_page_size",
                 label_visibility="collapsed", format_func=lambda n: f"{n} per page")
with c_pages:
    st.pagination(pages, key="board_page")
st.session_state["board_last_page"] = page
st.caption("Tick one row to see its posts, or several to analyse them. Click a company for its "
           "analysis page, a symbol for screener.in. A thread counts as one mention.")
st.caption(f"Closes up to {board_prices.last_close_day():%d %b %Y} from Yahoo Finance, adjusted "
           "for splits and dividends. First Mention: that day's close (or the next session's). "
           "When Added: the latest close when the app first recorded the stock.")

# --- Company click: that stock's analysis page ---------------------------------
if click := st.session_state.get("board_company_click"):
    st.switch_page("ui/stock_analysis.py", query_params={"symbol": page_symbols[click["row"]]})

# --- Ticked rows: analysis, and one stock's posts -------------------------------
selected = sorted(event.selection.rows) if event and event.selection else []
ticked = common.merge_ticks(ticked, page_symbols,
                            [page_symbols[i] for i in selected if i < len(page_symbols)])
st.session_state["board_ticked"] = ticked
if ticked:
    c_ticked, c_clear = st.columns([5, 1], vertical_alignment="center")
    c_ticked.markdown(f"**Ticked ({len(ticked)}):** {', '.join(ticked)}")
    c_clear.button("Clear", on_click=clear_ticks, key="board_clear", width="stretch")
run_analysis.run_button(store, ticked, load_symbols(),
                        f"Run fundamental analysis ({len(ticked)})")
run_analysis.report()

if len(ticked) == 1:
    row = next(r for r in board if r["symbol"] == ticked[0])
    st.subheader(f"{row['symbol']} · {row['company']}")
    st.link_button("Open on screener.in", board_prices.screener_url(row["symbol"]),
                   icon=":material/open_in_new:")
    st.write(f"**{row['unique_handles']}** unique handles · **{row['total_mentions']}** "
             f"mentions in the last {days} days")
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

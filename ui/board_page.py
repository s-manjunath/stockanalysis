"""The leaderboard page shared by the XStock, YouTube and Master boards.

A page file describes its board with a `Board` (what differs: where the rows come from, what
is counted, its toggles, extra columns, the one-stock detail) and calls `render(board)`. All
the rest (toolbar, KPIs, prices, filters, table, paging, ticks, analysis) lives here once.

Never fetches tweets or videos. It does download missing closing prices from Yahoo Finance.
The fundamental analysis of ticked stocks runs only after its warning is confirmed.
Session state is keyed `<prefix>_...`, so the boards do not share state."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable

import pandas as pd
import streamlit as st

from stocktracker import config, storage
from stocktracker.market import board_prices
from stocktracker.market.symbols import load_symbols

from ui import common, run_analysis, topic_columns
from ui.youtube_common import label

PAGE_SIZES = (10, 20, 50)
UNKNOWN = "Not classified"
CAPS = ("Large Cap", "Mid Cap", "Small Cap")


@dataclass(frozen=True)
class Toggle:
    """A switch that changes what is counted. `name` is the key `build` receives it under."""
    name: str
    key: str
    label: str
    help: str
    suffix: str  # added to the "Leaderboard" heading while it is on


@dataclass
class Board:
    # --- identity ---
    prefix: str                       # session-state prefix: "board", "yt" or "master"
    title: str
    caption: str
    back: str                        # a key of `common.BOARD_PAGES`: where the stock page links back
    filename: str                     # name of the JSON download
    # --- what is counted ---
    count_field: str                  # row field the board is ranked by, e.g. "unique_handles"
    count_noun: str                   # "handles", "channels", "sources"
    min_options: tuple[int, ...]      # the "Min unique ..." choices
    toggles: tuple[Toggle, ...]
    # --- data ---
    build: Callable[[int, dict], dict]     # (days, {toggle name: on}) -> summary with "leaderboard"
    data_key: Callable[[], tuple]          # changes when the stored data does (caches the summary)
    default_days: Callable[[], int]
    empty_gate: str | None = None          # shown (and the page stops) when the board cannot load
    youtube_topics: bool = False           # themes and buzz from videos
    x_topics: bool = True                  # themes and buzz from tweets
    # --- prices ---
    price_key: Callable[[], tuple] = lambda: ()
    update_prices: Callable[[list[dict]], str | None] = lambda ranked: None  # returns an error
    prices: Callable[[], dict] = lambda: {}
    # --- table ---
    kpis: Callable[[list[dict], dict, int], list[tuple]] = lambda ranked, summary, days: []
    search_placeholder: str = "Symbol or company"
    search_in: Callable[[dict], list[str]] = lambda row: []
    categories: bool = False               # a "Video category" filter
    lead_cells: Callable[[dict], dict] = lambda row: {}   # columns before the prices
    tail_cells: Callable[[dict], dict] = lambda row: {}   # columns after the prices
    column_config: dict = field(default_factory=dict)
    # --- around the table ---
    intro: Callable[[], None] = lambda: None              # under the header
    before_kpis: Callable[[dict], None] = lambda summary: None
    after_kpis: Callable[[dict, int], None] = lambda summary, days: None
    footer: Callable[[dict], None] = lambda summary: None  # under the table, also when empty
    empty: str = "No stocks match the current window and filters."
    table_help: str = ""
    price_help: str = ""
    # --- the one ticked stock ---
    detail: Callable[[dict, int], None] = lambda row, days: None
    analysis_store: object = None          # the store the fundamental analysis reads and saves in
    refresh_help: str = "Re-read the stored data. Does not fetch anything."


def _price_columns(prices: dict, symbol: str) -> dict:
    p = prices.get(symbol) or {}
    return {
        "Latest Close": p.get("latest"),
        "Price at First Mention": p.get("mention_price"),
        "Since Mention %": p.get("mention_change"),
        "Price When Added": p.get("added_price"),
        "Since Added %": p.get("added_change"),
        "First Mentioned": common.to_ist(p["first_mention_at"]).date() if p else None,
        "Added On": common.to_ist(p["added_at"]).date() if p else None,
    }


def _pick(column, title: str, field_name: str, among: list[dict], key: str, order=sorted) -> list[str]:
    """Multiselect of the values present; nothing picked means all."""
    values = {r[field_name] or UNKNOWN for r in among}
    options = order(values - {UNKNOWN}) + ([UNKNOWN] if UNKNOWN in values else [])
    return column.multiselect(title, options, key=key, placeholder="All")


def _matches(row: dict, field_name: str, chosen: list[str]) -> bool:
    return not chosen or (row[field_name] or UNKNOWN) in chosen


def awaiting_banner(count: int) -> None:
    """The note that videos are waiting for analysis, with a link to analyse them."""
    if count:
        note, link = st.columns([3, 1], vertical_alignment="center")
        note.info(f"{count} video(s) not analysed yet, so their stocks are not counted.",
                  icon=":material/pending_actions:")
        link.page_link("ui/youtube_videos.py", label="Analyse videos", icon=":material/arrow_forward:")


@st.cache_data(ttl=900, max_entries=32, show_spinner="Building the board...")
def _summary(prefix: str, days: int, flags: tuple, data_key: tuple, db_path: str, _build) -> dict:
    """The board's summary, shared by every browser session until the stored data, the
    window or a toggle changes (or 15 minutes pass: the window moves with the clock)."""
    return _build(days, dict(flags))


def render(b: Board) -> None:
    p = b.prefix
    # A click on a company name opens that stock's analysis page at once, before the board is
    # rebuilt: the symbols of the rows last shown were kept for this.
    shown = st.session_state.get(f"{p}_page_symbols", [])
    if (click := st.session_state.get(f"{p}_company_click")) and click["row"] < len(shown):
        st.switch_page("ui/stock_analysis.py", query_params={"symbol": shown[click["row"]], "from": b.back})
    if not config.SYMBOLS_PATH.exists():
        st.error("`nse_symbols.json` is missing. Run `python -m stocktracker.setup_symbols` once, then reload.")
        st.stop()
    common.header(b.title, b.caption)
    b.intro()
    if b.empty_gate:
        st.info(b.empty_gate)
        st.stop()

    # --- Toolbar ---------------------------------------------------------------
    days = int(st.slider("Lookback days", 1, 30, min(max(b.default_days(), 1), 30), key=f"{p}_days"))
    bar = st.columns(2 + len(b.toggles), vertical_alignment="center")
    refresh = bar[0].button("Refresh view", width="stretch", icon=":material/refresh:", help=b.refresh_help)
    flags = {t.name: bar[2 + i].toggle(t.label, key=t.key, help=t.help) for i, t in enumerate(b.toggles)}

    # --- The summary, rebuilt only when the data or the window changes ---------
    symbols = load_symbols()
    marks = storage.get_storage()
    data_key = (*b.data_key(), config.SYMBOLS_PATH.stat().st_mtime_ns)
    view_key = (days, tuple(flags.values()), data_key)
    if refresh or st.session_state.get(f"{p}_view_key") != view_key:
        if refresh:
            _summary.clear()
        try:
            st.session_state[f"{p}_summary"] = _summary(
                p, days, tuple(flags.items()), data_key, str(marks.db_path), b.build)
            st.session_state[f"{p}_view_key"] = view_key
        except Exception as exc:
            st.error(f"Could not build the view: {exc}")
            st.stop()
        if refresh:
            st.toast("View refreshed from stored data (nothing fetched)", icon=":material/check_circle:")
    summary: dict = st.session_state[f"{p}_summary"]
    ranked = topic_columns.annotate(summary["leaderboard"], days, youtube=b.youtube_topics, x=b.x_topics)
    with bar[1]:
        st.download_button("Download JSON", icon=":material/download:", width="stretch",
                           mime="application/json", file_name=b.filename,
                           data=lambda: json.dumps({**summary, "leaderboard": ranked}, indent=2,
                                                   ensure_ascii=False).encode())

    # --- Notes and KPIs ----------------------------------------------------------
    b.before_kpis(summary)
    for col, (name, value, delta) in zip(st.columns(4), b.kpis(ranked, summary, days)):
        col.metric(name, value, delta, delta_color="off")
    b.after_kpis(summary, days)

    # --- Prices -----------------------------------------------------------------
    # The update re-reads every stored post, so it runs only when the stored data or the last
    # close changed (the note is saved in the database, so a new browser session skips it) or
    # on Refresh view. Closes are downloaded only for stocks not yet downloaded since the close.
    price_key = json.dumps([board_prices.last_close_day(), *b.price_key()], default=str)
    mark = f"prices_{p}"
    if refresh or (marks.mark(mark) != price_key and st.session_state.get(f"{p}_price_key") != price_key):
        with st.spinner("Updating first mentions and closing prices..."):
            st.session_state[f"{p}_price_error"] = b.update_prices(ranked)
        if not st.session_state[f"{p}_price_error"]:
            marks.set_mark(mark, price_key)
    st.session_state[f"{p}_price_key"] = price_key
    if error := st.session_state.get(f"{p}_price_error"):
        st.warning(f"Could not download prices ({error}). Showing the saved ones; "
                   "Refresh view tries again.", icon=":material/cloud_off:")
    prices = b.prices()

    # --- Filters ----------------------------------------------------------------
    f_search, f_min = st.columns([3, 1])
    query = f_search.text_input("Search", placeholder=b.search_placeholder, key=f"{p}_search")
    min_count = int(f_min.selectbox(f"Min unique {b.count_noun}", [f"{n}+" for n in b.min_options],
                                    key=f"{p}_min").rstrip("+"))
    q = query.strip().lower().lstrip("$#@")
    f_cap, f_sector, f_industry = st.columns(3)
    caps = _pick(f_cap, "Cap", "cap", ranked, f"{p}_cap",
                 order=lambda values: [c for c in CAPS if c in values])
    sectors = _pick(f_sector, "Sector", "sector", ranked, f"{p}_sector")
    industries = _pick(f_industry, "Industry", "industry",
                       [r for r in ranked if _matches(r, "sector", sectors)], f"{p}_industry")
    if ranked and not any(r["cap"] or r["industry"] for r in ranked):
        st.caption("No cap or industry data yet: run `python -m stocktracker.setup_symbols --classify`.")
    kinds: list[str] = []
    if b.categories:
        from stocktracker.youtube import analyse
        kinds = st.multiselect("Video category",
                               [k for k in analyse.VIDEO_CATEGORIES if any(k in r["categories"] for r in ranked)],
                               format_func=label, placeholder="All", key=f"{p}_kinds",
                               help="Stocks that appeared in a video of this category.")
    topic_ok, topic_state = topic_columns.controls(ranked, p)

    rows = [
        r for r in ranked
        if r[b.count_field] >= min_count and topic_ok(r)
        and _matches(r, "cap", caps) and _matches(r, "sector", sectors) and _matches(r, "industry", industries)
        and (not kinds or set(kinds) & set(r["categories"]))
        and (not q or q in r["symbol"].lower() or q in r["company"].lower()
             or any(q in text.lower() for text in b.search_in(r)))
    ]

    st.subheader(f"Leaderboard · last {days} days" + "".join(t.suffix for t in b.toggles if flags[t.name]))
    if not rows:
        st.info(b.empty)
        b.footer(summary)
        st.stop()

    # --- Paging -----------------------------------------------------------------
    size = st.session_state.get(f"{p}_page_size", 20)
    filters = (days, min_count, q, tuple(flags.values()), tuple(caps), tuple(sectors), tuple(industries),
               tuple(kinds), topic_state, size)
    pages = (len(rows) - 1) // size + 1
    if st.session_state.get(f"{p}_filters", filters) != filters:
        st.session_state[f"{p}_page"] = st.session_state[f"{p}_last_page"] = 1
    st.session_state[f"{p}_filters"] = filters
    if f"{p}_page" not in st.session_state:  # back from another page of the app
        st.session_state[f"{p}_page"] = min(st.session_state.get(f"{p}_last_page", 1), pages)
    page = min(st.session_state[f"{p}_page"], pages)
    page_rows = rows[(page - 1) * size:page * size]
    page_symbols = [r["symbol"] for r in page_rows]
    st.session_state[f"{p}_page_symbols"] = page_symbols

    # Ticks are kept by symbol, so they survive a change of page.
    on_board = {r["symbol"] for r in ranked}
    ticked = [s for s in st.session_state.get(f"{p}_ticked", []) if s in on_board]
    table_key = f"{p}_table_{filters}_{page}_{st.session_state.get(f'{p}_clears', 0)}"
    if table_key not in st.session_state:  # a table not on screen starts with its ticks
        st.session_state[f"{p}_default"] = [i for i, s in enumerate(page_symbols) if s in ticked]

    def clear_ticks() -> None:
        st.session_state[f"{p}_ticked"] = []
        st.session_state[f"{p}_clears"] = st.session_state.get(f"{p}_clears", 0) + 1

    table = pd.DataFrame([{
        "Rank": r["rank"],
        "Symbol": board_prices.screener_url(r["symbol"], r["symbol"]),
        "Company": f":material/query_stats: {r['company']}",
        "Cap": r["cap"], "Industry": r["industry"], "Sector": r["sector"],
        **topic_columns.cells(r),
        **b.lead_cells(r),
        **_price_columns(prices, r["symbol"]),
        **b.tail_cells(r),
    } for r in page_rows])

    event = st.dataframe(
        table, hide_index=True, width="stretch", on_select="rerun", selection_mode="multi-row",
        key=table_key, selection_default={"selection": {"rows": st.session_state[f"{p}_default"]}},
        placeholder="—", height="content",
        column_config={
            "Rank": st.column_config.NumberColumn(width="small"),
            "Symbol": st.column_config.LinkColumn(display_text=r"#(.*)$", help="Opens screener.in"),
            "Company": st.column_config.ButtonColumn(
                "Company · analyse", type="secondary", alignment="left", key=f"{p}_company_click",
                help="Opens the stock's analysis page"),
            **{name: st.column_config.NumberColumn(format="₹%.2f")
               for name in ("Latest Close", "Price at First Mention", "Price When Added")},
            **{name: st.column_config.NumberColumn(format="%+.1f%%")
               for name in ("Since Mention %", "Since Added %")},
            **{name: st.column_config.DateColumn(format="DD MMM YYYY")
               for name in ("First Mentioned", "Added On")},
            **topic_columns.CONFIG,
            **b.column_config,
        },
    )
    c_count, c_size, c_pages = st.columns([2, 1, 3], vertical_alignment="center")
    c_count.caption(f"{(page - 1) * size + 1}–{(page - 1) * size + len(page_rows)} of {len(rows)} stocks")
    c_size.selectbox("Stocks per page", PAGE_SIZES, index=1, key=f"{p}_page_size",
                     label_visibility="collapsed", format_func=lambda n: f"{n} per page")
    with c_pages:
        st.pagination(pages, key=f"{p}_page")
    st.session_state[f"{p}_last_page"] = page
    st.caption(b.table_help)
    st.caption(f"Closes up to {board_prices.last_close_day():%d %b %Y} from Yahoo Finance, adjusted "
               f"for splits and dividends. {b.price_help}")
    b.footer(summary)

    # --- Ticked rows: analysis, and one stock's detail ------------------------------
    selected = sorted(event.selection.rows) if event and event.selection else []
    ticked = common.merge_ticks(ticked, page_symbols,
                                [page_symbols[i] for i in selected if i < len(page_symbols)])
    st.session_state[f"{p}_ticked"] = ticked
    if ticked:
        c_ticked, c_clear = st.columns([5, 1], vertical_alignment="center")
        c_ticked.markdown(f"**Ticked ({len(ticked)}):** {', '.join(ticked)}")
        c_clear.button("Clear", on_click=clear_ticks, key=f"{p}_clear", width="stretch")
    run_analysis.run_button(b.analysis_store, ticked, symbols, f"Run fundamental analysis ({len(ticked)})")
    run_analysis.report()

    if len(ticked) == 1:
        row = next(r for r in ranked if r["symbol"] == ticked[0])
        st.subheader(f"{row['symbol']} · {row['company']}")
        st.link_button("Open on screener.in", board_prices.screener_url(row["symbol"]),
                       icon=":material/open_in_new:")
        b.detail(row, days)

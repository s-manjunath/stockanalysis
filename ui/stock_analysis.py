"""Stock Analysis: one stock, opened from the Stock Board.

Prices, averages and figures are free (Yahoo Finance). The model's verdict uses plan
usage or credit, and is only made from the Run button."""
from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from stocktracker import config
from stocktracker.market import board_prices
from stocktracker.market.symbols import load_symbols
from stocktracker.stock_agent import agent, fundamentals, indicators

from ui import common, run_analysis
from ui.run_analysis import plain

source, store = common.page_context()

# rating -> (colour of the box, what it says)
VERDICTS = {indicators.STRONG: (st.success, "Invest"), indicators.NEUTRAL: (st.info, "Neutral"),
            indicators.WEAK: (st.error, "Don't invest")}
BADGE = {indicators.STRONG: "green", indicators.NEUTRAL: "blue", indicators.WEAK: "red",
         indicators.NO_DATA: "gray"}


@st.cache_data(ttl=6 * 3600, show_spinner="Getting company figures from Yahoo Finance...")
def company_figures(symbol: str) -> dict:
    found = fundamentals.fetch(symbol)
    if not found:
        raise LookupError("Yahoo Finance has no fundamentals for this stock.")  # not cached
    return found


def badge(rating: str) -> str:
    return f":{BADGE.get(rating, 'gray')}-badge[{rating}]"


def number(value, unit: str = "") -> str:
    if value is None:
        return "n/a"
    if unit == "₹ crore":
        return f"₹{value:,.0f} cr"
    return f"{value:,.2f}{unit}"


def signed(value) -> str:
    return "n/a" if value is None else f"{value:+.1f}%"


def banner(title: str, rating: str | None, note: str = "") -> None:
    """One coloured verdict; grey when there is no rating to colour."""
    if rating in VERDICTS:
        box, verdict = VERDICTS[rating]
        box(f"**{title}: {verdict}**  \nRated {rating}{note}")
        return
    with st.container(border=True):
        st.markdown(f":gray[**{title}: {rating or 'Not analysed'}**]  \n:gray[{note or 'No rating yet'}]")


def verdict_section(symbol: str, trend: dict) -> None:
    fundamental, price = st.columns(2)
    record = store.latest_analysis(symbol)
    with fundamental:
        if record:
            banner("Fundamentals", record["rating"],
                   f" on {pd.Timestamp(record['close_day']):%d %b %Y}")
        else:
            banner("Fundamentals", None, "Run the analysis to rate it")
    with price:
        day = trend.get("price_date")
        banner("Price trend", trend["trend_rating"],
               f" on {pd.Timestamp(day):%d %b %Y}" if day and trend["trend_rating"] in VERDICTS
               else "Needs 200 days of prices")
    st.caption("Screening signals from public data, not investment advice.")


def price_section(closes: dict, error: str | None, found: dict) -> None:
    if error:
        st.warning(f"Could not download prices ({error}). Showing the saved ones.",
                   icon=":material/cloud_off:")
    st.subheader("Price and moving averages")
    st.markdown(f"Trend: {badge(found['trend_rating'])} {found['trend_reason']}")
    if not found["sessions"]:
        return

    table = indicators.series(closes).iloc[-indicators.YEAR_SESSIONS:]
    long = table.rename_axis("Date").reset_index().melt("Date", var_name="Line", value_name="₹")
    st.altair_chart(alt.Chart(long.dropna()).mark_line().encode(
        x=alt.X("Date:T", title=None), y=alt.Y("₹:Q", scale=alt.Scale(zero=False)),
        color=alt.Color("Line:N", title=None, sort=list(table.columns),
                        legend=alt.Legend(orient="top")),
        tooltip=["Date:T", "Line:N", alt.Tooltip("₹:Q", format=",.2f")]), width="stretch")

    a, b, c, d = st.columns(4)
    a.metric("Close", number(found["price"]) if found["price"] is None else f"₹{found['price']:,.2f}")
    b.metric("vs 50 DMA", signed(found["vs_sma50_pct"]))
    c.metric("vs 200 DMA", signed(found["vs_sma200_pct"]))
    d.metric("RSI (14)", number(found["rsi14"]))
    a, b, c, d = st.columns(4)
    a.metric("200 DMA, 1 month", signed(found["sma200_change_1m_pct"]))
    cross = found["last_cross"]
    b.metric("Last 50/200 cross", cross["type"].title() if cross else "None",
             f"{pd.Timestamp(cross['date']):%d %b %Y}" if cross else None, delta_color="off")
    c.metric("From 52-week high", signed(found["from_high_pct"]))
    d.metric("From 52-week low", signed(found["from_low_pct"]))
    st.caption(f"Closes up to {pd.Timestamp(found['price_date']):%d %b %Y}, adjusted for splits "
               "and dividends. A golden cross is the 50 DMA moving above the 200 DMA; a death "
               "cross, below.")


def figures_section(symbol: str) -> None:
    st.subheader("Company figures")
    try:
        found = company_figures(symbol)
    except Exception as exc:
        st.info(f"Figures unavailable: {exc}")
        return
    st.dataframe(pd.DataFrame([{"Figure": label, "Value": number(found["metrics"][key], unit)}
                               for key, label, _, _, unit in fundamentals.METRICS]),
                 hide_index=True, width="stretch", height="content")
    if found["quarters"]:
        currency = found["statement_currency"]
        st.caption(f"Recent quarters, {currency} crore")
        st.dataframe(pd.DataFrame([{
            "Quarter end": pd.Timestamp(q["quarter_end"]).strftime("%b %Y"),
            "Revenue": number(q["revenue_cr"]), "Net profit": number(q["net_income_cr"]),
        } for q in found["quarters"]]), hide_index=True, width="stretch")


def analysis_section(symbol: str) -> None:
    st.subheader("Fundamental analysis")
    record = store.latest_analysis(symbol)
    if not record:
        st.info("Not analysed yet.")
    else:
        answer = record["result"]
        st.markdown(f"{badge(record['rating'])} {plain(answer['summary'])}")
        for title, key in (("Reasons", "reasons"), ("Strengths", "strengths"),
                           ("Risks", "risks"), ("Missing or doubtful data", "data_gaps")):
            if answer.get(key):
                st.markdown(f"**{title}**\n" + "\n".join(f"- {plain(x)}" for x in answer[key]))
        if answer.get("trend_comment"):
            st.markdown(f"**Trend:** {plain(answer['trend_comment'])}")
        cost = "" if record["cost_usd"] is None else f" · cost {run_analysis.money(record['cost_usd'])}"
        st.caption(f"`{record['model']}` · made {common.ist(record['created_at'])} IST on the close "
                   f"of {pd.Timestamp(record['close_day']):%d %b %Y}{cost}")


if not config.SYMBOLS_PATH.exists():
    st.error("`nse_symbols.json` is missing. Run `python -m stocktracker.setup_symbols` once.")
    st.stop()

symbols = load_symbols()
symbol = st.query_params.get("symbol", "").strip().upper()
BACK = {"youtube": ("ui/youtube_board.py", "Back to YouTube Board"),
        "master": ("ui/master_board.py", "Back to Master Board")}
back = BACK.get(st.query_params.get("from"), ("ui/stock_board.py", "Back to Stock Board"))
st.page_link(back[0], label=back[1], icon=":material/arrow_back:")
if symbol not in symbols:
    common.header("Stock Analysis", "Open a stock from the Stock Board: click its company name.")
    st.stop()

company = symbols[symbol]
common.header(company.get("name", symbol), " · ".join(
    [symbol, *(company[f] for f in ("cap", "sector", "industry") if company.get(f))]))
top = st.container()  # the verdicts, filled once the prices are in
with st.container(horizontal=True):
    run_analysis.run_button(store, [symbol], symbols, "Run fundamental analysis")
    st.link_button("Open on screener.in", board_prices.screener_url(symbol),
                   icon=":material/open_in_new:")
run_analysis.report()

with st.spinner("Getting closing prices from Yahoo Finance..."):
    closes, price_error = agent.price_history(store, symbol)
trend = indicators.compute(closes)
with top:
    verdict_section(symbol, trend)

# Add further sections here.
price_section(closes, price_error, trend)
figures_section(symbol)
analysis_section(symbol)
st.caption("A screening aid from public data, not investment advice. Check the figures before "
           "acting on them.")

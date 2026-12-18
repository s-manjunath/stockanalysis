"""Master Board: the stocks that both approved X handles and tracked YouTube channels
looked at. Never fetches tweets or videos; it does download missing closing prices from
Yahoo Finance. The fundamental analysis of ticked stocks runs only after its warning is
confirmed. The page itself is `ui/board_page.py`, shared with the XStock and YouTube boards."""
from __future__ import annotations

import streamlit as st

from stocktracker import config, storage
from stocktracker.analysis import leaderboard, master
from stocktracker.handles import sync_handles
from stocktracker.market import board_prices
from stocktracker.market.symbols import load_symbols
from stocktracker.youtube import board
from stocktracker.youtube.channels import sync_channels

from ui import board_cards, board_page, common
from ui.youtube_common import label

source, x_store = common.page_context()
store = storage.get_storage()
approved = x_store.approved_handles(sync_handles(x_store, source.handles_path))
channels = sync_channels(store)


def build(days: int, flags: dict) -> dict:
    symbols = load_symbols()
    x_summary = leaderboard.build_summary(days=days, store=x_store, handles_path=source.handles_path,
                                          bullish_only=flags["bullish"])
    yt_summary = board.build(store, symbols, days, buy_only=flags["buy"])
    return {"lookback_days": days, "awaiting_analysis": yt_summary["awaiting_analysis"],
            "leaderboard": master.merge(x_summary["leaderboard"], yt_summary["leaderboard"])}


def update_prices(ranked: list[dict]) -> str | None:
    reports = [board_prices.update(x_store, source.handles_path), board.update_prices(store)]
    # The history: stocks new to the board are recorded with their entry price.
    reports.append(master.record(x_store, source.handles_path, store, load_symbols(), ranked=ranked))
    master.settle(store)
    return next((r["error"] for r in reports if r["error"]), None)


def kpis(ranked: list[dict], summary: dict, days: int) -> list[tuple]:
    return [(f"Common Stocks ({days}d)", len(ranked), None),
            ("Top Stock", ranked[0]["symbol"] if ranked else "—",
             f"{ranked[0]['unique_sources']} sources" if ranked else None),
            ("Approved Handles", len(approved), None),
            ("Channels", len(channels), None)]


def detail(row: dict, days: int) -> None:
    st.write(f"**{row['unique_handles']}** handles · **{row['total_mentions']}** mentions · "
             f"**{row['unique_channels']}** channels · **{row['total_videos']}** videos "
             f"in the last {days} days")
    x_tab, yt_tab = st.tabs([f"X posts ({len(row['posts'])})", f"Videos ({len(row['videos'])})"])
    with x_tab:
        board_cards.post_cards(row["posts"], row["symbol"], source)
    with yt_tab:
        board_cards.video_cards(row["videos"])


def handles_mtime() -> int:
    return source.handles_path.stat().st_mtime_ns if source.handles_path.exists() else 0


board_page.render(board_page.Board(
    prefix="master",
    title="Master Board",
    caption="Stocks that both approved X handles and tracked YouTube channels looked at, "
            "ranked by unique handles and channels.",
    back="master",
    filename="master_stocks.json",
    count_field="unique_sources", count_noun="sources", min_options=(2, 3, 4),
    toggles=(
        board_page.Toggle("bullish", "master_bullish", "Bullish tweets only",
                          "Count only X mentions with bullish or actionable words.",
                          " · bullish tweets only"),
        board_page.Toggle("buy", "master_buy", "Buy calls only",
                          "Count only videos where the speaker said to buy.", " · buy calls only"),
    ),
    build=build,
    data_key=lambda: (x_store.tweets_version(), store.yt_version(), handles_mtime(), tuple(approved)),
    default_days=config.default_lookback_days,
    empty_gate=None if approved and channels else
    "The Master Board needs both: approved handles (**XSource Analysis**) and "
    "YouTube channels (`youtube.md`).",
    youtube_topics=True, x_topics=True,
    price_key=lambda: (x_store.tweets_version(), store.yt_version(), tuple(approved)),
    update_prices=update_prices,
    prices=lambda: master.merge_prices(board_prices.figures(x_store),
                                       board_prices.figures(store.for_source(board.SOURCE))),
    kpis=kpis,
    search_placeholder="Symbol, company, handle or channel",
    search_in=lambda r: [*r["quoting_handles"], *r["channels"]],
    categories=True,
    lead_cells=lambda r: {"Categories": ", ".join(label(k) for k in r["categories"])},
    tail_cells=lambda r: {
        "Bullish Mentions": r["bullish_mentions"],
        "Buy Videos": r["buy_videos"],
        "Unique Sources": r["unique_sources"],
        "Unique Handles": r["unique_handles"],
        "Unique Channels": r["unique_channels"],
        "Total Mentions": r["total_mentions"],
        "Total Videos": r["total_videos"],
        "Quoting Handles": ", ".join("@" + h for h in r["quoting_handles"]),
        "Channels": ", ".join(r["channels"]),
        "Latest": common.to_ist(r["latest_at"]).tz_localize(None),
    },
    column_config={
        "Unique Sources": st.column_config.ProgressColumn(
            format="%d", min_value=0, max_value=len(approved) + len(channels)),
        "Latest": st.column_config.DatetimeColumn(format="DD MMM YYYY, HH:mm", help="IST"),
    },
    before_kpis=lambda summary: board_page.awaiting_banner(summary["awaiting_analysis"]),
    empty="No stock is named on both X and YouTube in this window and filters.",
    table_help="Only stocks named by both an approved handle and a tracked channel. Tick one row to "
               "see its posts and videos, or several to analyse them. Click a company for its "
               "analysis page, a symbol for screener.in. A thread or a video counts as one mention.",
    price_help="First Mention: the earlier of the X and YouTube mentions. YouTube stocks come from "
               "auto-generated captions read by a model: check the video before acting. "
               "Not investment advice.",
    detail=detail,
    analysis_store=store,
))

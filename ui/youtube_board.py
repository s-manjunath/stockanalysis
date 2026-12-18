"""YouTube Stock Board: stocks the tracked channels' videos looked at. Never fetches
videos; it does download missing closing prices from Yahoo Finance. The page itself is
`ui/board_page.py`, shared with the XStock and Master boards."""
from __future__ import annotations

import streamlit as st

from stocktracker import config, storage
from stocktracker.market import board_prices
from stocktracker.market.symbols import load_symbols
from stocktracker.youtube import board
from stocktracker.youtube.channels import sync_channels

from ui import board_cards, board_page, common
from ui.youtube_common import label

store = storage.get_storage()
channels = sync_channels(store)


def build(days: int, flags: dict) -> dict:
    return board.build(store, load_symbols(), days, buy_only=flags["buy"])


def before_kpis(summary: dict) -> None:
    board_page.awaiting_banner(summary["awaiting_analysis"])


def kpis(ranked: list[dict], summary: dict, days: int) -> list[tuple]:
    return [(f"Unique Stocks ({days}d)", len(ranked), None),
            ("Top Stock", ranked[0]["symbol"] if ranked else "—",
             f"{ranked[0]['unique_channels']} channels" if ranked else None),
            ("Videos Analysed", f"{summary['analysed']} of {summary['videos']}", None),
            ("Channels", len(channels), None)]


def footer(summary: dict) -> None:
    if summary["unmatched"]:
        with st.expander(f"Not matched to an NSE symbol ({len(summary['unmatched'])})"):
            st.text(", ".join(summary["unmatched"]))


board_page.render(board_page.Board(
    prefix="yt",
    title="YouTube Stock Board",
    caption="Stocks looked at in the tracked channels' videos, ranked by unique channels.",
    back="youtube",
    filename="youtube_stocks.json",
    count_field="unique_channels", count_noun="channels", min_options=(1, 2, 3),
    toggles=(board_page.Toggle(
        "buy", "yt_buy_only", "Buy calls only",
        "Count only videos where the speaker said to buy.", " · buy calls only"),),
    build=build,
    data_key=lambda: (store.yt_version(),),
    default_days=config.youtube_lookback_days,
    empty_gate=None if channels else "No channels yet. Add YouTube channel links to `youtube.md`.",
    youtube_topics=True, x_topics=False,
    price_key=lambda: (store.yt_version(),),
    update_prices=lambda ranked: board.update_prices(store)["error"],
    prices=lambda: board_prices.figures(store.for_source(board.SOURCE)),
    kpis=kpis,
    search_placeholder="Symbol, company or channel",
    search_in=lambda r: r["channels"],
    categories=True,
    lead_cells=lambda r: {"Categories": ", ".join(label(k) for k in r["categories"])},
    tail_cells=lambda r: {
        "Buy Videos": r["buy_videos"],
        "Unique Channels": r["unique_channels"],
        "Total Videos": r["total_videos"],
        "Channels": ", ".join(r["channels"]),
        "Latest Video": common.to_ist(r["latest_video_at"]).tz_localize(None),
    },
    column_config={
        "Unique Channels": st.column_config.ProgressColumn(
            format="%d", min_value=0, max_value=max(len(channels), 1)),
        "Latest Video": st.column_config.DatetimeColumn(format="DD MMM YYYY, HH:mm", help="IST"),
    },
    before_kpis=before_kpis, footer=footer,
    empty="No stocks match. Stocks appear here once videos are analysed.",
    table_help="Tick one row to see its videos, or several to analyse them. Click a company for its "
               "analysis page, a symbol for screener.in. One video counts once.",
    price_help="Stocks come from auto-generated captions read by a model: check the video "
               "before acting. Not investment advice.",
    detail=lambda row, days: board_cards.video_cards(row["videos"]),
    analysis_store=store,
    refresh_help="Re-read the stored data. Does not fetch videos.",
))

"""XStock Board: stocks mentioned by approved handles. Never fetches tweets (no Apify);
it does download missing closing prices from Yahoo Finance. The page itself is
`ui/board_page.py`, shared with the YouTube and Master boards."""
from __future__ import annotations

import streamlit as st

from stocktracker import config
from stocktracker.analysis import leaderboard
from stocktracker.handles import sync_handles
from stocktracker.market import board_prices

from ui import board_cards, board_page, common

source, store = common.page_context()
approved = store.approved_handles(sync_handles(store, source.handles_path))


def intro() -> None:
    pending = [r for r in store.list_handles(include_inactive=False) if r["status"] == "pending"]
    if pending:
        note, link = st.columns([3, 1], vertical_alignment="center")
        note.info(f"{len(pending)} handle(s) waiting for onboarding or approval.",
                  icon=":material/pending_actions:")
        link.page_link("ui/source_analysis.py", label="Review handles", icon=":material/arrow_forward:")


def before_kpis(summary: dict) -> None:
    notes = []
    if summary["data_updated_at"]:
        notes.append(f"Stored tweets last updated {common.to_ist(summary['data_updated_at']):%d %b %Y %H:%M} IST")
    if summary["last_fetch_run_at"]:
        notes.append(f"last fetch run {common.to_ist(summary['last_fetch_run_at']):%d %b %H:%M} IST")
    if notes:
        st.caption(" · ".join(notes))
    if summary["handles_without_data"]:
        st.warning("No fetched tweets yet for "
                   + ", ".join("@" + h for h in summary["handles_without_data"])
                   + ". Fetch them on Data Procurement.", icon=":material/cloud_download:")
    if not store.load_tweets()["posts"]:
        st.info("Nothing fetched yet. Use **Data Procurement**.")


def after_kpis(summary: dict, days: int) -> None:
    st.caption(f"Window: {common.to_ist(summary['window_start']):%d %b %Y %H:%M} → "
               f"{common.to_ist(summary['window_end']):%d %b %Y %H:%M} IST")
    with st.expander(f"Approved handles ({len(approved)})"):
        st.markdown(" · ".join(f"[@{h}]({source.url(h)})" for h in approved))


def kpis(ranked: list[dict], summary: dict, days: int) -> list[tuple]:
    top = ranked[0] if ranked else None
    return [(f"Unique Stocks ({days}d)", summary["unique_stocks"], None),
            ("Top Stock by Unique Handles", top["symbol"] if top else "—",
             f"{top['unique_handles']} handles" if top else None),
            (f"Posts Scanned ({days}d)", summary["posts_scanned"], None),
            ("Approved Handles", summary["tracked_handles_count"], None)]


def detail(row: dict, days: int) -> None:
    st.write(f"**{row['unique_handles']}** unique handles · **{row['total_mentions']}** "
             f"mentions in the last {days} days")
    board_cards.post_cards(row["posts"], row["symbol"], source)


def handles_mtime() -> int:
    return source.handles_path.stat().st_mtime_ns if source.handles_path.exists() else 0


board_page.render(board_page.Board(
    prefix="board",
    title="XStock Board",
    caption="Stocks mentioned by approved handles, ranked by unique handles.",
    back="x",
    filename="mentions_summary.json",
    count_field="unique_handles", count_noun="handles", min_options=(1, 2, 3),
    toggles=(board_page.Toggle(
        "bullish", "board_bullish", "Bullish only",
        "Count and rank only mentions with bullish or actionable words (buy, breakout, target, "
        "CMP, accumulate, chart, entry…). A word match: \"don't buy\" still counts.",
        " · bullish only"),),
    build=lambda days, flags: leaderboard.build_summary(
        days=days, store=store, handles_path=source.handles_path, bullish_only=flags["bullish"]),
    data_key=lambda: (store.tweets_version(), handles_mtime(), source.key, tuple(approved)),
    default_days=config.default_lookback_days,
    empty_gate=None if approved else
    "No approved handles yet. Approve handles on **XSource Analysis** to fill the board.",
    youtube_topics=False, x_topics=True,
    price_key=lambda: (store.tweets_version(), source.key, tuple(approved)),
    update_prices=lambda ranked: board_prices.update(store, source.handles_path)["error"],
    prices=lambda: board_prices.figures(store),
    kpis=kpis,
    search_placeholder="Symbol, company or handle (e.g. BEL, Reliance, vsvicky_)",
    search_in=lambda r: r["quoting_handles"],
    tail_cells=lambda r: {
        "Bullish Mentions": r["bullish_mentions"],
        "Unique Handles": r["unique_handles"],
        "Total Mentions": r["total_mentions"],
        "Quoting Handles": ", ".join("@" + h for h in r["quoting_handles"]),
        "Latest Post": common.to_ist(r["latest_post_at"]).tz_localize(None),
    },
    column_config={
        "Unique Handles": st.column_config.ProgressColumn(
            format="%d", min_value=0, max_value=max(len(approved), 1)),
        "Latest Post": st.column_config.DatetimeColumn(format="DD MMM YYYY, HH:mm", help="IST"),
    },
    intro=intro, before_kpis=before_kpis, after_kpis=after_kpis,
    table_help="Tick one row to see its posts, or several to analyse them. Click a company for its "
               "analysis page, a symbol for screener.in. A thread counts as one mention.",
    price_help="First Mention: that day's close (or the next session's). "
               "When Added: the latest close when the app first recorded the stock.",
    detail=detail,
    analysis_store=store,
    refresh_help="Re-read the handle list and stored data. Does not fetch anything.",
))

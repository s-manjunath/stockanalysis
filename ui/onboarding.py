"""Onboarding view of XSource Analysis: where each handle is, and fetching its history."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from stocktracker.analysis import evaluation
from stocktracker.fetching import fetcher
from stocktracker.handles import sync_handles

from ui import common, history_fetch

STAGES = (evaluation.AWAITING, evaluation.PARTIAL, evaluation.READY, "Approved", "Paused", "Rejected")


def selected_handle(event, names: list[str]) -> str | None:
    """The handle ticked in the table, if any. `names` is in table row order."""
    rows = event.selection.rows if event and event.selection else []
    return names[rows[0]] if rows and rows[0] < len(names) else None


def render(source, store) -> None:
    sync_handles(store, source.handles_path)
    bt_store = store.backtest()
    rows = bt_store.list_handles(include_inactive=False)
    stages = {r["handle"]: evaluation.stage(r) for r in rows}
    st.caption(f"To add a handle, add a line to `{source.handles_path.name}`. Then fetch its history, "
               "check its record under **Review**, and approve it for the Stock Board.")

    cols = [c for _ in range(0, len(STAGES), 3) for c in st.columns(3)]
    for col, name in zip(cols, STAGES):
        col.metric(name, sum(s == name for s in stages.values()))

    ordered = sorted(rows, key=lambda r: STAGES.index(stages[r["handle"]]))
    names = [r["handle"] for r in ordered]
    st.caption("Tick the box beside a handle to fetch its history.")
    # The key follows the row order, so a re-sort never leaves another handle ticked.
    event = st.dataframe(pd.DataFrame([{
        "Handle": "@" + r["handle"],
        "Stage": stages[r["handle"]],
        "History": {evaluation.READY: 'Full', evaluation.PARTIAL: 'Partial',
                    evaluation.AWAITING: 'None'}[evaluation.history_state(r)],
        "History since": r["coverage_since"] or "—",
        "Analysis tweets": r["tweets"],
        "Last fetched": common.ist(r["last_fetched_at"]),
    } for r in ordered]), hide_index=True, width="stretch", on_select="rerun",
        selection_mode="single-row", key=f"onboard_table_{hash(tuple(names))}")

    picked = selected_handle(event, names)
    st.subheader("Fetch history")
    st.caption(f"Fills the last {fetcher.history_days()} days for the ticked handle. "
               "This is the only step here that spends Apify credits.")
    history_fetch.render("onboard", store, names, [], selected=[picked] if picked else [])

"""Tables > Approval History (read-only)."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from stocktracker.analysis import evaluation

from ui import common

source, store = common.page_context()
common.header("Approval History", "Every approve, pause and reject, with the numbers seen at the time.")
decisions = store.list_decisions()
if not decisions:
    st.info("No decisions recorded yet. Handles tracked before approvals existed started as approved.")
    st.stop()


def metric(d: dict, key: str, fmt: str) -> str:
    value = (d["metrics"] or {}).get(key)
    return "—" if value is None else fmt.format(value)


st.dataframe(pd.DataFrame([{
    "When (IST)": common.ist(d["decided_at"]),
    "Handle": "@" + d["handle"],
    "From": evaluation.STATUS_LABELS[d["from_status"]],
    "To": evaluation.STATUS_LABELS[d["to_status"]],
    "Hint": d["hint"] or "—",
    "Horizon": metric(d, "horizon", "{}"),
    "Completed calls": metric(d, "calls", "{}"),
    "Win rate": metric(d, "win_rate", "{:.0f}%"),
    "Average": metric(d, "avg", "{:+.1f}%"),
    "Note": d["note"] or "",
} for d in decisions]), hide_index=True, width="stretch")

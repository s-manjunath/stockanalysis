"""The paid "Run fundamental analysis" button, its cost warning and the outcome.

A model is only ever called from the dialog's Run button."""
from __future__ import annotations

import streamlit as st

from stocktracker.stock_agent import agent
from stocktracker.stock_agent.llm import get_provider

ICONS = {"done": "✅", "cached": "♻️", "skipped": "⏭️", "error": "⚠️"}


def plain(text: str) -> str:
    """Model and data text as markdown: a '$' must not start a formula."""
    return str(text).replace("$", "\\$")


def money(value: float) -> str:
    return plain(f"${value:.2f}")


def _forget_ticks() -> None:
    """Each run is confirmed afresh."""
    st.session_state.pop("analyse_agree", None)
    st.session_state.pop("analyse_again", None)


@st.dialog("Run fundamental analysis", on_dismiss=_forget_ticks)
def _confirm(store, names: list[str], symbols: dict) -> None:
    try:
        provider = get_provider()
    except ValueError as exc:
        st.error(str(exc))
        return
    st.write(", ".join(f"**{n}**" for n in names))
    stored = [n for n in names if agent.reusable(store, n)]
    again = bool(stored) and st.checkbox(
        f"Analyse again: {', '.join(stored)} already done for the latest close", key="analyse_again")
    paid = len(names) if again else len(names) - len(stored)

    if paid:
        estimate = provider.estimate(paid)
        cost = (f"about {money(estimate[0])} to {money(estimate[1])}" if estimate
                else "an amount this app cannot estimate for this model")
        st.warning(f"This uses paid API credit: {paid} stock(s) with `{provider.model}`, {cost}. "
                   "The estimate is rough; your provider's bill is what counts.",
                   icon=":material/paid:")
    else:
        st.info("All of these are already done for the latest close: showing them costs nothing.")

    missing = provider.missing() if paid else None
    if missing:
        st.error(missing)
    agreed = not paid or st.checkbox("I understand this uses paid API credit", key="analyse_agree")
    if not st.button("Run", type="primary", disabled=bool(missing) or not agreed, key="analyse_run"):
        return

    progress = st.progress(0.0)
    outcomes = []
    for i, name in enumerate(names):
        progress.progress(i / len(names), text=f"Analysing {name}…")
        outcomes.append(agent.run(store, name, symbols, provider, force=again))
    st.session_state["analysis_report"] = outcomes
    _forget_ticks()
    st.rerun()


def run_button(store, names: list[str], symbols: dict, label: str) -> None:
    too_many = len(names) > agent.MAX_STOCKS
    if st.button(label, icon=":material/query_stats:", disabled=not names or too_many,
                 key="analyse_open"):
        _confirm(store, names, symbols)
    if too_many:
        st.caption(f"Tick at most {agent.MAX_STOCKS} stocks for one run.")


def report() -> None:
    """What the last run did, until the next one."""
    for item in st.session_state.get("analysis_report", []):
        record = item["record"]
        text = f"{ICONS[item['status']]} **{item['symbol']}**"
        if record:
            text += f": {record['rating']}"
            if item["status"] == "done" and record["cost_usd"] is not None:
                text += f" · cost {money(record['cost_usd'])}"
        if item["message"]:
            text += f" · {plain(item['message'])}"
        st.markdown(text)

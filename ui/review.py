"""Review view of XSource Analysis: one handle's record, and the manual decision."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from stocktracker.analysis import backtest
from stocktracker.analysis import evaluation
from stocktracker.fetching import fetcher
from stocktracker.handles import sync_handles

from ui import common


def _decide(store, handle: str, status: str, result: dict) -> None:
    store.set_status(handle, status, note=st.session_state.get("review_note", ""),
                     hint=result["hint"], metrics=result["metrics"])
    st.session_state["review_note"] = ""
    st.toast(f"@{handle}: {evaluation.STATUS_LABELS[status]}", icon=":material/check_circle:")


def render(source, store) -> None:
    sync_handles(store, source.handles_path)
    bt_store = store.backtest()
    rows = {r["handle"]: r for r in bt_store.list_handles(include_inactive=False)}
    if not rows:
        st.info(f"No handles in `{source.handles_path.name}` yet.")
        return
    stages = {h: evaluation.stage(r) for h, r in rows.items()}
    order = (evaluation.READY, evaluation.PARTIAL, evaluation.AWAITING, "Approved", "Paused", "Rejected")
    names = sorted(rows, key=lambda h: order.index(stages[h]))
    if st.session_state.get("review_handle") not in names:
        st.session_state.pop("review_handle", None)
    handle = st.selectbox("Handle", names, key="review_handle",
                          format_func=lambda h: f"@{h} · {stages[h]}")
    row = rows[handle]
    bar = evaluation.thresholds()
    days = fetcher.history_days()
    st.markdown(f"[@{handle}]({source.url(handle)}) · **{evaluation.STATUS_LABELS[row['status']]}**"
                + (f" since {common.ist(row['status_changed_at'], '%d %b %Y')}"
                   if row["status_changed_at"] else ""))

    state = evaluation.history_state(row)
    result = evaluation.assess(None, bar)
    if state == evaluation.AWAITING:
        st.warning("No history fetched for this handle yet. Fetch it under **Onboarding** first.",
                   icon=":material/cloud_download:")
    else:
        if state == evaluation.PARTIAL:
            st.warning(f"Partial history: stored only back to {row['coverage_since'] or 'an unknown date'}, "
                       f"not the full {days} days.", icon=":material/warning:")
        horizons = sorted(set(backtest.configured_horizon_days()) | {bar["horizon_days"]})
        key = (source.key, handle, days, tuple(horizons), bt_store.tweets_version())
        if st.session_state.get("review_key") != key:
            with st.spinner("Matching calls to NSE prices..."):
                st.session_state["review_result"] = backtest.run_backtest(
                    handle, days, store=store, horizons=horizons,
                    handles_path=source.handles_path)
            st.session_state["review_key"] = key
        res = st.session_state["review_result"]
        card = res["scorecard"].get(handle)
        result = evaluation.assess(card, bar)
        m = result["metrics"]
        if res["prices"]["error"]:
            st.error(f"Could not download prices: {res['prices']['error']}. Showing what is cached.")

        show = {evaluation.MEETS: st.success, evaluation.BELOW: st.warning}.get(result["hint"], st.info)
        show(f"**{result['hint']}** · " + " · ".join(result["reasons"]))
        c = st.columns(4)
        c[0].metric(f"Completed calls ({m['horizon']})", m["calls"], border=True)
        c[1].metric("Win rate", "—" if m["win_rate"] is None else f"{m['win_rate']:.0f}%", border=True)
        c[2].metric("Average return", "—" if m["avg"] is None else f"{m['avg']:+.1f}%", border=True)
        c[3].metric("Median return", "—" if m["median"] is None else f"{m['median']:+.1f}%", border=True)
        if card:
            st.dataframe(pd.DataFrame([{
                "Horizon": lb,
                "Completed": s["calls"],
                "Win rate": "—" if s["win_rate"] is None else f"{s['win_rate']:.0f}%",
                "Average": "—" if s["avg"] is None else f"{s['avg']:+.1f}%",
                "Median": "—" if s["median"] is None else f"{s['median']:+.1f}%",
                "Pending": s["pending"],
            } for lb, s in card["horizons"].items()]), hide_index=True, width="stretch")
        st.caption(f"{m['total_calls']} calls in the last {days} days. Every mention counts as a buy "
                   "call, including sell or news tweets; check **Performance** for the individual calls.")

    st.subheader("Decision")
    st.text_input("Note (optional)", key="review_note", placeholder="Why this decision?")
    b = st.columns([1, 1, 1, 2])
    status = row["status"]
    b[0].button("Keep approved" if status == "approved" else "Approve", type="primary", width="stretch",
                key="approve", on_click=_decide, args=(store, handle, "approved", result))
    b[1].button("Pause", width="stretch", key="pause", disabled=status != "approved",
                on_click=_decide, args=(store, handle, "paused", result))
    b[2].button("Reject", width="stretch", key="reject", disabled=status == "rejected",
                on_click=_decide, args=(store, handle, "rejected", result))
    st.caption("Only approved handles appear on the Stock Board. Pausing or rejecting keeps the tweets.")

    if history := store.list_decisions(handle):
        with st.expander(f"Decision history ({len(history)})"):
            st.dataframe(pd.DataFrame([{
                "When": common.ist(d["decided_at"]),
                "From": evaluation.STATUS_LABELS[d["from_status"]],
                "To": evaluation.STATUS_LABELS[d["to_status"]],
                "Hint": d["hint"], "Note": d["note"],
            } for d in history]), hide_index=True, width="stretch")

"""Handle Backtest & Track Record: how did each handle's stock calls perform?

Reads the backtest tweets (their own tables, filled from the Fetch data page's
"Backtest tweets" tab) or a generated demo history, plus cached NSE prices. This
page never fetches tweets; prices come from Yahoo Finance and are cached in the
database. Horizons (7D, 14D, 1M, ...) are picked here; defaults from BACKTEST_HORIZONS.
"""
from __future__ import annotations

import json

import altair as alt
import pandas as pd
import streamlit as st

import backtest
import fetcher
import storage
import tracker

IST = "Asia/Kolkata"
ALL = "All Handles Comparison"
LOOKBACKS = {90: "90 days", 180: "180 days", 365: "1 year", 730: "2 years"}
UP, DOWN = "#006c10", "#b3261e"      # text colours for gains / losses (always with a +/- sign)
MARK, RULE, GRID = "#257de0", "#c2c2c2", "#e7e7e7"

store = storage.get_storage()
bt_store = store.backtest()
handles = tracker.sync_handles(store)


def pct(v) -> str:
    return "—" if v is None or pd.isna(v) else f"{v:+.1f}%"


def as_text(df: pd.DataFrame, fmt: dict[str, str], empty: str = "Pending") -> pd.DataFrame:
    """Format numeric columns as text. Streamlit draws empty cells as 'None' whatever
    a Styler says, so 'Pending' has to be a real value."""
    for col, f in fmt.items():
        df[col] = [empty if v is None or pd.isna(v) else f.format(v) for v in df[col]]
    return df


def color_returns(v):
    """Green for gains, red for losses; the +/- sign always carries the meaning too."""
    if isinstance(v, str):
        if v.startswith("+") and v.strip("+0.%"):
            return f"color: {UP}"
        if v.startswith("-"):
            return f"color: {DOWN}"
        return ""
    if v is None or pd.isna(v) or v == 0:
        return ""
    return f"color: {UP if v > 0 else DOWN}"


st.title("🎯 Handle Backtest & Track Record")
st.caption("Each stock a handle mentioned is a *call*. Entry is that day's NSE close (the next session's "
           "if posted on a weekend or holiday); returns are measured at the horizons you pick, on "
           "split/bonus-adjusted closes. Repeat mentions of the same stock within "
           f"{backtest.COOLDOWN_DAYS} days are follow-ups of the first call, not new calls.")

# --- Controls -----------------------------------------------------------------------
has_tweets = bool(bt_store.load_tweets()["posts"])
c1, c2, c3 = st.columns([1.3, 1.2, 1])
dataset = c1.radio("Tweets", list(backtest.DATASETS), index=0 if has_tweets else 1,
                   format_func=lambda d: {"fetched": "Backtest tweets", "demo": "Demo history"}[d],
                   horizontal=True,
                   help="Backtest tweets: fetched for this page on Fetch data → Backtest tweets "
                        "(separate from the Dashboard's tweets). Demo: generated calls "
                        "(not real tweets), evaluated on real prices.")
choice = c2.selectbox("Handle", [ALL] + handles, format_func=lambda h: h if h == ALL else "@" + h)
default_days = min(LOOKBACKS, key=lambda d: abs(d - fetcher.history_days()))
days = c3.selectbox("Lookback", list(LOOKBACKS), index=list(LOOKBACKS).index(default_days),
                    format_func=LOOKBACKS.get)
default_hz = list(backtest.configured_horizon_days())
hz_days = st.multiselect(
    "Horizons", sorted(set(backtest.HORIZON_CHOICES) | set(default_hz)), default=default_hz,
    format_func=lambda d: backtest.horizon_label(d) + ("" if backtest.horizon_label(d).endswith("D")
                                                     else f" ({d}d)"),
    help="How long after the entry to measure each call. Defaults from BACKTEST_HORIZONS in .env. "
         f"Horizons up to {backtest.SHORT_RUN_MAX_DAYS} days count as short run, longer as long run.")
if not hz_days:
    st.info("Pick at least one horizon.")
    st.stop()
horizons = backtest.make_horizons(hz_days)
LABELS = [lb for lb, _ in horizons]
SHORT, LONG = backtest.split_runs(horizons)
bullish = st.toggle("Only tweets with bullish / actionable words (buy, breakout, target, CMP, "
                    "accumulate, chart, entry…)", value=False,
                    help="Off: every stock mention counts as a call.")
handle = None if choice == ALL else choice

if dataset == "fetched" and not has_tweets:
    st.info("No backtest tweets stored yet. Fetch them on **Fetch data → 🎯 Backtest tweets** "
            "(choose handles and how far back), or switch to **Demo history**.", icon="📥")
    st.page_link("ui/fetch_page.py", label="Go to Fetch data", icon="📥")
    st.stop()

# --- Compute (prices cached in the DB; re-run only when inputs change) -------------
r1, r2 = st.columns([1, 3])
force = r1.button("🔄 Refresh prices", help="Re-download closes from Yahoo Finance now.")
key = (dataset, handle, days, bullish, tuple(hz_days), bt_store.tweets_version(),
       tracker.HANDLES_PATH.stat().st_mtime_ns if tracker.HANDLES_PATH.exists() else 0)
if force or st.session_state.get("bt_key") != key:
    with st.spinner("Matching calls to NSE prices (Yahoo Finance, cached)..."):
        st.session_state["bt"] = backtest.run_backtest(dataset, handle, days, bullish, store=store,
                                                       force_prices=force, horizons=horizons)
    st.session_state["bt_key"] = key
res: dict = st.session_state["bt"]
pr = res["prices"]
r2.caption(f"{res['dataset_label']} · {len(res['calls'])} calls from {res['tweets_scanned']} tweets · "
           f"prices: {pr['requested']} downloaded, {pr['cached']} from cache · as of {res['today']}")
if pr["error"]:
    st.error(f"Could not download prices: {pr['error']}. Showing what is cached.", icon="⚠️")
if pr["missing"]:
    st.caption("No Yahoo Finance prices for: " + ", ".join(pr["missing"]))
if dataset == "fetched":
    oldest ={h: s for h, s in res["history_since"].items() if s}
    if oldest:
        span = ", ".join(f"@{h} since {s}" for h, s in oldest.items())
        st.caption(f"Backtest tweets go back to: {span}. Fetch further back on "
                   "Fetch data → Backtest tweets.")
if not res["calls"]:
    st.info("No stock calls in this window. Try a longer lookback, turn off the bullish filter, "
            "fetch more backtest tweets, or switch to Demo history.")
    st.stop()

card, rows = res["scorecard"], res["calls"]

# --- Section A: comparison ----------------------------------------------------------
if handle is None:
    st.subheader("Handle comparison")
    ordered = sorted(res["comparison"], key=lambda c: c["calls"], reverse=True)
    run_cols = ([("Short run avg %", "short_run_avg")] if SHORT else []) + \
               ([("Long run avg %", "long_run_avg")] if LONG else [])
    comp = pd.DataFrame([{
        "Handle": "@" + c["handle"], "Total calls": c["calls"],
        **{f"{lb} avg %": c[f"{lb}_avg"] for lb in LABELS},
        **{name: c[k] for name, k in run_cols},
    } for c in ordered])
    ret_cols = [f"{lb} avg %" for lb in LABELS] + [name for name, _ in run_cols]
    wins = pd.DataFrame([{
        "Handle": "@" + c["handle"], "Total calls": c["calls"],
        **{f"{lb} win %": c[f"{lb}_win_rate"] for lb in LABELS},
    } for c in ordered])
    t1, t2 = st.tabs(["Average return", "Win rate"])
    with t1:
        st.dataframe(as_text(comp, {c: "{:+.1f}%" for c in ret_cols}).style
                     .map(color_returns, subset=ret_cols), hide_index=True, width="stretch")
    with t2:
        st.dataframe(as_text(wins, {f"{lb} win %": "{:.0f}%" for lb in LABELS}),
                     hide_index=True, width="stretch")
    st.caption("Over completed calls only; *Pending* = no call has reached that horizon yet. "
               "Win rate = share of calls with a positive return."
               + (f" Short run = mean of the {'/'.join(SHORT)} averages." if SHORT else "")
               + (f" Long run = mean of {'/'.join(LONG)}." if LONG else ""))

# --- Section B: scorecard + horizon charts ------------------------------------------
st.subheader(("@" + handle) if handle else "All handles together")
stats = (backtest.scorecard([{**r, "handle": "all"} for r in rows], horizons)["all"]
         if handle is None else card.get(handle))
if stats:
    per_row = 3 if len(LABELS) <= 6 else 4  # rows of tiles: fits narrow screens
    cols = [c for i in range(0, len(LABELS), per_row) for c in st.columns(per_row)]
    for col, lb in zip(cols, LABELS):
        h = stats["horizons"][lb]
        col.metric(f"{lb} avg return", pct(h["avg"]) if h["calls"] else "—", border=True,
                   help=f"{h['calls']} completed call(s), {h['pending']} pending. "
                        + (f"Median {pct(h['median'])}." if h["calls"] else ""))
        col.caption(f"**{h['win_rate']:.0f}%** win · {h['calls']} calls" if h["calls"]
                    else f"Pending · {h['pending']} calls")
    sr, lr = stats["short_run_avg"], stats["long_run_avg"]
    parts = ([f"Short run ({'/'.join(SHORT)}) avg **{pct(sr)}**"] if SHORT else []) + \
            ([f"Long run ({'/'.join(LONG)}) avg **{pct(lr)}**"] if LONG else [])
    st.caption(" · ".join(parts) + (f" · edge: **{stats['edge']}**" if stats["edge"] else ""))

    chart_df = pd.DataFrame([{"Horizon": lb, "order": i,
                              "Average return %": stats["horizons"][lb]["avg"],
                              "Win rate %": stats["horizons"][lb]["win_rate"],
                              "Calls": stats["horizons"][lb]["calls"]}
                             for i, lb in enumerate(LABELS)])
    x = alt.X("Horizon:N", sort=LABELS, title=None, axis=alt.Axis(labelAngle=0))
    tip = [alt.Tooltip("Horizon:N"), alt.Tooltip("Average return %:Q", format="+.2f"),
           alt.Tooltip("Win rate %:Q", format=".0f"), alt.Tooltip("Calls:Q")]
    avg_chart = (alt.Chart(chart_df).mark_bar(color=MARK, cornerRadiusEnd=4, size=28)
                 .encode(x=x, y=alt.Y("Average return %:Q", title="Average return (%)"), tooltip=tip)
                 + alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color=RULE).encode(y="y:Q"))
    win_chart = (alt.Chart(chart_df).mark_line(color=MARK, strokeWidth=2, point=alt.OverlayMarkDef(
                     color=MARK, size=70, filled=True))
                 .encode(x=x, y=alt.Y("Win rate %:Q", title="Win rate (%)",
                                      scale=alt.Scale(domain=[0, 100])), tooltip=tip)
                 + alt.Chart(pd.DataFrame({"y": [50]})).mark_rule(color=RULE, strokeDash=[4, 4])
                 .encode(y="y:Q"))
    g1, g2 = st.columns(2)
    with g1:
        st.markdown("**Average return by horizon**")
        st.altair_chart(avg_chart.properties(height=260).configure_axis(gridColor=GRID),
                        use_container_width=True)
    with g2:
        st.markdown("**Win rate by horizon** · dashed line = 50%")
        st.altair_chart(win_chart.properties(height=260).configure_axis(gridColor=GRID),
                        use_container_width=True)

    bw = pd.DataFrame([{
        "Horizon": lb, "Calls": h["calls"], "Win rate": h["win_rate"], "Average": h["avg"],
        "Median": h["median"],
        "Best call": f"{h['best']['symbol']} {pct(h['best']['return'])}" if h["best"] else "—",
        "Worst call": f"{h['worst']['symbol']} {pct(h['worst']['return'])}" if h["worst"] else "—",
        "Pending": h["pending"],
    } for lb, h in stats["horizons"].items()])
    bw = as_text(bw, {"Win rate": "{:.0f}%", "Average": "{:+.2f}%", "Median": "{:+.2f}%"}, empty="—")
    st.dataframe(bw.style.map(color_returns, subset=["Average", "Median"]),
                 hide_index=True, width="stretch")

# --- Section C: call-by-call audit ---------------------------------------------------
st.subheader("Call-by-call audit")
rows = sorted(rows, key=lambda r: r["created_at"], reverse=True)  # table row i == rows[i]
audit = pd.DataFrame([{
    "Tweet date": pd.Timestamp(r["created_at"]).tz_convert(IST).tz_localize(None),
    **({"Handle": "@" + r["handle"]} if handle is None else {}),
    "Symbol": r["symbol"],
    "Entry date": r["entry_date"] or ("Pending" if r["entry_status"] == "pending" else "No price"),
    "Entry ₹": r["entry_price"],
    **{k: v for lb in LABELS for k, v in ((f"{lb} ₹", r[f"{lb}_price"]), (f"{lb} %", r[f"{lb}_return"]))},
    "Follow-ups": len(r["follow_ups"]),
    "Tweet": r["text"].replace("\n", " ")[:140],
} for r in rows])
pct_cols = [f"{lb} %" for lb in LABELS]
price_cols = ["Entry ₹"] + [f"{lb} ₹" for lb in LABELS]
csv_bytes = audit.to_csv(index=False).encode("utf-8")  # numbers, before formatting as text
audit = as_text(audit, {**{c: "₹{:,.2f}" for c in price_cols}, **{c: "{:+.2f}%" for c in pct_cols}})
event = st.dataframe(audit.style.map(color_returns, subset=pct_cols), hide_index=True,
                     width="stretch", on_select="rerun", selection_mode="single-row",
                     key=f"audit_{dataset}_{handle}_{days}_{bullish}_{'-'.join(map(str, hz_days))}",
                     column_config={
                         "Tweet date": st.column_config.DatetimeColumn(format="DD MMM YYYY, HH:mm",
                                                                       help="IST"),
                         "Tweet": st.column_config.TextColumn(width="large")})
st.caption("Pending: the horizon hasn't been reached yet (or that session's close isn't out yet). "
           "Select a row for the full tweet, follow-ups and the price path.")

d1, d2, _ = st.columns([1, 1, 3])
export = [{k: v for k, v in r.items()} for r in rows]
d1.download_button("⬇️ CSV", csv_bytes,
                   file_name="backtest_calls.csv", mime="text/csv", width="stretch")
d2.download_button("⬇️ JSON", json.dumps({k: v for k, v in res.items() if k != "calls"} | {"calls": export},
                                        indent=2, ensure_ascii=False, default=str).encode("utf-8"),
                   file_name="backtest.json", mime="application/json", width="stretch")

sel = event.selection.rows if event and event.selection else []
if sel:
    match = rows[sel[0]]
    tweet_date = pd.Timestamp(match["created_at"]).tz_convert(IST)
    with st.container(border=True):
        st.markdown(f"**{match['symbol']} · {match['company']}** — "
                    f"[@{match['handle']}]({match.get('url') or 'https://x.com/' + match['handle']}) · "
                    f"{tweet_date:%d %b %Y, %H:%M} IST")
        st.info(match["text"])
        for f in match["follow_ups"]:
            st.caption(f"Follow-up · {pd.Timestamp(f['created_at']).tz_convert(IST):%d %b %Y, %H:%M}")
            st.text(f["text"])
        if match["entry_date"]:
            closes = store.load_prices([match["symbol"]])[match["symbol"]]
            path = pd.DataFrame([{"Date": pd.Timestamp(d), "Close ₹": c} for d, c in closes.items()
                                 if d >= match["entry_date"]])
            marks = pd.DataFrame([{"Date": pd.Timestamp(match[f"{lb}_date"]), "Close ₹": match[f"{lb}_price"],
                                   "Horizon": lb, "Return": pct(match[f"{lb}_return"])}
                                  for lb in LABELS if match[f"{lb}_date"]]
                                 + [{"Date": pd.Timestamp(match["entry_date"]),
                                     "Close ₹": match["entry_price"], "Horizon": "Entry", "Return": ""}])
            line = alt.Chart(path).mark_line(color=MARK, strokeWidth=2).encode(
                x=alt.X("Date:T", title=None), y=alt.Y("Close ₹:Q", scale=alt.Scale(zero=False)),
                tooltip=[alt.Tooltip("Date:T"), alt.Tooltip("Close ₹:Q", format=",.2f")])
            pts = alt.Chart(marks).mark_point(color=MARK, filled=True, size=80,
                                              stroke="#ffffff", strokeWidth=2).encode(
                x="Date:T", y="Close ₹:Q",
                tooltip=["Horizon", alt.Tooltip("Date:T"), alt.Tooltip("Close ₹:Q", format=",.2f"), "Return"])
            labels = alt.Chart(marks).mark_text(dy=-12, color="#666666", fontSize=11).encode(
                x="Date:T", y="Close ₹:Q", text="Horizon")
            st.markdown("**Price since entry** (adjusted close) · points mark entry and each horizon")
            st.altair_chart((line + pts + labels).properties(height=260).configure_axis(gridColor=GRID),
                            use_container_width=True)

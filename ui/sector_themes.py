"""Sector and Themes: what the tracked X handles talk about. Reads stored data only.

The topics come from `python -m stocktracker.analysis.topics` (free); this page never
fetches tweets and calls no model."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import streamlit as st

from stocktracker import config, storage
from stocktracker.analysis import creator_type, sector_themes as agg

from ui import common

TOP = 15


@st.cache_data(show_spinner=False)
def load_tweets(version: tuple) -> list[dict]:
    """Board and analysis tweets, once each. `version` changes when either set changes."""
    return storage.get_storage().all_tweets()


store = storage.get_storage()
common.header("Sector and Themes",
              "Which sectors, industries and themes the tracked handles talk about. "
              "Sectors come from the stocks a tweet names; themes from keywords.")

built_at = store.topics_built_at()
if not built_at:
    st.info("No topics yet. Build them (free, no tweets fetched) with "
            "`python -m stocktracker.analysis.topics`.")
    st.stop()

handles = [h for h in store.list_handles(include_inactive=False) if h["creator_type"] or h["tweets"]]
f_days, f_type, f_handle = st.columns(3)
days = int(f_days.slider("Lookback days", 7, 365, 30, key="st_days"))
types = f_type.multiselect("Creator type", sorted({h["creator_type"] for h in handles if h["creator_type"]}),
                           format_func=creator_type.label, placeholder="All", key="st_types")
pool = [h["handle"] for h in handles if not types or h["creator_type"] in types]
chosen = f_handle.multiselect("Handle", pool, format_func=lambda h: "@" + h, placeholder="All",
                              key="st_handles")
active = set(chosen or pool)

since = config.iso(datetime.now(timezone.utc) - timedelta(days=days))
topics = [t for t in store.topics(since=since) if t["handle"] in active]
ids = {h["id"]: h["handle"] for h in handles}
tweets = [t for t in load_tweets((store.tweets_version(), store.backtest().tweets_version()))
          if t["created_at"] >= since and ids.get(t["handle_id"]) in active]
with_topic = {t["tweet_id"] for t in topics}

if not tweets:
    st.info("No stored tweets for this window and filters.")
    st.stop()

sectors = agg.summarise(agg.pick(topics, "sector"))
themes = agg.summarise(agg.pick(topics, "theme"))
k1, k2, k3, k4 = st.columns(4)
k1.metric("Tweets analysed", f"{len(tweets):,}", border=True)
k2.metric("With a sector or theme", f"{len(with_topic):,}", f"{len(with_topic) / len(tweets):.0%}",
          delta_color="off", border=True)
k3.metric("Top sector", sectors[0]["label"] if sectors else "—",
          f"{sectors[0]['tweets']} tweets" if sectors else None, delta_color="off", border=True)
k4.metric("Top theme", themes[0]["label"] if themes else "—",
          f"{themes[0]['tweets']} tweets" if themes else None, delta_color="off", border=True)

kind = st.segmented_control("View", agg.KINDS, default="sector", required=True,
                            format_func=agg.KIND_NAMES.get, key="st_kind")
rows = agg.pick(topics, kind)
summary = agg.summarise(rows)
if not summary:
    st.info(f"No {agg.KIND_NAMES[kind].lower()} found in this window.")
    st.stop()

with st.container(border=True):
    st.markdown(f"**Most discussed {agg.KIND_NAMES[kind].lower()}** · last {days} days")
    top = pd.DataFrame(summary[:TOP])[["label", "tweets"]]
    st.echarts_chart(
        {"tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
         "dataset": {"source": top},
         "grid": {"left": 8, "right": 24, "containLabel": True},
         "xAxis": {"type": "value", "name": "Tweets"},
         "yAxis": {"type": "category", "inverse": True},
         "series": [{"type": "bar", "encode": {"x": "tweets", "y": "label"}}]},
        height=60 + 24 * len(top),
        alt=f"Tweets per {kind}, {summary[0]['label']} the most discussed")

table = pd.DataFrame([{
    "Rank": i + 1, agg.KIND_NAMES[kind][:-1]: e["label"], "Tweets": e["tweets"],
    "Handles": e["handles"], "Stocks named": ", ".join(e["stocks"]) or "—",
    "Latest tweet": pd.Timestamp(e["latest"]).tz_convert(common.IST).tz_localize(None),
} for i, e in enumerate(summary)])
event = st.dataframe(
    table, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
    key=f"st_table_{kind}_{days}_{len(summary)}", placeholder="—",
    alt=f"{agg.KIND_NAMES[kind]} ranked by tweets and handles",
    column_config={"Rank": st.column_config.NumberColumn(width="small"),
                   "Handles": st.column_config.ProgressColumn(
                       format="%d", min_value=0, max_value=max(len(active), 1)),
                   "Latest tweet": st.column_config.DatetimeColumn(
                       format="DD MMM YYYY, HH:mm", help="IST")})
st.caption("Tick a row to see its weekly trend and tweets. A tweet counts once per label. "
           f"Topics built {common.ist(built_at)} IST. Keyword themes are approximate; "
           "tweets naming more than 8 stocks add no sector.")

picked = event.selection.rows if event and event.selection else []
if picked and picked[0] < len(summary):
    label = summary[picked[0]]["label"]
    st.subheader(label)
    trend = agg.weekly(rows, label)
    trend["week"] = trend["week"].astype(str)
    with st.container(border=True):
        st.markdown("**Tweets per week**")
        st.echarts_chart(
            {"tooltip": {"trigger": "axis"}, "dataset": {"source": trend},
             "xAxis": {"type": "category"}, "yAxis": {"minInterval": 1},
             "series": [{"type": "bar", "encode": {"x": "week", "y": "tweets"}}]},
            height=220, alt=f"Tweets per week mentioning {label}")
    wanted = {r["tweet_id"] for r in rows if r["label"] == label}
    own = [t for t in tweets if t["id"] in wanted][:25]
    st.markdown(f"**Latest tweets** (up to {len(own)} of {len(wanted)})")
    st.dataframe(pd.DataFrame([{
        "Date": pd.Timestamp(t["created_at"]).tz_convert(common.IST).tz_localize(None),
        "Handle": "@" + t["handle"], "Tweet": t["text"], "Link": t.get("url")} for t in own]),
        hide_index=True, width="stretch", placeholder="—", alt=f"Latest tweets about {label}",
        column_config={"Date": st.column_config.DatetimeColumn(format="DD MMM YYYY, HH:mm"),
                       "Tweet": st.column_config.TextColumn(width="large"),
                       "Link": st.column_config.LinkColumn(display_text="open")})

with st.expander("Who talks about what"):
    matrix = agg.by_handle(rows, [e["label"] for e in summary[:10]])
    st.dataframe(matrix, hide_index=True, width="stretch",
                 alt=f"Tweets per handle for the ten most discussed {agg.KIND_NAMES[kind].lower()}")

"""Sector and Themes: what the tracked X handles and YouTube channels talk about, for X,
YouTube or both. Reads stored data only.

The topics come from `python -m stocktracker.analysis.topics` (free); this page never
fetches tweets or videos and calls no model."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import streamlit as st

from stocktracker import config, storage
from stocktracker.analysis import creator_type, sector_themes as agg, topics as topic_build
from stocktracker.analysis.leaderboard import is_bullish

from ui import common

TOP = 15
X, YT, BOTH = agg.X, agg.YOUTUBE, "Both"
AUTHOR = {X: "Handle", YT: "Channel", BOTH: "Handle or channel"}
PLURAL = {X: "Handles", YT: "Channels", BOTH: "Handles and channels"}


@st.cache_data(show_spinner=False)
def load_tweets(version: tuple) -> list[dict]:
    """Board and analysis tweets, once each. `version` changes when either set changes."""
    return storage.get_storage().all_tweets()


@st.cache_data(show_spinner=False)
def load_videos(version: int) -> list[dict]:
    """Videos of the active channels, newest first. `version` changes with stored YouTube data."""
    return storage.get_storage().yt_videos()


@st.cache_data(show_spinner=False)
def bullish_videos(version: int) -> set[str]:
    """Ids of the videos whose words are dense with bullish cues (same rule as the topics)."""
    return {v["video_id"] for v in storage.get_storage().yt_texts()
            if topic_build.video_is_bullish(
                "\n".join(filter(None, (v["title"], v.get("description"), v.get("captions")))))}


store = storage.get_storage()
common.header("Sector and Themes",
              "Which sectors, industries and themes the tracked X handles and YouTube channels "
              "talk about. Sectors come from the stocks named; themes from keywords.")

source = st.radio("Source", agg.SOURCES, index=2, horizontal=True, key="st_source",
                  help="X: tweets of the tracked handles. YouTube: videos of the tracked "
                       "channels. Both: the two together.")
x_built, yt_built = store.topics_built_at(), store.video_topics_built_at()
use_x = source in (X, BOTH) and bool(x_built)
use_yt = source in (YT, BOTH) and bool(yt_built)
if not (use_x or use_yt):
    st.info("No topics yet for this source. Build them (free, nothing fetched) with "
            "`python -m stocktracker.analysis.topics`.")
    st.stop()
if source == BOTH and not (use_x and use_yt):
    st.caption(f"Only {X if use_x else YT} topics are built so far; "
               "run `python -m stocktracker.analysis.topics` for the other.")
source = BOTH if use_x and use_yt else (X if use_x else YT)
noun = agg.POST_NAMES[source]

# Everyone who could be shown: author name -> creator type.
x_handles = [h for h in store.list_handles(include_inactive=False)
             if h["creator_type"] or h["tweets"]] if use_x else []
channels = [c for c in store.yt_channels(include_inactive=False)
            if c["creator_type"] or c["videos"]] if use_yt else []
kinds = {"@" + h["handle"]: h["creator_type"] for h in x_handles}
kinds.update({(c["title"] or c["handle"]): c["creator_type"] for c in channels})

bullish = st.toggle("Bullish only", key="st_bullish",
                    help="Count only tweets with a bullish or actionable word (buy, target, breakout, "
                         "SL...) and videos where such words are frequent. A word match: negation "
                         "is not detected.")
# Every topic row of the chosen source(s); the period and filters below cut it down.
every = (agg.from_x(store.topics()) if use_x else []) + \
        (agg.from_youtube(store.video_topics()) if use_yt else [])
LAST = "Last N days"
f_period, f_days, f_type, f_author = st.columns(4)
period = f_period.selectbox("Period", [LAST, *agg.months(every)], key="st_period",
                            format_func=lambda p: p if p == LAST else
                            pd.Timestamp(p + "-01").strftime("%b %Y"),
                            help="The last N days, or one calendar month (IST).")
days = int(f_days.slider("Lookback days", 7, 365, 30, key="st_days", disabled=period != LAST))
types = f_type.multiselect("Creator type", sorted({t for t in kinds.values() if t}),
                           format_func=creator_type.label, placeholder="All", key="st_types")
pool = sorted((a for a, t in kinds.items() if not types or t in types), key=str.lower)
chosen = f_author.multiselect(AUTHOR[source], pool, placeholder="All", key="st_authors")
active = set(chosen or pool)

if period == LAST:
    since, until = config.iso(datetime.now(timezone.utc) - timedelta(days=days)), "9"
    when = f"last {days} days"
else:
    since, until = agg.month_window(period)
    when = pd.Timestamp(period + "-01").strftime("%B %Y")
scoped = [t for t in every if t["author"] in active and (t["bullish"] or not bullish)]
topics = [t for t in scoped if since <= t["created_at"] < until]

# Every post in the window that the filters allow (the base for "share with a topic").
posts: dict[str, dict] = {}
if use_x:
    names = {h["id"]: "@" + h["handle"] for h in x_handles}
    for t in load_tweets((store.tweets_version(), store.backtest().tweets_version())):
        if since <= t["created_at"] < until and names.get(t["handle_id"]) in active and (
                not bullish or is_bullish(t["text"])):
            posts["x:" + t["id"]] = {"source": X, "created_at": t["created_at"],
                                     "author": names[t["handle_id"]], "text": t["text"],
                                     "url": t.get("url")}
if use_yt:
    good = bullish_videos(store.yt_version()) if bullish else None
    for v in load_videos(store.yt_version()):
        if since <= v["published_at"] < until and v["channel"] in active and (
                good is None or v["video_id"] in good):
            posts["yt:" + v["video_id"]] = {"source": YT, "created_at": v["published_at"],
                                            "author": v["channel"], "text": v["title"],
                                            "url": v["url"]}
if not posts:
    st.info("No " + ("bullish " if bullish else "stored ") + "tweets or videos for this period and filters.")
    st.stop()

with_topic = {t["post_id"] for t in topics}
sectors = agg.summarise(agg.pick(topics, "sector"))
themes = agg.summarise(agg.pick(topics, "theme"))
k1, k2, k3, k4 = st.columns(4)
k1.metric(f"{'Bullish ' if bullish else ''}{noun} analysed".capitalize(), f"{len(posts):,}", border=True)
k2.metric("With a sector or theme", f"{len(with_topic):,}", f"{len(with_topic) / len(posts):.0%}",
          delta_color="off", border=True)
k3.metric("Top sector", sectors[0]["label"] if sectors else "—",
          f"{sectors[0]['posts']} {noun}" if sectors else None, delta_color="off", border=True)
k4.metric("Top theme", themes[0]["label"] if themes else "—",
          f"{themes[0]['posts']} {noun}" if themes else None, delta_color="off", border=True)

kind = st.segmented_control("View", agg.KINDS, default="sector", required=True,
                            format_func=agg.KIND_NAMES.get, key="st_kind")
rows = agg.pick(topics, kind)
summary = agg.summarise(rows)
if not summary:
    st.info(f"No {agg.KIND_NAMES[kind].lower()} found in this window.")
    st.stop()

with st.container(border=True):
    st.markdown(f"**Most discussed {agg.KIND_NAMES[kind].lower()}** · {when}")
    top = pd.DataFrame(summary[:TOP]).rename(columns={"x": X, "youtube": YT})
    if source == BOTH:
        series = [{"type": "bar", "name": name, "stack": "total", "encode": {"x": name, "y": "label"}}
                  for name in (X, YT)]
    else:
        series = [{"type": "bar", "encode": {"x": "posts", "y": "label"}}]
    st.echarts_chart(
        {"tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
         "legend": {"show": source == BOTH},
         "dataset": {"source": top[["label", "posts", X, YT]]},
         "grid": {"left": 8, "right": 24, "containLabel": True},
         "xAxis": {"type": "value", "name": noun.capitalize()},
         "yAxis": {"type": "category", "inverse": True},
         "series": series},
        height=60 + 24 * len(top) + (30 if source == BOTH else 0),
        alt=f"{noun.capitalize()} per {kind}, {summary[0]['label']} the most discussed")

split = {"X tweets": "x", "YouTube videos": "youtube"} if source == BOTH else {}
table = pd.DataFrame([{
    "Rank": i + 1, agg.KIND_NAMES[kind][:-1]: e["label"], noun.capitalize(): e["posts"],
    **{name: e[key] for name, key in split.items()},
    PLURAL[source]: e["authors"], "Stocks named": ", ".join(e["stocks"]) or "—",
    "Latest": pd.Timestamp(e["latest"]).tz_convert(common.IST).tz_localize(None),
} for i, e in enumerate(summary)])
event = st.dataframe(
    table, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
    key=f"st_table_{source}_{kind}_{period}_{days}_{len(summary)}", placeholder="—",
    alt=f"{agg.KIND_NAMES[kind]} ranked by {noun} and {PLURAL[source].lower()}",
    column_config={"Rank": st.column_config.NumberColumn(width="small"),
                   PLURAL[source]: st.column_config.ProgressColumn(
                       format="%d", min_value=0, max_value=max(len(active), 1)),
                   "Latest": st.column_config.DatetimeColumn(format="DD MMM YYYY, HH:mm", help="IST")})
built = " · ".join(f"{name} topics built {common.ist(at)} IST"
                   for name, at, on in ((X, x_built, use_x), (YT, yt_built, use_yt)) if on)
st.caption(f"Tick a row to see its weekly trend and latest {noun}. A tweet or video counts once "
           f"per label. {built}. Keyword themes are approximate: a tweet naming more than 8 "
           "stocks adds no sector; a video counts a stock only when it names it at least twice "
           "(English captions; Hindi script is not read).")

picked = event.selection.rows if event and event.selection else []
if picked and picked[0] < len(summary):
    label = summary[picked[0]]["label"]
    st.subheader(label)
    trend = agg.weekly(rows, label)
    trend["week"] = trend["week"].astype(str)
    shown = [X, YT] if source == BOTH else [source]
    with st.container(border=True):
        st.markdown(f"**{noun.capitalize()} per week**")
        st.echarts_chart(
            {"tooltip": {"trigger": "axis"}, "legend": {"show": source == BOTH},
             "dataset": {"source": trend}, "xAxis": {"type": "category"},
             "yAxis": {"minInterval": 1},
             "series": [{"type": "bar", "name": name, "stack": "total",
                         "encode": {"x": "week", "y": name}} for name in shown]},
            height=220, alt=f"{noun.capitalize()} per week mentioning {label}")
    wanted = {r["post_id"] for r in rows if r["label"] == label}
    own = sorted((posts[i] for i in wanted if i in posts), key=lambda p: p["created_at"],
                 reverse=True)[:25]
    st.markdown(f"**Latest {noun}** (up to {len(own)} of {len(wanted)})")
    st.dataframe(pd.DataFrame([{
        "Date": pd.Timestamp(p["created_at"]).tz_convert(common.IST).tz_localize(None),
        "Source": p["source"], AUTHOR[BOTH]: p["author"], "Text": p["text"], "Link": p["url"]}
        for p in own]),
        hide_index=True, width="stretch", placeholder="—", alt=f"Latest {noun} about {label}",
        column_config={"Date": st.column_config.DatetimeColumn(format="DD MMM YYYY, HH:mm"),
                       "Text": st.column_config.TextColumn(width="large"),
                       "Link": st.column_config.LinkColumn(display_text="open")})

with st.expander("Who talks about what"):
    matrix = agg.by_author(rows, [e["label"] for e in summary[:10]])
    st.dataframe(matrix.rename(columns={"Author": AUTHOR[source]}), hide_index=True, width="stretch",
                 alt=f"{noun.capitalize()} per {AUTHOR[source].lower()} for the ten most "
                     f"discussed {agg.KIND_NAMES[kind].lower()}")

with st.expander("Month by month"):
    shown = [e["label"] for e in agg.summarise(agg.pick(scoped, kind))[:10]]
    grid = agg.by_month(agg.pick(scoped, kind), shown)
    if grid.empty:
        st.caption("Nothing to show for these filters.")
    else:
        st.caption(f"The ten most discussed {agg.KIND_NAMES[kind].lower()} over all months, with "
                   f"{noun} per calendar month (IST). Follows the source, Bullish only and the "
                   "creator type / handle filters, not the period."
                   + (" YouTube covers only the videos fetched so far, so older months are X alone."
                      if source == BOTH else ""))
        st.dataframe(grid.rename(columns={"Label": agg.KIND_NAMES[kind][:-1]}), hide_index=True,
                     width="stretch", alt=f"{noun.capitalize()} per month for the ten most "
                                          f"discussed {agg.KIND_NAMES[kind].lower()}")
        months_ = [c for c in grid.columns if c != "Label"]
        st.echarts_chart(
            {"tooltip": {"trigger": "axis"}, "legend": {"type": "scroll", "top": 0},
             "xAxis": {"type": "category", "data": months_},
             "yAxis": {"type": "value", "minInterval": 1}, "grid": {"top": 40},
             "series": [{"type": "line", "name": r["Label"], "data": [int(r[m]) for m in months_]}
                        for _, r in grid.iterrows()]},
            height=280, alt=f"{noun.capitalize()} per month for the most discussed "
                            f"{agg.KIND_NAMES[kind].lower()}")

"""Indian Stock Mentions Tracker: Streamlit entry point and menu.

Run:  streamlit run app.py

Menu:
  Ideas    Master Board       stocks both X handles and YouTube channels looked at
           Master History     each Master Board stock since it became common, with returns
           XStock Board       stocks mentioned by approved handles (never fetches)
           YouTube Board      stocks looked at in the tracked channels' videos
           Sector and Themes  sectors, industries and themes X and YouTube talk about (X / YouTube / Both)
           Stock Analysis     one stock, opened from the board (not in the menu)
  Sources  XSource Analysis   onboard, review and approve handles; performance
           YouTube Videos     each video's summary, key points and stocks
  Data     Data Procurement   runs Apify only when you click a fetch button;
                              YouTube videos are fetched here too (free)
  Tables   Tweets, X Handles, YouTube Channels, Approval History, XFetch Runs,
           YouTube Fetch Runs, Stock Analyses, Prices (read-only)
"""
import streamlit as st

from stocktracker import storage

st.set_page_config(page_title="Stock Mentions Tracker", page_icon=":material/monitoring:", layout="wide")


@st.cache_resource(ttl=3600)
def drop_old_raw_files() -> None:
    """Raw Apify responses are kept for 7 days (also applied after every fetch)."""
    store = storage.get_storage()
    store.prune_raw()
    store.backtest().prune_raw()


drop_old_raw_files()


def page(path: str, title: str, icon: str, **kw):
    return st.Page(path, title=title, icon=f":material/{icon}:", **kw)


st.navigation({
    "Ideas": [page("ui/master_board.py", "Master Board", "hub", default=True),
              page("ui/master_history.py", "Master History", "history_edu"),
              page("ui/stock_board.py", "XStock Board", "leaderboard"),
              page("ui/youtube_board.py", "YouTube Board", "smart_display"),
              page("ui/sector_themes.py", "Sector and Themes", "category"),
              # Opened from a stock on the board, so it is not in the menu.
              page("ui/stock_analysis.py", "Stock Analysis", "analytics", visibility="hidden")],
    "Sources": [page("ui/source_analysis.py", "XSource Analysis", "person_search"),
                page("ui/youtube_videos.py", "YouTube Videos", "video_library")],
    "Data": [page("ui/data_procurement.py", "Data Procurement", "cloud_download")],
    "Tables": [
        page("ui/tables/tweets.py", "Tweets", "forum"),
        page("ui/tables/handles.py", "X Handles", "alternate_email"),
        page("ui/tables/youtube_channels.py", "YouTube Channels", "subscriptions"),
        page("ui/tables/approvals.py", "Approval History", "fact_check"),
        page("ui/tables/fetch_runs.py", "XFetch Runs", "history"),
        page("ui/tables/youtube_fetch_runs.py", "YouTube Fetch Runs", "history_toggle_off"),
        page("ui/tables/stock_analyses.py", "Stock Analyses", "analytics"),
        page("ui/tables/prices.py", "Prices", "currency_rupee"),
    ],
}, expanded=True).run()

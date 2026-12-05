"""Indian Stock Mentions Tracker: Streamlit entry point.

Run:  streamlit run app.py

Pages:
  Dashboard   (ui/dashboard.py)  - views stored data; never fetches
  Fetch data  (ui/fetch_page.py) - runs Apify only when you click "Run fetch"
  Backtest    (ui/backtest_page.py) - handle track records vs NSE prices (+ historical sync)
  Records     (ui/records.py)    - browse the SQLite tables (read-only)
"""
import streamlit as st

st.set_page_config(page_title="Indian Stock Mentions Tracker", page_icon="📈", layout="wide")

page = st.navigation([
    st.Page("ui/dashboard.py", title="Dashboard", icon="📈", default=True),
    st.Page("ui/fetch_page.py", title="Fetch data", icon="📥"),
    st.Page("ui/backtest_page.py", title="Backtest & Track Record", icon="🎯"),
    st.Page("ui/records.py", title="Records", icon="🗄️"),
])
page.run()

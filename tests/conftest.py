"""Shared test guard: no real keys, no Apify, no Yahoo Finance, no model calls."""
import pytest

from stocktracker.fetching import apify
from stocktracker.market import prices as market_prices
from stocktracker.stock_agent import fundamentals
from stocktracker.stock_agent.llm import claude_code
from stocktracker.youtube import source


@pytest.fixture(autouse=True)
def no_live_keys(monkeypatch):
    """Tests never use the developer's real .env settings and never reach the network."""
    for key in ("APIFY_TOKEN", "X_BEARER_TOKEN", "APIFY_ACTOR_ID", "APIFY_MAX_ITEMS",
                "APIFY_FETCH_THREAD_PARENTS", "APIFY_PLAN_ITEM_CAP",
                "HISTORY_LOOKBACK_DAYS", "HISTORY_MAX_TWEETS_PER_HANDLE", "BACKTEST_HORIZONS",
                "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANALYSIS_PROVIDER", "ANALYSIS_MODEL",
                "YOUTUBE_LOOKBACK_DAYS", "YOUTUBE_PAUSE_SCALE"):
        monkeypatch.delenv(key, raising=False)

    def no_apify(*a, **k):
        raise AssertionError("a test tried to create a real ApifyClient")

    def no_yahoo(*a, **k):
        raise AssertionError("a test tried to download prices from Yahoo Finance")
    def no_fundamentals(*a, **k):
        raise AssertionError("a test tried to download fundamentals from Yahoo Finance")
    monkeypatch.setattr(fundamentals, "download", no_fundamentals)

    def no_claude_code(*a, **k):
        raise AssertionError("a test tried to run the real claude command")
    monkeypatch.setattr(claude_code, "run_cli", no_claude_code)
    monkeypatch.setattr(claude_code, "find_cli", lambda: None)
    def no_youtube(*a, **k):
        raise AssertionError("a test tried to reach YouTube")
    monkeypatch.setattr(source, "_youtube_dl", no_youtube)
    monkeypatch.setattr(apify, "ApifyClient", no_apify)
    monkeypatch.setattr(market_prices, "download_closes", no_yahoo)

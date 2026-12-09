"""Shared test guard: no real keys, no Apify, no Yahoo Finance."""
import pytest

from stocktracker.fetching import apify
from stocktracker.market import prices as market_prices


@pytest.fixture(autouse=True)
def no_live_keys(monkeypatch):
    """Tests never use the developer's real .env settings and never reach the network."""
    for key in ("APIFY_TOKEN", "X_BEARER_TOKEN", "APIFY_ACTOR_ID", "APIFY_MAX_ITEMS",
                "APIFY_FETCH_THREAD_PARENTS", "APIFY_PLAN_ITEM_CAP",
                "HISTORY_LOOKBACK_DAYS", "HISTORY_MAX_TWEETS_PER_HANDLE", "BACKTEST_HORIZONS"):
        monkeypatch.delenv(key, raising=False)

    def no_apify(*a, **k):
        raise AssertionError("a test tried to create a real ApifyClient")

    def no_yahoo(*a, **k):
        raise AssertionError("a test tried to download prices from Yahoo Finance")
    monkeypatch.setattr(apify, "ApifyClient", no_apify)
    monkeypatch.setattr(market_prices, "download_closes", no_yahoo)

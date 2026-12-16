"""Sector and Themes numbers."""
from stocktracker.analysis import sector_themes as st_


def row(tweet, handle, label, day="2026-12-01", kind="sector", symbol=None):
    return {"tweet_id": tweet, "handle": handle, "label": label, "kind": kind,
            "created_at": f"{day}T05:00:00+00:00", "symbol": symbol, "via": "symbol"}


ROWS = [row("1", "A", "Energy", symbol="ONGC"), row("1", "A", "Energy", symbol="IOC"),
        row("2", "B", "Energy", "2026-12-09", symbol="ONGC"), row("3", "B", "Utilities"),
        row("4", "A", "Theme X", kind="theme")]


def test_pick_filters_kind_and_handles():
    assert {r["label"] for r in st_.pick(ROWS, "sector")} == {"Energy", "Utilities"}
    assert st_.pick(ROWS, "sector", {"A"}) == [r for r in ROWS if r["handle"] == "A" and r["kind"] == "sector"]
    assert st_.pick(ROWS, "sector", set()) == []


def test_summarise_counts_unique_tweets_and_handles():
    top = st_.summarise(st_.pick(ROWS, "sector"))
    assert top[0] == {"label": "Energy", "tweets": 2, "handles": 2,
                      "stocks": ["ONGC", "IOC"], "latest": "2026-12-09T05:00:00+00:00"}
    assert top[1]["label"] == "Utilities"


def test_weekly_fills_empty_weeks():
    w = st_.weekly(ROWS, "Energy")
    assert list(w["tweets"]) == [1, 1] and len(w) == 2
    assert st_.weekly(ROWS, "nothing").empty


def test_by_handle_matrix():
    m = st_.by_handle(ROWS, ["Energy", "Utilities"])
    assert m.set_index("Handle").loc["@A", "Energy"] == 1
    assert m.set_index("Handle").loc["@B", "Energy"] == 1 and m.set_index("Handle").loc["@B", "Utilities"] == 1

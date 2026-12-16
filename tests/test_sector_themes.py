"""Sector and Themes numbers, for X, YouTube and both together."""
from stocktracker.analysis import sector_themes as st_


def row(post, author, label, day="2026-12-01", kind="sector", symbol=None, source="X"):
    return {"post_id": post, "author": author, "label": label, "kind": kind, "source": source,
            "created_at": f"{day}T05:00:00+00:00", "symbol": symbol}


ROWS = [row("x:1", "@A", "Energy", symbol="ONGC"), row("x:1", "@A", "Energy", symbol="IOC"),
        row("x:2", "@B", "Energy", "2026-12-09", symbol="ONGC"), row("x:3", "@B", "Utilities"),
        row("x:4", "@A", "Theme X", kind="theme"),
        row("yt:1", "Chan", "Energy", "2026-12-10", symbol="ONGC", source="YouTube"),
        row("yt:1", "Chan", "Utilities", "2026-12-10", source="YouTube")]


def test_pick_filters_kind_and_authors():
    assert {r["label"] for r in st_.pick(ROWS, "sector")} == {"Energy", "Utilities"}
    assert st_.pick(ROWS, "sector", {"@A"}) == [r for r in ROWS if r["author"] == "@A" and r["kind"] == "sector"]
    assert st_.pick(ROWS, "sector", set()) == []


def test_summarise_counts_unique_posts_authors_and_sources():
    top = st_.summarise(st_.pick(ROWS, "sector"))
    assert top[0] == {"label": "Energy", "posts": 3, "x": 2, "youtube": 1, "authors": 3,
                      "stocks": ["ONGC", "IOC"], "latest": "2026-12-10T05:00:00+00:00"}
    assert top[1]["label"] == "Utilities" and top[1]["posts"] == 2


def test_one_source_alone():
    only_x = [r for r in ROWS if r["source"] == "X"]
    assert st_.summarise(st_.pick(only_x, "sector"))[0]["youtube"] == 0


def test_weekly_fills_empty_weeks_and_splits_sources():
    w = st_.weekly(ROWS, "Energy")
    assert list(w["X"]) == [1, 1] and list(w["YouTube"]) == [0, 1] and len(w) == 2
    assert st_.weekly(ROWS, "nothing").empty


def test_by_author_matrix():
    m = st_.by_author(ROWS, ["Energy", "Utilities"]).set_index("Author")
    assert m.loc["@A", "Energy"] == 1
    assert m.loc["@B", "Energy"] == 1 and m.loc["@B", "Utilities"] == 1
    assert m.loc["Chan", "Energy"] == 1


def test_rows_from_both_sources_share_a_shape():
    x = st_.from_x([{"tweet_id": "9", "handle": "A", "created_at": "2026-12-01T00:00:00+00:00",
                     "kind": "theme", "label": "Defence", "symbol": None, "bullish": 0}])
    y = st_.from_youtube([{"video_id": "v", "channel": "Chan", "published_at": "2026-12-01T00:00:00+00:00",
                           "kind": "theme", "label": "Defence", "symbol": None, "bullish": 1}])
    assert x[0].keys() == y[0].keys() and x[0]["bullish"] is False
    assert x[0]["author"] == "@A" and y[0]["author"] == "Chan"
    assert x[0]["post_id"] != y[0]["post_id"]


def test_months_are_ist_and_newest_first():
    rows = [row("1", "@A", "E", "2026-11-30"),            # 05:00 UTC: still 30 Nov in IST
            {**row("2", "@A", "E"), "created_at": "2026-11-30T20:00:00+00:00"},   # 1 Dec IST
            row("3", "@A", "E", "2026-10-02")]
    assert st_.months(rows) == ["2026-12", "2026-11", "2026-10"]
    assert st_.months([]) == []


def test_month_window_follows_ist():
    assert st_.month_window("2026-11") == ("2026-10-31T18:30:00+00:00", "2026-11-30T18:30:00+00:00")
    assert st_.month_window("2026-12")[1] == "2026-12-31T18:30:00+00:00"


def test_by_month_counts_unique_posts_per_label():
    rows = [row("x:1", "@A", "Energy", "2026-11-05"), row("x:1", "@A", "Energy", "2026-11-05"),
            row("x:2", "@A", "Energy", "2026-12-05"), row("x:3", "@B", "Metals", "2026-12-06")]
    grid = st_.by_month(rows, ["Energy", "Metals"]).set_index("Label")
    assert list(grid.columns) == ["2026-11", "2026-12"]
    assert grid.loc["Energy"].tolist() == [1, 1] and grid.loc["Metals"].tolist() == [0, 1]
    assert st_.by_month(rows, ["nothing"]).empty

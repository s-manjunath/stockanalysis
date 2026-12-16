"""Themes and buzz for board stocks."""
from stocktracker.analysis import stock_topics as stt


def topic(post, kind, label, author="@A", day="2026-12-01", source="X"):
    return {"post_id": post, "author": author, "source": source, "kind": kind, "label": label,
            "created_at": f"{day}T05:00:00+00:00", "symbol": None, "bullish": False}


TOPICS = [
    topic("x:1", "theme", "Defence"), topic("x:1", "sector", "Industrials"),
    topic("x:2", "theme", "Defence"), topic("x:2", "sector", "Industrials"),
    topic("x:3", "theme", "Banking"), topic("x:3", "sector", "Financial Services"),
    topic("x:4", "theme", "Results / earnings"),
    topic("yt:v", "theme", "Defence", source="YouTube"), topic("yt:v", "sector", "Industrials", source="YouTube"),
]


def row(symbol, sector, posts=(), videos=()):
    return {"symbol": symbol, "sector": sector,
            "posts": [{"id": i, **({"thread_parts": [{"id": p} for p in parts]} if parts else {})}
                      for i, *parts in posts],
            "videos": [{"video_id": v} for v in videos]}


def test_post_ids_include_thread_parts_and_videos():
    r = row("HAL", "Industrials", posts=[("1", "9", "10")], videos=["v"])
    assert stt.post_ids(r) == ["x:1", "x:9", "x:10", "yt:v"]


def test_annotate_themes_and_buzz():
    rows = [row("HAL", "Industrials", posts=[("1",), ("3",)], videos=["v"]),
            row("SBIN", "Financial Services", posts=[("3",)]),
            row("NONE", None, posts=[("99",)])]
    hal, sbin, none = stt.annotate(rows, TOPICS)
    assert hal["themes"] == ["Defence", "Banking"]          # hottest first
    assert hal["sector_buzz"] == 3 and hal["sector_rank"] == 1
    assert hal["theme_buzz"] == 3 and hal["theme_rank"] == 1
    assert sbin["themes"] == ["Banking"] and sbin["sector_rank"] == 2
    assert none["themes"] == [] and none["sector_buzz"] is None and none["theme_buzz"] is None


def test_filters():
    rows = stt.annotate([row("HAL", "Industrials", posts=[("1",)]),
                         row("SBIN", "Financial Services", posts=[("3",)]),
                         row("X", "Utilities", posts=[("4",)])], TOPICS)
    by = {r["symbol"]: r for r in rows}
    assert stt.keep(by["HAL"], ["Defence"], None, None)
    assert not stt.keep(by["SBIN"], ["Defence"], None, None)
    assert stt.keep(by["SBIN"], [], None, None)                       # nothing picked: all
    assert stt.keep(by["HAL"], [], 1, None) and not stt.keep(by["SBIN"], [], 1, None)
    assert not stt.keep(by["X"], [], 3, None)                         # sector without buzz
    assert stt.keep(by["SBIN"], [], None, 3)
    assert stt.shown(by["HAL"]) == "Defence"

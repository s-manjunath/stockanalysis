"""Theme and buzz figures for the stocks on the boards. Pure functions over stored topic rows.

For one stock in a window:
  themes        the themes of the tweets / videos that name it, most discussed theme first
  sector_buzz   unique posts (tweets and/or videos) discussing its sector
  theme_buzz    the same for its hottest theme
Ranks (1 = the most discussed) let the pages offer "Top 3 / 5 / 10" filters.
"""
from __future__ import annotations

from collections import defaultdict

from stocktracker.analysis import sector_themes as agg

TOPS = (3, 5, 10)
SHOWN_THEMES = 3


def post_themes(topics: list[dict]) -> dict[str, list[str]]:
    """{post_id: [theme, ...]} from rows in the common shape (`sector_themes.from_x` / `from_youtube`)."""
    out: dict[str, set[str]] = defaultdict(set)
    for t in topics:
        if t["kind"] == "theme":
            out[t["post_id"]].add(t["label"])
    return {k: sorted(v) for k, v in out.items()}


def post_ids(row: dict) -> list[str]:
    """Common-shape ids of the tweets and videos behind a board row: every tweet of every
    post (thread parts included) and every video."""
    ids = []
    for post in row.get("posts", []):
        ids.append("x:" + post["id"])
        ids.extend("x:" + part["id"] for part in post.get("thread_parts", []))
    ids.extend("yt:" + v["video_id"] for v in row.get("videos", []))
    return ids


def annotate(rows: list[dict], topics: list[dict]) -> list[dict]:
    """Add themes, sector_buzz, sector_rank, theme_buzz and theme_rank to each row (a new dict).

    `topics` are the window's rows in the common shape. Rows keep their order."""
    sectors = agg.summarise(agg.pick(topics, "sector"))
    themes = agg.summarise(agg.pick(topics, "theme"))
    sector_of = {e["label"]: (e["posts"], i) for i, e in enumerate(sectors, start=1)}
    theme_of = {e["label"]: (e["posts"], i) for i, e in enumerate(themes, start=1)}
    by_post = post_themes(topics)
    out = []
    for r in rows:
        mine = {t for pid in post_ids(r) for t in by_post.get(pid, [])}
        ordered = sorted(mine, key=lambda t: (theme_of.get(t, (0, 10 ** 9))[1], t))
        buzz, rank = sector_of.get(r.get("sector"), (None, None))
        top_theme = theme_of.get(ordered[0]) if ordered else None
        out.append({**r, "themes": ordered, "sector_buzz": buzz, "sector_rank": rank,
                    "theme_buzz": top_theme[0] if top_theme else None,
                    "theme_rank": top_theme[1] if top_theme else None,
                    "theme_ranks": [theme_of[t][1] for t in ordered if t in theme_of]})
    return out


def keep(row: dict, themes: list[str], hot_sector: int | None, hot_theme: int | None) -> bool:
    """Does the annotated row pass the Theme / Hot sector / Hot theme filters?
    Nothing picked (empty list / None) keeps everything."""
    if themes and not set(themes) & set(row["themes"]):
        return False
    if hot_sector and not (row["sector_rank"] and row["sector_rank"] <= hot_sector):
        return False
    if hot_theme and not any(rank <= hot_theme for rank in row["theme_ranks"]):
        return False
    return True


def shown(row: dict) -> str:
    """The Themes cell: up to SHOWN_THEMES themes."""
    return ", ".join(row["themes"][:SHOWN_THEMES])

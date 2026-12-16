"""Which sectors, industries and themes do the tweets and videos talk about? Free; no model,
no network.

For every stored tweet (board and analysis tweets, each id once):
  - each NSE stock it names adds that stock's sector and industry (data/nse_symbols.json);
  - each theme keyword in analysis/themes.py adds a theme.
For every video of an active YouTube channel, the same over its title, description and
captions; because that text is long, a stock counts only when named at least twice, and only
the most named stocks are used.

The results are rebuilt in full into `tweet_topics` and `yt_video_topics`:

    python -m stocktracker.analysis.topics [--source x|youtube|all] [--dry-run]
"""
from __future__ import annotations

import argparse
from collections import Counter

from stocktracker.analysis.leaderboard import BULLISH_RE, is_bullish
from stocktracker.analysis.themes import find_themes
from stocktracker.market.symbols import SymbolMatcher, load_symbols


MAX_STOCKS = 8     # a tweet naming more stocks than this adds no sector or industry
VIDEO_MIN_NAMED = 2   # a video must name a stock this many times for it to count
VIDEO_THEME_HITS = 3  # a video must match a theme's keywords this many times
VIDEO_BULLISH_HITS = 5      # bullish / actionable words a video needs ...
VIDEO_BULLISH_DENSITY = 4.0  # ... and at least this many per 1000 words
CHUNK = 400           # characters per piece when counting how often a video names a stock


def _rows(named: list[str], text: str, symbols: dict, theme_hits: int = 1) -> list[tuple]:
    found: dict[tuple, tuple] = {}
    for symbol in named:
        info = symbols.get(symbol, {})
        for kind in ("sector", "industry"):
            if label := (info.get(kind) or "").strip():
                found.setdefault((kind, label), (kind, label, "symbol", symbol))
    for label in find_themes(text, theme_hits):
        found.setdefault(("theme", label), ("theme", label, "keyword", None))
    return list(found.values())


def video_is_bullish(text: str) -> bool:
    """A long text is bullish when the Stock Board's bullish words are frequent in it."""
    hits = len(BULLISH_RE.findall(text))
    return hits >= VIDEO_BULLISH_HITS and hits / max(len(text.split()), 1) * 1000 >= VIDEO_BULLISH_DENSITY


def topics_for(text: str, matcher: SymbolMatcher, symbols: dict) -> list[tuple]:
    """(kind, label, via, symbol) rows for one tweet, each (kind, label) once."""
    named = sorted(matcher.extract(text))
    if len(named) > MAX_STOCKS:          # a gainers / holdings list says nothing about one sector
        named = []
    return _rows(named, text, symbols)


def _chunks(text: str, size: int = CHUNK) -> list[str]:
    """Pieces of about `size` characters, cut at spaces (a name is never split in two)."""
    out, start = [], 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text) and (cut := text.rfind(" ", start, end)) > start:
            end = cut
        out.append(text[start:end])
        start = end
    return out


def named_often(text: str, matcher: SymbolMatcher) -> list[str]:
    """The stocks a long text names in at least VIDEO_MIN_NAMED places, most first (top 8).

    The matcher reports a stock once per text, so the text is cut into short pieces and the
    pieces that name the stock are counted."""
    counts: Counter = Counter()
    for piece in _chunks(text):
        counts.update(matcher.extract(piece))
    top = [(n, s) for s, n in counts.items() if n >= VIDEO_MIN_NAMED]
    return [s for _, s in sorted(top, key=lambda ns: (-ns[0], ns[1]))[:MAX_STOCKS]]


def video_topics_for(text: str, matcher: SymbolMatcher, symbols: dict) -> list[tuple]:
    """(kind, label, via, symbol) rows for one video's words, each (kind, label) once."""
    return _rows(named_often(text, matcher), text, symbols, VIDEO_THEME_HITS)


def build(tweets: list[dict], symbols: dict) -> list[dict]:
    matcher = SymbolMatcher(symbols)
    rows = []
    for t in tweets:
        bullish = is_bullish(t["text"])
        for kind, label, via, symbol in topics_for(t["text"], matcher, symbols):
            rows.append({"tweet_id": t["id"], "handle_id": t["handle_id"],
                         "created_at": t["created_at"], "kind": kind, "label": label,
                         "via": via, "symbol": symbol, "bullish": int(bullish)})
    return rows


def build_videos(videos: list[dict], symbols: dict) -> list[dict]:
    """Topic rows for videos (`store.yt_texts()`): title, description and captions together."""
    matcher = SymbolMatcher(symbols)
    rows = []
    for v in videos:
        text = "\n".join(filter(None, (v["title"], v.get("description"), v.get("captions"))))
        bullish = video_is_bullish(text)
        for kind, label, via, symbol in video_topics_for(text, matcher, symbols):
            rows.append({"video_id": v["video_id"], "channel_ref": v["channel_ref"],
                         "published_at": v["published_at"], "kind": kind, "label": label,
                         "via": via, "symbol": symbol, "bullish": int(bullish)})
    return rows


def _show(rows: list[dict], items: int, noun: str, id_key: str) -> None:
    print(f"{items} {noun} -> {len(rows)} topic rows "
          f"({len({r[id_key] for r in rows})} with at least one topic)")
    for kind in ("sector", "industry", "theme"):
        counts = Counter(r["label"] for r in rows if r["kind"] == kind)
        print(f"\nTop {kind}s:")
        for label, n in counts.most_common(10):
            print(f"  {n:>5}  {label}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--source", choices=("x", "youtube", "all"), default="all",
                        help="what to build topics for (default: all)")
    parser.add_argument("--dry-run", action="store_true", help="print the result; store nothing")
    args = parser.parse_args()
    from stocktracker import storage
    store = storage.get_storage()
    symbols = load_symbols()
    if args.source in ("x", "all"):
        tweets = store.all_tweets()
        rows = build(tweets, symbols)
        print("X")
        _show(rows, len(tweets), "tweets", "tweet_id")
        if not args.dry_run:
            store.replace_topics(rows)
            print(f"\nStored {len(rows)} X topic rows.")
    if args.source in ("youtube", "all"):
        videos = store.yt_texts()
        rows = build_videos(videos, symbols)
        print("\nYouTube")
        _show(rows, len(videos), "videos", "video_id")
        if not args.dry_run:
            store.replace_video_topics(rows)
            print(f"\nStored {len(rows)} YouTube topic rows.")
    if args.dry_run:
        print("\nDry run: nothing stored.")


if __name__ == "__main__":
    main()

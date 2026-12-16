"""Which sectors, industries and themes do the tweets talk about? Free; no model, no network.

For every stored tweet (board and analysis tweets, each id once):
  - each NSE stock it names adds that stock's sector and industry (data/nse_symbols.json);
  - each theme keyword in analysis/themes.py adds a theme.

The result is rebuilt in full into `tweet_topics`:

    python -m stocktracker.analysis.topics [--dry-run]
"""
from __future__ import annotations

import argparse
from collections import Counter

from stocktracker.analysis.themes import find_themes
from stocktracker.market.symbols import SymbolMatcher, load_symbols


MAX_STOCKS = 8     # a tweet naming more stocks than this adds no sector or industry


def topics_for(text: str, matcher: SymbolMatcher, symbols: dict) -> list[tuple]:
    """(kind, label, via, symbol) rows for one tweet, each (kind, label) once."""
    found: dict[tuple, tuple] = {}
    named = sorted(matcher.extract(text))
    if len(named) > MAX_STOCKS:          # a gainers / holdings list says nothing about one sector
        named = []
    for symbol in named:
        info = symbols.get(symbol, {})
        for kind in ("sector", "industry"):
            if label := (info.get(kind) or "").strip():
                found.setdefault((kind, label), (kind, label, "symbol", symbol))
    for label in find_themes(text):
        found.setdefault(("theme", label), ("theme", label, "keyword", None))
    return list(found.values())


def build(tweets: list[dict], symbols: dict) -> list[dict]:
    matcher = SymbolMatcher(symbols)
    rows = []
    for t in tweets:
        for kind, label, via, symbol in topics_for(t["text"], matcher, symbols):
            rows.append({"tweet_id": t["id"], "handle_id": t["handle_id"],
                         "created_at": t["created_at"], "kind": kind, "label": label,
                         "via": via, "symbol": symbol})
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="print the result; store nothing")
    args = parser.parse_args()
    from stocktracker import storage
    store = storage.get_storage()
    tweets = store.all_tweets()
    rows = build(tweets, load_symbols())
    print(f"{len(tweets)} tweets -> {len(rows)} topic rows "
          f"({len({r['tweet_id'] for r in rows})} tweets with at least one topic)")
    for kind in ("sector", "industry", "theme"):
        counts = Counter(r["label"] for r in rows if r["kind"] == kind)
        print(f"\nTop {kind}s:")
        for label, n in counts.most_common(10):
            print(f"  {n:>5}  {label}")
    if args.dry_run:
        print("\nDry run: nothing stored.")
    else:
        store.replace_topics(rows)
        print(f"\nStored {len(rows)} topic rows.")


if __name__ == "__main__":
    main()

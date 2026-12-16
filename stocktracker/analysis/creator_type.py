"""What kind of creator is a handle? Worked out from its stored tweets with cue words.

Free and repeatable: no model, no network. Each tweet is checked against every cue
family; a family's score is the share of the handle's tweets that match it. The
highest score names the type, if it is clear enough.

    python -m stocktracker.analysis.creator_type [--dry-run]
"""
from __future__ import annotations

import argparse
import re
from collections import defaultdict

# family -> (label shown in the app, cue pattern)
FAMILIES: dict[str, tuple[str, re.Pattern]] = {
    "momentum_swing": ("Momentum / swing trader", re.compile(
        r"breakout|breakdown|\bswing\b|momentum|\bvolume\b|\bsl\b|stop ?loss|\btargets?\b|\bcmp\b|"
        r"52 ?w|all[- ]time high|\bath\b|positional|buy (above|near|around|on dips?)|\bretest",
        re.I)),
    "intraday_options": ("Intraday / options trader", re.compile(
        r"intraday|nifty|bank ?nifty|\bfinnifty\b|\bce\b|\bpe\b|\bstrikes?\b|expiry|"
        r"\boptions?\b|\bfutures?\b|\bscalp|\bgap ?(up|down)|\bvix\b", re.I)),
    "long_term": ("Long-term investor", re.compile(
        r"long[- ]?term|\bsip\b|compounder|multi-?bagger|accumulate|wealth|buy (and|&) hold|"
        r"\b\d+ ?(year|yr)s?\b|dividend|\bmoat\b|fundamentals?|portfolio|\bcagr\b|"
        r"undervalued|valuation", re.I)),
    "educator": ("Educator", re.compile(
        r"\blearn|lesson|\bthread\b|how to|mistakes?|\brules?\b|beginners?|explained|"
        r"understand|psychology|discipline|\btips?\b|\bwhy\b|\bhere'?s (how|what)", re.I)),
    "news_macro": ("News / macro commentator", re.compile(
        r"\bresults?\b|\bq[1-4]\b|order (win|book)|\brbi\b|\bfii\b|\bdii\b|\bfpi\b|budget|\bgdp\b|"
        r"inflation|earnings|\bipo\b|policy|\bsebi\b|rate (cut|hike)|crude|\bfed\b", re.I)),
}
LABELS = {k: v[0] for k, v in FAMILIES.items()}
LABELS.update({"mixed": "Mixed", "unclear": "Unclear", "too_few": "Too few tweets"})

MIN_TWEETS = 10        # fewer tweets than this: no judgement
MIN_SHARE = 0.05       # the top family must match at least this share of tweets
MIXED_RATIO = 0.8      # runner-up within this fraction of the top: "Mixed"
FULL_SAMPLE = 100      # confidence reaches its maximum at this many tweets


def label(creator_type: str | None) -> str:
    return LABELS.get(creator_type or "", "Not analysed")


def classify(texts: list[str]) -> dict:
    """{creator_type, confidence, scores, tweets} for one handle's tweet texts."""
    n = len(texts)
    hits = defaultdict(int)
    for text in texts:
        for name, (_, pattern) in FAMILIES.items():
            if pattern.search(text):
                hits[name] += 1
    scores = {name: round(hits[name] / n, 3) if n else 0.0 for name in FAMILIES}
    if n < MIN_TWEETS:
        return {"creator_type": "too_few", "confidence": 0.0, "scores": scores, "tweets": n}
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    (top, top_share), (_, second_share) = ranked[0], ranked[1]
    if top_share < MIN_SHARE:
        kind = "unclear"
    elif second_share >= MIXED_RATIO * top_share:
        kind = "mixed"
    else:
        kind = top
    margin = (top_share - second_share) / top_share if top_share else 0.0
    confidence = round(margin * min(1.0, n / FULL_SAMPLE), 2) if kind not in ("unclear",) else 0.0
    return {"creator_type": kind, "confidence": confidence, "scores": scores, "tweets": n}


def analyse_handles(store) -> dict[int, dict]:
    """Creator type per handle id, from every stored tweet (board and analysis, once each)."""
    texts: dict[int, list[str]] = defaultdict(list)
    for t in store.all_tweets():
        texts[t["handle_id"]].append(t["text"])
    return {h["id"]: {**classify(texts.get(h["id"], [])), "handle": h["handle"]}
            for h in store.list_handles(include_inactive=False)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="print the result; store nothing")
    args = parser.parse_args()
    from stocktracker import storage
    store = storage.get_storage()
    results = analyse_handles(store)
    for r in sorted(results.values(), key=lambda r: r["handle"].lower()):
        top = ", ".join(f"{k} {v:.0%}" for k, v in sorted(r["scores"].items(), key=lambda kv: -kv[1])[:3])
        print(f"@{r['handle']:<22} {label(r['creator_type']):<26} conf {r['confidence']:.2f}  "
              f"({r['tweets']} tweets: {top})")
    if args.dry_run:
        print("Dry run: nothing stored.")
    else:
        store.set_creator_types(results)
        print(f"Stored creator type for {len(results)} handles.")


if __name__ == "__main__":
    main()

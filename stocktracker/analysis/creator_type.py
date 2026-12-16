"""What kind of creator is a handle or channel? Worked out from its stored tweets (or video
titles, descriptions and captions) with cue words.

Free and repeatable: no model, no network. Each tweet is checked against every cue
family; a family's score is the share of the handle's tweets that match it. The
highest score names the type, if it is clear enough.

    python -m stocktracker.analysis.creator_type [--source x|youtube|all] [--dry-run]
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
LABELS.update({"mixed": "Mixed", "unclear": "Unclear", "too_few": "Too few posts"})

MIN_TWEETS = 10        # fewer tweets than this: no judgement
MIN_SHARE = 0.05       # the top family must match at least this share of tweets
MIXED_RATIO = 0.8      # runner-up within this fraction of the top: "Mixed"
FULL_SAMPLE = 100      # confidence reaches its maximum at this many tweets

# YouTube: a video's words (title, description, captions) are long, so a stray cue word means
# little. A video matches a family when its cues are dense (hits per 1000 words) and at least
# a few; a channel is judged on the share of its videos that match.
MIN_VIDEOS = 3         # fewer videos than this: no judgement
VIDEO_MIN_HITS = 3     # cue hits for a video to match a family
VIDEO_MIN_DENSITY = 3.0   # ... and at least this many per 1000 words
VIDEO_MIN_SHARE = 0.15
VIDEO_FULL_SAMPLE = 30


def label(creator_type: str | None) -> str:
    return LABELS.get(creator_type or "", "Not analysed")


def decide(scores: dict[str, float], n: int, minimum: int, min_share: float,
           full_sample: int) -> tuple[str, float]:
    """(creator_type, confidence) from the share of posts matching each family."""
    if n < minimum:
        return "too_few", 0.0
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    (top, top_share), (_, second_share) = ranked[0], ranked[1]
    if top_share < min_share:
        return "unclear", 0.0
    kind = "mixed" if second_share >= MIXED_RATIO * top_share else top
    margin = (top_share - second_share) / top_share
    return kind, round(margin * min(1.0, n / full_sample), 2)


def classify(texts: list[str]) -> dict:
    """{creator_type, confidence, scores, tweets} for one handle's tweet texts."""
    n = len(texts)
    hits = defaultdict(int)
    for text in texts:
        for name, (_, pattern) in FAMILIES.items():
            if pattern.search(text):
                hits[name] += 1
    scores = {name: round(hits[name] / n, 3) if n else 0.0 for name in FAMILIES}
    kind, confidence = decide(scores, n, MIN_TWEETS, MIN_SHARE, FULL_SAMPLE)
    return {"creator_type": kind, "confidence": confidence, "scores": scores, "tweets": n}


def classify_videos(texts: list[str]) -> dict:
    """{creator_type, confidence, scores, videos} for one channel's video texts."""
    n = len(texts)
    hits = defaultdict(int)
    for text in texts:
        words = max(len(text.split()), 1)
        for name, (_, pattern) in FAMILIES.items():
            found = len(pattern.findall(text))
            if found >= VIDEO_MIN_HITS and found / words * 1000 >= VIDEO_MIN_DENSITY:
                hits[name] += 1
    scores = {name: round(hits[name] / n, 3) if n else 0.0 for name in FAMILIES}
    kind, confidence = decide(scores, n, MIN_VIDEOS, VIDEO_MIN_SHARE, VIDEO_FULL_SAMPLE)
    return {"creator_type": kind, "confidence": confidence, "scores": scores, "videos": n}


def analyse_handles(store) -> dict[int, dict]:
    """Creator type per handle id, from every stored tweet (board and analysis, once each)."""
    texts: dict[int, list[str]] = defaultdict(list)
    for t in store.all_tweets():
        texts[t["handle_id"]].append(t["text"])
    return {h["id"]: {**classify(texts.get(h["id"], [])), "handle": h["handle"]}
            for h in store.list_handles(include_inactive=False)}


def video_text(video: dict) -> str:
    """Everything a video says: title, description and captions."""
    return " ".join(filter(None, (video["title"], video.get("description"), video.get("captions"))))


def analyse_channels(store) -> dict[int, dict]:
    """Creator type per active YouTube channel id, from every stored video."""
    texts: dict[int, list[str]] = defaultdict(list)
    for v in store.yt_texts():
        texts[v["channel_ref"]].append(video_text(v))
    return {c["id"]: {**classify_videos(texts.get(c["id"], [])), "handle": c["handle"]}
            for c in store.yt_channels(include_inactive=False)}


def _show(results: dict, count_key: str, prefix: str) -> None:
    for r in sorted(results.values(), key=lambda r: r["handle"].lower()):
        top = ", ".join(f"{k} {v:.0%}" for k, v in sorted(r["scores"].items(), key=lambda kv: -kv[1])[:3])
        print(f"{prefix}{r['handle']:<24} {label(r['creator_type']):<26} conf {r['confidence']:.2f}  "
              f"({r[count_key]} {count_key}: {top})")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--source", choices=("x", "youtube", "all"), default="all",
                        help="which creators to analyse (default: all)")
    parser.add_argument("--dry-run", action="store_true", help="print the result; store nothing")
    args = parser.parse_args()
    from stocktracker import storage
    store = storage.get_storage()
    if args.source in ("x", "all"):
        results = analyse_handles(store)
        _show(results, "tweets", "@")
        if not args.dry_run:
            store.set_creator_types(results)
            print(f"Stored creator type for {len(results)} X handles.")
    if args.source in ("youtube", "all"):
        results = analyse_channels(store)
        _show(results, "videos", "")
        if not args.dry_run:
            store.yt_set_creator_types(results)
            print(f"Stored creator type for {len(results)} YouTube channels.")
    if args.dry_run:
        print("Dry run: nothing stored.")


if __name__ == "__main__":
    main()

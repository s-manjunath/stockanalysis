"""View-side logic for the Indian Stock Mentions Tracker. Never calls the network.

    stored tweets (storage.py) or demo dataset
        -> symbol extraction -> lookback window -> unique-handle leaderboard
        -> data/mentions_summary.json

Fetching lives in fetcher.py (fetch component) and only runs when asked.
"""
from __future__ import annotations

import json
import logging
import os
import random
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

from dotenv import load_dotenv

load_dotenv()

import storage as storage_mod  # noqa: E402

log = logging.getLogger("tracker")

BASE_DIR = Path(__file__).parent
HANDLES_PATH = BASE_DIR / "handles.md"
SYMBOLS_PATH = BASE_DIR / "nse_symbols.json"

DEFAULT_DAYS = 7
SEED_SPAN_DAYS = 30


def default_lookback_days() -> int:
    """DEFAULT_LOOKBACK_DAYS from .env, falling back to 7."""
    try:
        value = int(os.getenv("DEFAULT_LOOKBACK_DAYS", DEFAULT_DAYS))
        return value if value >= 1 else DEFAULT_DAYS
    except ValueError:
        return DEFAULT_DAYS



# ---------------------------------------------------------------------------
# Handles
# ---------------------------------------------------------------------------
_HANDLE_RE = re.compile(
    r"""^(?:[-*+]\s+)?                                    # optional list bullet
        (?:<?https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/)?  # optional URL
        @?([A-Za-z0-9_]{1,15})                              # the username
        (?:[/?#][^\s]*)?>?\s*$""",
    re.VERBOSE,
)


def parse_handles(path: Path | str = HANDLES_PATH) -> list[str]:
    """Parse handles.md. Accepts x.com / twitter.com URLs, @user or plain user.

    Markdown headings, blank lines and prose lines are ignored. Order is kept,
    duplicates (case-insensitive) are dropped.
    """
    path = Path(path)
    if not path.exists():
        return []
    handles: list[str] = []
    seen: set[str] = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith(">"):
            continue
        match = _HANDLE_RE.match(line)
        if not match:
            continue
        handle = match.group(1)
        if handle.lower() in {"home", "search", "explore", "i"}:
            continue
        if handle.lower() not in seen:
            seen.add(handle.lower())
            handles.append(handle)
    return handles


def sync_handles(store=None, path: Path | str = HANDLES_PATH) -> list[str]:
    """Tracked handles: handles.md is the source of truth, mirrored into the
    store's handles table (new handles get an id; removed ones become inactive)."""
    handles = parse_handles(path)
    store = store or storage_mod.get_storage()
    if hasattr(store, "sync_handles"):
        store.sync_handles(handles)
    return handles


# ---------------------------------------------------------------------------
# Symbols & extraction
# ---------------------------------------------------------------------------
# Trading jargon / market words that look like tickers but are not stocks.
JARGON = {
    "IPO", "NSE", "BSE", "SEBI", "RSI", "EMA", "ATH", "CMP", "SL", "TGT", "FII", "DII",
    "SMA", "MACD", "VWAP", "ATL", "OI", "PE", "CE", "FNO", "F&O", "EPS", "PAT", "ROE",
    "ROCE", "YOY", "QOQ", "Q1", "Q2", "Q3", "Q4", "FY", "GDP", "RBI", "USD", "INR",
    "NIFTY", "NIFTY50", "BANKNIFTY", "FINNIFTY", "SENSEX", "MIDCAP", "SMALLCAP",
    "BUY", "SELL", "LONG", "SHORT", "HOLD", "STOP", "LOSS", "TARGET", "BTST", "STBT",
    "DYOR", "NFA", "SIP", "MF", "ETF", "QIP", "OFS", "PSU", "AI", "IT", "EV", "CEO",
    "CFO", "MD", "AGM", "EGM", "GST", "US", "UK", "THE", "AND", "FOR", "NEW", "NOW",
    "ALL", "TOP", "BIG", "LTP", "HNI", "NRI", "DMA", "ADX", "ATR", "VIX", "IMO",
}


def load_symbols(path: Path | str = SYMBOLS_PATH) -> dict[str, dict]:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(
            f"{path.name} not found. Run `python setup_symbols.py` once to create it."
        )
    return json.loads(path.read_text(encoding="utf-8"))


class SymbolMatcher:
    """Finds canonical NSE symbols in free text."""

    _TAG_RE = re.compile(r"[$#]([A-Za-z][A-Za-z0-9&\-]{0,19})")
    _UPPER_RE = re.compile(r"(?<![\w$#&\-])([A-Z][A-Z0-9&\-]*[A-Z0-9]|[A-Z]{2,})(?![\w&])")

    def __init__(self, symbols: dict[str, dict], jargon: Iterable[str] = JARGON):
        self.symbols = symbols
        self.jargon = {j.upper() for j in jargon}
        multi: dict[str, str] = {}   # lowercased multi-word alias -> symbol
        single: dict[str, str] = {}  # exact-case single-word alias -> symbol
        for sym, info in symbols.items():
            for alias in info.get("aliases", []):
                alias = alias.strip()
                if not alias or alias.upper() in self.jargon:
                    continue
                if " " in alias:
                    multi.setdefault(alias.lower(), sym)
                elif len(alias) >= 3:
                    single.setdefault(alias, sym)
        self._multi, self._single = multi, single
        self._multi_re = self._alternation(multi, re.IGNORECASE)
        self._single_re = self._alternation(single, 0)

    @staticmethod
    def _alternation(aliases: dict[str, str], flags: int):
        if not aliases:
            return None
        parts = sorted((re.escape(a) for a in aliases), key=len, reverse=True)
        return re.compile(r"(?<![\w&])(" + "|".join(parts) + r")(?![\w&])", flags)

    def _valid(self, token: str) -> str | None:
        token = token.upper().rstrip("-")
        if token in self.jargon or token not in self.symbols:
            return None
        return token

    def extract(self, text: str) -> set[str]:
        found: set[str] = set()
        for m in self._TAG_RE.finditer(text):           # $TICKER / #TICKER
            if sym := self._valid(m.group(1)):
                found.add(sym)
        for m in self._UPPER_RE.finditer(text):         # bare uppercase TICKER
            if sym := self._valid(m.group(1)):
                found.add(sym)
        masked = text
        if self._multi_re:                              # "Reliance Industries"
            for m in self._multi_re.finditer(text):
                sym = self._multi[m.group(1).lower()]
                if sym not in self.jargon:
                    found.add(sym)
                # Blank out the span so "Reliance Power" can't also match "Reliance".
                masked = masked[:m.start()] + " " * (m.end() - m.start()) + masked[m.end():]
        if self._single_re:                             # "Infosys", "Airtel"
            for m in self._single_re.finditer(masked):
                sym = self._single[m.group(1)]
                if sym not in self.jargon:
                    found.add(sym)
        return found


def extract_symbols(text: str, symbols: dict[str, dict]) -> set[str]:
    """Convenience wrapper (builds a matcher each call; use SymbolMatcher in loops)."""
    return SymbolMatcher(symbols).extract(text)


# ---------------------------------------------------------------------------
# Posts: storage, live hook, seeding
# ---------------------------------------------------------------------------
def _parse_dt(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()



# (symbol, alias as people write it) used to generate realistic demo posts.
_SEED_STOCKS = [
    ("RELIANCE", "Reliance Industries"), ("INFY", "Infosys"), ("TCS", "TCS"),
    ("HDFCBANK", "HDFC Bank"), ("ICICIBANK", "ICICI Bank"), ("SBIN", "SBI"),
    ("BEL", "Bharat Electronics"), ("HAL", "Hindustan Aeronautics"),
    ("TRENT", "Trent"), ("SUZLON", "Suzlon Energy"), ("DIXON", "Dixon Technologies"),
    ("POLYCAB", "Polycab India"), ("TATASTEEL", "Tata Steel"), ("IRFC", "IRFC"),
    ("MAZDOCK", "Mazagon Dock"), ("CDSL", "CDSL"), ("KPITTECH", "KPIT Technologies"),
    ("BHARTIARTL", "Bharti Airtel"), ("ADANIENT", "Adani Enterprises"),
    ("COCHINSHIP", "Cochin Shipyard"), ("ANGELONE", "Angel One"), ("RVNL", "RVNL"),
]
# Recently "hot" names get extra weight so the leaderboard has a clear top.
_HOT = {"BEL": 4, "RELIANCE": 3, "SUZLON": 3, "HDFCBANK": 2, "DIXON": 2, "TRENT": 2}

_TEMPLATES = [
    "${sym} breakout above {lvl} with strong volumes. CMP {cmp}, SL {sl}, TGT {tgt}. #SwingTrading",
    "#{sym} looking strong on the weekly chart. RSI above 60 and price holding the 50 EMA.",
    "{alias} results were solid, margins up YoY. Accumulating on dips. Not SEBI registered, DYOR.",
    "Watchlist for tomorrow: {sym} and {sym2}. FII buying visible in both. CMP {cmp}.",
    "{sym} trading near ATH. Trail SL to {sl}. IPO frenzy elsewhere, this is the real compounder.",
    "Added {alias} to my long-term portfolio today. NSE delivery % rising steadily.",
    "Cup and handle on ${sym}. Entry above {lvl}, SL {sl}. Risk-reward looks favourable.",
    "DII support keeps {alias} resilient while the broader market corrects. Holding.",
    "Booked partial profits in #{sym} at {tgt}. Rest riding with SL at cost.",
    "{alias} vs {alias2}: which one would you hold for 2 years? My vote: {sym}.",
]


def generate_seed_posts(handles: list[str], now: datetime | None = None,
                        span_days: int = SEED_SPAN_DAYS, seed: int = 2026) -> list[dict]:
    """Deterministic, realistic Indian FinTwit demo posts spread over span_days.

    Each handle gets its own RNG stream, so seeding a newly added handle never
    changes the posts already generated for the others.
    """
    now = now or datetime.now(timezone.utc)
    weighted = [s for s in _SEED_STOCKS for _ in range(1 + _HOT.get(s[0], 0))]
    posts: list[dict] = []
    for handle in handles:
        rng = random.Random(f"{seed}:{handle.lower()}")
        for p_idx in range(14):
            sym, alias = rng.choice(weighted)
            sym2, alias2 = rng.choice([s for s in _SEED_STOCKS if s[0] != sym])
            # Hot names are skewed towards the recent days.
            max_age = 8 if sym in _HOT and rng.random() < 0.7 else span_days
            created = now - timedelta(days=rng.uniform(0, max_age - 0.01))
            cmp = rng.randint(80, 3500)
            text = rng.choice(_TEMPLATES).format(
                sym=sym, alias=alias, sym2=sym2, alias2=alias2, cmp=cmp,
                lvl=int(cmp * 0.98), sl=int(cmp * 0.93), tgt=int(cmp * 1.12),
            )
            post_id = f"seed-{handle.lower()}-{p_idx:02d}-{rng.randint(10**8, 10**9 - 1)}"
            posts.append({
                "id": post_id,
                "handle": handle,
                "text": text,
                "created_at": _iso(created),
                "url": f"https://x.com/{handle}",
                "source": "seed",
            })
    return posts



def snapshot_posts(snapshot: dict, handles: list[str], now: datetime) -> list[dict]:
    """Snapshot tweets for tracked handles, time-shifted so the snapshot looks fresh.

    Every timestamp moves forward by (now - fetched_at), keeping the real gaps
    between tweets, so the 1-30 day windows stay meaningful as the snapshot ages.
    The real time is kept in `original_created_at`.
    """
    tracked = {h.lower(): h for h in handles}
    offset = max(now - _parse_dt(snapshot["fetched_at"]), timedelta(0))
    out = []
    for p in snapshot["posts"]:
        key = p["handle"].lower()
        if key not in tracked:
            continue
        created = _parse_dt(p["created_at"])
        out.append({**p, "handle": tracked[key], "source": "snapshot",
                    "original_created_at": p["created_at"], "created_at": _iso(created + offset)})
    return out



# ---------------------------------------------------------------------------
# Windowing & aggregation
# ---------------------------------------------------------------------------

def filter_posts_by_window(posts: list[dict], days: int = DEFAULT_DAYS,
                           now: datetime | None = None) -> list[dict]:
    """Keep posts with now - timedelta(days=days) <= created_at <= now."""
    if int(days) < 1:
        raise ValueError("days must be >= 1")
    now = now or datetime.now(timezone.utc)
    start = now - timedelta(days=int(days))
    return [p for p in posts if start <= _parse_dt(p["created_at"]) <= now]


def aggregate(posts: list[dict], symbols: dict[str, dict], handles: list[str],
              days: int = DEFAULT_DAYS, now: datetime | None = None) -> dict:
    """Rank stocks by unique handles in the window.

    A thread (the author's post plus their own replies, sharing a thread_id)
    counts as ONE mention unit: its in-window parts are scanned together, and a
    stock named in several parts of the same thread is counted once. Comments
    (replies to other people) are never counted.
    """
    now = now or datetime.now(timezone.utc)
    tracked = {h.lower(): h for h in handles}
    usable = [p for p in posts
              if p.get("kind") != "comment" and p.get("handle", "").lower() in tracked]
    in_window = filter_posts_by_window(usable, days, now)
    matcher = SymbolMatcher(symbols)

    def unit_key(p: dict) -> tuple[str, str]:
        return p["handle"].lower(), p.get("thread_id") or p["id"]

    whole_threads: dict[tuple, list] = {}
    for p in usable:
        whole_threads.setdefault(unit_key(p), []).append(p)
    units: dict[tuple, list] = {}
    for p in in_window:
        units.setdefault(unit_key(p), []).append(p)
    window_ids = {p["id"] for p in in_window}

    stats: dict[str, dict] = {}
    for key, parts in units.items():
        parts.sort(key=lambda p: p["created_at"])
        handle = tracked[key[0]]
        part_syms = {p["id"]: matcher.extract(p["text"]) for p in parts}
        syms = set().union(*part_syms.values())
        if not syms:
            continue
        unit = {**parts[0], "handle": handle, "latest_at": parts[-1]["created_at"]}
        context = sorted(whole_threads[key], key=lambda p: p["created_at"])
        if len(context) > 1:
            unit["thread_size"] = len(context)
            unit["thread_parts"] = [{
                "id": p["id"], "text": p["text"], "created_at": p["created_at"], "url": p.get("url"),
                "in_window": p["id"] in window_ids,
                "symbols": sorted(part_syms.get(p["id"], set())),
            } for p in context]
        for sym in syms:
            s = stats.setdefault(sym, {"handles": set(), "posts": []})
            s["handles"].add(handle)
            s["posts"].append(unit)

    leaderboard = []
    for sym, s in stats.items():
        quoting = sorted(s["handles"], key=str.lower)
        s["posts"].sort(key=lambda u: u["latest_at"], reverse=True)
        leaderboard.append({
            "symbol": sym,
            "company": symbols.get(sym, {}).get("name", sym),
            "unique_handles": len(quoting),
            "total_mentions": len(s["posts"]),
            "quoting_handles": quoting,
            "latest_post_at": s["posts"][0]["latest_at"],
            "posts": s["posts"],
        })
    leaderboard.sort(key=lambda r: (-r["unique_handles"], -r["total_mentions"],
                                    -_parse_dt(r["latest_post_at"]).timestamp(), r["symbol"]))
    for i, row in enumerate(leaderboard, start=1):
        row["rank"] = i
    leaderboard = [{"rank": r.pop("rank"), **r} for r in leaderboard]

    return {
        "lookback_days": int(days),
        "generated_at": _iso(now),
        "window_start": _iso(now - timedelta(days=int(days))),
        "window_end": _iso(now),
        "tracked_handles": handles,
        "tracked_handles_count": len(handles),
        "posts_scanned": len(in_window),
        "unique_stocks": len(leaderboard),
        "leaderboard": leaderboard,
    }





# ---------------------------------------------------------------------------
# Datasets the dashboard can show
# ---------------------------------------------------------------------------
DATASETS = {
    "fetched": "Fetched tweets",
    "demo": "Demo dataset",
}


def load_dataset(dataset: str, handles: list[str], store, now: datetime) -> tuple[list[dict], dict]:
    """Posts for the chosen dataset plus a little metadata for the UI.

    fetched: tweets stored by the fetch component, real dates.
    demo:    the frozen snapshot, time-shifted to today, plus generated
             sample posts for any handle the snapshot doesn't cover.
    """
    if dataset == "fetched":
        data = store.load_tweets()
        have = {p["handle"].lower() for p in data["posts"]}
        return data["posts"], {
            "updated_at": data["updated_at"],
            "handles_without_data": [h for h in handles if h.lower() not in have],
            "generated_for": [],
            "snapshot": None,
        }
    if dataset == "demo":
        snap = store.load_snapshot()
        covered = {h.lower() for h in snap["handles"]} if snap else set()
        posts = snapshot_posts(snap, handles, now) if snap else []
        uncovered = [h for h in handles if h.lower() not in covered]
        posts += generate_seed_posts(uncovered, now)
        return posts, {
            "updated_at": snap["fetched_at"] if snap else None,
            "handles_without_data": [],
            "generated_for": uncovered,
            "snapshot": ({"fetched_at": snap["fetched_at"], "posts": len(snap["posts"])} if snap else None),
        }
    raise ValueError(f"Unknown dataset {dataset!r}; expected one of {sorted(DATASETS)}")


def default_dataset(store) -> str:
    """Fetched tweets when there are any, otherwise the demo dataset."""
    return "fetched" if store.load_tweets()["posts"] else "demo"


def build_summary(days: int = DEFAULT_DAYS, dataset: str | None = None,
                  handles_path: Path | str = HANDLES_PATH, symbols_path: Path | str = SYMBOLS_PATH,
                  store=None, now: datetime | None = None, write: bool = True) -> dict:
    """Re-read handles.md + stored data, aggregate for `days`, write the summary.

    Pure view work: no fetching, no network.
    """
    store = store or storage_mod.get_storage()
    now = now or datetime.now(timezone.utc)
    handles = sync_handles(store, handles_path)
    symbols = load_symbols(symbols_path)
    dataset = dataset or default_dataset(store)
    posts, info = load_dataset(dataset, handles, store, now)
    summary = aggregate(posts, symbols, handles, days=days, now=now)
    runs = store.list_runs()
    head = ("lookback_days", "generated_at", "window_start", "window_end")
    label = DATASETS[dataset]
    if dataset == "demo" and info["snapshot"]:
        label += " · real snapshot"
    summary = {
        **{k: summary[k] for k in head},
        "dataset": dataset,
        "dataset_label": label,
        "data_updated_at": info["updated_at"],
        "last_fetch_run_at": runs[-1].get("finished_at") if runs else None,
        "handles_without_data": info["handles_without_data"],
        "generated_for": info["generated_for"],
        "snapshot": info["snapshot"],
        **{k: v for k, v in summary.items() if k not in head},
    }
    if write:
        store.write_summary(summary)
    return summary


if __name__ == "__main__":
    import sys

    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    d = int(args[0]) if args else default_lookback_days()
    result = build_summary(days=d, dataset="demo" if "--demo" in sys.argv else None)
    print(f"{result['dataset_label']}: {result['lookback_days']}d window, "
          f"{result['posts_scanned']} posts, {result['unique_stocks']} stocks")
    if result["handles_without_data"]:
        print("No fetched tweets yet for: " + ", ".join("@" + h for h in result["handles_without_data"]))
    for row in result["leaderboard"][:10]:
        print(f"{row['rank']:>3}. {row['symbol']:<12} {row['unique_handles']} handles "
              f"/ {row['total_mentions']} mentions")

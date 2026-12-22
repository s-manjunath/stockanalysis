"""Fetch real tweets for the tracked handles through an Apify tweet-search Actor.

Default Actor: kaitoeasyapi/twitter-x-data-tweet-scraper-pay-per-result-cheapest
(input: {"searchTerms": [...], "maxItems": n, "queryType": "Latest"} or
{"tweetIDs": [...]} to look tweets up by id).

Search terms are built per handle from what is already stored (see
build_queries): a new handle gets the whole lookback window; a handle fetched
before only gets tweets since its last fetch, plus any older days of the window
that were never fetched.

Threads vs comments
-------------------
* original post  -> kept (kind "post")
* thread reply   -> the author replying to their own post/thread: kept
                    (kind "thread_reply", grouped by thread_id = conversation id)
* comment        -> a reply to someone else, or anything under such a reply:
                    dropped (only its id is remembered, to classify later replies)
If a thread reply's earlier part was not fetched, it can be looked up by id
(fill_thread_parents) so the opening post of a thread isn't lost.
"""
from __future__ import annotations

import html
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

try:  # optional: viewing stored data works without it
    from apify_client import ApifyClient
except ImportError:  # pragma: no cover
    ApifyClient = None  # type: ignore[assignment]

log = logging.getLogger(__name__)

DEFAULT_ACTOR_ID = "kaitoeasyapi/twitter-x-data-tweet-scraper-pay-per-result-cheapest"
DEFAULT_MAX_ITEMS = 500
MIN_ITEMS_PER_TERM = 20  # the default Actor rejects maxItems below 20
DEFAULT_PLAN_ITEM_CAP = 50  # Apify Free plan: a run returns at most 50 items
MAX_THREAD_DEPTH = 25


def apify_token() -> str:
    return (os.getenv("APIFY_TOKEN") or "").strip()


def actor_id() -> str:
    return (os.getenv("APIFY_ACTOR_ID") or "").strip() or DEFAULT_ACTOR_ID


def max_items() -> int:
    try:
        return max(MIN_ITEMS_PER_TERM, int(os.getenv("APIFY_MAX_ITEMS", DEFAULT_MAX_ITEMS)))
    except ValueError:
        return DEFAULT_MAX_ITEMS


def plan_item_cap() -> int:
    """Items an Apify run silently stops at on your plan (Free plan: 50). 0 = no cap.

    A run that returns this many items is treated as cut short, so coverage only
    counts the days it actually returned, whatever maxItems asked for.
    """
    try:
        return max(0, int(os.getenv("APIFY_PLAN_ITEM_CAP", DEFAULT_PLAN_ITEM_CAP)))
    except ValueError:
        return DEFAULT_PLAN_ITEM_CAP


def fill_threads_enabled() -> bool:
    return (os.getenv("APIFY_FETCH_THREAD_PARENTS", "1").strip().lower() not in ("0", "false", "no"))


# ---------------------------------------------------------------------------
# Query construction
# ---------------------------------------------------------------------------
def window_dates(days: int, now: datetime | None = None) -> tuple[str, str]:
    """(since_date, until_date) as YYYY-MM-DD; `until:` is exclusive, hence +1 day."""
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=days)).strftime("%Y-%m-%d")
    until = (now + timedelta(days=1)).strftime("%Y-%m-%d")
    return since, until


QUERY_KINDS = {
    "window": "first fetch",            # handle never fetched: the whole lookback window
    "new": "new since last fetch",       # from the day before the last fetch up to now
    "backfill": "older days not fetched yet",  # window start up to where stored data begins
}


def shift_day(value: str, add: int = 0) -> str:
    return (datetime.strptime(value[:10], "%Y-%m-%d") + timedelta(days=add)).strftime("%Y-%m-%d")


# X search (through the Actor) can quietly return only the most recent few weeks
# when a query spans many months, so a short result for a wide range does not mean
# "nothing older exists". Long histories are fetched in slices of SLICE_DAYS, and a
# result is only trusted as complete for ranges up to TRUSTED_SPAN_DAYS.
SLICE_DAYS = 30
TRUSTED_SPAN_DAYS = 35


def span_days(q: dict) -> int:
    """Calendar days a query covers (until: is exclusive)."""
    return (datetime.strptime(q["until"], "%Y-%m-%d") - datetime.strptime(q["since"], "%Y-%m-%d")).days


def _query(handle: str, since: str, until: str, kind: str) -> dict:
    return {"handle": handle, "since": since, "until": until, "kind": kind,
            "query": f"from:{handle} since:{since} until:{until} -filter:retweets"}


def build_queries(handles: list[str], days: int, now: datetime | None = None,
                  coverage: dict | None = None, max_span_days: int | None = None) -> list[dict]:
    """X search queries for each handle, based on what is already stored.

    coverage[handle] = {"since": day, "fetched_at": time} means every tweet from
    `since` up to `fetched_at` is stored. Per handle:
      * never fetched      -> one "window" query for the last `days` days
      * fetched before     -> one "new" query from the day before `fetched_at`
                              (X's since: is day-precise; the overlap is de-duplicated)
      * window starts earlier than stored data -> plus one "backfill" query for
                              just those older days
    `-filter:retweets` drops pure retweets but keeps original posts and quote tweets.

    max_span_days (backtest history): the window / backfill query only covers the
    most recent `max_span_days` of what is missing; repeat to go further back.
    """
    now = now or datetime.now(timezone.utc)
    window_since, until = window_dates(days, now)
    coverage = coverage or {}
    queries = []
    for handle in handles:
        cov = coverage.get(handle.lower()) or {}
        stored_since, fetched_at = cov.get("since"), cov.get("fetched_at")
        if not (stored_since and fetched_at):
            since = window_since
            if max_span_days:
                since = max(window_since, shift_day(until, -max_span_days))
            queries.append(_query(handle, since, until, "window"))
            continue
        last = (_parse_any_dt(fetched_at) - timedelta(days=1)).strftime("%Y-%m-%d")
        new_since = max(window_since, last)
        queries.append(_query(handle, new_since, until, "new"))
        if stored_since > window_since and new_since > window_since:
            # until: is exclusive, so +1 day re-reads the first stored day in full
            since = window_since
            if max_span_days:
                since = max(window_since, shift_day(stored_since, -max_span_days))
            queries.append(_query(handle, since, min(until, shift_day(stored_since, 1)), "backfill"))
    return queries


def describe_query(q: dict) -> str:
    return f"{q['since']} → {shift_day(q['until'], -1)} ({QUERY_KINDS.get(q.get('kind'), 'search')})"


def merge_coverage(old: dict | None, q: dict, outcome: str, oldest: str | None,
                   now: datetime) -> dict | None:
    """Coverage for one handle after running query `q`.

    outcome: "complete" (everything in the range was returned) or "partial" (the
    run hit its item cap, so only tweets from `oldest` onward are known complete).
    Coverage stays one contiguous range; a gap resets it to what is known.
    """
    if outcome == "partial" and not oldest:
        return old
    old = old or {}
    stored_since, fetched_at = old.get("since"), old.get("fetched_at")
    if outcome == "complete":
        start_day = q["since"]
        start = datetime.strptime(q["since"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    else:
        start_day, start = oldest[:10], _parse_any_dt(oldest)
    if q.get("kind") == "backfill":
        if stored_since and stored_since < q["until"]:  # still adjoins the stored range
            return {**old, "since": min(stored_since, start_day)}
        return old or None
    since = start_day
    if stored_since and fetched_at and start <= _parse_any_dt(fetched_at):
        since = min(stored_since, start_day)  # no gap: extend what was stored
    return {"since": since, "fetched_at": now.replace(microsecond=0).isoformat()}


def build_run_input(q: dict, cap: int) -> dict:
    return {"searchTerms": [q["query"]], "maxItems": max(MIN_ITEMS_PER_TERM, cap), "queryType": "Latest"}


# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------
def _parse_any_dt(value) -> datetime:
    """Parse ISO-8601, Twitter's legacy 'Thu Oct 17 09:30:41 +0000 2024', or epoch seconds/ms."""
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)) or (isinstance(value, str) and value.strip().isdigit()):
        num = float(value)
        dt = datetime.fromtimestamp(num / 1000 if num > 1e11 else num, tz=timezone.utc)
    else:
        text = str(value).strip()
        try:
            dt = datetime.strptime(text, "%a %b %d %H:%M:%S %z %Y")
        except ValueError:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _first(item: dict, *paths: str):
    """First non-empty value among dotted paths, e.g. 'author.userName'."""
    for path in paths:
        cur = item
        for part in path.split("."):
            cur = cur.get(part) if isinstance(cur, dict) else None
            if cur is None:
                break
        if cur not in (None, ""):
            return cur
    return None


def normalize_item(item: dict) -> dict | None:
    """Map an Apify tweet item (any common variant) to the stored post shape.

    Returns None for items that are not usable tweets (mock/placeholder rows,
    pure retweets, missing id/text/author/date). Reply metadata is kept and a
    provisional kind is set: "post", "self_reply" (author replying to
    themselves) or "comment" (replying to someone else). classify_threads()
    resolves self-replies into thread replies or comments.
    """
    if not isinstance(item, dict):
        return None
    if item.get("type") not in (None, "tweet"):
        return None
    if item.get("isRetweet") and not item.get("isQuote"):
        return None
    tweet_id = _first(item, "id_str", "id", "tweetId", "rest_id")
    text = _first(item, "full_text", "fullText", "text")
    handle = _first(item, "author.userName", "author.username", "author.screen_name",
                    "user.screen_name", "user.username", "username", "screen_name")
    created = _first(item, "created_at", "createdAt", "date", "timestamp")
    if not (tweet_id and text and handle and created):
        return None
    if str(text).startswith("RT @") and not item.get("isQuote"):
        return None
    try:
        created_iso = _parse_any_dt(created).astimezone(timezone.utc).replace(microsecond=0).isoformat()
    except (ValueError, TypeError, OverflowError):
        return None
    handle = str(handle).lstrip("@")
    tweet_id = str(tweet_id)
    url = _first(item, "url", "twitterUrl") or f"https://x.com/{handle}/status/{tweet_id}"

    reply_to_id = _first(item, "inReplyToId", "in_reply_to_status_id_str", "in_reply_to_status_id")
    reply_to_user = _first(item, "inReplyToUsername", "in_reply_to_screen_name")
    reply_to_uid = _first(item, "inReplyToUserId", "in_reply_to_user_id_str")
    author_uid = _first(item, "author.id", "user.id_str", "user.id")
    is_reply = bool(item.get("isReply")) or bool(reply_to_id)
    conversation_id = _first(item, "conversationId", "conversation_id_str", "conversation_id")
    if is_reply:
        to_self = (reply_to_user and str(reply_to_user).lower() == handle.lower()) or \
                  (reply_to_uid and author_uid and str(reply_to_uid) == str(author_uid))
        kind = "self_reply" if to_self else "comment"
    else:
        kind = "post"
    return {
        "id": tweet_id,
        "handle": handle,
        "text": html.unescape(str(text)),  # X returns &amp; &lt; &gt; escaped
        "created_at": created_iso,
        "url": str(url),
        "source": "apify",
        "kind": kind,
        "thread_id": str(conversation_id) if conversation_id else tweet_id,
        "in_reply_to_id": str(reply_to_id) if reply_to_id else None,
    }


def classify_threads(items: list[dict], known: dict[str, str] | None = None) -> tuple[list[dict], set[str]]:
    """Resolve provisional kinds into thread replies vs comments.

    items: normalised tweets (any order, may include comments).
    known: kinds of previously stored tweets {id: "post"|"thread_reply"|"comment"}.
    Returns (kept, comment_ids): kept = posts + thread replies (comments removed),
    each thread reply marked with parent_missing=True when its earlier part
    isn't available. A self-reply under one of the author's own comments is a
    comment too (it continues a conversation on someone else's post).
    """
    known = known or {}
    by_id = {p["id"]: p for p in items}
    resolved: dict[str, str] = {}

    def resolve(p: dict) -> tuple[str, bool]:
        cur, missing = p, False
        for _ in range(MAX_THREAD_DEPTH):
            kind = resolved.get(cur["id"], cur["kind"])
            if kind == "comment":
                return "comment", False
            if kind in ("post", "thread_reply") and cur is not p:
                return "thread_reply", missing
            if kind == "post":
                return "post", False
            parent_id = cur.get("in_reply_to_id")
            if parent_id in by_id:
                cur = by_id[parent_id]
                continue
            parent_kind = known.get(parent_id)
            if parent_kind == "comment":
                return "comment", False
            if parent_kind is None:
                missing = True
            return "thread_reply", missing
        return "thread_reply", True

    kept, comments = [], set()
    for p in items:
        kind, missing = resolve(p)
        resolved[p["id"]] = kind
        if kind == "comment":
            comments.add(p["id"])
            continue
        out = {**p, "kind": kind}
        if kind == "thread_reply":
            out["parent_missing"] = missing
        else:
            out.pop("parent_missing", None)
        kept.append(out)
    return kept, comments


def missing_parent_ids(posts: list[dict]) -> list[str]:
    """Ids of earlier thread parts that classify_threads() couldn't find."""
    have = {p["id"] for p in posts}
    return sorted({p["in_reply_to_id"] for p in posts
                   if p.get("kind") == "thread_reply" and p.get("parent_missing")
                   and p.get("in_reply_to_id") and p["in_reply_to_id"] not in have})


# ---------------------------------------------------------------------------
# Fetch
# ---------------------------------------------------------------------------
@dataclass
class FetchResult:
    posts: list[dict]
    coverage: dict                      # updated coverage entries per handle (lowercase key)
    raw_items: int = 0
    run_id: str | None = None
    warnings: list[str] = field(default_factory=list)
    comment_ids: set = field(default_factory=set)
    thread_parents_fetched: int = 0
    complete: bool = False              # the query returned everything in its range
    oldest: str | None = None           # oldest tweet the query's search returned


def _run_attr(run, camel: str, snake: str):
    if run is None:
        return None
    if isinstance(run, dict):
        return run.get(camel, run.get(snake))
    return getattr(run, snake, None)


def _make_client(client):
    if client is not None:
        return client
    token = apify_token()
    if not token:
        raise RuntimeError("APIFY_TOKEN is not set")
    if ApifyClient is None:
        raise RuntimeError("apify-client is not installed (pip install apify-client)")
    return ApifyClient(token=token)


LIMIT_RE = re.compile(r"limit reached|fair[- ]use|usage limit|quota|0 items billed", re.IGNORECASE)


class UnusableResultError(RuntimeError):
    """The Actor returned tweets this app can't use; nothing may count as fetched."""


def _looks_like_tweet(item) -> bool:
    """A row carrying tweet text: not a retweet, not a "no results" placeholder."""
    return (isinstance(item, dict) and bool(_first(item, "full_text", "fullText", "text"))
            and "mock" not in str(item.get("type") or "").lower() and not item.get("isRetweet")
            and not str(_first(item, "full_text", "fullText", "text")).startswith("RT @"))


class PlanLimitError(RuntimeError):
    """The Apify plan refused the work (e.g. Free plan fair-use limit); retry later."""


BUSY_RE = re.compile(r"at capacity", re.IGNORECASE)


class BusyError(RuntimeError):
    """The Actor's search queue is full right now; the same run can work minutes later."""


def _run_actor(client, run_input: dict, cap: int):
    run = client.actor(actor_id()).call(run_input=run_input, max_items=cap)
    if run is None:
        raise RuntimeError("Apify run did not return (timed out or was aborted)")
    status = _run_attr(run, "status", "status")
    status = str(getattr(status, "value", status) or "").upper()
    message = str(_run_attr(run, "statusMessage", "status_message") or "")
    if BUSY_RE.search(message):  # also says "0 items billed", but is not a usage limit
        raise BusyError(f"Apify is busy: {message}")
    if status and status != "SUCCEEDED":
        raise RuntimeError(f"Apify run {status.lower()}: {message}".strip(": "))
    if LIMIT_RE.search(message):
        # The Actor "succeeds" with 0 items when the plan's usage limit is hit;
        # that must not look like a quiet period with no tweets.
        raise PlanLimitError(f"Apify usage limit: {message}")
    dataset_id = _run_attr(run, "defaultDatasetId", "default_dataset_id")
    if not dataset_id:
        raise RuntimeError("Apify run returned no dataset id")
    return run, list(client.dataset(dataset_id).iterate_items())


def fetch_by_ids(tweet_ids: list[str], client=None, raw_sink: list | None = None) -> list[dict]:
    """Look tweets up by id (one Actor run). Returns raw items."""
    if not tweet_ids:
        return []
    client = _make_client(client)
    cap = max(MIN_ITEMS_PER_TERM, len(tweet_ids))
    _, items = _run_actor(client, {"tweetIDs": list(tweet_ids), "maxItems": cap}, cap)
    if raw_sink is not None:
        raw_sink.extend(items)
    return items


def _normalize_tracked(raw_items: list[dict], tracked: dict[str, str]) -> list[dict]:
    out = {}
    for item in raw_items:
        post = normalize_item(item)
        if not post or post["handle"].lower() not in tracked:
            continue  # untracked author or placeholder row
        post["handle"] = tracked[post["handle"].lower()]
        out.setdefault(post["id"], post)
    return list(out.values())


def resolve_threads(raw_items: list[dict], handles: list[str], known: dict[str, str] | None = None,
                    client=None, raw_sink: list | None = None, fill_parents: bool = False,
                    max_rounds: int = 3) -> tuple[list[dict], set[str], int]:
    """Normalise + classify raw items; optionally fetch missing thread parents by id.

    Returns (kept_posts, comment_ids, parents_fetched).
    """
    tracked = {h.lower(): h for h in handles}
    normalized = _normalize_tracked(raw_items, tracked)
    fetched = 0
    if fill_parents:
        requested: set[str] = set()  # never ask twice for an id X didn't return (deleted/protected)
        for _ in range(max_rounds):
            kept, _comments = classify_threads(normalized, known)
            have = {p["id"] for p in normalized} | set(known or {}) | requested
            wanted = [i for i in missing_parent_ids(kept) if i not in have]
            if not wanted:
                break
            requested.update(wanted)
            extra = fetch_by_ids(wanted, client=client, raw_sink=raw_sink)
            fetched += len(extra)
            new = [p for p in _normalize_tracked(extra, tracked) if p["id"] not in have]
            if not new:
                break
            normalized += new
    kept, comments = classify_threads(normalized, known)
    return kept, comments, fetched


def fetch_posts(query: dict, days: int, now: datetime | None = None,
                coverage: dict | None = None, client=None,
                raw_sink: list | None = None, known: dict[str, str] | None = None,
                fill_parents: bool | None = None, cap: int | None = None) -> FetchResult:
    """Run the Actor once for one handle's date range (see build_queries) and
    return normalised, de-duplicated posts plus that handle's updated coverage.

    Comments (replies to other people) are removed; thread replies by the author
    are kept and grouped by thread_id. If fill_parents (default: env
    APIFY_FETCH_THREAD_PARENTS, on), earlier thread parts missing from the
    results are looked up by id in an extra, small Actor run.
    raw_sink, if given, receives every raw dataset item (for archiving).
    Raises on configuration problems or a failed run; the caller decides how to
    fall back.
    """
    now = now or datetime.now(timezone.utc)
    coverage = coverage or {}
    handle, key = query["handle"], query["handle"].lower()
    client = _make_client(client)
    fill_parents = fill_threads_enabled() if fill_parents is None else fill_parents

    cap = max(MIN_ITEMS_PER_TERM, int(cap)) if cap else max_items()
    run_input = build_run_input(query, cap)
    log.info("Apify run %s: %s, cap=%d", actor_id(), query["query"], cap)
    run, items = _run_actor(client, run_input, cap)
    if raw_sink is not None:
        raw_sink.extend(items)
    raw = len(items)

    window_start = now - timedelta(days=days)
    in_search = _normalize_tracked(items, {key: handle})
    # Everything the search returned (comments included) counts for its coverage.
    hits = [p["created_at"] for p in in_search if query["since"] <= p["created_at"][:10] < query["until"]]
    oldest = min(hits, default=None)

    # A changed or different Actor must not pass for a quiet period: an exception
    # here leaves coverage alone, so the range is fetched again.
    if any(map(_looks_like_tweet, items)):
        if not any(map(normalize_item, items)):
            raise UnusableResultError(
                f"{raw} items returned but none could be read; {actor_id()} may use "
                "different field names. Nothing was marked as fetched.")
        if in_search and not hits:
            raise UnusableResultError(
                f"{actor_id()} returned only tweets outside {query['since']} → {query['until']}; "
                "it may ignore since:/until:. Nothing was marked as fetched.")

    parent_sink: list = []
    kept, comments, parents = resolve_threads(items, [handle], known, client=client,
                                              raw_sink=parent_sink, fill_parents=fill_parents)
    if raw_sink is not None:
        raw_sink.extend(parent_sink)
    search_ids = {p["id"] for p in in_search}
    posts = [p for p in kept
             if p["id"] not in search_ids  # earlier thread parts are kept for context
             or window_start <= _parse_any_dt(p["created_at"]) <= now + timedelta(minutes=5)]

    # Coverage is recorded conservatively: the Apify plan can silently cap a run
    # (the Free plan stops at 50 items). A run that hit the cap is only complete
    # from its oldest returned tweet.
    plan_cap = plan_item_cap()
    cut_short = bool(plan_cap) and raw >= plan_cap  # the plan stopped the run, not maxItems
    # A short answer to a months-wide search is not proof that nothing older
    # exists (X search can stop after the recent weeks): trust only what came back.
    trusted = span_days(query) <= TRUSTED_SPAN_DAYS
    complete = len(hits) < run_input["maxItems"] and not cut_short and trusted
    warnings = []
    if not trusted and len(hits) < run_input["maxItems"]:
        warnings.append(f"@{handle}: {len(hits)} tweets for {query['since']} → "
                        f"{shift_day(query['until'], -1)}; a range this wide may be incomplete, so only "
                        f"{(oldest or '')[:10] or 'nothing'} onward is counted as fetched.")
    merged = merge_coverage(coverage.get(key), query, "complete" if complete else "partial", oldest, now)
    still_missing = missing_parent_ids(posts)
    if still_missing:
        warnings.append(f"{len(still_missing)} thread(s) are missing an earlier part "
                        "(not returned by Apify).")

    return FetchResult(posts=posts, coverage={key: merged} if merged else {}, raw_items=raw,
                       complete=complete, oldest=oldest, run_id=_run_attr(run, "id", "id"),
                       warnings=warnings, comment_ids=comments, thread_parents_fetched=parents)

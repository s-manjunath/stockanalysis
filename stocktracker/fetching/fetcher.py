"""Fetch component: the ONLY code that calls Apify. Runs only when asked.

Used by the Data Procurement page and from the command line, as
`python -m stocktracker.fetching.fetcher <command>`:

    status                          what is stored, last runs (no credits)
    fetch --days 7 --dry-run        what each handle would fetch (no credits)
    fetch --days 7                  one Apify run per date range (spends credits)
    fetch --days 30 --handles BaluGorade vsvicky_
    fetch --no-threads              don't look up missing thread parts
    backtest --days 365 --dry-run   analysis fetch plan (no credits)
    backtest --days 365 --handles A B   analysis tweets (spends credits)
    rebuild [--fill-threads]        re-classify the saved raw files

Each handle is fetched from today back to its previous fetch, with as many runs
as that takes (a new handle: the last `--days` days). A fetch writes the raw
Actor output to the archive, merges new tweets (posts + thread replies; comments
dropped) into storage, de-duplicated by tweet id, and appends a record to the
fetch-run log. It never aggregates and never touches the Stock Board.
"""
from __future__ import annotations

import argparse
import os
import sys
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Callable

from stocktracker import storage as storage_mod
from stocktracker.config import HANDLES_PATH
from stocktracker.fetching import apify
from stocktracker.handles import parse_handles, sync_handles

PRICE_PER_1K_FREE_PLAN = 0.14  # USD, as quoted on the default Actor's page; estimate only
MAX_RUNS_PER_HANDLE = 10       # since-last-fetch: safety stop for one click


@dataclass
class FetchOptions:
    days: int = 7
    handles: list[str] | None = None   # None = every handle in handles.md
    fill_threads: bool = True           # look up missing earlier thread parts by id
    max_items: int | None = None        # per run; None = APIFY_MAX_ITEMS
    kinds: tuple[str, ...] | None = None  # only these range kinds (window/new/backfill); None = all
    slice_days: int | None = None       # backtest: fetch older days at most this many days at a time
    since_last: bool = False            # fetched-before handles: only back to the previous fetch


def history_days() -> int:
    """HISTORY_LOOKBACK_DAYS: how far back the historical sync fills each handle."""
    try:
        return max(1, int(os.getenv("HISTORY_LOOKBACK_DAYS", 365)))
    except ValueError:
        return 365


def history_cap() -> int:
    """HISTORY_MAX_TWEETS_PER_HANDLE: credit guard per handle for one historical sync."""
    try:
        return max(apify.MIN_ITEMS_PER_TERM, int(os.getenv("HISTORY_MAX_TWEETS_PER_HANDLE", 300)))
    except ValueError:
        return 300


@dataclass
class GroupResult:
    handles: list[str]
    ranges: list[str] = field(default_factory=list)
    run_id: str | None = None
    raw_items: int = 0
    kept: int = 0
    new_posts: int = 0
    thread_parents_fetched: int = 0
    warnings: list[str] = field(default_factory=list)
    error: str | None = None


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def token_configured() -> bool:
    return bool(apify.apify_token())


def _queries(options: FetchOptions, handles: list[str], coverage: dict,
             now: datetime | None) -> list[dict]:
    if options.since_last:
        now = now or _now()
        out = []
        for h in handles:
            prev = _previous(coverage, h)
            if prev:
                _, until = apify.window_dates(0, now)
                out.append(_since_query(h, _day(prev["fetched_at"]), until))
            else:
                out += apify.build_queries([h], options.days, now)
        return out
    qs = apify.build_queries(handles, options.days, now or _now(), coverage,
                                     max_span_days=options.slice_days)
    return [q for q in qs if options.kinds is None or q["kind"] in options.kinds]


def _previous(coverage: dict, handle: str) -> dict | None:
    """The handle's stored coverage, if it has been fetched before."""
    cov = coverage.get(handle.lower()) or {}
    return cov if cov.get("since") and cov.get("fetched_at") else None


def _day(iso: str) -> str:
    return apify._parse_any_dt(iso).astimezone(timezone.utc).strftime("%Y-%m-%d")


def _since_query(handle: str, first_day: str, until: str) -> dict:
    """The newest slice (at most SLICE_DAYS) of [first_day, until). Wider searches
    can silently return only recent weeks."""
    since = max(first_day, apify.shift_day(until, -apify.SLICE_DAYS))
    return apify._query(handle, since, until, "new")


def _next_query(q: dict, prev: dict, res) -> tuple[bool, dict | None]:
    """(gap closed, next query). Closed: everything since the previous fetch is in.
    Not closed with no next query: the search cannot go further back."""
    first_day = _day(prev["fetched_at"])
    if res.complete:
        if q["since"] <= first_day:
            return True, None
        return False, _since_query(q["handle"], first_day, q["since"])
    if not res.oldest:
        return False, None
    if apify._parse_any_dt(res.oldest) <= apify._parse_any_dt(prev["fetched_at"]):
        return True, None  # reached tweets the previous fetch already had
    until = apify.shift_day(_day(res.oldest), 1)  # until: is exclusive
    if until >= q["until"]:
        return False, None
    return False, _since_query(q["handle"], first_day, until)


def plan(options: FetchOptions, handles_path=HANDLES_PATH, store=None,
         now: datetime | None = None) -> dict:
    """What a fetch would do, without doing it (for the confirmation UI).

    With since_last, "runs" is the minimum and "max_runs" allows for handles with
    more tweets than one run returns; costs are for max_runs.
    """
    store = store or storage_mod.get_storage()
    handles = _select_handles(options, handles_path, store)
    coverage = store.load_tweets()["coverage"]
    now = now or _now()
    queries = _queries(options, handles, coverage, now)
    runs = max_runs = len(queries)  # one Actor run per date range
    cap = options.max_items or apify.max_items()
    if options.since_last:
        runs = max_runs = 0
        for i, q in enumerate(queries):
            prev = _previous(coverage, q["handle"])
            if not prev:
                runs, max_runs = runs + 1, max_runs + 1
                continue
            q = queries[i] = {**q, "since": _day(prev["fetched_at"])}  # show the whole range
            slices = -(-max(1, apify.span_days(q)) // apify.SLICE_DAYS)
            runs, max_runs = runs + min(slices, MAX_RUNS_PER_HANDLE), max_runs + MAX_RUNS_PER_HANDLE
        if apify.plan_item_cap():
            cap = min(cap, apify.plan_item_cap())
    max_tweets = max_runs * cap
    return {
        "handles": handles,
        "ranges": [{**q, "label": apify.describe_query(q)} for q in queries],
        "runs": runs,
        "max_runs": max_runs,
        "cap_per_run": cap,
        "max_tweets": max_tweets,
        "max_cost_usd": round(max_tweets / 1000 * PRICE_PER_1K_FREE_PLAN, 4),
    }


def _select_handles(options: FetchOptions, handles_path=HANDLES_PATH, store=None) -> list[str]:
    store = store or storage_mod.get_storage()
    all_handles = sync_handles(store, handles_path)  # new handles.md entries get an id
    if store.scope == "dashboard":  # the Stock Board only follows approved handles
        all_handles = store.approved_handles(all_handles)
    if options.handles is None:  # None = every handle; [] = none selected
        return all_handles
    wanted = {h.lower().lstrip("@") for h in options.handles}
    return [h for h in all_handles if h.lower() in wanted]


# A save replaces the stored tweet set with what the fetch loaded plus what it got,
# so two fetches into the same tables must not overlap.
_FETCH_LOCKS = {"dashboard": threading.Lock(), "backtest": threading.Lock()}


def run_fetch(options: FetchOptions | None = None, store=None, client=None,
              handles_path=HANDLES_PATH, now: datetime | None = None,
              progress: Callable[[str], None] | None = None, log_run: bool = True) -> dict:
    store = store or storage_mod.get_storage()
    with _FETCH_LOCKS[getattr(store, "scope", "dashboard")]:
        return _run_fetch(options, store, client, handles_path, now, progress, log_run)


def _run_fetch(options, store, client, handles_path, now, progress, log_run) -> dict:
    """Run Apify for the selected handles and merge the results into storage.

    A failing group is recorded and the remaining groups still run. Returns the
    run report (also appended to the fetch-run log unless log_run is False).
    """
    options = options or FetchOptions()
    say = progress or (lambda msg: None)
    started = now or _now()
    handles = _select_handles(options, handles_path, store)
    report = {"started_at": started.isoformat(), "options": asdict(options), "handles": handles,
              "groups": [], "new_posts": 0, "raw_items": 0, "errors": 0}
    if not handles:
        report["errors"] = 1
        report["error"] = "No matching approved handles in handles.md"
        return report
    if client is None and not token_configured():
        report["errors"] = 1
        report["error"] = "APIFY_TOKEN is not set in .env"
        return report

    data = store.load_tweets()
    posts = {p["id"]: p for p in data["posts"]}
    comment_ids = set(data["comment_ids"])
    coverage = dict(data["coverage"])

    clock = now or _now()
    before = dict(coverage)  # previous fetch marks; since_last moves one only when its gap is closed
    queue = _queries(options, handles, coverage, clock)  # one Actor run per date range
    total, i, rounds = len(queue), 0, {}
    while queue:
        query, i = queue.pop(0), i + 1
        name = query["handle"]
        prev = _previous(before, name) if options.since_last else None
        days = options.days
        if prev:  # fetch_posts drops tweets older than `days`
            days = max(days, (clock - apify._parse_any_dt(prev["fetched_at"])).days + 2)
        label = f"@{name} {apify.describe_query(query)}"
        say(f"Run {i}/{total}: {label}...")
        result = GroupResult(handles=[name], ranges=[apify.describe_query(query)])
        known = {pid: p.get("kind", "post") for pid, p in posts.items()}
        known.update({cid: "comment" for cid in comment_ids})
        raw: list[dict] = []
        try:
            res = apify.fetch_posts(
                query, days, now or _now(), coverage, client=client, raw_sink=raw,
                known=known, fill_parents=options.fill_threads, cap=options.max_items)
        except Exception as exc:
            result.error = f"{type(exc).__name__}: {exc}"
            report["errors"] += 1
            say(f"   {label} failed: {result.error}")
        else:
            new = [p for p in res.posts if p["id"] not in posts]
            for p in res.posts:
                posts[p["id"]] = p  # newer copy wins (e.g. thread flags resolved)
            comment_ids |= res.comment_ids
            if not prev:
                coverage.update(res.coverage)
            result.run_id, result.raw_items = res.run_id, res.raw_items
            result.kept, result.new_posts = len(res.posts), len(new)
            result.thread_parents_fetched = res.thread_parents_fetched
            result.warnings = res.warnings
            say(f"   {label}: {res.raw_items} items, {len(new)} new tweets")
            if prev:
                key = name.lower()
                rounds[key] = rounds.get(key, 0) + 1
                closed, more = _next_query(query, prev, res)
                if closed:
                    coverage[key] = {"since": prev["since"],
                                     "fetched_at": clock.replace(microsecond=0).isoformat()}
                elif more and rounds[key] < MAX_RUNS_PER_HANDLE:
                    queue.insert(0, more)
                    total += 1
                else:
                    why = (f"stopped after {MAX_RUNS_PER_HANDLE} runs" if more
                           else "the search returned nothing older")
                    result.warnings = result.warnings + [
                        f"@{name}: not fetched all the way back to {_day(prev['fetched_at'])} "
                        f"({why}). The next fetch covers it again."]
                    say("   " + result.warnings[-1])
        if raw:
            store.save_raw(raw, f"_{name}")
        # Save after every group so a crash midway keeps what was already paid for.
        store.save_tweets(list(posts.values()), comment_ids, coverage)
        report["groups"].append(asdict(result))
        report["new_posts"] += result.new_posts
        report["raw_items"] += result.raw_items
        if result.error and result.error.startswith("PlanLimitError"):
            report["limit_reached"] = True
            report["error"] = ("Apify plan usage limit reached; stopped. Nothing after this point "
                               "was marked as fetched. Run again after the limit resets.")
            say("   " + report["error"])
            break  # every further run would come back empty too

    report["finished_at"] = _now().isoformat()
    report["stored_tweets"] = len(posts)
    if log_run:
        store.append_run(report)
        say(f"Done: {report['new_posts']} new tweets, {report['errors']} failed run(s).")
    return report


# ---------------------------------------------------------------------------
# Backtest fetch (Backtest & Track Record): separate tables, separate runs
# ---------------------------------------------------------------------------
def backtest_store(store=None):
    """The backtest view of the database: bt_tweets / bt_coverage / bt_fetch_runs."""
    store = store or storage_mod.get_storage()
    if getattr(store, "scope", None) == "backtest":
        return store
    return store.backtest()


def backtest_plan(days: int | None = None, handles: list[str] | None = None,
                 max_tweets_per_handle: int | None = None, max_items: int | None = None,
                 handles_path=HANDLES_PATH, store=None, now: datetime | None = None) -> dict:
    """What a backtest fetch would do per handle, without fetching."""
    store = backtest_store(store)
    days, cap = days or history_days(), max_tweets_per_handle or history_cap()
    per_run = _history_per_run(cap, max_items)
    opts = FetchOptions(days=days, handles=handles, slice_days=apify.SLICE_DAYS)
    selected = _select_handles(opts, handles_path, store)
    coverage = store.load_tweets()["coverage"]
    now = now or _now()
    rows, total_runs, total_tweets = [], 0, 0
    for h in selected:
        qs = _queries(opts, [h], coverage, now)
        missing_days = _missing_days(coverage.get(h.lower()), days, now)
        runs = _max_rounds(qs, missing_days, cap, per_run)
        tweets = min(cap, runs * per_run)
        total_runs, total_tweets = total_runs + runs, total_tweets + tweets
        rows.append({"handle": h, "ranges": [apify.describe_query(q) for q in qs],
                     "needs_history": missing_days > 0, "missing_days": missing_days,
                     "max_runs": runs, "max_tweets": tweets})
    return {"days": days, "cap_per_handle": cap, "per_run": per_run, "handles": rows,
            "runs": total_runs, "max_tweets": total_tweets,
            "max_cost_usd": round(total_tweets / 1000 * PRICE_PER_1K_FREE_PLAN, 4)}


def _missing_days(cov: dict | None, days: int, now: datetime) -> int:
    """Days of the backtest window older than what is stored for a handle."""
    window_since, _ = apify.window_dates(days, now)
    stored_since = (cov or {}).get("since") if (cov or {}).get("fetched_at") else None
    if not stored_since:
        return days + 1
    return max(0, (datetime.strptime(stored_since, "%Y-%m-%d")
                   - datetime.strptime(window_since, "%Y-%m-%d")).days)


def _max_rounds(qs: list[dict], missing_days: int, cap: int, per_run: int) -> int:
    """Upper bound on Apify runs for one handle: the "new" range, one run per
    month-sized slice of missing history (a quiet month returns few tweets), plus
    the extra runs a busy month needs (each of those returns a full per_run)."""
    if not qs:
        return 0
    new = sum(q["kind"] == "new" for q in qs)
    if not missing_days:
        return new
    slices = -(-missing_days // apify.SLICE_DAYS)
    return new + slices + -(-cap // per_run)


def _history_per_run(cap: int, max_items: int | None) -> int:
    per_run = max_items or apify.max_items()
    plan_cap = apify.plan_item_cap()
    if plan_cap:
        per_run = min(per_run, plan_cap)  # asking for more is wasted on a capped plan
    return max(apify.MIN_ITEMS_PER_TERM, min(per_run, cap))


def run_backtest_fetch(days: int | None = None, handles: list[str] | None = None,
                     max_tweets_per_handle: int | None = None, max_items: int | None = None,
                     fill_threads: bool = True, store=None, client=None,
                     handles_path=HANDLES_PATH, now: datetime | None = None,
                     progress: Callable[[str], None] | None = None) -> dict:
    """Fill each handle's tweets back to `days` ago, at most `max_tweets_per_handle`
    returned items per handle.

    Re-uses the incremental fetch: days already stored are never fetched again.
    The first round per handle also picks up tweets since its last fetch; later
    rounds only go further back, one capped run at a time, and stop at the window
    start, at the per-handle cap, on an error, or when a run brings nothing older.
    Everything goes to the backtest tables (bt_tweets, bt_coverage, bt_fetch_runs),
    never the dashboard's. One combined record is added to the backtest run log.
    """
    store = backtest_store(store)
    say = progress or (lambda msg: None)
    days, cap = days or history_days(), max_tweets_per_handle or history_cap()
    per_run = _history_per_run(cap, max_items)
    selected = _select_handles(FetchOptions(days=days, handles=handles), handles_path, store)
    report = {"kind": "backtest", "started_at": (now or _now()).isoformat(),
              "options": {"days": days, "max_tweets_per_handle": cap, "per_run": per_run,
                          "fill_threads": fill_threads},
              "handles": selected, "groups": [], "new_posts": 0, "raw_items": 0, "errors": 0,
              "per_handle": {}}
    if not selected:
        report.update(errors=1, error="No matching handles in handles.md")
        return report
    if client is None and not token_configured():
        report.update(errors=1, error="APIFY_TOKEN is not set in .env")
        return report

    for n, h in enumerate(selected, start=1):
        spent, rounds, new = 0, 0, 0
        say(f"@{h} ({n}/{len(selected)}): filling the last {days} days, up to {cap} tweets, "
            f"{apify.SLICE_DAYS} days at a time")
        first = FetchOptions(days=days, handles=[h], slice_days=apify.SLICE_DAYS)
        coverage = store.load_tweets()["coverage"]
        max_rounds = _max_rounds(_queries(first, [h], coverage, now),
                                 _missing_days(coverage.get(h.lower()), days, now or _now()),
                                 cap, per_run)
        while spent < cap and rounds < max_rounds:
            before = store.load_tweets()["coverage"].get(h.lower(), {}).get("since")
            opts = FetchOptions(days=days, handles=[h], fill_threads=fill_threads,
                                max_items=max(apify.MIN_ITEMS_PER_TERM, min(per_run, cap - spent)),
                                kinds=None if rounds == 0 else ("window", "backfill"),
                                slice_days=apify.SLICE_DAYS)
            if not _queries(opts, [h], store.load_tweets()["coverage"], now):
                break  # the whole window is stored
            rep = run_fetch(opts, store=store, client=client, handles_path=handles_path, now=now,
                            progress=say, log_run=False)
            rounds += 1
            spent += rep["raw_items"]
            new += rep["new_posts"]
            report["groups"] += rep["groups"]
            report["errors"] += rep["errors"]
            after = store.load_tweets()["coverage"].get(h.lower(), {}).get("since")
            # A quiet month (0 tweets) still moves coverage back, so keep going; stop
            # on a failure or when a round gained no older days.
            if rep.get("limit_reached"):
                report.update(limit_reached=True, error=rep["error"])
            if rep["errors"] or (after == before and (rounds > 1 or rep["raw_items"] == 0)):
                break
        since = store.load_tweets()["coverage"].get(h.lower(), {}).get("since")
        report["per_handle"][h] = {"rounds": rounds, "items": spent,
                                   "new_posts": new, "stored_since": since}
        report["new_posts"] += new
        report["raw_items"] += spent
        say(f"   @{h}: {new} new tweets, stored back to {since or '—'}")
        if report.get("limit_reached"):
            rest = selected[n:]
            if rest:
                say("   Skipped (usage limit): " + ", ".join("@" + x for x in rest))
            report["skipped"] = rest
            break

    report["finished_at"] = _now().isoformat()
    report["stored_tweets"] = len(store.load_tweets()["posts"])
    store.append_run(report)
    say(f"Backtest fetch done: {report['new_posts']} new tweets, {report['errors']} failed run(s).")
    return report


def rebuild(store=None, handles_path=HANDLES_PATH, fill_threads: bool = False, client=None) -> dict:
    """Re-classify every saved raw file and update the stored tweets (no credits
    unless fill_threads).

    The raw files only go back a few days, so this adds and updates: tweets that
    are not in them stay as they are.
    """
    store = store or storage_mod.get_storage()
    with _FETCH_LOCKS[store.scope]:
        raw = store.load_raw()
        if not raw:
            return {"error": "No raw files to rebuild from"}
        old = store.load_tweets()
        posts = {p["id"]: p for p in old["posts"]}
        comment_ids = set(old["comment_ids"])
        known = {pid: p.get("kind", "post") for pid, p in posts.items()}
        known.update({cid: "comment" for cid in comment_ids})
        parents: list[dict] = []
        kept, comments, fetched = apify.resolve_threads(
            raw, parse_handles(handles_path), known, client=client, raw_sink=parents,
            fill_parents=fill_threads)
        if parents:
            store.save_raw(parents, "_thread_parents")
        posts.update({p["id"]: p for p in kept})
        for cid in comments:
            posts.pop(cid, None)
        store.save_tweets(list(posts.values()), comment_ids | comments, old["coverage"])
    return {"kept": len(kept), "comments": len(comments), "thread_parents_fetched": fetched,
            "threads_missing_parts": len(apify.missing_parent_ids(kept))}


def status(store=None, handles_path=HANDLES_PATH) -> dict:
    """Per-handle view of what is stored (for the Fetch page and the CLI)."""
    store = store or storage_mod.get_storage()
    handles = sync_handles(store, handles_path)
    data = store.load_tweets()
    known = {r["handle"].lower(): r for r in store.list_handles()}
    rows = []
    for h in handles:
        mine = [p for p in data["posts"] if p["handle"].lower() == h.lower()]
        cov = data["coverage"].get(h.lower(), {})
        rows.append({
            "id": known.get(h.lower(), {}).get("id"),
            "status": known.get(h.lower(), {}).get("status"),
            "handle": h,
            "tweets": len(mine),
            "thread_replies": sum(p.get("kind") == "thread_reply" for p in mine),
            "oldest": min((p["created_at"] for p in mine), default=None),
            "newest": max((p["created_at"] for p in mine), default=None),
            "last_fetched": cov.get("fetched_at"),
            "stored_since": cov.get("since"),
        })
    runs = store.list_runs()
    return {"token": token_configured(), "actor": apify.actor_id(),
            "stored_tweets": len(data["posts"]), "comments_excluded": len(data["comment_ids"]),
            "updated_at": data["updated_at"], "handles": rows, "last_run": runs[-1] if runs else None,
            "runs": len(runs)}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Stock mentions tracker: fetch component")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    f = sub.add_parser("fetch")
    f.add_argument("--days", type=int, default=7)
    f.add_argument("--handles", nargs="*")
    f.add_argument("--no-threads", action="store_true", help="don't fetch missing thread parts")
    f.add_argument("--max-items", type=int, help="cap per run (default APIFY_MAX_ITEMS)")
    f.add_argument("--dry-run", action="store_true", help="show the date ranges, fetch nothing")
    hs = sub.add_parser("backtest", help="fetch tweets for the backtest into its own tables (spends credits)")
    hs.add_argument("--days", type=int, help="default HISTORY_LOOKBACK_DAYS")
    hs.add_argument("--handles", nargs="*")
    hs.add_argument("--max-tweets", type=int, help="per handle, default HISTORY_MAX_TWEETS_PER_HANDLE")
    hs.add_argument("--dry-run", action="store_true", help="show the plan, fetch nothing")
    r = sub.add_parser("rebuild")
    r.add_argument("--fill-threads", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "status":
        s = status()
        print(f"Token: {'set' if s['token'] else 'NOT set'} | actor {s['actor']} | "
              f"{s['stored_tweets']} tweets stored, {s['comments_excluded']} comments excluded | "
              f"{s['runs']} fetch runs logged")
        for row in s["handles"]:
            print(f"  #{row['id'] or '-':<3} @{row['handle']:<18} {row['tweets']:>4} tweets  "
                  f"{(row['oldest'] or '-')[:10]} -> {(row['newest'] or '-')[:10]}  "
                  f"last fetched {(row['last_fetched'] or 'never')[:16]}")
        return 0
    if args.cmd == "fetch":
        opts = FetchOptions(days=args.days, handles=args.handles, since_last=True,
                            fill_threads=not args.no_threads, max_items=args.max_items)
        p = plan(opts)
        for r in p["ranges"]:
            print(f"  @{r['handle']:<18} {r['label']}")
        print(f"{p['runs']} to {p['max_runs']} run(s), up to {p['max_tweets']} tweets "
              f"(~${p['max_cost_usd']} at Free-plan pricing)")
        if args.dry_run:
            return 0
        rep = run_fetch(opts, progress=print)
        if rep.get("error"):
            print(rep["error"])
        return 0 if not rep["errors"] else 3
    if args.cmd == "backtest":
        p = backtest_plan(args.days, args.handles, args.max_tweets)
        for row in p["handles"]:
            print(f"  @{row['handle']:<18} up to {row['max_runs']} run(s) / {row['max_tweets']} tweets"
                  f"  {'; '.join(row['ranges']) or 'already stored'}")
        print(f"{p['runs']} run(s) at most, up to {p['max_tweets']} tweets "
              f"(~${p['max_cost_usd']} at Free-plan pricing)")
        if args.dry_run:
            return 0
        rep = run_backtest_fetch(args.days, args.handles, args.max_tweets, progress=print)
        if rep.get("error"):
            print(rep["error"])
        return 0 if not rep["errors"] else 3
    if args.cmd == "rebuild":
        print(rebuild(fill_threads=args.fill_threads))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

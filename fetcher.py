"""Fetch component: the ONLY code that calls Apify. Runs only when asked.

Used by the "Fetch data" page and from the command line:

    python fetcher.py status                       # what is stored, last runs (no credits)
    python fetcher.py fetch --days 7 --dry-run     # show what each handle would fetch (no credits)
    python fetcher.py fetch --days 7               # one Apify run per date range (spends credits)
    python fetcher.py fetch --days 30 --handles BaluGorade vsvicky_
    python fetcher.py fetch --batched              # one run for all handles (paid plans)
    python fetcher.py fetch --no-threads           # don't look up missing thread parts
    python fetcher.py backtest --days 365 --dry-run  # backtest fetch plan (no credits)
    python fetcher.py backtest --days 365 --handles A B  # backtest tweets (spends credits)
    python fetcher.py rebuild [--fill-threads]     # re-classify saved raw files
    python fetcher.py snapshot                     # freeze stored tweets as the demo dataset

Each handle is fetched from its last fetch onward (a new handle: the last
`--days` days); older days of the window that were never stored are
backfilled in a separate range. A fetch writes the raw Actor output to the archive, merges new tweets
(posts + thread replies; comments dropped) into storage, de-duplicated by
tweet id, and appends a record to the fetch-run log. It never aggregates and
never touches the dashboard.
"""
from __future__ import annotations

import argparse
import os
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Callable

from dotenv import load_dotenv

load_dotenv()

import apify_fetcher  # noqa: E402
import storage as storage_mod  # noqa: E402
from tracker import HANDLES_PATH, parse_handles, sync_handles  # noqa: E402

PRICE_PER_1K_FREE_PLAN = 0.14  # USD, as quoted on the default Actor's page; estimate only


@dataclass
class FetchOptions:
    days: int = 7
    handles: list[str] | None = None   # None = every handle in handles.md
    per_handle: bool = True             # one Actor run per handle (fits the Free plan)
    fill_threads: bool = True           # look up missing earlier thread parts by id
    max_items: int | None = None        # per run; None = APIFY_MAX_ITEMS
    kinds: tuple[str, ...] | None = None  # only these range kinds (window/new/backfill); None = all
    slice_days: int | None = None       # backtest: fetch older days at most this many days at a time


def history_days() -> int:
    """HISTORY_LOOKBACK_DAYS: how far back the historical sync fills each handle."""
    try:
        return max(1, int(os.getenv("HISTORY_LOOKBACK_DAYS", 365)))
    except ValueError:
        return 365


def history_cap() -> int:
    """HISTORY_MAX_TWEETS_PER_HANDLE: credit guard per handle for one historical sync."""
    try:
        return max(apify_fetcher.MIN_ITEMS_PER_TERM, int(os.getenv("HISTORY_MAX_TWEETS_PER_HANDLE", 300)))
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
    return bool(apify_fetcher.apify_token())


def _queries(options: FetchOptions, handles: list[str], coverage: dict,
             now: datetime | None) -> list[dict]:
    qs = apify_fetcher.build_queries(handles, options.days, now or _now(), coverage,
                                     max_span_days=options.slice_days)
    return [q for q in qs if options.kinds is None or q["kind"] in options.kinds]


def _groups(options: FetchOptions, queries: list[dict]) -> list[list[dict]]:
    """Per-handle mode: one Actor run per date range. Batched: everything in one run."""
    if not queries:
        return []
    return [[q] for q in queries] if options.per_handle else [queries]


def plan(options: FetchOptions, handles_path=HANDLES_PATH, store=None,
         now: datetime | None = None) -> dict:
    """What a fetch would do, without doing it (for the confirmation UI).

    Each handle is fetched from its last fetch onward; a new handle gets the
    whole lookback window; older days of the window not stored yet are backfilled.
    """
    store = store or storage_mod.get_storage()
    handles = _select_handles(options, handles_path, store)
    queries = _queries(options, handles, store.load_tweets()["coverage"], now)
    runs = len(_groups(options, queries))
    cap = options.max_items or apify_fetcher.max_items()
    max_tweets = runs * cap
    return {
        "handles": handles,
        "ranges": [{**q, "label": apify_fetcher.describe_query(q)} for q in queries],
        "runs": runs,
        "cap_per_run": cap,
        "max_tweets": max_tweets,
        "max_cost_usd": round(max_tweets / 1000 * PRICE_PER_1K_FREE_PLAN, 4),
    }


def _select_handles(options: FetchOptions, handles_path=HANDLES_PATH, store=None) -> list[str]:
    all_handles = sync_handles(store, handles_path)  # new handles.md entries get an id
    if options.handles is None:  # None = every handle; [] = none selected
        return all_handles
    wanted = {h.lower().lstrip("@") for h in options.handles}
    return [h for h in all_handles if h.lower() in wanted]


def run_fetch(options: FetchOptions | None = None, store=None, client=None,
              handles_path=HANDLES_PATH, now: datetime | None = None,
              progress: Callable[[str], None] | None = None, log_run: bool = True) -> dict:
    """Run Apify for the selected handles and merge the results into storage.

    A failing group is recorded and the remaining groups still run. Returns the
    run report (also appended to the fetch-run log unless log_run is False).
    """
    options = options or FetchOptions()
    store = store or storage_mod.get_storage()
    say = progress or (lambda msg: None)
    started = now or _now()
    handles = _select_handles(options, handles_path, store)
    report = {"started_at": started.isoformat(), "options": asdict(options), "handles": handles,
              "groups": [], "new_posts": 0, "raw_items": 0, "errors": 0}
    if not handles:
        report["errors"] = 1
        report["error"] = "No matching handles in handles.md"
        return report
    if client is None and not token_configured():
        report["errors"] = 1
        report["error"] = "APIFY_TOKEN is not set in .env"
        return report

    data = store.load_tweets()
    posts = {p["id"]: p for p in data["posts"]}
    comment_ids = set(data["comment_ids"])
    coverage = dict(data["coverage"])

    groups = _groups(options, _queries(options, handles, coverage, now))
    for i, group in enumerate(groups, start=1):
        names = list(dict.fromkeys(q["handle"] for q in group))
        label = ("@" + names[0] + " " + apify_fetcher.describe_query(group[0])
                 if len(group) == 1 else f"{len(names)} handles, {len(group)} ranges")
        say(f"Run {i}/{len(groups)}: {label}...")
        result = GroupResult(handles=names, ranges=[apify_fetcher.describe_query(q) for q in group])
        known = {pid: p.get("kind", "post") for pid, p in posts.items()}
        known.update({cid: "comment" for cid in comment_ids})
        raw: list[dict] = []
        try:
            res = apify_fetcher.fetch_posts(
                names, options.days, now or _now(), coverage, client=client, raw_sink=raw,
                known=known, fill_parents=options.fill_threads, cap=options.max_items,
                queries=group)
        except Exception as exc:
            result.error = f"{type(exc).__name__}: {exc}"
            report["errors"] += 1
            say(f"   {label} failed: {result.error}")
        else:
            new = [p for p in res.posts if p["id"] not in posts]
            for p in res.posts:
                posts[p["id"]] = p  # newer copy wins (e.g. thread flags resolved)
            comment_ids |= res.comment_ids
            coverage.update(res.coverage)
            result.run_id, result.raw_items = res.run_id, res.raw_items
            result.kept, result.new_posts = len(res.posts), len(new)
            result.thread_parents_fetched = res.thread_parents_fetched
            result.warnings = res.warnings
            say(f"   {label}: {res.raw_items} items, {len(new)} new tweets")
        if raw:
            store.save_raw(raw, f"_{names[0]}" if len(names) == 1 else "_batch")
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
    opts = FetchOptions(days=days, handles=handles, slice_days=apify_fetcher.SLICE_DAYS)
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
        rows.append({"handle": h, "ranges": [apify_fetcher.describe_query(q) for q in qs],
                     "needs_history": missing_days > 0, "missing_days": missing_days,
                     "max_runs": runs, "max_tweets": tweets})
    return {"days": days, "cap_per_handle": cap, "per_run": per_run, "handles": rows,
            "runs": total_runs, "max_tweets": total_tweets,
            "max_cost_usd": round(total_tweets / 1000 * PRICE_PER_1K_FREE_PLAN, 4)}


def _missing_days(cov: dict | None, days: int, now: datetime) -> int:
    """Days of the backtest window older than what is stored for a handle."""
    window_since, _ = apify_fetcher.window_dates(days, now)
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
    slices = -(-missing_days // apify_fetcher.SLICE_DAYS)
    return new + slices + -(-cap // per_run)


def _history_per_run(cap: int, max_items: int | None) -> int:
    per_run = max_items or apify_fetcher.max_items()
    plan_cap = apify_fetcher.plan_item_cap()
    if plan_cap:
        per_run = min(per_run, plan_cap)  # asking for more is wasted on a capped plan
    return max(apify_fetcher.MIN_ITEMS_PER_TERM, min(per_run, cap))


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
            f"{apify_fetcher.SLICE_DAYS} days at a time")
        first = FetchOptions(days=days, handles=[h], slice_days=apify_fetcher.SLICE_DAYS)
        coverage = store.load_tweets()["coverage"]
        max_rounds = _max_rounds(_queries(first, [h], coverage, now),
                                 _missing_days(coverage.get(h.lower()), days, now or _now()),
                                 cap, per_run)
        while spent < cap and rounds < max_rounds:
            before = store.load_tweets()["coverage"].get(h.lower(), {}).get("since")
            opts = FetchOptions(days=days, handles=[h], fill_threads=fill_threads,
                                max_items=max(apify_fetcher.MIN_ITEMS_PER_TERM, min(per_run, cap - spent)),
                                kinds=None if rounds == 0 else ("window", "backfill"),
                                slice_days=apify_fetcher.SLICE_DAYS)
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
    """Re-classify every saved raw file (no credits unless fill_threads)."""
    store = store or storage_mod.get_storage()
    raw = store.load_raw()
    if not raw:
        return {"error": "No raw files to rebuild from"}
    handles = parse_handles(handles_path)
    parents: list[dict] = []
    kept, comments, fetched = apify_fetcher.resolve_threads(
        raw, handles, client=client, raw_sink=parents, fill_parents=fill_threads)
    if parents:
        store.save_raw(parents, "_thread_parents")
    old = store.load_tweets()
    store.save_tweets(kept, set(old["comment_ids"]) | comments, old["coverage"])
    return {"kept": len(kept), "comments": len(comments), "thread_parents_fetched": fetched,
            "threads_missing_parts": len(apify_fetcher.missing_parent_ids(kept))}


def freeze_snapshot(store=None) -> dict:
    """Copy the stored tweets into the demo snapshot (the Demo dataset)."""
    store = store or storage_mod.get_storage()
    data = store.load_tweets()
    if not data["posts"]:
        return {"error": "No stored tweets to snapshot"}
    snapshot = {
        "fetched_at": data["updated_at"] or _now().isoformat(),
        "frozen_at": _now().isoformat(),
        "handles": sorted({p["handle"] for p in data["posts"]}, key=str.lower),
        "posts": data["posts"],
    }
    store.save_snapshot(snapshot)
    return {"posts": len(data["posts"]), "handles": len(snapshot["handles"])}


def status(store=None, handles_path=HANDLES_PATH) -> dict:
    """Per-handle view of what is stored (for the Fetch page and the CLI)."""
    store = store or storage_mod.get_storage()
    handles = sync_handles(store, handles_path)
    data = store.load_tweets()
    ids = ({r["handle"].lower(): r["id"] for r in store.list_handles()}
           if hasattr(store, "list_handles") else {})
    rows = []
    for h in handles:
        mine = [p for p in data["posts"] if p["handle"].lower() == h.lower()]
        cov = data["coverage"].get(h.lower(), {})
        rows.append({
            "id": ids.get(h.lower()),
            "handle": h,
            "tweets": len(mine),
            "thread_replies": sum(p.get("kind") == "thread_reply" for p in mine),
            "oldest": min((p["created_at"] for p in mine), default=None),
            "newest": max((p["created_at"] for p in mine), default=None),
            "last_fetched": cov.get("fetched_at"),
            "stored_since": cov.get("since"),
        })
    runs = store.list_runs()
    return {"token": token_configured(), "actor": apify_fetcher.actor_id(),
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
    f.add_argument("--batched", action="store_true", help="one run for all handles")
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
    sub.add_parser("snapshot")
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
        opts = FetchOptions(days=args.days, handles=args.handles, per_handle=not args.batched,
                            fill_threads=not args.no_threads, max_items=args.max_items)
        p = plan(opts)
        for r in p["ranges"]:
            print(f"  @{r['handle']:<18} {r['label']}")
        print(f"{p['runs']} run(s), up to {p['max_tweets']} tweets "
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
    if args.cmd == "snapshot":
        print(freeze_snapshot())
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

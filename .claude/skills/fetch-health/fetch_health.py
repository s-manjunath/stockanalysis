"""Recent fetch runs and the scheduler lock. Reads only; never fetches.

Run from the project root.
"""
import argparse
import json
import os
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

sys.path.insert(0, os.getcwd())
from stocktracker import scheduler  # noqa: E402

RUN_TABLES = (("Board tweets", "fetch_runs", "new_posts"),
              ("Analysis tweets", "bt_fetch_runs", "new_posts"),
              ("YouTube", "yt_fetch_runs", "new_videos"))


def problems(report: dict) -> list[str]:
    """Every error and warning in a run report, without repeats."""
    found = [report.get("error")]
    for group in report.get("groups") or []:
        found += [group.get("error"), *(group.get("warnings") or [])]
    for channel in report.get("channels") or []:
        if channel.get("note"):
            found.append(f"{channel['handle']}: {channel['note']}")
    return list(dict.fromkeys(str(p) for p in found if p))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("-n", type=int, default=5, help="runs to show per kind")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    db = Path("data/tracker.db")
    if not db.exists():
        sys.exit("No data/tracker.db here. Run from the main folder.")

    lock = scheduler.LOCK_PATH
    if not lock.exists():
        print("Scheduler lock: free")
    else:
        hours = (time.time() - lock.stat().st_mtime) / 3600
        stale = scheduler._is_stale(lock, time.time)
        print(f"Scheduler lock: held for {hours:.1f} h, "
              f"{'stale (the next run clears it)' if stale else 'a run appears to be going'}")

    with closing(sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)) as conn:
        for title, table, new in RUN_TABLES:
            rows = conn.execute(
                f"SELECT started_at, finished_at, {new}, errors, report FROM {table} "
                "ORDER BY id DESC LIMIT ?", (args.n,)).fetchall()
            print(f"\n{title}: {'last ' + str(len(rows)) + ' runs, newest first' if rows else 'no runs'}")
            for started, finished, count, errors, report in rows:
                print(f"  {(started or '?')[:16]}  {count or 0:>4} new  {errors or 0} errors"
                      f"{'' if finished else '  (did not finish)'}")
                for text in problems(json.loads(report))[:4]:
                    print(f"      {text[:200]}")


if __name__ == "__main__":
    main()

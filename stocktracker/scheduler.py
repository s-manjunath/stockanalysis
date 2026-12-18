"""Scheduled fetch: X tweets for every approved handle, then YouTube videos.

Run by Windows Task Scheduler once a day, in the morning (see scripts/install_schedule.ps1):
    python -m stocktracker.scheduler run [--slot morning|evening] [--dry-run]
    python -m stocktracker.scheduler status

The tweet fetch spends Apify credits. Each handle goes back to its previous
fetch, so a second run in a day only pays for the new tweets.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from stocktracker import config, storage
from stocktracker.fetching import daily, fetcher
from stocktracker.youtube import fetch as yt_fetch

LOG_PATH = config.DATA_DIR / "logs" / "scheduler.log"
LOCK_PATH = config.DATA_DIR / "scheduler.lock"
STALE_LOCK_SECONDS = 6 * 3600       # unreadable lock file
REUSED_PID_SECONDS = 24 * 3600      # a live id on a lock this old is a reused id

log = logging.getLogger("scheduler")


class AlreadyRunning(Exception):
    pass


def pid_alive(pid: int) -> bool:
    """Is a process with this id running? (os.kill(pid, 0) would kill it on Windows.)"""
    if pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except OSError:
            return True
        return True
    import ctypes
    k32 = ctypes.windll.kernel32
    handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return k32.GetLastError() == 5  # access denied: it exists
    try:
        code = ctypes.c_ulong()
        return bool(k32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
    finally:
        k32.CloseHandle(handle)


def _is_stale(path: Path, now, alive=pid_alive) -> bool:
    """A lock is a crashed run's when its process is gone. A run that is merely stuck
    (the PC slept in a wait) keeps its lock however old it is; only a lock older than
    STALE_LOCK_SECONDS whose id cannot be read, or an id reused after days, is dropped."""
    try:
        age = now() - path.stat().st_mtime
        pid = int(path.read_text().strip())
    except FileNotFoundError:
        return False
    except ValueError:
        return age > STALE_LOCK_SECONDS
    if not alive(pid):
        return True
    return age > REUSED_PID_SECONDS


@contextmanager
def lock(path: Path | None = None, now=time.time, alive=pid_alive):
    """One scheduled run at a time, held by this process while it lives."""
    path = path or LOCK_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and _is_stale(path, now, alive):
        path.unlink(missing_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise AlreadyRunning(f"another scheduled run holds {path.name}") from None
    mine = str(os.getpid())
    try:
        os.write(fd, mine.encode())
        os.close(fd)
        yield
    finally:  # never remove a lock another run has since taken over
        try:
            if path.read_text().strip() == mine:
                path.unlink(missing_ok=True)
        except OSError:
            pass


def setup_logging(path: Path = LOG_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    log.setLevel(logging.INFO)
    log.handlers.clear()
    for handler in (logging.FileHandler(path, encoding="utf-8"), logging.StreamHandler()):
        handler.setFormatter(fmt)
        log.addHandler(handler)


def run_tweets(store, handles_path=config.HANDLES_PATH, **kw) -> dict:
    """Every approved handle since its previous fetch, one at a time."""
    _, approved = daily.due_handles(store, handles_path)
    log.info("Tweets: %d approved handle(s)", len(approved))
    report = daily.run(approved, store, handles_path, daily.gap_minutes() * 60,
                       progress=log.info, **kw)
    for r in report["results"]:
        log.info("  @%s: %s", r["handle"], r["message"])
    if report["stopped"] == "limit":
        log.warning("Apify usage limit reached: tweet fetch stopped.")
    return report


def run_videos(store) -> dict:
    report = yt_fetch.run_fetch(store=store, progress=log.info)
    log.info("YouTube: %d new videos, %d transcripts, %d errors. %s", report["new_videos"],
             report["transcripts"], report["errors"], report["error"] or "")
    return report


def run(slot: str = "manual", dry_run: bool = False, store=None) -> int:
    """Tweets, then videos. Each part is independent: one failing does not skip the other.

    Exit code 0 when both finished cleanly, 1 otherwise.
    """
    store = store or storage.get_storage()
    if dry_run:
        due, approved = daily.due_handles(store, config.HANDLES_PATH)
        log.info("Dry run (%s): would fetch %d approved handle(s) since their last fetch "
                 "(%d not yet fetched today), then every YouTube channel. Nothing fetched.",
                 slot, len(approved), len(due))
        return 0
    try:
        with lock():
            log.info("Scheduled run started (%s)", slot)
            ok = True
            for name, part in (("Tweets", lambda: run_tweets(store)),
                               ("YouTube", lambda: run_videos(store))):
                try:
                    report = part()
                    if report.get("stopped") or report.get("error") or report.get("errors"):
                        ok = False
                except Exception:  # keep going: the other part may still work
                    log.exception("%s fetch crashed", name)
                    ok = False
            log.info("Scheduled run finished (%s): %s", slot, "ok" if ok else "with problems")
            return 0 if ok else 1
    except AlreadyRunning as exc:
        log.warning("Skipped: %s", exc)
        return 2


def status() -> int:
    print(f"Lock: {'held' if LOCK_PATH.exists() else 'free'}")
    if LOG_PATH.exists():
        lines = LOG_PATH.read_text(encoding="utf-8", errors="replace").splitlines()
        print(f"Last log lines ({LOG_PATH}):")
        print("\n".join(lines[-15:]))
    else:
        print("No scheduled run yet.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m stocktracker.scheduler", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--slot", default="manual", choices=("morning", "evening", "manual"))
    r.add_argument("--dry-run", action="store_true", help="show what would run, fetch nothing")
    sub.add_parser("status")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if args.cmd == "status":
        return status()
    setup_logging()
    return run(args.slot, args.dry_run)


if __name__ == "__main__":
    sys.exit(main())

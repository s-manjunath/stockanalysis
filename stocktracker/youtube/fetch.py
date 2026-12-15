"""Fetch recent videos and their captions for the channels in youtube.md.

    python -m stocktracker.youtube.fetch status            # what is stored
    python -m stocktracker.youtube.fetch fetch --dry-run   # what a fetch would do
    python -m stocktracker.youtube.fetch fetch [--days 7] [--channels @name ...]

Free (no Apify, no model). Videos already stored with their captions are not asked
for again.
"""
from __future__ import annotations

import argparse
import random
import sys
import threading
from datetime import datetime, timedelta, timezone
from typing import Callable

from stocktracker import config
from stocktracker import storage
from stocktracker.youtube import source
from stocktracker.youtube.channels import sync_channels

TABS = ("videos", "streams")  # Shorts are their own tab and are not fetched
SCAN_LIMIT = 40               # newest entries looked at per tab
OLDER_TO_STOP = 3             # this many older videos in a row end a tab
MEMBERS_ONLY_STOP = 3         # this many members-only videos in a row end the channel
# Random waits (seconds) so YouTube does not see a steady rhythm of requests and block us.
# YOUTUBE_PAUSE_SCALE in .env multiplies both.
REQUEST_PAUSE = (3.0, 6.0)    # after every request to YouTube
CHANNEL_PAUSE = (20.0, 40.0)  # before each channel after the first
MAX_TRANSCRIPT_CHARS = 200_000  # several hours of speech; never cut, only skipped
SETTLED = ("ok", "unsupported_language", "too_long")  # nothing more to get

_lock = threading.Lock()


def _wait(pause: Callable[[float], object], span: tuple[float, float]) -> float:
    seconds = random.uniform(*span) * config.youtube_pause_scale()
    pause(seconds)
    return seconds


def _transcript(client, video: dict) -> tuple[str, str | None, dict | None]:
    """(status, note, transcript) for one video."""
    track = video["track"]
    if not track:
        spoken = video["language"]
        if spoken and spoken not in source.LANGUAGES:
            return "unsupported_language", f"Spoken language: {spoken}", None
        return "no_captions", "No English or Hindi captions yet", None
    try:
        segs = client.captions(track)
    except source.BlockedError:
        raise
    except source.YouTubeError as exc:
        return "error", str(exc), None
    if not segs:
        return "no_captions", "The captions were empty", None
    chars = sum(len(text) for _, text in segs)
    if chars > MAX_TRANSCRIPT_CHARS:
        return "too_long", f"{chars:,} characters of captions", None
    return "ok", None, {"language": track[0], "kind": track[1], "segments": segs}


def _fetch_channel(channel: dict, store, client, cutoff: datetime, result: dict,
                   say, pause, stop: threading.Event) -> None:
    known = store.yt_known_videos(channel["id"])
    name = channel["title"] or channel["handle"]
    for tab in TABS:
        if stop.is_set():
            break
        listing = client.channel_videos(channel["url"], tab, SCAN_LIMIT)
        _wait(pause, REQUEST_PAUSE)
        store.yt_update_channel(channel["id"], channel_id=listing["channel_id"],
                                title=listing["title"])
        name = listing["title"] or name
        older = members = 0
        for video_id in listing["ids"]:
            if older >= OLDER_TO_STOP or members >= MEMBERS_ONLY_STOP or stop.is_set():
                break
            stored = known.get(video_id)
            if stored:
                if config.parse_dt(stored["published_at"]) < cutoff:
                    older += 1
                    continue
                if stored["transcript_status"] in SETTLED:
                    older = 0
                    continue
            try:
                video = client.video(video_id)
                _wait(pause, REQUEST_PAUSE)
                if video["live_now"]:
                    continue
                if config.parse_dt(video["published_at"]) < cutoff:
                    older += 1
                    continue
                older = members = 0
                status, note, transcript = _transcript(client, video)
                if video["track"]:  # the captions were a request of their own
                    _wait(pause, REQUEST_PAUSE)
            except source.BlockedError:
                raise
            except source.YouTubeError as exc:  # premiere, members only, removed...
                _wait(pause, REQUEST_PAUSE)  # the failed request was one too
                if source.is_members_only(exc):  # nothing to read, and nothing to fix
                    members += 1
                    say(f"{name}: {video_id} is members-only")
                    continue
                result["errors"] += 1
                result["note"] = result["note"] or f"A video was skipped: {exc}"
                say(f"{name}: skipped {video_id}: {exc}")
                continue
            store.yt_save_video({**video, "channel_ref": channel["id"],
                                 "transcript_status": status, "transcript_note": note}, transcript)
            result["new_videos"] += stored is None
            result["transcripts"] += status == "ok"
            result["errors"] += status == "error"
            say(f"{name}: {video['title'][:70]} ({'captions saved' if transcript else note})")
        else:
            if len(listing["ids"]) >= SCAN_LIMIT and older < OLDER_TO_STOP:
                result["note"] = f"Only the newest {SCAN_LIMIT} {tab} were looked at."
        if members >= MEMBERS_ONLY_STOP:
            result["note"] = ("Its newest videos are members-only, so there is nothing to read. "
                              "Remove it from youtube.md if it never posts public videos.")
            return


def plan(store=None, channels: list[str] | None = None, path=None) -> list[dict]:
    """The channels a fetch would read. No network."""
    store = store or storage.get_storage()
    active = sync_channels(store, path)
    if channels:
        wanted = {c.lower() for c in channels}
        active = [c for c in active if c["handle"].lower() in wanted]
    return active


def run_fetch(days: int | None = None, channels: list[str] | None = None, store=None,
              client=None, path=None, progress: Callable[[str], None] | None = None,
              now: datetime | None = None, pause: Callable[[float], object] | None = None,
              stop: threading.Event | None = None) -> dict:
    """Fetch the last `days` of videos. Each video is saved as it arrives."""
    store = store or storage.get_storage()
    days = days or config.youtube_lookback_days()
    now = now or datetime.now(timezone.utc).replace(microsecond=0)
    say = progress or (lambda msg: None)
    stop = stop or threading.Event()
    pause = pause or stop.wait  # so Stop also ends a pause
    report = {"started_at": now.isoformat(), "days": days, "channels": [], "new_videos": 0,
              "transcripts": 0, "errors": 0, "error": None, "blocked": False}
    if not client and (reason := source.missing()):
        return {**report, "finished_at": now.isoformat(), "error": reason, "errors": 1}
    client = client or source.YouTubeClient()

    with _lock:  # two fetches never overlap
        for number, channel in enumerate(plan(store, channels, path)):
            if stop.is_set():
                break
            if number:
                say(f"Waiting before the next channel ({_wait(pause, CHANNEL_PAUSE):.0f} s)...")
                if stop.is_set():
                    break
            result = {"handle": channel["handle"], "new_videos": 0, "transcripts": 0,
                      "errors": 0, "note": None}
            say(f"Reading {channel['handle']}...")
            done = False
            try:
                _fetch_channel(channel, store, client, now - timedelta(days=days), result,
                               say, pause, stop)
                done = not stop.is_set()
            except source.BlockedError as exc:
                report["blocked"] = True
                report["error"] = result["note"] = (f"YouTube is refusing requests: {exc}. "
                                                    "Wait about an hour before fetching again.")
                result["errors"] += 1
            except source.YouTubeError as exc:
                result["errors"] += 1
                result["note"] = str(exc)
            if done:
                store.yt_update_channel(channel["id"], last_fetched_at=now.isoformat())
            report["channels"].append(result)
            for key in ("new_videos", "transcripts", "errors"):
                report[key] += result[key]
            if report["blocked"]:
                break
        report["finished_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        store.yt_append_run(report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m stocktracker.youtube.fetch",
                                     description=__doc__.split("\n")[0])
    parser.add_argument("command", choices=("status", "fetch"))
    parser.add_argument("--days", type=int)
    parser.add_argument("--channels", nargs="+")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):  # Hindi titles on a Windows console
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    store = storage.get_storage()
    channels = plan(store, args.channels)
    if args.command == "status" or args.dry_run:
        if args.dry_run:
            days = args.days or config.youtube_lookback_days()
            print(f"Would read the last {days} days of {len(channels)} channel(s). Free.")
        for c in channels:
            print(f"{c['handle']:<30} {c['videos']:>4} videos, {c['transcripts']:>4} with captions, "
                  f"last fetched {c['last_fetched_at'] or 'never'}")
        return 0
    report = run_fetch(args.days, args.channels, store=store, progress=print)
    print(f"{report['new_videos']} new videos, {report['transcripts']} transcripts, "
          f"{report['errors']} errors. {report['error'] or ''}".strip())
    return 1 if report["error"] else 0


if __name__ == "__main__":
    sys.exit(main())

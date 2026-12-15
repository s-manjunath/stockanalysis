"""The only code that talks to YouTube, through yt-dlp. Free: no key, no Apify.

Only page data and caption files are read; no video or audio is downloaded.
"""
from __future__ import annotations

import json
import shutil
import sysconfig
from datetime import datetime, timezone
from pathlib import Path

LANGUAGES = ("en", "hi")  # captions the analysis can read
LIVE_NOW = ("is_live", "is_upcoming", "post_live")
# Parts of YouTube's messages that mean "stop asking for a while".
BLOCKED = ("429", "too many requests", "not a bot", "rate-limited", "rate limited")


class YouTubeError(Exception):
    """One channel or video could not be read."""


class BlockedError(YouTubeError):
    """YouTube is refusing requests: the whole fetch should stop."""


def _deno() -> str | None:
    """yt-dlp needs a JavaScript runtime; pip puts Deno beside Python's scripts."""
    found = shutil.which("deno")
    if found:
        return found
    for name in ("deno.exe", "deno"):
        path = Path(sysconfig.get_path("scripts")) / name
        if path.exists():
            return str(path)
    return None


def missing() -> str | None:
    """Why a fetch is impossible, or None."""
    install = 'run `python -m pip install "yt-dlp[default,deno]"`, then restart the app.'
    try:
        import yt_dlp  # noqa: F401
    except ImportError:
        return f"yt-dlp is not installed: {install}"
    if not _deno():
        return f"Deno was not found: {install}"
    return None


class _Quiet:
    def debug(self, msg): pass
    def info(self, msg): pass
    def warning(self, msg): pass
    def error(self, msg): pass


def _youtube_dl(options: dict):
    import yt_dlp
    deno = _deno()
    return yt_dlp.YoutubeDL({
        "quiet": True, "skip_download": True, "logger": _Quiet(), "socket_timeout": 30,
        **({"js_runtimes": {"deno": {"path": deno}}} if deno else {}), **options})


def _fail(exc: Exception) -> YouTubeError:
    text = str(exc).replace("ERROR: ", "")[:300]
    kind = BlockedError if any(s in text.lower() for s in BLOCKED) else YouTubeError
    return kind(text)


def is_members_only(exc: Exception) -> bool:
    """True when YouTube says the video is for channel members."""
    text = str(exc).lower()
    return "members-only" in text or "join this channel" in text


def pick_track(info: dict) -> tuple[str, str, list] | None:
    """(language, manual/auto, formats) of the captions to read, or None.

    Creator-written captions come first, then YouTube's own captions in the spoken
    language. Auto-translated captions are never used."""
    manual: dict[str, list] = {}
    for key, formats in (info.get("subtitles") or {}).items():
        manual.setdefault(key.split("-")[0], formats)
    for lang in LANGUAGES:
        if lang in manual:
            return lang, "manual", manual[lang]
    auto = info.get("automatic_captions") or {}
    for lang in LANGUAGES:
        if f"{lang}-orig" in auto:
            return lang, "auto", auto[f"{lang}-orig"]
    spoken = (info.get("language") or "").split("-")[0]
    if spoken in LANGUAGES and spoken in auto:
        return spoken, "auto", auto[spoken]
    return None


def segments(captions: dict) -> list[list]:
    """[[start_seconds, text], ...] from YouTube's json3 captions."""
    out = []
    for event in captions.get("events", []):
        text = "".join(s.get("utf8", "") for s in event.get("segs") or []).strip()
        if text:
            out.append([int(event.get("tStartMs", 0) // 1000), text])
    return out


class YouTubeClient:
    def channel_videos(self, url: str, tab: str, limit: int) -> dict:
        """{channel_id, title, ids} of a channel tab ("videos" or "streams"), newest first."""
        try:
            with _youtube_dl({"extract_flat": True, "playlistend": limit}) as ydl:
                listing = ydl.extract_info(f"{url}/{tab}", download=False)
        except Exception as exc:
            if "does not have a" in str(exc):  # many channels have no streams tab
                return {"channel_id": None, "title": None, "ids": []}
            raise _fail(exc) from None
        return {"channel_id": listing.get("channel_id"), "title": listing.get("channel"),
                "ids": [e["id"] for e in listing.get("entries") or [] if e.get("id")]}

    def video(self, video_id: str) -> dict:
        """One video's details, with `track` naming the captions to read (or None)."""
        url = f"https://www.youtube.com/watch?v={video_id}"
        try:
            with _youtube_dl({}) as ydl:
                info = ydl.extract_info(url, download=False)
        except Exception as exc:
            raise _fail(exc) from None
        stamp = info.get("release_timestamp") or info.get("timestamp")
        if not stamp:
            raise YouTubeError("YouTube gave no publish time")
        live = info.get("live_status")
        return {"video_id": video_id, "url": url, "title": info.get("title") or video_id,
                "description": info.get("description") or "",
                "published_at": datetime.fromtimestamp(stamp, timezone.utc).isoformat(),
                "duration_seconds": int(info.get("duration") or 0) or None,
                "kind": "live" if live == "was_live" else "video",
                "live_now": live in LIVE_NOW,
                "language": (info.get("language") or "").split("-")[0] or None,
                "track": pick_track(info)}

    def captions(self, track: tuple) -> list[list]:
        fmt = next((f for f in track[2] if f.get("ext") == "json3"), None)
        if not fmt:
            raise YouTubeError("no json3 caption format")
        try:
            with _youtube_dl({}) as ydl:
                raw = ydl.urlopen(fmt["url"]).read()
            return segments(json.loads(raw.decode("utf-8")))
        except Exception as exc:
            raise _fail(exc) from None

"""The tracked channels: youtube.md, mirrored into storage."""
from __future__ import annotations

import re
from pathlib import Path

from stocktracker import config

_LINE_RE = re.compile(
    r"""^(?:[-*+]\s+)?                                        # optional list bullet
        (?:<?(?:https?://)?(?:www\.|m\.)?youtube\.com/)?      # optional URL
        (@[\w.\-]{3,60}|channel/UC[\w\-]{22}|(?:c|user)/[\w.\-]{1,100})
        (?:[/?#]\S*)?>?\s*$""",
    re.VERBOSE,
)


def parse_channels(path: Path | str | None = None) -> list[tuple[str, str]]:
    """(handle, url) per channel line. Headings and prose are ignored; duplicates dropped."""
    path = Path(path or config.YOUTUBE_PATH)
    if not path.exists():
        return []
    out: dict[str, tuple[str, str]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if match := _LINE_RE.match(line.strip()):
            handle = match.group(1)
            out.setdefault(handle.lower(), (handle, f"https://www.youtube.com/{handle}"))
    return list(out.values())


def sync_channels(store, path: Path | str | None = None) -> list[dict]:
    """Mirror youtube.md into the yt_channels table. Returns the active channels."""
    return store.yt_sync_channels(parse_channels(path))

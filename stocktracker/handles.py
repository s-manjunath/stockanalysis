"""The tracked handles: handles.md, mirrored into storage."""
from __future__ import annotations

import re
from pathlib import Path

from stocktracker import config
from stocktracker import storage as storage_mod

_HANDLE_RE = re.compile(
    r"""^(?:[-*+]\s+)?                                    # optional list bullet
        (?:<?https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/)?  # optional URL
        @?([A-Za-z0-9_]{1,15})                              # the username
        (?:[/?#][^\s]*)?>?\s*$""",
    re.VERBOSE,
)


def parse_handles(path: Path | str = config.HANDLES_PATH) -> list[str]:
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


def sync_handles(store=None, path: Path | str = config.HANDLES_PATH) -> list[str]:
    """Tracked handles: handles.md is the source of truth, mirrored into the
    store's handles table (new handles get an id; removed ones become inactive).
    The store's source decides how its list file is parsed."""
    from stocktracker import sources  # lazy: sources imports this module

    store = store or storage_mod.get_storage()
    handles = sources.get(getattr(store, "source", "x")).parse_handles(path)
    if hasattr(store, "sync_handles"):
        store.sync_handles(handles)
    return handles

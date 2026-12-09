"""The places handles come from. Only X (Twitter) today.

To add another source: give it an entry here (its own list file and parser) and
write its fetcher. Storage keeps every source's handles and tweets apart
(`store.for_source(key)`), and the UI shows a source picker once there are two.
Fetching (stocktracker/fetching/) is X-specific.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from stocktracker import config
from stocktracker.handles import parse_handles


@dataclass(frozen=True)
class Source:
    key: str                                   # stored in handles.source
    label: str
    handles_path: Path
    parse_handles: Callable[[Path], list[str]]
    profile_url: str                           # "{handle}" is replaced

    def url(self, handle: str) -> str:
        return self.profile_url.format(handle=handle)


SOURCES = {
    "x": Source("x", "X (Twitter)", config.HANDLES_PATH, parse_handles,
                "https://x.com/{handle}"),
}


def get(key: str = "x") -> Source:
    return SOURCES[key]

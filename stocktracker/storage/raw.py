"""Raw Apify output, one file per run, kept for RAW_KEEP_DAYS (for "Rebuild")."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

RAW_GLOB = "apify_raw_*.json"
RAW_KEEP_DAYS = 7


def prune(folder: Path, now: datetime | None = None) -> int:
    """Delete raw files older than RAW_KEEP_DAYS, by the time in their name."""
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=RAW_KEEP_DAYS)
    removed = 0
    for path in folder.glob(RAW_GLOB):
        try:
            saved = datetime.strptime(path.name[10:25], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
        except ValueError:
            continue  # not one of ours
        if saved < cutoff:
            path.unlink(missing_ok=True)
            removed += 1
    return removed


class RawStore:
    def save_raw(self, items: list[dict], suffix: str = "") -> str:
        """Raw Apify output: data/raw/ for the Stock Board, data/raw/backtest/ for the analysis."""
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        path = self.raw_dir / f"apify_raw_{stamp}{suffix}.json"
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(items, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        tmp.replace(path)  # readers never see half a file
        prune(self.raw_dir)
        return path.name

    def load_raw(self) -> list[dict]:
        items: list[dict] = []
        for path in sorted(self.raw_dir.glob(RAW_GLOB)):
            try:
                items += json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
        return items

    def prune_raw(self) -> int:
        return prune(self.raw_dir)

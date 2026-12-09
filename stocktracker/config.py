"""Where things live, settings from .env, and India time."""
from __future__ import annotations

import os
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
HANDLES_PATH = BASE_DIR / "handles.md"
SYMBOLS_PATH = DATA_DIR / "nse_symbols.json"

IST = ZoneInfo("Asia/Kolkata")
DEFAULT_DAYS = 7


def default_lookback_days() -> int:
    """DEFAULT_LOOKBACK_DAYS from .env, falling back to 7."""
    try:
        value = int(os.getenv("DEFAULT_LOOKBACK_DAYS", DEFAULT_DAYS))
        return value if value >= 1 else DEFAULT_DAYS
    except ValueError:
        return DEFAULT_DAYS


def parse_dt(value: str) -> datetime:
    """An ISO time as stored; without an offset it is UTC."""
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def ist_day(value: str) -> date:
    """Calendar day of a time in India (a 10pm UTC tweet is already the next day in IST)."""
    return parse_dt(value).astimezone(IST).date()


def today_ist(now: datetime | None = None) -> date:
    return (now or datetime.now(timezone.utc)).astimezone(IST).date()

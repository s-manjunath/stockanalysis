"""Finds NSE symbols in tweet text (data/nse_symbols.json)."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable

from stocktracker import config

# Trading jargon / market words that look like tickers but are not stocks.
JARGON = {
    "IPO", "NSE", "BSE", "SEBI", "RSI", "EMA", "ATH", "CMP", "SL", "TGT", "FII", "DII",
    "SMA", "MACD", "VWAP", "ATL", "OI", "PE", "CE", "FNO", "F&O", "EPS", "PAT", "ROE",
    "ROCE", "YOY", "QOQ", "Q1", "Q2", "Q3", "Q4", "FY", "GDP", "RBI", "USD", "INR",
    "NIFTY", "NIFTY50", "BANKNIFTY", "FINNIFTY", "SENSEX", "MIDCAP", "SMALLCAP",
    "BUY", "SELL", "LONG", "SHORT", "HOLD", "STOP", "LOSS", "TARGET", "BTST", "STBT",
    "DYOR", "NFA", "SIP", "MF", "ETF", "QIP", "OFS", "PSU", "AI", "IT", "EV", "CEO",
    "CFO", "MD", "AGM", "EGM", "GST", "US", "UK", "THE", "AND", "FOR", "NEW", "NOW",
    "ALL", "TOP", "BIG", "LTP", "HNI", "NRI", "DMA", "ADX", "ATR", "VIX", "IMO",
}


def load_symbols(path: Path | str | None = None) -> dict[str, dict]:
    path = Path(path or config.SYMBOLS_PATH)
    if not path.exists():
        raise FileNotFoundError(
            f"{path.name} not found. Run `python -m stocktracker.setup_symbols` once to create it."
        )
    return json.loads(path.read_text(encoding="utf-8"))


class SymbolMatcher:
    """Finds canonical NSE symbols in free text."""

    _TAG_RE = re.compile(r"[$#]([A-Za-z][A-Za-z0-9&\-]{0,19})")
    _UPPER_RE = re.compile(r"(?<![\w$#&\-])([A-Z][A-Z0-9&\-]*[A-Z0-9]|[A-Z]{2,})(?![\w&])")

    def __init__(self, symbols: dict[str, dict], jargon: Iterable[str] = JARGON):
        self.symbols = symbols
        self.jargon = {j.upper() for j in jargon}
        multi: dict[str, str] = {}   # lowercased multi-word alias -> symbol
        single: dict[str, str] = {}  # exact-case single-word alias -> symbol
        for sym, info in symbols.items():
            for alias in info.get("aliases", []):
                alias = alias.strip()
                if not alias or alias.upper() in self.jargon:
                    continue
                if " " in alias:
                    multi.setdefault(alias.lower(), sym)
                elif len(alias) >= 3:
                    single.setdefault(alias, sym)
        self._multi, self._single = multi, single
        self._multi_re = self._alternation(multi, re.IGNORECASE)
        self._single_re = self._alternation(single, 0)

    @staticmethod
    def _alternation(aliases: dict[str, str], flags: int):
        if not aliases:
            return None
        parts = sorted((re.escape(a) for a in aliases), key=len, reverse=True)
        return re.compile(r"(?<![\w&])(" + "|".join(parts) + r")(?![\w&])", flags)

    def _valid(self, token: str) -> str | None:
        token = token.upper().rstrip("-")
        if token in self.jargon or token not in self.symbols:
            return None
        return token

    def extract(self, text: str) -> set[str]:
        found: set[str] = set()
        for m in self._TAG_RE.finditer(text):           # $TICKER / #TICKER
            if sym := self._valid(m.group(1)):
                found.add(sym)
        for m in self._UPPER_RE.finditer(text):         # bare uppercase TICKER
            if sym := self._valid(m.group(1)):
                found.add(sym)
        masked = text
        if self._multi_re:                              # "Reliance Industries"
            for m in self._multi_re.finditer(text):
                sym = self._multi[m.group(1).lower()]
                if sym not in self.jargon:
                    found.add(sym)
                # Blank out the span so "Reliance Power" can't also match "Reliance".
                masked = masked[:m.start()] + " " * (m.end() - m.start()) + masked[m.end():]
        if self._single_re:                             # "Infosys", "Airtel"
            for m in self._single_re.finditer(masked):
                sym = self._single[m.group(1)]
                if sym not in self.jargon:
                    found.add(sym)
        return found


def extract_symbols(text: str, symbols: dict[str, dict]) -> set[str]:
    """Convenience wrapper (builds a matcher each call; use SymbolMatcher in loops)."""
    return SymbolMatcher(symbols).extract(text)

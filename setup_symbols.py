"""One-time setup: build nse_symbols.json from NSE's official equity list.

Usage:
    python setup_symbols.py            # try NSE, fall back to bundled list
    python setup_symbols.py --offline  # use the bundled list only

Output shape (nse_symbols.json):
    {
      "RELIANCE": {"name": "Reliance Industries Limited",
                   "aliases": ["Reliance Industries", "Reliance"]},
      ...
    }

The main app only ever reads nse_symbols.json; it never calls NSE.
"""
from __future__ import annotations

import csv
import io
import json
import re
import sys
from pathlib import Path

import requests

NSE_EQUITY_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
OUTPUT_PATH = Path(__file__).parent / "nse_symbols.json"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/csv,text/plain,application/octet-stream,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}

# Bundled fallback: major NSE stocks (symbol -> official company name).
FALLBACK_SYMBOLS: dict[str, str] = {
    "RELIANCE": "Reliance Industries Limited",
    "TCS": "Tata Consultancy Services Limited",
    "INFY": "Infosys Limited",
    "HDFCBANK": "HDFC Bank Limited",
    "ICICIBANK": "ICICI Bank Limited",
    "SBIN": "State Bank of India",
    "KOTAKBANK": "Kotak Mahindra Bank Limited",
    "AXISBANK": "Axis Bank Limited",
    "BHARTIARTL": "Bharti Airtel Limited",
    "ITC": "ITC Limited",
    "LT": "Larsen & Toubro Limited",
    "HINDUNILVR": "Hindustan Unilever Limited",
    "BAJFINANCE": "Bajaj Finance Limited",
    "BAJAJFINSV": "Bajaj Finserv Limited",
    "BAJAJ-AUTO": "Bajaj Auto Limited",
    "MARUTI": "Maruti Suzuki India Limited",
    "M&M": "Mahindra & Mahindra Limited",
    "TITAN": "Titan Company Limited",
    "ASIANPAINT": "Asian Paints Limited",
    "ULTRACEMCO": "UltraTech Cement Limited",
    "NESTLEIND": "Nestle India Limited",
    "SUNPHARMA": "Sun Pharmaceutical Industries Limited",
    "DRREDDY": "Dr. Reddy's Laboratories Limited",
    "CIPLA": "Cipla Limited",
    "LUPIN": "Lupin Limited",
    "ZYDUSLIFE": "Zydus Lifesciences Limited",
    "WIPRO": "Wipro Limited",
    "HCLTECH": "HCL Technologies Limited",
    "TECHM": "Tech Mahindra Limited",
    "PERSISTENT": "Persistent Systems Limited",
    "COFORGE": "Coforge Limited",
    "KPITTECH": "KPIT Technologies Limited",
    "TATASTEEL": "Tata Steel Limited",
    "TATAPOWER": "Tata Power Company Limited",
    "TRENT": "Trent Limited",
    "JSWSTEEL": "JSW Steel Limited",
    "HINDALCO": "Hindalco Industries Limited",
    "VEDL": "Vedanta Limited",
    "COALINDIA": "Coal India Limited",
    "NTPC": "NTPC Limited",
    "POWERGRID": "Power Grid Corporation of India Limited",
    "ONGC": "Oil & Natural Gas Corporation Limited",
    "ADANIENT": "Adani Enterprises Limited",
    "ADANIPORTS": "Adani Ports and Special Economic Zone Limited",
    "ADANIGREEN": "Adani Green Energy Limited",
    "BEL": "Bharat Electronics Limited",
    "HAL": "Hindustan Aeronautics Limited",
    "MAZDOCK": "Mazagon Dock Shipbuilders Limited",
    "COCHINSHIP": "Cochin Shipyard Limited",
    "BDL": "Bharat Dynamics Limited",
    "IRFC": "Indian Railway Finance Corporation Limited",
    "RVNL": "Rail Vikas Nigam Limited",
    "IRCTC": "Indian Railway Catering And Tourism Corporation Limited",
    "IREDA": "Indian Renewable Energy Development Agency Limited",
    "SUZLON": "Suzlon Energy Limited",
    "DIXON": "Dixon Technologies (India) Limited",
    "POLYCAB": "Polycab India Limited",
    "CDSL": "Central Depository Services (India) Limited",
    "ANGELONE": "Angel One Limited",
    "DEEPAKNTR": "Deepak Nitrite Limited",
    "PIDILITIND": "Pidilite Industries Limited",
    "DMART": "Avenue Supermarts Limited",
    "PNB": "Punjab National Bank",
    "BANKBARODA": "Bank of Baroda",
    "CANBK": "Canara Bank",
    "YESBANK": "Yes Bank Limited",
    "IDEA": "Vodafone Idea Limited",
    "ETERNAL": "Eternal Limited",
    "NYKAA": "FSN E-Commerce Ventures Limited",
    "PAYTM": "One 97 Communications Limited",
    "TATAELXSI": "Tata Elxsi Limited",
    "TATACHEM": "Tata Chemicals Limited",
    "TATACOMM": "Tata Communications Limited",
    "BSE": "BSE Limited",
}

# Hand-curated short aliases people actually type on FinTwit.
EXTRA_ALIASES: dict[str, list[str]] = {
    "RELIANCE": ["Reliance", "RIL"],
    "TCS": ["Tata Consultancy"],
    "SBIN": ["SBI"],
    "BHARTIARTL": ["Airtel", "Bharti Airtel"],
    "LT": ["L&T", "Larsen"],
    "HINDUNILVR": ["HUL"],
    "M&M": ["Mahindra"],
    "SUNPHARMA": ["Sun Pharma"],
    "DRREDDY": ["Dr Reddy", "Dr Reddys"],
    "ZYDUSLIFE": ["Zydus"],
    "HCLTECH": ["HCL Tech"],
    "TATAPOWER": ["Tata Power"],
    "TATASTEEL": ["Tata Steel"],
    "ULTRACEMCO": ["UltraTech"],
    "ASIANPAINT": ["Asian Paints"],
    "MAZDOCK": ["Mazagon Dock"],
    "COCHINSHIP": ["Cochin Shipyard"],
    "IDEA": ["Vodafone Idea"],
    "DMART": ["DMart", "Avenue Supermarts"],
    "ETERNAL": ["Zomato"],
    "NYKAA": ["Nykaa"],
    "PAYTM": ["Paytm"],
    "DIXON": ["Dixon Tech"],
    "POWERGRID": ["Power Grid"],
    "ADANIENT": ["Adani Enterprises"],
    "ADANIPORTS": ["Adani Ports"],
    "KOTAKBANK": ["Kotak Bank"],
}

_SUFFIX_RE = re.compile(r"[\s,.-]*\b(limited|ltd\.?)\s*$", re.IGNORECASE)
_PAREN_RE = re.compile(r"\s*\((india|i)\)\s*", re.IGNORECASE)

# Aliases that are too generic to match on their own.
GENERIC_ALIASES = {
    "india", "indian", "bank", "industries", "india industries", "limited",
    "the", "and", "company", "corporation", "finance", "capital", "power",
    "energy", "steel", "global", "international", "enterprises", "holdings",
    "services", "systems", "technologies", "infra", "life", "vision", "gold",
    "focus", "future", "prime", "smart", "bliss", "star", "super", "best",
}


def clean_alias(name: str) -> str:
    """Strip "Limited"/"Ltd" (and "(India)") from a company name."""
    alias = _PAREN_RE.sub(" ", name)
    alias = _SUFFIX_RE.sub("", alias)
    return re.sub(r"\s+", " ", alias).strip(" ,.-")


def build_entry(symbol: str, name: str) -> dict:
    aliases: list[str] = []
    for candidate in [clean_alias(name), *EXTRA_ALIASES.get(symbol, [])]:
        candidate = candidate.strip()
        if (
            len(candidate) >= 2
            and candidate.lower() not in GENERIC_ALIASES
            and candidate.upper() != symbol
            and candidate not in aliases
        ):
            aliases.append(candidate)
    return {"name": name.strip(), "aliases": aliases}


def fetch_nse_equity_list(timeout: int = 20) -> dict[str, str]:
    """Download EQUITY_L.csv and return {SYMBOL: NAME OF COMPANY}."""
    session = requests.Session()
    session.headers.update(HEADERS)
    resp = session.get(NSE_EQUITY_URL, timeout=timeout)
    resp.raise_for_status()
    reader = csv.DictReader(io.StringIO(resp.content.decode("utf-8-sig")))
    result: dict[str, str] = {}
    for row in reader:
        row = {(k or "").strip(): (v or "").strip() for k, v in row.items()}
        symbol, name = row.get("SYMBOL"), row.get("NAME OF COMPANY")
        if symbol and name:
            result[symbol.upper()] = name
    if len(result) < 100:
        raise ValueError(f"NSE list looks incomplete ({len(result)} rows)")
    return result


def build_symbols(raw: dict[str, str]) -> dict[str, dict]:
    return {sym: build_entry(sym, name) for sym, name in sorted(raw.items())}


def main(argv: list[str]) -> int:
    offline = "--offline" in argv
    source = "bundled fallback"
    raw = dict(FALLBACK_SYMBOLS)
    if not offline:
        try:
            raw = fetch_nse_equity_list()
            source = "NSE EQUITY_L.csv"
        except Exception as exc:  # network blocked, 403, parse error, ...
            print(f"[warn] NSE download failed ({exc}); using bundled fallback list.")
    symbols = build_symbols(raw)
    OUTPUT_PATH.write_text(json.dumps(symbols, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {len(symbols)} symbols to {OUTPUT_PATH.name} (source: {source}).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

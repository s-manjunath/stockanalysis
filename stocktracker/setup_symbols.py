"""Setup: build nse_symbols.json from NSE's official equity list, and classify it.

Usage:
    python -m stocktracker.setup_symbols             # try NSE, fall back to bundled list
    python -m stocktracker.setup_symbols --offline   # use the bundled list only
    python -m stocktracker.setup_symbols --classify  # add cap category, sector and industry
    python -m stocktracker.setup_symbols --classify --amfi <link or file>  # a newer AMFI list

Output shape (data/nse_symbols.json):
    {
      "RELIANCE": {"name": "Reliance Industries Limited",
                   "aliases": ["Reliance Industries", "Reliance"],
                   "isin": "INE002A01018", "cap": "Large Cap",
                   "sector": "Energy", "industry": "Oil & Gas Refining & Marketing"},
      ...
    }

cap comes from AMFI's six-monthly list (new every January and July), sector and
industry from Yahoo Finance. A rebuild keeps them. --classify can be run again:
it only asks Yahoo about stocks it has not answered for yet.

The main app only ever reads nse_symbols.json; it never calls NSE or AMFI.
"""
from __future__ import annotations

import csv
import io
import json
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Callable

import requests

from stocktracker import config

NSE_EQUITY_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
OUTPUT_PATH = config.SYMBOLS_PATH
# AMFI "Average Market Capitalization of listed companies", six months to 30 Jun 2026.
AMFI_URL = "https://portal.amfiindia.com/spages/AverageMarketCapitalization30Jun2026.xlsx"
CLASS_FIELDS = ("isin", "cap", "sector", "industry")
CAPS = ("Large Cap", "Mid Cap", "Small Cap")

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


def _download(url: str, timeout: int = 60) -> bytes:
    resp = requests.get(url, headers=HEADERS, timeout=timeout)
    resp.raise_for_status()
    return resp.content


def _equity_rows(timeout: int = 20) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(_download(NSE_EQUITY_URL, timeout).decode("utf-8-sig")))
    return [{(k or "").strip(): (v or "").strip() for k, v in row.items()} for row in reader]


def fetch_nse_equity_list(timeout: int = 20) -> dict[str, str]:
    """Download EQUITY_L.csv and return {SYMBOL: NAME OF COMPANY}."""
    result: dict[str, str] = {}
    for row in _equity_rows(timeout):
        symbol, name = row.get("SYMBOL"), row.get("NAME OF COMPANY")
        if symbol and name:
            result[symbol.upper()] = name
    if len(result) < 100:
        raise ValueError(f"NSE list looks incomplete ({len(result)} rows)")
    return result


def build_symbols(raw: dict[str, str]) -> dict[str, dict]:
    return {sym: build_entry(sym, name) for sym, name in sorted(raw.items())}


def read_xlsx(data: bytes) -> list[dict[str, str]]:
    """First sheet of an .xlsx as rows of {column letter: text}; no extra package."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

    def text(node) -> str:
        return "".join(t.text or "" for t in node.iter(ns + "t"))

    with zipfile.ZipFile(io.BytesIO(data)) as book:
        shared = ([text(si) for si in ET.fromstring(book.read("xl/sharedStrings.xml"))]
                  if "xl/sharedStrings.xml" in book.namelist() else [])
        sheet = ET.fromstring(book.read("xl/worksheets/sheet1.xml"))
    rows = []
    for row in sheet.iter(ns + "row"):
        cells = {}
        for cell in row.findall(ns + "c"):
            kind, value = cell.get("t"), cell.find(ns + "v")
            if kind == "inlineStr":
                content = text(cell)
            elif value is None:
                continue
            else:
                content = shared[int(value.text)] if kind == "s" else value.text
            cells[re.match("[A-Z]+", cell.get("r")).group()] = (content or "").strip()
        rows.append(cells)
    return rows


def parse_amfi(data: bytes) -> tuple[dict[str, str], dict[str, str]]:
    """({ISIN: cap}, {NSE symbol: cap}) from AMFI's categorisation spreadsheet."""
    rows = read_xlsx(data)
    for n, row in enumerate(rows):
        headers = {value.lower(): column for column, value in row.items()}
        isin, symbol = headers.get("isin"), headers.get("nse symbol")
        cap = next((c for h, c in headers.items() if h.startswith("categori")), None)
        if isin and symbol and cap:
            break
    else:
        raise ValueError("AMFI file has no ISIN / NSE Symbol / Categorization columns")
    by_isin, by_symbol = {}, {}
    for row in rows[n + 1:]:
        if row.get(cap) not in CAPS:
            continue
        if row.get(isin):
            by_isin[row[isin].upper()] = row[cap]
        if row.get(symbol) not in (None, "", "-"):
            by_symbol[row[symbol].upper()] = row[cap]
    if not by_isin:
        raise ValueError("AMFI file lists no categorised companies")
    return by_isin, by_symbol


def yahoo_profile(symbol: str) -> dict[str, str] | None:
    """{sector, industry} ("" where Yahoo has none), or None if Yahoo doesn't know the stock."""
    import yfinance as yf

    info = yf.Ticker(f"{symbol}.NS").info or {}
    if not info.get("quoteType"):
        return None
    return {"sector": info.get("sector") or "", "industry": info.get("industry") or ""}


def classify(symbols: dict[str, dict], isins: dict[str, str], by_isin: dict[str, str],
             by_symbol: dict[str, str], profile: Callable | None = None,
             save: Callable[[dict], None] = lambda s: None,
             say: Callable[[str], None] = print) -> dict:
    """Add the CLASS_FIELDS to `symbols` in place; names and aliases are untouched."""
    for symbol, entry in symbols.items():
        if isins.get(symbol):
            entry["isin"] = isins[symbol]
        cap = by_isin.get(entry.get("isin", "")) or by_symbol.get(symbol)
        if cap:
            entry["cap"] = cap
        else:
            entry.pop("cap", None)
    save(symbols)

    todo = [s for s, e in symbols.items() if "industry" not in e]
    say(f"Cap category done. Asking Yahoo Finance for the industry of {len(todo)} stock(s)...")
    failures = 0
    for n, symbol in enumerate(todo, start=1):
        try:
            found = (profile or yahoo_profile)(symbol)
        except Exception as exc:  # throttled or offline; unknown stocks don't raise
            failures += 1
            if failures >= 5:
                say(f"Stopped after 5 failures in a row ({type(exc).__name__}: {exc}). "
                    "Run --classify again later; it continues where it stopped.")
                break
            continue
        failures = 0
        if found:
            symbols[symbol].update(found)
        if n % 100 == 0:
            save(symbols)
            say(f"  {n}/{len(todo)}")
    save(symbols)
    return {"stocks": len(symbols), **{f: sum(bool(e.get(f)) for e in symbols.values())
                                       for f in ("cap", "sector", "industry")}}


def save_symbols(symbols: dict, path: Path | None = None) -> None:
    path = path or OUTPUT_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(symbols, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)  # the app never reads half a file


def load_existing(path: Path | None = None) -> dict:
    path = path or OUTPUT_PATH
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def keep_classification(new: dict, old: dict) -> dict:
    for symbol, entry in new.items():
        entry.update({f: v for f, v in old.get(symbol, {}).items() if f in CLASS_FIELDS})
    return new


def run_classify(amfi: str) -> int:
    symbols = load_existing()
    if not symbols:
        print(f"{OUTPUT_PATH.name} is missing; run `python -m stocktracker.setup_symbols` first.")
        return 1
    data = Path(amfi).read_bytes() if Path(amfi).is_file() else _download(amfi)
    by_isin, by_symbol = parse_amfi(data)
    try:
        isins = {r["SYMBOL"].upper(): r["ISIN NUMBER"].upper() for r in _equity_rows()
                 if r.get("SYMBOL") and r.get("ISIN NUMBER")}
    except Exception as exc:
        print(f"[warn] NSE list unavailable ({exc}); matching AMFI by symbol.")
        isins = {}
    done = classify(symbols, isins, by_isin, by_symbol, save=save_symbols)
    print(f"{done['stocks']} stocks: cap {done['cap']}, sector {done['sector']}, "
          f"industry {done['industry']}.")
    return 0


def main(argv: list[str]) -> int:
    if "--classify" in argv:
        amfi = argv[argv.index("--amfi") + 1] if "--amfi" in argv else AMFI_URL
        return run_classify(amfi)
    offline = "--offline" in argv
    source = "bundled fallback"
    raw = dict(FALLBACK_SYMBOLS)
    if not offline:
        try:
            raw = fetch_nse_equity_list()
            source = "NSE EQUITY_L.csv"
        except Exception as exc:  # network blocked, 403, parse error, ...
            print(f"[warn] NSE download failed ({exc}); using bundled fallback list.")
    symbols = keep_classification(build_symbols(raw), load_existing())
    save_symbols(symbols)
    print(f"Wrote {len(symbols)} symbols to {OUTPUT_PATH.name} (source: {source}).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

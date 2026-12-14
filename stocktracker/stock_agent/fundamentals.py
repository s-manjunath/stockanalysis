"""Company figures from Yahoo Finance (free). Missing values stay None."""
from __future__ import annotations

import math

QUARTERS = 5
CRORE = 1e7

# (our name, label, Yahoo's name, factor to the shown unit, unit)
METRICS = (
    ("market_cap_cr", "Market cap", "marketCap", 1 / CRORE, "₹ crore"),
    ("pe_trailing", "P/E (trailing)", "trailingPE", 1, "x"),
    ("pe_forward", "P/E (forward)", "forwardPE", 1, "x"),
    ("price_to_book", "Price / book", "priceToBook", 1, "x"),
    ("roe_pct", "Return on equity", "returnOnEquity", 100, "%"),
    ("roa_pct", "Return on assets", "returnOnAssets", 100, "%"),
    ("debt_to_equity", "Debt / equity", "debtToEquity", 0.01, "x"),
    ("revenue_growth_pct", "Revenue growth (yoy)", "revenueGrowth", 100, "%"),
    ("earnings_growth_pct", "Earnings growth (yoy)", "earningsGrowth", 100, "%"),
    ("profit_margin_pct", "Profit margin", "profitMargins", 100, "%"),
    ("operating_margin_pct", "Operating margin", "operatingMargins", 100, "%"),
    ("dividend_yield_pct", "Dividend yield", "dividendYield", 1, "%"),
)


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def download(symbol: str) -> tuple[dict, list[dict]]:
    """(Yahoo's info, [{end, revenue, net_income}] newest first) for an NSE symbol."""
    import yfinance as yf  # imported here so the rest works without it

    ticker = yf.Ticker(f"{symbol}.NS")
    info = ticker.info or {}
    quarters = []
    try:
        table = ticker.quarterly_income_stmt
        for column in list(table.columns)[:QUARTERS]:
            values = table[column]
            revenue = values.get("Total Revenue")
            if _number(revenue) is None:  # banks report only this one
                revenue = values.get("Operating Revenue")
            quarters.append({"end": column.strftime("%Y-%m-%d"),
                             "revenue": revenue,
                             "net_income": values.get("Net Income")})
    except Exception:  # some stocks have no statements; the ratios still help
        quarters = []
    return info, quarters


def fetch(symbol: str, downloader=None) -> dict | None:
    """The figures for one stock, or None when Yahoo has no ratios or statements."""
    info, quarters = (downloader or download)(symbol)
    metrics = {}
    for key, _, source, factor, _unit in METRICS:
        value = _number(info.get(source))
        metrics[key] = None if value is None else round(value * factor, 2)

    currency = info.get("financialCurrency") or "INR"
    rows = []
    for q in quarters:
        figures = {name: _number(q.get(name)) for name in ("revenue", "net_income")}
        if any(v is not None for v in figures.values()):
            rows.append({"quarter_end": q["end"],
                         **{f"{n}_cr": None if v is None else round(v / CRORE, 1)
                            for n, v in figures.items()}})

    ratios = [v for k, v in metrics.items() if k != "market_cap_cr" and v is not None]
    if not ratios and not rows:
        return None
    return {"metrics": metrics, "quarters": rows, "statement_currency": currency,
            "sector": info.get("sector") or None, "industry": info.get("industry") or None}

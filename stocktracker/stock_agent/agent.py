"""One stock: collect prices and figures (free), compute indicators, ask the model.

The model step uses the user's Claude plan or paid API credit.

Only public company data goes to the model: no tweet text, no handle names.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from stocktracker import config
from stocktracker.market import prices as market_prices
from stocktracker.market.board_prices import CLOSE_TIME, last_close_day
from stocktracker.stock_agent import fundamentals, indicators

MAX_STOCKS = 10
HISTORY_DAYS = 730  # enough for a 200 DMA across a one-year chart

RATINGS = [indicators.STRONG, indicators.NEUTRAL, indicators.WEAK, indicators.NO_DATA]

_LIST = {"type": "array", "items": {"type": "string"}}
ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "rating": {"type": "string", "enum": RATINGS},
        "summary": {"type": "string"},
        "reasons": _LIST,
        "strengths": _LIST,
        "risks": _LIST,
        "data_gaps": _LIST,
        "trend_comment": {"type": "string"},
    },
    "required": ["rating", "summary", "reasons", "strengths", "risks", "data_gaps",
                 "trend_comment"],
    "additionalProperties": False,
}

SYSTEM = """You are a fundamental analyst screening Indian (NSE) stocks.

You get one company's figures from Yahoo Finance and price indicators, as JSON. Rate the
business on its fundamentals: Strong, Neutral, Weak, or Not enough data.

- Use only the figures given. Do not add facts, news or numbers from memory.
- Judge each ratio against what is normal for the sector. Banks and lenders have no
  meaningful debt/equity or operating margin in this feed.
- A null value is missing, not zero. Say what is missing in data_gaps.
- If the newest quarter ends more than six months before price_date, say in data_gaps that
  the statements are out of date.
- Figures that look implausible (for example a ratio distorted by a statement currency
  other than INR) belong in data_gaps; do not rest the rating on them.
- reasons: 2 to 5 short points, each citing the number it rests on.
- strengths and risks: at most 4 short points each.
- summary: two or three plain sentences.
- trend_comment: one sentence on the given price indicators. They are already rated by
  fixed rules; do not change that rating or let it decide the fundamental one.
- This is screening, not investment advice: give no price targets and no buy or sell calls.
"""


def price_history(store, symbol: str, now: datetime | None = None,
                  downloader=None) -> tuple[dict[str, float], str | None]:
    """(closes up to the last close, error). Downloads when the stored ones are old or short."""
    end = last_close_day(now)
    start = end - timedelta(days=HISTORY_DAYS)
    fetched = store.price_fetches().get(symbol)
    closed_at = datetime.combine(end, CLOSE_TIME, config.IST)
    error = None
    if (not fetched or fetched["start"] > start.isoformat()
            or config.parse_dt(fetched["fetched_at"]) < closed_at):
        try:
            data = (downloader or market_prices.download_closes)([symbol], start, end)
            if data.get(symbol):
                # The whole range again, so a split or bonus adjusts every close.
                store.save_prices(symbol, data[symbol], start.isoformat(), end.isoformat())
            else:
                error = "Yahoo Finance returned no prices"
        except Exception as exc:  # network down, throttling, yfinance missing...
            error = f"{type(exc).__name__}: {exc}"
    closes = store.load_prices([symbol])[symbol]
    return {d: c for d, c in closes.items() if start.isoformat() <= d <= end.isoformat()}, error


def reusable(store, symbol: str, now: datetime | None = None) -> dict | None:
    """The stored analysis made for the latest close, if there is one."""
    record = store.latest_analysis(symbol)
    return record if record and record["close_day"] == last_close_day(now).isoformat() else None


def run(store, symbol: str, symbols: dict, provider, *, force: bool = False,
        now: datetime | None = None, price_downloader=None, info_downloader=None) -> dict:
    """Analyse one stock. status: done / cached / skipped (nothing paid) / error.

    This is the only place a model is called."""
    now = now or datetime.now(timezone.utc).replace(microsecond=0)

    def result(status: str, message: str = "", record: dict | None = None) -> dict:
        return {"symbol": symbol, "status": status, "message": message, "record": record}

    if not force and (stored := reusable(store, symbol, now)):
        return result("cached", "Analysed earlier for this close.", stored)
    if reason := provider.missing():
        return result("error", reason)
    try:
        figures = fundamentals.fetch(symbol, info_downloader)
    except Exception as exc:
        return result("error", f"Could not get fundamentals ({type(exc).__name__}: {exc}).")
    if not figures:
        return result("skipped", "Yahoo Finance has no fundamentals for this stock; nothing sent.")
    closes, _ = price_history(store, symbol, now, price_downloader)
    trend = indicators.compute(closes)

    company = symbols.get(symbol, {})
    data = {"symbol": symbol, "company": company.get("name", symbol),
            "market_cap_category": company.get("cap"),
            "sector": company.get("sector") or figures["sector"],
            "industry": company.get("industry") or figures["industry"],
            "fundamentals": figures["metrics"],
            "statement_currency": figures["statement_currency"],
            "recent_quarters": figures["quarters"],
            "price_indicators": trend}
    try:
        answer, usage = provider.analyse(SYSTEM, data, ANSWER_SCHEMA)
        if answer.get("rating") not in RATINGS:
            raise ValueError("the answer has no valid rating")
    except Exception as exc:
        return result("error", f"Analysis failed ({type(exc).__name__}: {exc}).")

    record = {"symbol": symbol, "created_at": now.isoformat(),
              "close_day": last_close_day(now).isoformat(), "price_date": trend.get("price_date"),
              "provider": provider.name, "model": usage.get("model") or provider.model or "unknown",
              "rating": answer["rating"], "result": answer, "data": data,
              "input_tokens": usage["input_tokens"], "output_tokens": usage["output_tokens"],
              "cost_usd": provider.cost(usage, usage.get("model"))}
    store.save_analysis(record)
    return result("done", record=record)

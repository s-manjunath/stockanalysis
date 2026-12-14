"""Moving averages and other price indicators, and the rule-based trend rating."""
from __future__ import annotations

import pandas as pd

YEAR_SESSIONS = 252
SLOPE_SESSIONS = 21   # the 200 DMA's direction is measured over about a month

STRONG, NEUTRAL, WEAK, NO_DATA = "Strong", "Neutral", "Weak", "Not enough data"


def series(closes: dict[str, float]) -> pd.DataFrame:
    """Close, 50 DMA and 200 DMA per trading day, oldest first."""
    days = sorted(closes)
    close = pd.Series([float(closes[d]) for d in days], index=pd.to_datetime(days), dtype=float)
    return pd.DataFrame({"Close": close, "50 DMA": close.rolling(50).mean(),
                         "200 DMA": close.rolling(200).mean()})


def rsi(close: pd.Series, period: int = 14) -> float | None:
    """Wilder's RSI of the last session."""
    if len(close) <= period:
        return None
    change = close.diff().dropna()
    smooth = {"alpha": 1 / period, "adjust": False}
    gain = change.clip(lower=0).ewm(**smooth).mean().iloc[-1]
    loss = (-change.clip(upper=0)).ewm(**smooth).mean().iloc[-1]
    if loss == 0:
        return 100.0 if gain > 0 else 50.0
    return float(100 - 100 / (1 + gain / loss))


def last_cross(table: pd.DataFrame) -> dict | None:
    """The latest day the 50 DMA crossed the 200 DMA: golden (upwards) or death."""
    both = table.dropna()
    above = both["50 DMA"] > both["200 DMA"]
    changed = above[above != above.shift()].iloc[1:]  # the first row is not a cross
    if changed.empty:
        return None
    return {"type": "golden" if changed.iloc[-1] else "death",
            "date": changed.index[-1].date().isoformat()}


def _pct(value: float | None, base: float | None) -> float | None:
    return round((value - base) / base * 100, 2) if value is not None and base else None


def _number(value) -> float | None:
    return None if value is None or pd.isna(value) else round(float(value), 2)


def trend_rating(price: float | None, sma50: float | None, sma200: float | None,
                 sma200_change: float | None) -> tuple[str, str]:
    """(rating, the rule that gave it)."""
    if price is None or sma50 is None or sma200 is None:
        return NO_DATA, "Needs at least 200 trading days of prices."
    if price > sma50 > sma200 and sma200_change is not None and sma200_change > 0:
        return STRONG, "Price is above the 50 DMA, which is above a rising 200 DMA."
    if price < sma200 and sma50 < sma200:
        return WEAK, "Price and the 50 DMA are both below the 200 DMA."
    return NEUTRAL, "The price and the two averages do not all point the same way."


def compute(closes: dict[str, float]) -> dict:
    """The indicators of the latest close in `closes` (date -> close)."""
    table = series(closes)
    if table.empty:
        return {"sessions": 0, "trend_rating": NO_DATA, "trend_reason": "No prices."}
    close = table["Close"]
    price = _number(close.iloc[-1])
    sma50, sma200 = _number(table["50 DMA"].iloc[-1]), _number(table["200 DMA"].iloc[-1])
    earlier = (_number(table["200 DMA"].iloc[-1 - SLOPE_SESSIONS])
               if len(table) > SLOPE_SESSIONS else None)
    sma200_change = _pct(sma200, earlier)
    year = close.iloc[-YEAR_SESSIONS:]
    high, low = _number(year.max()), _number(year.min())
    rating, reason = trend_rating(price, sma50, sma200, sma200_change)
    return {
        "sessions": len(table),
        "price": price, "price_date": table.index[-1].date().isoformat(),
        "sma50": sma50, "sma200": sma200,
        "vs_sma50_pct": _pct(price, sma50), "vs_sma200_pct": _pct(price, sma200),
        "sma200_change_1m_pct": sma200_change,
        "last_cross": last_cross(table),
        "high_52w": high, "low_52w": low,
        "from_high_pct": _pct(price, high), "from_low_pct": _pct(price, low),
        "rsi14": _number(rsi(close)),
        "trend_rating": rating, "trend_reason": reason,
    }

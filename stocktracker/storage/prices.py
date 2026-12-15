"""Daily closes and the Stock Board's stocks with their starting prices."""
from __future__ import annotations

from typing import Iterable

from stocktracker.storage.base import _now_iso

class PriceStore:
    def save_prices(self, symbol: str, closes: dict[str, float], start: str, end: str) -> None:
        """Store daily closes for one symbol and remember what range was requested."""
        with self._tx() as conn:
            conn.executemany("INSERT OR REPLACE INTO prices(symbol, date, close) VALUES(?,?,?)",
                             [(symbol, d, float(c)) for d, c in closes.items()])
            old = conn.execute("SELECT start, end FROM price_fetches WHERE symbol = ?",
                               (symbol,)).fetchone()
            if old and old["start"] and old["end"]:
                start, end = min(start, old["start"]), max(end, old["end"])
            n = conn.execute("SELECT COUNT(*) FROM prices WHERE symbol = ?", (symbol,)).fetchone()[0]
            conn.execute("INSERT OR REPLACE INTO price_fetches VALUES(?,?,?,?,?,?)",
                         (symbol, start, end, _now_iso(), "ok" if n else "no_data", n))

    def load_prices(self, symbols: Iterable[str]) -> dict[str, dict[str, float]]:
        symbols = list(symbols)
        out: dict[str, dict[str, float]] = {s: {} for s in symbols}
        with self._tx() as conn:
            for i in range(0, len(symbols), 500):
                chunk = symbols[i:i + 500]
                for r in conn.execute(f"SELECT symbol, date, close FROM prices WHERE symbol IN "
                                      f"({','.join('?' * len(chunk))}) ORDER BY date", chunk):
                    out[r["symbol"]][r["date"]] = r["close"]
        return out

    def price_fetches(self) -> dict[str, dict]:
        with self._tx() as conn:
            return {r["symbol"]: dict(r) for r in conn.execute("SELECT * FROM price_fetches")}

    def board_stocks(self) -> dict[str, dict]:
        with self._tx() as conn:
            return {r["symbol"]: dict(r) for r in conn.execute(
                "SELECT * FROM board_stocks WHERE source = ? ORDER BY symbol", (self.source,))}

    def save_board_stocks(self, rows: Iterable[dict]) -> None:
        cols = ("symbol", "first_mention_at", "mention_price", "mention_price_date",
                "added_at", "added_price", "added_price_date")
        with self._tx() as conn:
            conn.executemany(
                f"INSERT OR REPLACE INTO board_stocks(source, {', '.join(cols)}) "
                f"VALUES({', '.join('?' * (len(cols) + 1))})",
                [(self.source, *(r.get(c) for c in cols)) for r in rows])

    # Not per source: a Master Board stock belongs to both sources.
    def master_stocks(self) -> dict[str, dict]:
        with self._tx() as conn:
            return {r["symbol"]: dict(r) for r in conn.execute(
                "SELECT * FROM master_stocks ORDER BY became_common_at, symbol")}

    def save_master_stocks(self, rows: Iterable[dict]) -> None:
        cols = ("symbol", "became_common_at", "entry_price", "entry_price_date", "recorded_at",
                "handles_then", "channels_then", "rank_then")
        with self._tx() as conn:
            conn.executemany(
                f"INSERT OR REPLACE INTO master_stocks({', '.join(cols)}) "
                f"VALUES({', '.join('?' * len(cols))})", [tuple(r.get(c) for c in cols) for r in rows])

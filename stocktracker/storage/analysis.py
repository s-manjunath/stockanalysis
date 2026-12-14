"""Saved stock analyses. Every run is kept; the latest one per stock is shown."""
from __future__ import annotations

import json

COLUMNS = ("symbol", "created_at", "close_day", "price_date", "provider", "model", "rating",
           "result", "data", "input_tokens", "output_tokens", "cost_usd")


class AnalysisStore:
    def save_analysis(self, record: dict) -> None:
        row = {**record, "result": json.dumps(record["result"], ensure_ascii=False),
               "data": json.dumps(record["data"], ensure_ascii=False)}
        with self._tx() as conn:
            conn.execute(f"INSERT INTO stock_analysis({', '.join(COLUMNS)}) "
                         f"VALUES({', '.join('?' * len(COLUMNS))})",
                         [row.get(c) for c in COLUMNS])

    def latest_analysis(self, symbol: str) -> dict | None:
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM stock_analysis WHERE symbol = ? "
                               "ORDER BY id DESC LIMIT 1", (symbol,)).fetchone()
        if not row:
            return None
        return {**dict(row), "result": json.loads(row["result"]), "data": json.loads(row["data"])}

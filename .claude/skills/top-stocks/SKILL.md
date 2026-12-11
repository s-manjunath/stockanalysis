---
name: top-stocks
description: List the top stocks (default 5) mentioned by approved X handles in the stock tracker, ranked like the Stock Board. Use when asked for the top, most mentioned or trending stocks. Reads stored tweets only; never fetches.
allowed-tools: Bash(python .claude/skills/top-stocks/top_stocks.py:*), PowerShell(python .claude/skills/top-stocks/top_stocks.py:*)
---

# Top stocks

Run from the project root (the folder with `app.py` and `stocktracker/`):

```
python .claude/skills/top-stocks/top_stocks.py
```

Options from the user's request: `-n 10` (how many), `--days 30` (window; default as on
the Stock Board), `--bullish`.

## Report

- A table: rank, symbol, company, cap, handles, mentions (bullish).
- One line on the window and when the data was last updated. If that is over a day
  old, say so.
- These are mention counts, not buy or sell advice. Say so in a few words.

Never run a fetch to refresh the data: it spends the user's Apify credits.

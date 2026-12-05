# Indian Stock Mentions Tracker: Specs

These specs describe the app **as built** on 5 Dec 2026, derived from the code. If code and spec disagree, decide which is right and fix the other.

## Purpose
Track which NSE stocks a set of X (FinTwit) handles mention, rank them by how many different handles mention them, and measure how each handle's mentions performed afterwards.

## Specs
| File | Covers |
|---|---|
| [01-architecture-and-data.md](01-architecture-and-data.md) | Modules, configuration, storage |
| [02-fetching.md](02-fetching.md) | Apify fetching, coverage, threads, cost guards |
| [03-mentions-dashboard.md](03-mentions-dashboard.md) | Handles, symbol extraction, leaderboard |
| [04-backtest.md](04-backtest.md) | Calls, prices, returns, scorecards |
| [05-ui.md](05-ui.md) | The four Streamlit pages |
| [06-status-and-open-items.md](06-status-and-open-items.md) | Data state, limitations, next work |

## Core rules
1. Only `fetcher.py` (through `apify_fetcher.py`) calls Apify, and only on an explicit CLI command or button click.
2. Viewing never fetches tweets. The Backtest page may download prices from Yahoo Finance.
3. `handles.md` is the source of truth for tracked handles.
4. Dashboard tweets and backtest tweets are stored separately.
5. Tests never use real keys or the network.

## Run
```powershell
pip install -r requirements.txt
```
```powershell
python setup_symbols.py
```
```powershell
streamlit run app.py
```
```powershell
python -m pytest -q
```

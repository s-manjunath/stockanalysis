# Indian Stock Mentions Tracker: Specs

These specs describe the app **as built** on 7 Dec 2026, derived from the code. If code and spec disagree, decide which is right and fix the other.

## Purpose
Track which NSE stocks a set of X (FinTwit) handles mention, rank them by how many different handles mention them, and measure how each handle's mentions performed afterwards. Only handles approved on that record feed the board. YouTube channels have their own board, built from what their videos say. The Master Board shows the stocks both boards share.

## Specs
| File | Covers |
|---|---|
| [01-architecture-and-data.md](01-architecture-and-data.md) | Layout, configuration, storage |
| [02-fetching.md](02-fetching.md) | Apify fetching, coverage, threads, cost guards |
| [03-mentions-dashboard.md](03-mentions-dashboard.md) | Handles, onboarding and approval, symbol extraction, leaderboard |
| [04-backtest.md](04-backtest.md) | Calls, prices, returns, scorecards |
| [05-ui.md](05-ui.md) | Menu and pages |
| [06-status-and-open-items.md](06-status-and-open-items.md) | Data state, limitations, next work |
| [07-stock-analysis.md](07-stock-analysis.md) | Fundamentals, moving averages, model rating |
| [08-youtube.md](08-youtube.md) | YouTube videos, captions, analysis, YouTube Board |
| [09-later.md](09-later.md) | Options set aside, to raise again |

## Core rules
1. Only `stocktracker/fetching/` calls Apify, and only on an explicit CLI command or button click with credit confirmation.
2. Viewing never fetches tweets. XSource Analysis and the YouTube Board may download prices from Yahoo Finance.
3. `handles.md` is the source of truth for tracked handles; approval (manual) decides which feed the Stock Board.
4. Stock Board tweets and analysis (backtest) tweets are stored separately.
5. Tests never use real keys or the network.
6. A language model is called only for a stock analysis (`stocktracker/stock_agent/`) or a video analysis (`stocktracker/youtube/analyse.py`), and only from a Run button after its usage warning.
7. YouTube is read only by `stocktracker/youtube/source.py`, and only on the Fetch button or its command.

## Run
```powershell
pip install -r requirements.txt
```
```powershell
python -m stocktracker.setup_symbols
python -m stocktracker.setup_symbols --classify
```
```powershell
python -m streamlit run app.py
```
```powershell
python -m pytest -q
```

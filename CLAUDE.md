# Indian Stock Mentions Tracker

Streamlit app that ranks NSE stocks mentioned by chosen X handles, and back-tests
each handle's mentions, to shortlist swing-trade and long-term ideas.
It also ranks stocks discussed in chosen YouTube channels' videos (`youtube.md`).
Specs are in `specs/` (start at `specs/README.md`).

## Rules
- Never run a tweet fetch (button, or `fetcher fetch` / `backtest` /
  `rebuild --fill-threads` / `scheduler run`): it spends my Apify credits. `status` and `--dry-run` are free.
- Never print or copy values from `.env`.
- `data/` is real data. Back it up before changing tables or deleting anything.
- Do not approve, pause or reject handles unless I ask.
- Only `stocktracker/fetching/` may call Apify. Viewing a page must never fetch tweets.
- Tests never use real keys or the network.
- Never run a stock analysis (the Run button, or `stock_agent.agent.run` with a real
  provider): it spends my Claude plan usage or API credit.
- Never run a video analysis (an Analyse button's Run, or `youtube.analyse.run` / `run_many`
  with a real provider) for the same reason.
- When a request touches something set aside in `specs/09-later.md` (other ways to get
  YouTube content, more languages, Shorts, back-testing channels...), remind me of it.

## Commands (Windows PowerShell)
- App: `python -m streamlit run app.py` (port 8501, this computer only; plain
  `streamlit` is not on PATH in every shell)
- Tests: `python -m pytest -q`
- What is stored: `python -m stocktracker.fetching.fetcher status`
- Scheduled fetch (spends credits): `python -m stocktracker.scheduler status` or `run --dry-run` are free; never `run`. Tasks installed by `scripts\install_schedule.ps1`.
- YouTube (free): `python -m stocktracker.youtube.fetch status`, or `fetch [--dry-run]`
- Symbols, cap and industry: `python -m stocktracker.setup_symbols --classify`
- If `git` is not found, it is `D:\Softwares\Git\cmd\git.exe`.
- Back up the database (copying `tracker.db` alone can miss recent writes):
  `python -c "import sqlite3, time; s = sqlite3.connect('data/tracker.db'); d = sqlite3.connect('data/backups/tracker_' + time.strftime('%Y%m%d_%H%M%S') + '.db'); s.backup(d); d.close(); s.close()"`

## Layout
- `stocktracker/`: `storage/` (all persisted data), `fetching/`, `market/`, `analysis/`, `stock_agent/`, `youtube/`
- `ui/`: Streamlit pages. `tests/`: tests. `data/`: database, symbol list, raw responses

## Traps
- Restart the app after editing `stocktracker/`; Streamlit keeps the old modules.
  First check that no fetch is running, because a restart kills it.
- There is no database migration code. `schema.py` only creates missing tables, so a
  changed column needs a one-off migration of `data/tracker.db`.
- Stock Board tweets and analysis tweets are separate tables (`bt_*`).
- `handles.md` decides which handles are tracked; only approved ones reach the board.
- Raw Apify responses are deleted after 7 days.

## How I like to work
- For a larger feature, plan it with me before writing code.
- Keep the UI minimal and elegant.
- Update `specs/` when behaviour changes.

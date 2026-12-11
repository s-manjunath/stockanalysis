---
name: data-status
description: Report what the stock mentions tracker has stored - tweets per handle, how fresh each handle is, fetch runs, prices and backtest tables in data/tracker.db. Use when asked what data we have, how fresh or stale it is, which handles need fetching, or before planning a fetch. Never fetches and spends no Apify credits.
allowed-tools: Read, Bash(python -m stocktracker.fetching.fetcher status), Bash(python -m stocktracker.storage), PowerShell(python -m stocktracker.fetching.fetcher status), PowerShell(python -m stocktracker.storage)
---

# Data status

Report on the data in `data/tracker.db` without fetching anything.

## Steps

Run from the project root (the folder with `app.py` and `stocktracker/`):

1. `python -m stocktracker.fetching.fetcher status`
   - Whether the Apify token is set (prints only "set" / "NOT set"), total Stock Board
     tweets, excluded comments, fetch runs, and per handle: tweet count, oldest -> newest
     tweet date, last fetched.
   - Free, but it syncs `handles.md` into the handles table (the app does this too).
2. `python -m stocktracker.storage`
   - Database size, row count per table, and per handle: active/inactive, approval
     status, coverage start, last fetched.

## Report

Keep it short:

- **Overview:** tweets stored, fetch runs, last fetch, database size, and the
  analysis (`bt_*`) and `prices` table sizes.
- **Per handle:** a table of handle, approval status, tweets, newest tweet, last fetched.
- **Needs attention:** handles not fetched in 2+ days, handles with 0 tweets,
  handles not approved (they do not reach the Stock Board), token not set.
- **Suggested next step,** if any, e.g. "run the Daily fetch on Data Procurement".
  Leave running it to the user.

## Rules

- Never run `fetcher fetch`, `fetcher backtest` or `fetcher rebuild`, and never click a
  fetch button: fetches spend the user's Apify credits. `fetch --dry-run` is free if
  the user wants to see what a fetch would cost.
- Never print or copy values from `.env`.
- Do not change handle approval or edit `data/`.

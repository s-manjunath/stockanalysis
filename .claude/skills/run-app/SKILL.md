---
name: run-app
description: Start, restart or UI-test the stock mentions tracker on port 8501 - check that no fetch is running, start Streamlit, open each page and report errors. Use when asked to run, start, restart, open or test the app or system. Never fetches and spends no Apify credits.
---

# Run app

Work from the project root (the folder with `app.py`). Run
`python -m stocktracker.fetching.fetcher status`. If it reports 0 tweets stored (usual in
a git worktree), say that the app would show no real data and ask before going on.

## 1. See what is running

```powershell
Get-NetTCPConnection -LocalPort 8501 -State Listen -ErrorAction SilentlyContinue | Select-Object OwningProcess
Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object CommandLine -match 'streamlit|fetching\.fetcher\s+(fetch|backtest)' | Select-Object ProcessId, CreationDate, CommandLine
```

- Nothing on 8501: go to step 3.
- Something on 8501: confirm it was started from this folder before using or stopping it.
  A server in `preview_list`, or a full path in the command line, can show that. If neither
  does (another folder or worktree may own the port), ask the user.
- This app already up and the user did not ask to restart: use it, go to step 4. If any
  file in `stocktracker/` was modified after the process's `CreationDate`, say a restart
  is needed.

## 2. Restart only when safe

A restart kills any running fetch.

1. A `fetching.fetcher fetch` or `backtest` process means a fetch is running: stop here.
2. Open `http://localhost:8501/data_procurement` and wait until it has fully loaded. If
   it is still loading or shows an error, you cannot tell: stop and ask. A running fetch
   panel, "A history fetch is running" or "A daily fetch is running" means stop here. If
   the page says there are no approved handles, switch to its "Analysis history" view and
   check there.
3. A "Fetch tweets" run started in another tab does not show there. Ask the user if
   one may be running.
4. Otherwise stop only the process that listens on 8501, after confirming from its
   command line that it is this Streamlit app.

## 3. Start

Use `preview_start` with `{"name": "streamlit"}` (`.claude/launch.json`). Without that
tool: `python -m streamlit run app.py --server.headless true --server.port 8501`, in the
background.

## 4. Check the pages

Open each in the built-in browser (Chrome only if asked), wait for it to finish loading,
and look for a Streamlit error box or traceback. Check the server log too.

| Page | Path |
|---|---|
| Stock Board | `/` |
| XSource Analysis | `/source_analysis` |
| Data Procurement | `/data_procurement` |
| Tweets, Handles | `/tweets`, `/handles` |
| Approval History, Fetch Runs, Prices | `/approvals`, `/fetch_runs`, `/prices` |

Also switch to XSource Analysis "Review" and "Performance", and Data Procurement
"Analysis history", without clicking any decision or fetch button.

For "just run it", checking the Stock Board is enough.

## Rules

- Never click a fetch button ("Fetch tweets", "Run daily fetch", a history fetch) or tick
  the credit confirmation.
- Never approve, pause or reject a handle, and do not click "Rebuild stored tweets".
- Never print or copy values from `.env`.

## Report

Say the address, whether it was started, restarted or already running, and any page with
an error. Keep it to a few lines.

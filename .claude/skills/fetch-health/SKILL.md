---
name: fetch-health
description: Check whether fetches are working - the Windows scheduled task, the scheduler lock and log, and errors or warnings in recent tweet and YouTube fetch runs. Use when asked whether the scheduled fetch ran, why a fetch failed or brought nothing, or about a stuck lock or duplicate runs. Diagnoses only; never fetches and spends no Apify credits.
allowed-tools: Read, Bash(python .claude/skills/fetch-health/fetch_health.py:*), PowerShell(python .claude/skills/fetch-health/fetch_health.py:*), Bash(python -m stocktracker.scheduler status), PowerShell(python -m stocktracker.scheduler status)
---

# Fetch health

Work from the main folder (the one with `data/tracker.db`).

## Look

```powershell
python .claude/skills/fetch-health/fetch_health.py
```

`-n 10` shows more runs.

```powershell
python -m stocktracker.scheduler status
```

```powershell
Get-ScheduledTask -TaskName 'StockTracker*' | Get-ScheduledTaskInfo | Select-Object TaskName, LastRunTime, LastTaskResult, NextRunTime, NumberOfMissedRuns
```

```powershell
Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object CommandLine -match 'stocktracker' | Select-Object ProcessId, CreationDate, CommandLine
```

## Read the results

- `LastTaskResult`: 0 ok, 1 finished with problems, 2 skipped because another run held the
  lock, 267009 running now, 267011 never run. No task at all: not installed
  (`scripts\install_schedule.ps1`, which the user runs from the main folder).
- Run times in the database are UTC; India is 5 h 30 m ahead. The log is in computer time.
- A run with 0 new and no errors can be normal. Several in a row for every handle is not.
- A warning that tweets could not be read points to a change in the Apify actor's output:
  see `stocktracker/fetching/apify.py` and the saved responses in `data/raw/` (7 days).
- "usage limit" or "busy" comes from Apify; waiting is the fix.
- YouTube "refusing requests": wait about an hour. Repeated other errors: yt-dlp may need
  an update. `specs/09-later.md` lists other ways to get videos and words; remind the user.
- A held lock with no `stocktracker.scheduler run` process is left over from a crash.

## Report

Say first whether fetching is healthy. Then each problem with its evidence, likely cause
and suggested fix. Leave fixes that spend credits or change files to the user.

## Rules

- Never run a fetch or `scheduler run`, and never start the scheduled task: they spend the
  user's Apify credits. `fetcher fetch --dry-run` is free.
- Do not delete `data/scheduler.lock`, install or remove the task, or edit `data/`
  without the user asking.
- Never print or copy values from `.env`.

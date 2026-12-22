---
name: db-change
description: Change the tables or stored rows of data/tracker.db safely - back it up, rehearse on a copy, verify, and apply only after approval. Use when a feature needs a new or changed column or table, a data migration, a bulk fix or deletion of stored rows, or a restore from a backup. Never fetches and spends no Apify credits.
---

# Database change

`data/` is real data, and tweets cost Apify credits to fetch again. Work from the main
folder (the one with `data/tracker.db`); a git worktree has no database of its own.

## 1. Decide what is needed

| Change | How it reaches the real database |
|---|---|
| New table or index | Add it to `SCHEMA` in `stocktracker/storage/schema.py` (and `TABLES`); it is created when storage next opens |
| New column on `handles`, `yt_channels`, `tweet_topics` or `yt_video_topics` | Add it to `SCHEMA` and the matching `*_ADDED_COLUMNS`; `BaseStore` adds it when storage next opens. Nullable or with a default |
| Anything else (column elsewhere, rename, type, constraint, moving or deleting rows) | A one-off script (step 4) |

The first two still change the real database as soon as the new code opens it, so back up
and rehearse those too. Do not run the changed code against `data/` before step 6.

## 2. Check nothing is writing

```powershell
Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object CommandLine -match 'streamlit|stocktracker' | Select-Object ProcessId, CreationDate, CommandLine
```

```powershell
python -m stocktracker.scheduler status
```

A fetch, an analysis or a held scheduler lock means wait. The app being open counts: ask
the user to close it, or follow `run-app` to check it is idle before stopping it. The
scheduled task runs at 8:00 AM; do not start a change close to then.

## 3. Back up

```powershell
python -c "import sqlite3, time, os; os.makedirs('data/backups', exist_ok=True); s = sqlite3.connect('data/tracker.db'); d = sqlite3.connect('data/backups/tracker_' + time.strftime('%Y%m%d_%H%M%S') + '.db'); s.backup(d); d.close(); s.close()"
```

Name the new file to the user. Copying `tracker.db` alone can miss recent writes.

## 4. Write the change

For a one-off script: `scripts/migrations/<YYYYMMDD>_<topic>.py`, taking the database
path as its only argument (no default, so it cannot hit the real one by accident).

- One transaction, rolled back on any error: open with `isolation_level=None`, then
  `BEGIN` ... `COMMIT`, running statements one by one (`executescript` commits early).
- Safe to run twice: check `PRAGMA table_info` before adding or rebuilding.
- To rebuild a table: create the new one, copy the rows naming every column, drop the old,
  rename, recreate its indexes.
- Update `schema.py` to match, so a new database gets the same tables.

## 5. Rehearse on a copy

Copy the backup from step 3 to `data/backups/rehearsal/tracker.db`, then:

1. Record each table's row count on the copy.
2. Run the script on the copy, or for the automatic cases
   `python -c "from stocktracker import storage; storage.get_storage('data/backups/rehearsal')"`.
3. Check `PRAGMA integrity_check` returns `ok`, `PRAGMA foreign_key_check` returns nothing,
   row counts differ only where intended, and the new columns hold what you expect.
4. Run `python -m pytest -q`.

## 6. Ask, then apply

Show what changes, the before and after counts, and the backup file. Wait for a clear
yes. Deleting rows needs its own yes, naming how many. Then run the same step on
`data/tracker.db` and repeat the checks of step 5.

## Restore

Only when the user asks. Stop everything that writes (step 2), back up the current file
first, then copy the chosen backup over it with the same `backup()` call, source and
destination swapped. Never delete a backup.

## Report

What changed, the checks and their result, the backup file, and whether the app needs a
restart.

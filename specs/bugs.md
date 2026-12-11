# Bugs

## `run-app` skill (code review, 11 Dec 2026)
Fix in the main folder, in `.claude/skills/run-app/SKILL.md`. Found by reading the code, not reproduced. Line numbers are as reviewed. All fixed in the skill text on 11 Dec 2026; not yet exercised in a real run.

### Important
- [x] **Wrong app (line 19):** any app on port 8501 is reused or restarted, even one started from another folder or worktree. Fix: confirm which folder it was started from; ask if unclear.
- [x] **Page not loaded (line 32):** no fetch panel counts as safe to restart, even if the page is still loading or shows an error. Fix: require a fully loaded page; otherwise stop and ask.
- [x] **Missed fetch message (line 27):** the stop signals leave out "A daily fetch is running", shown on the Analysis history view. Fix: add it.
- [x] **Restart check (line 20):** asks whether `stocktracker/` changed since the app started, but never gets the start time. Fix: add `CreationDate` to the process query and compare it with file modification times.
- [x] **Empty database (line 8):** the "no real data" warning only checks that `data/tracker.db` exists, and starting the app creates an empty one. Fix: check its contents with `python -m stocktracker.fetching.fetcher status`.

### Minor
- [x] **Untested views (line 48):** only each page's default view is opened. Fix: also check XSource Analysis "Review" and "Performance", and Data Procurement "Analysis history", without clicking decision or fetch buttons.
- [x] **Extra browser tab (line 38):** the fallback start command lacks `--server.headless true`, so it opens the default browser.

---
name: commit
description: Commit, push and open a pull request for the stock mentions tracker, with secret, data and test checks. Use when asked to commit, save changes to git, push, or raise / open / update a PR. Never merges, never fetches tweets.
---

# Commit and pull request

Changes reach `main` only through a pull request on `s-manjunath/stockanalysis`.

## How far to go

| Asked for | Do steps |
|---|---|
| "commit" | 1-4, then report |
| "push", "PR", "raise a PR", "ship it" | 1-6 |

Never merge the pull request; the user does that on GitHub.

## Git on this computer

`git` is not on PATH in every shell. In PowerShell start with:

```powershell
$git = 'D:\Softwares\Git\cmd\git.exe'
```

## 1. Look

- `& $git status -sb` and `& $git diff` (plus `--staged`). Read new files before adding them.
- `& $git fetch origin`
- Branch:
  - On `main`: create a branch first (`& $git switch -c <short-topic>`). Never commit on `main`.
  - Branch's earlier pull request already merged: start a new branch for the new work.
- Several unrelated changes: make one commit each, and say so.

## 2. Check

- Tests, when any `.py`, `requirements.txt` or `pytest.ini` changed: `python -m pytest -q`.
  If they fail, stop and show the failure.
- `specs/`: if behaviour changed and no spec did, update the spec first.
- `stocktracker/storage/schema.py`: if a column changed, warn that `data/tracker.db`
  needs a one-off migration, and say so in the pull request.
- `handles.md`: list any handle added, removed or with a changed status, and confirm
  the user meant it.

## 3. Stage and screen

Stage files by name, never `git add -A` or `git add .`. Then:

```powershell
& $git diff --cached --name-only
```

```powershell
& $git grep --cached -lE 'apify_api_[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|sk-[A-Za-z0-9_-]{30,}|AIza[A-Za-z0-9_-]{30,}'
```

Stop and tell the user if:

- the first lists `.env` (`.env.example` is fine), `.streamlit/secrets.toml`, or anything
  under `data/` other than `data/nse_symbols.json`
- the second lists any file. Name the file only; never print the matching line.

## 4. Commit

Write the message to a file outside the repository and use `& $git commit -F <file>`.

- Summary line: what changed, imperative, under 72 characters.
- Blank line, then short bullets on what and why.
- End with the attribution lines the session gives, if any.

## 5. Push

```powershell
& $git push -u origin HEAD
```

Never force-push, amend a pushed commit or rewrite history. If the push is rejected,
report why. If `origin/main` has moved and conflicts, merge `origin/main` into the branch,
rerun the tests, and ask before resolving anything unclear.

## 6. Pull request

Title: the summary line. Body: **What changed**, **Why**, **Checks** (test result, and any
migration or handle changes).

- If `gh` is installed: `gh pr view` first. A push already updates an open pull request;
  otherwise `gh pr create --base main --title <title> --body-file <file>`.
- If not: give the user this link, and the title and body to paste. Say that the pull
  request is not open until they create it.
  `https://github.com/s-manjunath/stockanalysis/compare/main...<branch>?expand=1`

## Report

Say what was committed, what was left uncommitted, the test result, whether it was pushed,
and the pull request link.

## Rules

- Never print or copy values from `.env`.
- Never run a tweet fetch to test a change: it spends the user's Apify credits.
- After the user says the pull request is merged, the main folder can be updated with
  `& $git -C D:\MyWork\claude-code\xstockanalysis pull --ff-only`, if they ask.

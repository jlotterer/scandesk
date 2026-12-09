# Build and deploy notes

Working notes for the repository owner. Setup for users is in [README.md](../README.md), and
the developer guide is [CONTRIBUTING.md](../CONTRIBUTING.md).

## Deploy

On the server, in the repo folder:

```bash
git pull
docker compose up -d --build
```

## Run the tests

On the laptop, in PowerShell:

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -q
```

The tests run offline and need no Google account or Gemini key.

## Spec Kit

To install Spec Kit on this repo:

```powershell
specify init --here --force --non-interactive --integration claude --script ps
```

Each feature goes through `/speckit-specify`, `/speckit-plan`, `/speckit-tasks`, and
`/speckit-implement`.

## Where things stand

As of 2026-12-07:

| Feature | State |
|---------|-------|
| 001 baseline | Reference. Describes the app as first released. |
| 002 close baseline gaps | Part A (T001–T015) is done. Part B (T016–T072) is not started. |
| 003 provider interfaces | Done |
| 004 append pages | Done |

## What is left

- **Implement Part B of feature 002** (T016–T072): complete inbox listings, changes made in
  Drive, folder renames, password sign-in, duplicate detection, the filename pattern,
  currency, free-text model name, and removing the private server address. The notes under
  "Gate" in `specs/002-close-baseline-gaps/tasks.md` list what features 003 and 004 changed
  that Part B must allow for.
- **Check the Apply suggestion in a browser.** Re-analyze a filed scan so the suggested folder
  differs from its folder. Confirm the amber notice appears and that **Apply** changes only
  the folder list.
- **Add CI.** A GitHub Actions workflow that runs `pytest` on each push.
- **Pin dependency versions.** `requirements.txt` has minimums only.
- **Add a `CLAUDE.md`.** The constitution points to it, and it does not exist yet.
- **Remove the private address from `.env.example`.** Its comments name `192.168.1.13`. This
  is part of 002 Part B (US13) but is a one-line change.

Done since these notes were first written: the Apache 2.0 `LICENSE`, the contributor guide,
constitution v2, and features 003 and 004.

## Working with Git worktrees

A worktree is a second folder on your laptop that holds the same repository on a different
branch. You keep `main` in the usual `scandesk` folder and do feature work in the other
folder. Both share one history, so nothing needs copying between them.

Use one when you want to build a feature without touching `main`, so `main` always matches
what is running on the server.

Things to know before you start:

- Each worktree is on its own branch. A branch can be open in only one worktree at a time.
- A commit made in a worktree goes onto that worktree's branch only. `main` does not change
  until you merge.
- Files Git ignores are not shared. A new worktree has no `.venv`, no `data` folder, and no
  `.env`. Create a `.venv` in each worktree you run tests in.

The commands below are for PowerShell on the laptop. The example feature is
`004-append-pages`.

### 1. Create the worktree

Run this from the `scandesk` folder.

```powershell
git switch main
git pull
git worktree add ..\scandesk-004 -b 004-append-pages
```

This creates the folder `..\scandesk-004`, next to `scandesk`, on a new branch named
`004-append-pages` that starts from the current `main`.

### 2. Open it and set up the tests

```powershell
code ..\scandesk-004
```

In the terminal of that new window:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -q
```

### 3. Commit your work in the worktree

Run these from the worktree folder. They affect only the `004-append-pages` branch.

```powershell
git status
git add -A
git commit -m "feat: append pages to a scan"
```

`git status` shows what changed. `git add -A` selects every change in this folder. Commit as
often as you like.

To commit only some files, name them in place of `-A`:

```powershell
git add app/processor.py tests/test_reanalyze.py
git commit -m "fix: re-analyze saves the new analysis for a review scan"
```

### 4. Push the branch to GitHub

The first push of a new branch:

```powershell
git push -u origin 004-append-pages
```

After that, `git push` is enough.

### 5. Try the branch on the server (optional)

Do this to test against the real Google Drive before the work goes onto `main`. Run these on
the server, in the repo folder.

```bash
git fetch
git switch 004-append-pages
docker compose up -d --build
```

To go back to `main`:

```bash
git switch main
docker compose up -d --build
```

### 6. Put everything together

Merging brings the branch's commits onto `main`. Use either way.

**On GitHub, with a pull request.** Run these from the worktree folder:

```powershell
gh pr create --fill
gh pr merge --merge --delete-branch
```

The first command opens a pull request, which is a page on GitHub that shows every change.
The second merges it into `main` and deletes the branch on GitHub. Then update the `main`
folder on the laptop:

```powershell
cd ..\scandesk
git pull
```

**On the laptop, without a pull request.** Run these from the `scandesk` folder:

```powershell
git switch main
git pull
git merge 004-append-pages
git push
```

### 7. Deploy

On the server, in the repo folder:

```bash
git switch main
git pull
docker compose up -d --build
```

### 8. Clean up

Run these from the `scandesk` folder once the work is merged.

```powershell
git worktree remove ..\scandesk-004
git branch -d 004-append-pages
```

If you merged on the laptop and not through a pull request, also delete the branch on GitHub:

```powershell
git push origin --delete 004-append-pages
```

### If `main` changed while you were working

Bring the new `main` into your branch before you merge. Run these from the worktree folder:

```powershell
git fetch
git merge origin/main
```

If Git reports a conflict, it lists the files. Open each one in VS Code, choose which version
to keep at each marked place, then finish:

```powershell
git add -A
git commit
```

### If you already changed files on `main`

You do not need a worktree to move unfinished changes onto a branch. From the `scandesk`
folder:

```powershell
git switch -c fix-reanalyze
git add -A
git commit -m "fix: re-analyze saves the new analysis for a review scan"
git push -u origin fix-reanalyze
```

`git switch -c` creates a branch and takes your uncommitted changes with it. `main` is left as
it was. Merge the branch as in step 6, then return with `git switch main`.

### Quick reference

| To do this | Run this |
|------------|----------|
| List worktrees and their branches | `git worktree list` |
| See which branch a folder is on | `git status` |
| See recent commits | `git log --oneline -10` |
| Undo changes to one file you have not committed | `git restore path\to\file` |

Two messages you may see:

- **"is already checked out at …"**: that branch is open in another worktree. Work on it
  there, or remove that worktree first.
- **"contains modified or untracked files"** when removing a worktree: it has changes you have
  not committed. Commit them, or add `--force` to throw them away.

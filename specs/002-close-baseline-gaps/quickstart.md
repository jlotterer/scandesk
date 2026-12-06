# Quickstart: Close Baseline Gaps

**Date**: 2026-12-05 (revised after analysis) | **Plan**: [plan.md](plan.md)

How to verify each story. Setup and run instructions are in the baseline quickstart
([../001-scandesk-baseline/quickstart.md](../001-scandesk-baseline/quickstart.md)); API
details are in [contracts/api-changes.md](contracts/api-changes.md).

## Automated

```bash
pip install -r requirements-dev.txt     # added by T001
python -m pytest -q
```

**Expected**: all tests pass with no network access. Each story has its own test file, so one
story can be checked alone, for example `python -m pytest -q tests/test_drive_changes.py`.

| Story | Test file |
|-------|-----------|
| US1 | `tests/test_reanalyze.py` |
| US2, US3 | `tests/test_drive_consistency.py` |
| US4 | `tests/test_oauth_callback.py` |
| US5 | `tests/test_gdrive_pagination.py`, `tests/test_sync_batches.py` |
| US6 | `tests/test_drive_changes.py` |
| US7 | `tests/test_folder_changes.py` |
| US8 | `tests/test_auth.py` |
| US9 | `tests/test_duplicates.py` |
| US10 | `tests/test_filename_pattern.py` |
| US11, US12 | `tests/test_settings_fields.py` |
| Upgrade (FR-033) | `tests/test_upgrade.py` |
| Storage operations | `tests/test_storage_contract.py` (from feature 003, extended here) |

## Upgrade check (FR-033)

`tests/test_upgrade.py` checks this automatically with a synthetic baseline database. To
check it against real data as well:

1. Copy a `data/` directory from a baseline install.
2. Start this version against it.

**Expected**: it starts without error; every scan is listed with `file_state` of `ok` after
the first sync; settings are intact; Drive is still connected; each folder in
`data/config.json` now has an `id` and, after the first sync, a `storage_folder_id`.

## Manual, against real Google Drive

These need a connected Drive account and a Gemini key.

| Story | Do this | Expect |
|-------|---------|--------|
| US1 | Edit a folder description so a filed scan would classify elsewhere; select **Re-analyze** | Folder and Drive location unchanged; a notice shows the new suggestion with **Apply** |
| US2 | Disconnect Drive; rename a scan and save; then change only its notes and save | First save is refused with a reconnect message; second succeeds |
| US3 | Remove a file from Drive Trash permanently, then delete its scan | Scan is removed without error |
| US4 | Open `/api/drive/callback?error=<b>x</b>` | The page shows the literal text `<b>x</b>` |
| US5 | Put more than 50 PDFs in the inbox; select **Sync Now** | The button responds at once; a count of files still waiting appears and falls to zero; all are processed with no further action |
| US6 | In the Drive app, rename one filed file, move another to a different destination folder, and trash a third; wait one poll | New name shown; new folder shown; third marked **Missing from Drive** with a **Remove from ScanDesk** action, and renaming it is refused. Restore it from Trash: the marker clears. |
| US7 | Rename a destination folder that holds scans in Settings, save | The Drive folder is renamed, no second folder appears, scans show the new name. Removing a folder that holds filed scans is refused with a count. |
| US7 | Rename a destination folder in the Drive app; wait one poll | Settings and its scans show the new name; no second folder appears; new scans are filed into it |
| US8 | Set `SCANDESK_PASSWORD` in `.env`, recreate the container, open the app in a private window | Sign-in page only; `curl http://<server-address>:8765/api/scans` returns 401; `/api/health` returns `{"ok": true}`; after sign-in the app works and a **Sign out** control is present |
| US8 | Remove `SCANDESK_PASSWORD`, recreate | No sign-in page, no **Sign out** control |
| US9 | Upload the same PDF twice; then select **Re-analyze** on the second | Second is in **Needs Review**, marked as a possible duplicate with a link to the first, and is still in review after re-analysis |
| US10 | Set the pattern to `{tax_year}_{vendor}_{title}`; ingest a document; then try `{date}_{folder}` | Filename follows the pattern; the second pattern is refused with the list of allowed placeholders |
| US11 | Set the default currency to `EUR`; ingest a document | Amount shown in euros; changing the scan's currency in the inspector changes the display |
| US12 | Type a model name that is not suggested; save; reopen Settings | The name is kept |
| US13 | Search the repository for `192.168.1.13`; open the in-app guide | No matches outside `specs/`; the guide shows the address in the browser's address bar |

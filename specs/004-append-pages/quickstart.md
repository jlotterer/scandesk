# Quickstart: Checking Append Pages

**Feature**: 004-append-pages | **Date**: 2026-12-07

How to confirm the feature is complete. Steps 1 to 4 run offline. Steps 5 and 6 need a
browser and a real Google Drive connection.

## Prerequisites

```bash
pip install -r requirements-dev.txt
```

## 1. Nothing else changed

```bash
python -m pytest -q
```

**Expected**: every earlier test passes (143 before this feature), plus the new ones.

## 2. The storage operation (US6)

```bash
python -m pytest -q tests/test_storage_contract.py tests/test_gdrive_provider.py
```

**Expected**: pass. The contract checks run against two fakes, one with `keeps_versions` and
one without. See [contracts/storage-provider.md](contracts/storage-provider.md).

**Prove a check catches a break**: in `tests/fakes.py`, make `replace_file_content` give the
file a new ID, run the first command, see a check fail, and restore it.

## 3. Combining PDFs

```bash
python -m pytest -q tests/test_file_ops.py
```

**Expected**: pass. The tests build small PDFs, combine them, re-open the result, and check
the page count, the order of pages, and that each page's text is still readable.

## 4. The two actions (US1 to US5)

```bash
python -m pytest -q tests/test_merge_scans.py tests/test_add_pages.py
```

**Expected**: pass. Between them the tests cover:

- a merge and an add at the end and at the beginning, with pages and text in the right order;
- the target keeps its storage ID, link, name, folder, status, and descriptive fields;
- page count, size, and fingerprint match the combined document;
- a word found only in the added pages finds the target by search;
- the source's notes are appended; the source's file is in Trash and its record is gone;
- an add leaves the number of scans and the number of stored files unchanged;
- the AI stub receives no request;
- each refusal in [contracts/api-changes.md](contracts/api-changes.md) returns its status,
  and afterward the stored bytes of both files, the Trash state, and both records are
  identical to before;
- a failed replace changes nothing; a failed trash returns `source_removed: false` with the
  target updated and the source kept;
- a repeat of a completed merge returns 404 and the target still has the pages once;
- the fake's `versions` list holds the target's earlier content.

## 5. In a browser

Start the app and open a PDF scan.

1. Choose **Merge into…**. Type part of another scan's name, pick it, leave "At the end"
   selected, and confirm. **Expected**: the inspector shows the target; its preview has the
   pages of both documents; the source is gone from the list.
2. Open a PDF scan and choose **Add pages**. Pick a PDF, select "At the beginning", and
   confirm. **Expected**: the preview starts with the added pages.
3. Open a JPG or PNG scan. **Expected**: neither action is offered.
4. Search for a word that appears only in pages you added. **Expected**: the target is found.
5. Count the interactions in step 1 from opening the scan. **Expected**: four or fewer
   (SC-001).

## 6. On a real Google Drive account

This confirms the one assumption that cannot be tested offline (research R3).

1. After the merge in step 5, open the target in Google Drive and choose **File information →
   Manage versions**. **Expected**: two versions; the earlier one has **Keep forever** set.
2. Download the earlier version. **Expected**: it is the target as it was before the merge.
3. Open Drive's Trash. **Expected**: the source is there and can be restored.
4. Open a link to the target that you saved before the merge. **Expected**: it opens the
   combined document (SC-003).

If "Keep forever" is not set on the earlier version, stop: FR-026 is not met, and the pin in
`GoogleDriveStorage.replace_file_content` needs correcting before the feature is used.

## 7. Documentation

Open `README.md`. **Expected**: it describes both actions, says only PDFs can be combined,
and explains how to get back the earlier version and the merged source.

Open `CONTRIBUTING.md`. **Expected**: the storage table lists `replace_file_content`, and the
optional section lists `keeps_versions`.

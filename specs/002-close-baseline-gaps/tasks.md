---

description: "Task list for closing the 13 baseline gaps"
---

# Tasks: Close Baseline Gaps

**Input**: Design documents from `/specs/002-close-baseline-gaps/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/api-changes.md](contracts/api-changes.md)

**Revised**: 2026-12-05, after `/speckit-analyze` and constitution v2.0.0. Task numbers
changed from the first version.

**Tests**: Included. The spec requires them (FR-034) and so does constitution Principle V.
Within each story, write the test first and confirm it fails before implementing.

**Organization**: One phase per user story, one user story per baseline gap, in two parts
with feature 003 between them.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel with other [P] tasks in the same phase (different files, no
  dependency on an unfinished task)
- **[Story]**: The user story the task belongs to
- Paths are relative to the repository root
- `data-model.md` means `specs/002-close-baseline-gaps/data-model.md`; fields are cited as
  `Entity.field`

## Gap-to-Task Map

| Baseline gap | Story | Tasks |
|--------------|-------|-------|
| 1. Re-analyze changes folder without moving the file | US1 | T006–T008 |
| 2. Edits while disconnected update the record only | US2 | T009–T010 |
| 7. A failed trash still removes the record | US3 | T011–T013 |
| 9. Sign-in result page does not escape text | US4 | T014–T015 |
| 5. Only 50 inbox files and 100 folders are seen | US5 | T016–T020 |
| 3. Changes made in storage are not detected | US6 | T021–T029 |
| 4. Folder rename or removal leaves files and records behind | US7 | T030–T038 |
| 8. No sign-in | US8 | T039–T044 |
| 6. Identical documents are not detected | US9 | T045–T050 |
| 11. Filename pattern is only a hint | US10 | T051–T057 |
| 10. Amounts are always US dollars | US11 | T058–T061 |
| 13. Model choices are fixed | US12 | T062–T064 |
| 12. Hard-coded LAN address | US13 | T065–T066 |

---

# Part A: Builds on the code as it stands

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Make the tests installable and give every story a shared fixture.

- [X] T001 Create `requirements-dev.txt` containing `-r requirements.txt`, `pytest`, `httpx`, and `reportlab`
- [X] T002 Move `make_pdf_bytes`, `FakeGoogleDriveService`, and the `isolated_drive_app` fixture from `tests/test_scandesk.py` into a new `tests/conftest.py`; update `tests/test_scandesk.py` to use them; confirm `python -m pytest -q` still reports 2 passed

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Pieces more than one story depends on.

**⚠️ CRITICAL**: Finish this phase before starting any user story.

- [X] T003 Create `app/storage.py` containing `StorageNotConnectedError(RuntimeError)` and `StorageFileNotFoundError(FileNotFoundError)`; raise `StorageNotConnectedError` from `GoogleDriveService._get_service` in `app/gdrive_service.py` in place of the bare `RuntimeError`; in the same task make `FakeGoogleDriveService` in `tests/conftest.py` raise it from every storage operation when `connected` is false
- [X] T004 Register exception handlers in `app/main.py` that return 400 for `StorageNotConnectedError` and 404 for `StorageFileNotFoundError`, each with the error text; change the `except Exception` clauses in the scan routes so they re-raise both instead of converting them to 502
- [X] T005 Refactor the startup migration in `ScanDatabase._init_schema` in `app/database.py` into a module-level list of `(column, definition)` pairs plus a list of extra DDL statements, so later tasks add a column or index by appending one entry

**Checkpoint**: `python -m pytest -q` passes; no behavior has changed.

---

## Phase 3: User Story 1 - Re-analyzing a filed scan never misreports where it is (Priority: P1) 🎯 MVP

**Goal**: Re-analysis of a filed scan updates the suggestion and metadata, never the folder.

**Independent Test**: File a scan, re-analyze with the AI returning another folder, confirm
`folder` and the storage location are unchanged and `suggested_folder` is the new one.

- [X] T006 [US1] Write `tests/test_reanalyze.py`: a filed scan re-analyzed with a different folder keeps `folder`, `current_filename`, `status`, and its parent folder in the fake, and gets the new `suggested_folder`; a `needs_review` scan still behaves as in the baseline
- [X] T007 [US1] In `ScanProcessor.reanalyze_scan` in `app/processor.py`, build the update without `folder` when the scan's status is `filed`
- [X] T008 [US1] In `renderInspector` in `app/static/app.js`, show a notice when a filed scan's `suggested_folder` differs from `folder`, with an "Apply" control that sets the folder select only (not the filename) and marks the form dirty; add the notice markup to `app/static/index.html` and its style to `app/static/styles.css`

**Checkpoint**: Gap 1 closed.

---

## Phase 4: User Story 2 - Edits that cannot reach storage are refused (Priority: P1)

**Goal**: A rename, move, status change, or approval while storage is disconnected returns
400 and saves nothing; metadata-only edits still save.

**Independent Test**: Disconnect the fake, PATCH a new filename, expect 400 and an unchanged
record; PATCH only `notes`, expect 200.

- [X] T009 [US2] Write `tests/test_drive_consistency.py` covering: PATCH filename, PATCH folder, PATCH status, and approve each return 400 while disconnected and leave every field of the record unchanged; a notes-only PATCH returns 200
- [X] T010 [US2] In `ScanProcessor.update_scan_and_file` in `app/processor.py`, raise `StorageNotConnectedError` when the scan has a file ID, a storage update is needed, and storage is not connected, before any database write

**Checkpoint**: Gap 2 closed.

---

## Phase 5: User Story 3 - A failed delete does not lose track of the file (Priority: P1)

**Goal**: The record is removed only when the file is trashed or already gone.

**Independent Test**: Make the fake fail the trash call, DELETE a scan, expect 502 and the
scan still present.

- [X] T011 [US3] Extend `tests/test_drive_consistency.py`: trash failure returns 502 and keeps the record; file-not-found deletes normally; disconnected with `trash_in_drive=true` returns 400 and keeps the record; `trash_in_drive=false` deletes without calling storage
- [X] T012 [US3] Change `GoogleDriveService.trash_file` in `app/gdrive_service.py` to return normally on success or on an HTTP 404 and to raise on any other error; in the same task give `FakeGoogleDriveService` in `tests/conftest.py` the same behavior plus a `fail_trash` switch
- [X] T013 [US3] In `ScanProcessor.delete_scan` in `app/processor.py`: remove the `is_connected()` condition that silently skips the trash call, so a disconnected provider raises `StorageNotConnectedError`; delete the cache entry and the record only after `trash_file` returns. In `delete_scan` in `app/main.py`, map any other storage failure to 502

**Checkpoint**: Gap 7 closed.

---

## Phase 6: User Story 4 - The sign-in result page cannot be used to inject content (Priority: P1)

**Goal**: The OAuth callback page escapes everything it interpolates.

**Independent Test**: GET the callback with markup in the `error` parameter; the body
contains only the escaped form.

- [X] T014 [P] [US4] Write `tests/test_oauth_callback.py`: `GET /api/drive/callback?error=<script>x</script>` returns 400 and the body contains `&lt;script&gt;` and not `<script>x`; a success path with an email containing `<` is escaped (patch `finish_oauth_flow` on the fake)
- [X] T015 [US4] In `drive_oauth_callback` in `app/main.py`, pass the email and the exception text through `html.escape` before building the response

**Checkpoint**: Gap 9 closed. All P1 stories done. **Part A can ship.**

---

# Gate: feature 003-provider-interfaces

Complete feature `003-provider-interfaces` before starting Part B. Constitution v2.0.0
(Governance, Transition) says work that adds storage methods waits for it.

Part B assumes these outputs of 003. **Check them against the 003 plan when it exists and
adjust the paths below if they differ**:

| Assumed | Used for |
|---------|----------|
| `StorageProvider` protocol in `app/storage.py` | Every new storage operation is declared here first |
| Google implementation still in `app/gdrive_service.py` | Implements each new operation |
| `FakeStorage` in `tests/fakes.py` | In-memory implementation, replaces `FakeGoogleDriveService` |
| `tests/test_storage_contract.py` | Behavior every storage implementation must show |
| `Classifier` protocol and `Classification` model in `app/classifier.py` | US10, US11 |
| Gemini implementation still in `app/gemini_service.py` | US10, US11 |

**Checked against the 003 plan on 2026-12-05**: all six names above are confirmed. Three
details differ from the wording of some tasks below (003 research.md, R16):

- The Google class is `GoogleDriveStorage`, and the inbox listing is `list_files(folder_id)`
  (affects T016, T017).
- The archive-structure logic is `ScanProcessor.ensure_archive_structure()` in
  `app/processor.py`, not a storage operation (affects T034).
- Storage operations return `StoredFile` and `StoredFolder` objects, not dictionaries with
  Google's key names.

**Added by feature 004-append-pages on 2026-12-07** (004 research.md, R12): ScanDesk now
changes a stored file's content itself (merge, add pages) and trashes the merged source. When
US6 (changes made in storage) is built, a content change or a trashed file that ScanDesk
itself caused must not be reported as a change observed in storage. After either action the
record's `file_hash` and `file_size` match the stored file, so compare against those.

**Checked against the implemented code on 2026-12-07** (003 tasks T033): feature 003 is
complete and all of the above holds. Three more details for Part B:

- `AppState.drive` and `ScanProcessor.drive` are now `storage`.
- The workflow lists the inbox with `ScanProcessor.list_inbox_files()`, which filters
  `storage.list_files(folder_id)` to supported types.
- Tests supply a classifier result with `classifier_returns(...)` from `tests/conftest.py`,
  not by patching a function.

**Rule for Part B**: a task that adds a storage operation adds it to the protocol, the Google
implementation, the fake, and the contract tests **in that one task** (Principle V).

---

# Part B: Builds on the provider interfaces

## Phase 7: User Story 5 - A large backlog is fully seen (Priority: P2)

**Goal**: Every storage listing is complete; the inbox is worked in bounded passes; manual
sync returns at once.

**Independent Test**: A stubbed Google client that returns three pages yields all items; 60
files in the fake inbox are processed in three passes of 25, 25, and 10.

- [ ] T016 [P] [US5] Write `tests/test_gdrive_pagination.py`: build a stub object with the `files().list().execute()` shape that returns results in pages; inject it into a real `GoogleDriveService`; assert `list_inbox_files`, `list_folders`, and the name-collision check see items from every page
- [ ] T017 [US5] Add a private `_list_all(**list_kwargs)` helper to `GoogleDriveService` in `app/gdrive_service.py` that loops on `nextPageToken` (page size 200); use it in `list_inbox_files`, `list_folders`, and `_resolve_unique_drive_name`
- [ ] T018 [US5] Write `tests/test_sync_batches.py`: with 60 files in the fake inbox, `POST /api/drive/sync?wait=true` processes 25 and reports `remaining` 35; two more calls drain it; `POST /api/drive/sync` with no parameter returns 202 `{"started": true}`; `GET /api/scans/stats` reports `inbox_remaining` and `sync_in_progress`
- [ ] T019 [US5] In `app/processor.py` add the constant `SYNC_BATCH_LIMIT = 25` (data-model.md `SyncProgress.batch_limit`), make `sync_drive_inbox` stop after that many files and record `SyncProgress.in_progress` and `SyncProgress.inbox_remaining`; in `DriveSyncWatcher._loop` in `app/watcher.py` start the next pass immediately while `inbox_remaining` is above zero; in `app/main.py` add the `wait` parameter to `sync_drive_now` as specified in contracts/api-changes.md and add both progress fields to `get_stats`; update the sync calls in `tests/test_scandesk.py` to use `wait=true`
- [ ] T020 [US5] In `app/static/app.js` make the Sync Now handler show "Sync started" on 202 and show `inbox_remaining` beside the sync button while it is above zero; add one line on batch processing to `README.md`

**Checkpoint**: Gap 5 closed.

---

## Phase 8: User Story 6 - Changes made in storage show up in ScanDesk (Priority: P2)

**Goal**: Renames, moves, trashing, and restores done in storage are reflected within one
poll; no record is deleted because of them.

**Independent Test**: Rename, move, and trash three indexed files through the fake's simulate
helpers, run a sync, and check each scan.

- [ ] T021 [US6] In `app/database.py`: add column `file_state TEXT NOT NULL DEFAULT 'ok'` (data-model.md `Scan.file_state`; allowed values `ok`, `external`, `missing`) and index `idx_scans_file_state` through the migration lists; add table `app_state` with `get_state`, `set_state`, `delete_state`; add `file_state` to the `update_scan` allow-list; add `list_file_refs` and `find_by_drive_file_ids`; add `missing` and `external` to `get_stats`; add a `file_state` filter to `list_scans`
- [ ] T022 [US6] Add four operations to `StorageProvider` in `app/storage.py`, implement them in `app/gdrive_service.py` and in `FakeStorage` in `tests/fakes.py`, and cover them in `tests/test_storage_contract.py`: `get_changes_cursor()`; `list_changes(cursor)` returning `(changes, next_cursor)` across all pages, each change carrying file ID, removed flag, name, parent IDs, trashed flag, and web link; `list_files_in_folder(folder_id)`; `get_file_meta(file_id)` returning `None` when the file does not exist. Declare a `supports_change_feed` attribute on the protocol (true for both implementations). Give the fake an in-memory change log, an `invalidate_cursor` switch, a `fail_listing` switch, and helpers `simulate_rename`, `simulate_move`, `simulate_trash`, `simulate_restore`, `simulate_delete`
- [ ] T023 [US6] Write `tests/test_drive_changes.py` covering every acceptance scenario in spec US6, plus: a file with two parents takes the first parent that is a known ScanDesk folder; first run does a full comparison; a rejected cursor falls back to a full comparison; a provider with `supports_change_feed` false uses the full comparison every time; a storage failure during the full comparison writes nothing; a changed account discards the cursor; ScanDesk's own rename coming back through the feed is a no-op; the number of scan records never decreases; stats report `missing`; on a `missing` scan a notes-only PATCH returns 200 and rename, approve, re-analyze, and file download each return 404
- [ ] T024 [US6] Add `ScanProcessor.reconcile_storage_changes()` to `app/processor.py`: read `AppState.storage_changes_cursor`, fetch changes, map each matching scan using the table in research.md decision 6, write updates, store the new cursor; return the number of scans updated
- [ ] T025 [US6] Add `ScanProcessor.full_reconcile()` to `app/processor.py`: record a fresh cursor first (when the provider has a change feed), list the review folder and each destination folder, call `get_file_meta` for scans not found, collect every result, then write; write nothing if any storage call raised. Call it from `reconcile_storage_changes` when there is no cursor, the cursor is rejected, `AppState.storage_changes_account` differs from the connected account, or the provider has no change feed
- [ ] T026 [US6] In `ScanProcessor.update_scan_and_file` and `reanalyze_scan` in `app/processor.py`, raise `StorageFileNotFoundError` when the scan's `file_state` is `missing` and the operation needs the file (see the "Operations by file state" table in data-model.md); in `DriveSyncWatcher._loop` in `app/watcher.py`, call `reconcile_storage_changes()` after the inbox pass, inside the same error handling
- [ ] T027 [US6] In `app/main.py`: `sync_drive_now` with `wait=true` calls reconcile and returns `reconciled_count`; `disconnect_drive` deletes both `app_state` keys; `list_scans` accepts `file_state`; `serve_scan_file` returns 404 without calling storage when `file_state` is `missing`; `file_available` is false for missing scans
- [ ] T028 [US6] In `app/static/app.js`, `app/static/index.html`, and `app/static/styles.css`: show a "Missing from Drive" or "Outside archive" badge on scan cards; show an inspector notice for both states; replace the preview with an explanation for missing scans and disable the file-affecting controls; add a "Remove from ScanDesk" action that calls `DELETE ...?trash_in_drive=false`; show a "Missing (n)" chip in the list header when the count is above zero that filters by `file_state=missing`
- [ ] T029 [P] [US6] Add a "Changes made in Google Drive" section to `README.md`: what is detected, what the two markers mean, and that nothing is removed from ScanDesk automatically

**Checkpoint**: Gap 3 closed.

---

## Phase 9: User Story 7 - Renaming or removing a destination folder keeps everything consistent (Priority: P2)

**Goal**: Folders are identified by their identity in storage. A rename in Settings or in
storage is a real rename; removing a folder with filed scans is refused; a settings save is
all-or-nothing.

**Independent Test**: Rename a folder holding scans through `PUT /api/settings`; the fake has
one folder with the new name and the scans report it.

- [ ] T030 [US7] In `app/config.py` add `id` and `storage_folder_id` to `FolderRule` (data-model.md `FolderRule.id`: 12 lowercase hex, unique, generated when absent or duplicated; `FolderRule.storage_folder_id`: default empty); make `load_config` save the file when it generated any ID; make `save_config` keep both fields through sanitizing and de-duplication
- [ ] T031 [US7] Add `find_folder(name, parent_id)` (lookup without creating) and `rename_folder(folder_id, new_name)` to `StorageProvider` in `app/storage.py`, implement both in `app/gdrive_service.py` and in `FakeStorage` in `tests/fakes.py` (with a `fail_rename_on` switch), and cover them in `tests/test_storage_contract.py`
- [ ] T032 [P] [US7] In `app/database.py` add `count_filed_in_folder(name)`, `rename_folder(old, new, path_prefix)` updating `folder`, `suggested_folder`, and `drive_path`, and `repoint_review_folder(old, new)`
- [ ] T033 [US7] Write `tests/test_folder_changes.py` covering every acceptance scenario in spec US7, plus: a case-only rename succeeds; a rename and a removal in one save are both applied or neither; a rename while disconnected is refused when the folder has scans; a storage failure on the second of two renames rolls back the first; `storage_folder_id` is filled on first use and is not returned by `GET /api/settings`; when two storage folders share a name the one recorded in `storage_folder_id` is used; a folder renamed through `simulate_rename` on the fake is adopted into Settings and onto its scans with no new folder created
- [ ] T034 [US7] In the archive-structure logic (`ensure_archive_structure`, now reached through `StorageProvider`), resolve each destination folder by `FolderRule.storage_folder_id` first and by name second, and write back any ID it finds or creates through the config setter
- [ ] T035 [US7] Add `ScanProcessor.apply_folder_changes(old_cfg, new_cfg)` to `app/processor.py`: diff by `FolderRule.id`, validate all renames and removals first (raising `ValueError` with the folder name and count), apply storage renames, then database updates; carry `storage_folder_id` over by `id`; on a storage failure rename back what was already renamed and re-raise
- [ ] T036 [US7] In `reconcile_storage_changes` and `full_reconcile` in `app/processor.py`, when a change or lookup shows that the folder in `FolderRule.storage_folder_id` now has a different name, update the rule's `name` through the config setter and call `ScanDatabase.rename_folder`
- [ ] T037 [US7] In `update_settings` in `app/main.py`, call `apply_folder_changes` before `state.set_config`; map `ValueError` to 400 and storage failures to 502; leave settings unsaved on either; exclude `storage_folder_id` from `get_settings`
- [ ] T038 [US7] In `appendFolderRuleRow` and `saveSettings` in `app/static/app.js`, keep each row's `id` in a data attribute and send it back; show the server's refusal message in a toast and keep the modal open; add a "Renaming and removing folders" paragraph to `README.md`

**Checkpoint**: Gap 4 closed.

---

## Phase 10: User Story 8 - ScanDesk can be protected with a password (Priority: P2)

**Goal**: With `SCANDESK_PASSWORD` set, nothing is served without a valid session; unset,
nothing changes.

**Independent Test**: With the password set, `GET /api/scans` returns 401 before sign-in and
200 after; with it unset, 200 with no cookie.

- [ ] T039 [US8] Create `app/auth.py` implementing data-model.md `Session.password`, `Session.secret`, `Session.cookie`, and `Session.failed_attempts`: `auth_required()`; `load_or_create_secret()`; `issue_session()` and `verify_session(cookie)`; `check_password(candidate)` using `hmac.compare_digest`; and the failed-attempt limiter keyed by the direct peer address with the fixed delay on each failure
- [ ] T040 [US8] Write `tests/test_auth.py` covering every acceptance scenario in spec US8, plus: a tampered cookie is rejected; an expired cookie is rejected; a cookie issued under one password is rejected after the password changes; a cookie survives re-creating the app with the same data directory; the sixth failed attempt returns 429; an `X-Forwarded-For` header does not change which address is limited; unauthenticated `/api/health` returns exactly `{"ok": true}`; `/static/app.js` is not served without a session; the password appears in no file under the data directory and in no response body (patch the failure delay to zero in tests)
- [ ] T041 [US8] In `app/main.py` add the HTTP middleware (401 for `/api/*`, redirect to `/login` otherwise, with the exemptions listed in contracts/api-changes.md), the routes `GET /login`, `GET /api/auth/status`, `POST /api/auth/login`, `POST /api/auth/logout`, and the trimmed health response
- [ ] T042 [P] [US8] Create `app/static/login.html`: a password field and submit button that post to `/api/auth/login` and redirect to `/` on success, with messages for 401 and 429; add its styles to `app/static/styles.css`
- [ ] T043 [US8] In `app/static/app.js` redirect to `/login` when any API call returns 401; on load call `/api/auth/status` and show a "Sign out" button (added to the top bar in `app/static/index.html`) only when `auth_required` is true
- [ ] T044 [P] [US8] Pass `SCANDESK_PASSWORD` through in `docker-compose.yml`; add it, commented, to `.env.example`; add a "Protect ScanDesk with a password" section to `README.md` stating that it does not make ScanDesk safe to expose to the internet without HTTPS, and that the attempt limit is shared when devices reach ScanDesk through one address

**Checkpoint**: Gap 8 closed. All P2 stories done.

---

## Phase 11: User Story 9 - The same document scanned twice is flagged (Priority: P3)

**Goal**: A byte-identical file goes to review, marked with the scan it duplicates, and stays
there until the user decides.

**Independent Test**: Upload the same PDF twice; the second has `status` `needs_review` and
`duplicate_of` equal to the first scan's ID.

- [ ] T045 [US9] In `app/database.py`: add column `duplicate_of INTEGER` (data-model.md `Scan.duplicate_of`: nullable, not a foreign key) and index `idx_scans_file_hash` through the migration lists; add `duplicate_of` to the `update_scan` allow-list and to `insert_scan`; add `find_by_file_hash(file_hash, exclude_drive_file_id)` and `clear_duplicate_refs(scan_id)`
- [ ] T046 [US9] Write `tests/test_duplicates.py` covering every acceptance scenario in spec US9, plus: the classifier is not called for a duplicate; a high-confidence duplicate is still held in review; inbox and upload paths both flag; re-analyzing a flagged duplicate at high confidence leaves it in `needs_review` with `duplicate_of` still set; approving clears `duplicate_of`; deleting the original nulls it
- [ ] T047 [US9] In `app/processor.py` add a helper used by both `ingest_drive_file` and `ingest_upload` that, when `find_by_file_hash` returns a scan, builds the classification result from that scan's metadata with status `needs_review` and a reasoning line naming it, and skips classification; set `duplicate_of` on insert; clear it in `update_scan_and_file` when `force_approve` is true; call `clear_duplicate_refs` in `delete_scan`
- [ ] T048 [US9] In `ScanProcessor.reanalyze_scan` in `app/processor.py`, never pass `force_approve=True` while the scan's `duplicate_of` is set
- [ ] T049 [US9] In `get_scan` in `app/main.py` add `duplicate_of_filename` to the response
- [ ] T050 [US9] In `app/static/app.js`, `app/static/index.html`, and `app/static/styles.css`: show a "Possible duplicate" badge on scan cards and an inspector notice naming the original with a link that selects it; add a "Duplicates" paragraph to `README.md` saying only byte-identical files are detected

**Checkpoint**: Gap 6 closed.

---

## Phase 12: User Story 10 - The filename pattern is followed exactly (Priority: P3)

**Goal**: The server builds every suggested filename from the configured pattern.

**Independent Test**: Set the pattern to `{tax_year}_{vendor}_{title}`, ingest a document,
and compare the filename with the pattern applied to its metadata.

- [ ] T051 [P] [US10] Write `tests/test_filename_pattern.py`: rendering for each of the five placeholders in data-model.md `AppConfig.filename_template`; `{amount}` renders with two decimal places; an empty value drops its placeholder and one separator; all-empty falls back to the original stem; unknown placeholders (including `{folder}`) and patterns with none are rejected; `PUT /api/settings` with a bad pattern returns 422 naming the allowed placeholders; `POST /api/filename/render` returns the rendered name; an ingested scan's filename follows a non-default pattern
- [ ] T052 [US10] Update `tests/test_scandesk.py`: drop `suggested_filename=` from the classification fixtures and change the expected filenames to what the default pattern produces from each fixture's date, vendor, and title (these assertions fail until T055)
- [ ] T053 [US10] In `app/file_ops.py` add `FILENAME_PLACEHOLDERS` (`date`, `vendor`, `title`, `tax_year`, `amount`), `validate_filename_template(template)`, and `render_filename(template, fields, ext, fallback_stem)`; remove `build_filename_from_metadata`
- [ ] T054 [US10] Remove `suggested_filename` from `Classification` in `app/classifier.py` (data-model.md `Classification.suggested_filename`) and remove prompt rule 2 in `app/gemini_service.py`, renumbering the rest
- [ ] T055 [US10] In `ScanProcessor._classify_bytes` in `app/processor.py`, set `suggested_filename` with `render_filename` from the normalized metadata and `cfg.filename_template`
- [ ] T056 [US10] In `app/main.py` add a field validator on `SettingsUpdatePayload.filename_template` that calls `validate_filename_template` (so a bad pattern is a 422), and add `POST /api/filename/render`
- [ ] T057 [US10] In `app/static/app.js` make the "Build from metadata" handler call `/api/filename/render`; in `app/static/index.html` rename the settings label to "Filename Pattern" and list the five placeholders in its help text; document the pattern and placeholders in `README.md`

**Checkpoint**: Gap 11 closed.

---

## Phase 13: User Story 11 - Amounts carry their currency (Priority: P3)

**Goal**: Each scan has a currency from the AI or the default; the user can change both.

**Independent Test**: With the default set to `EUR`, an ingested scan has `currency` `EUR`;
one the AI marks `GBP` has `GBP`.

- [ ] T058 [US11] Write `tests/test_settings_fields.py` (currency part): default applied when the AI returns none; the AI's code is kept; an invalid code from the AI falls back to the default; PATCH with `eur` saves `EUR`; PATCH with `EURO` or `E1R` returns 422; `PUT /api/settings` accepts `gbp` as `GBP` and rejects a malformed `default_currency` with 422; scans created before the change still report `USD`
- [ ] T059 [US11] Add `default_currency` to `AppConfig` in `app/config.py` (data-model.md `AppConfig.default_currency`: exactly three letters A–Z, any case accepted, stored upper case); add optional `currency` to `Classification` in `app/classifier.py` (data-model.md `Classification.currency`); in `app/gemini_service.py` mention it in the prompt's amount rule and normalize it to three upper-case letters or the default
- [ ] T060 [US11] In `app/processor.py` carry `currency` (data-model.md `Scan.currency`) through `_classify_bytes`, both ingest paths, `reanalyze_scan`, and the editable keys in `update_scan_and_file`; in `app/main.py` add `currency` to `ScanUpdatePayload` and `default_currency` to `SettingsUpdatePayload`, each with a validator that upper-cases and enforces three letters, and add `default_currency` to `get_settings` and `update_settings`
- [ ] T061 [US11] In `app/static/app.js` and `app/static/index.html`: add a currency field beside the amount in the inspector; make `formatMoney` take the scan's currency and fall back to `<amount> <code>` when `Intl.NumberFormat` rejects it; add a "Default Currency" field on the AI settings tab; document the setting in `README.md`

**Checkpoint**: Gap 10 closed.

---

## Phase 14: User Story 12 - Any AI model can be chosen in Settings (Priority: P3)

**Goal**: The model name is free text with suggestions.

**Independent Test**: Save a model name that is not suggested and read it back.

- [ ] T062 [US12] Extend `tests/test_settings_fields.py` (model part): an unlisted well-formed model name is saved and returned; a blank name returns 422; a name with spaces or slashes returns 422
- [ ] T063 [US12] In `SettingsUpdatePayload` in `app/main.py`, constrain `gemini_model` to the pattern in data-model.md `AppConfig.gemini_model` (`^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$`) and remove the blank-to-default fallback in `update_settings`
- [ ] T064 [US12] In `app/static/index.html` replace the `s-model` select with a text input bound to a datalist of the three current models; in `app/static/app.js` remove the code that injects a missing option and read the input's value on save; note in `README.md` that any model name can be entered

**Checkpoint**: Gap 13 closed.

---

## Phase 15: User Story 13 - Setup instructions work on any server address (Priority: P3)

**Goal**: No specific private address appears in the repository or the app.

**Independent Test**: Searching the repository outside `specs/` for `192.168.1.13` finds
nothing.

- [ ] T065 [P] [US13] Replace `192.168.1.13` with `<server-address>` in `README.md` and `.env.example`, and reword "your home lab (`192.168.1.13`)" to "your home server"
- [ ] T066 [P] [US13] In the ScanSnap Cloud Guide tab in `app/static/index.html` replace the hard-coded address with a span, and fill it from `window.location.host` in `openSettings` in `app/static/app.js`

**Checkpoint**: Gap 12 closed. All 13 gaps closed.

---

## Phase 16: Polish & Cross-Cutting Concerns

- [ ] T067 [P] In `save_config` in `app/config.py`, restrict `config.json` to its owner with `os.chmod(..., 0o600)` inside a `try/except OSError`, and add a test for it in `tests/test_settings_fields.py` that is skipped on Windows
- [ ] T068 Write `tests/test_upgrade.py` (FR-033, FR-034): create a database with the baseline `scans` schema and one row, and a baseline `config.json` with no folder IDs and no `default_currency`; construct `ScanDatabase` and load the config; assert the row survives with `file_state` `ok`, `duplicate_of` null, `currency` `USD`, that `app_state` exists, that every folder has an `id`, and that `default_currency` is `USD`
- [ ] T069 Regenerate `specs/001-scandesk-baseline/contracts/openapi.json` with the command in `specs/001-scandesk-baseline/quickstart.md`
- [ ] T070 [P] In `specs/001-scandesk-baseline/spec.md`, mark each entry under "Known Gaps in Current Behavior" as closed with the story that closed it; add a line at the top of `specs/001-scandesk-baseline/data-model.md` and `contracts/http-api.md` pointing to this feature's change documents
- [ ] T071 Run `python -m pytest -q` and the upgrade check in `specs/002-close-baseline-gaps/quickstart.md` against a copy of a baseline `data/` directory
- [ ] T072 Run the manual table in `specs/002-close-baseline-gaps/quickstart.md` against a real Google Drive account and record the result of each row

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1 (Setup)**: none.
- **Phase 2 (Foundational)**: needs Phase 1. Blocks every story.
- **Phases 3–6 (Part A)**: each needs Phase 2 only, apart from US3 below.
- **Feature 003**: after Part A, before Part B.
- **Phases 7–15 (Part B)**: each needs feature 003, with the exceptions below.
- **Phase 16 (Polish)**: T067 at any time; T068 after US6, US7, US9, and US11 (it asserts their
  columns); the rest after the stories you intend to ship.

### Story Dependencies

| Story | Depends on | Why |
|-------|------------|-----|
| US3 | US2 | Shares `tests/test_drive_consistency.py`; T011 extends the file T009 creates |
| US6 | US5 | T022's Google implementation uses `_list_all` from T017; T026 and T027 extend the sync pass from T019 |
| US7 | US6 | T036 detects folder renames through the reconcile code from T024 and T025 |
| US11 | US10 | Both edit the prompt and `Classification`; doing US10 first avoids touching the same lines twice |
| US12 | US11 | Shares `tests/test_settings_fields.py`; T062 extends the file T058 creates |

US8, US9, and US13 depend on nothing but the gate.

### Why Few Tasks Are Marked [P]

The codebase is small and most stories pass through the same files: `app/processor.py`,
`app/main.py`, `app/static/app.js`, and the fake. Two stories worked on at once will conflict
there. The stories are independent in behavior, not in the lines they touch, so work through
them in order unless you are prepared to merge.

Tasks marked [P] are safe alongside their neighbors: T014, T016, T029, T032, T042, T044,
T051, T065, T066, T067, T070.

### Within Each Story

1. Database and storage-interface changes (interface, implementation, fake, and contract
   test together)
2. The story's test (it should fail)
3. Processor logic
4. Routes
5. Frontend and README, in the same change as the behavior they describe

---

## Implementation Strategy

1. **Phases 1–6** (T001–T015): setup, foundation, and the four P1 stories. Small, no product
   decision involved, and they fix real data-integrity and security defects. Ship them.
2. **Feature 003**: the provider interfaces, a refactor with no behavior change.
3. **Phases 7–10** (T016–T044): the P2 stories, in order.
4. **Phases 11–15** (T045–T066): the P3 stories, in order.
5. **Phase 16** (T067–T072): polish and verification.

All eight product decisions in [spec.md](spec.md#decisions) were accepted on 2026-12-05.

---

## Notes

- Commit after each task or each story.
- A story is done when its test file passes and the full suite still passes.
- Schema changes are additive only; do not alter or drop existing columns.
- New names are provider-neutral (`file_…`, `storage_…`); existing `drive_…` and `gemini_…`
  names are left alone.
- README changes ship with the story that changes the behavior (constitution, Docs rule).

---

description: "Task list for appending pages to a scan"
---

# Tasks: Append Pages to a Scan

**Input**: Design documents from `/specs/004-append-pages/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/](contracts/), [quickstart.md](quickstart.md)

**Tests**: Included. The spec requires them (FR-030, SC-004, SC-008) and so does constitution
Principle V. Within each story, write the test first and confirm it fails before implementing.

**Organization**: One phase per user story. The stories are implemented in the order the plan
gives ("Implementation Order"), not strictly by priority: US6 (P2) comes first because the
merge cannot be built without the storage operation it adds.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel with other [P] tasks in the same phase (different files, no
  dependency on an unfinished task)
- **[Story]**: The user story the task belongs to
- Paths are relative to the repository root
- `data-model.md` means `specs/004-append-pages/data-model.md`; fields are cited as
  `Entity.field`
- `R1` to `R13` are the decisions in `research.md`
- `api-changes.md` and `storage-provider.md` are the files in `specs/004-append-pages/contracts/`

## Rules for every task

- `python -m pytest -q` passes after each task, apart from a test written to fail first. The
  count before this feature is **143 passed**.
- No document is written to the server. Combining is done in memory (constitution Principle I).
- User-facing sentences are taken word for word from `api-changes.md` "Messages".
- An interface change, every provider, the fake, and the contract checks change together
  (CONTRIBUTING.md, "Change an interface").

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: A known starting point and the test helper every story uses.

- [X] T001 Run `python -m pytest -q` and confirm 143 passed; this is the baseline for `quickstart.md` step 1
- [X] T002 Add `make_pdf_pages(pages)` to `tests/conftest.py`: it takes a list of pages, each a list of text lines, and returns the bytes of a PDF with one page per entry. Keep `make_pdf_bytes` as it is

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: The pure PDF helpers and the one index change. Neither touches storage.

**⚠️ CRITICAL**: Finish this phase before starting any user story.

- [X] T003 [P] Add tests to `tests/test_file_ops.py` for the three helpers in R4, and confirm they fail: `read_pdf` accepts a PDF and raises `PdfUnreadableError` carrying its label for non-PDF bytes, truncated bytes, and a password-protected PDF (build one with `pypdf`); `page_order` returns the pairs in data-model.md "Page order" for `"end"` and `"start"`; `combine_pdf_pages` returns a PDF that re-opens, has the pages in the given order, keeps each page's text readable, accepts an order that repeats or omits pages, and rejects a pair naming a page that does not exist
- [X] T004 Implement `PdfUnreadableError`, `read_pdf(data, label)`, `page_order(target_pages, added_pages, position)`, and `combine_pdf_pages(documents, order)` in `app/file_ops.py` per R4 and data-model.md "Page order" and "PdfUnreadableError". A PDF marked encrypted is refused even with an empty password
- [X] T005 [P] Add `file_hash` to the fields `ScanDatabase.update_scan` may write in `app/database.py` (R11, data-model.md `Target.file_hash`), with a test in `tests/test_file_ops.py` or a new `tests/test_database.py` that updates it and reads it back

**Checkpoint**: suite passes; no behavior has changed.

---

## Phase 3: User Story 6 - Storage providers gain one defined operation (Priority: P2)

**Goal**: `replace_file_content` is part of the storage definition, with checks, and the fake
and the Google provider both offer it.

**Independent Test**: `python -m pytest -q tests/test_storage_contract.py tests/test_gdrive_provider.py`
passes; making the fake change the file's ID on replace makes a check fail.

### Tests for User Story 6

- [X] T006 [P] [US6] Add to `tests/test_storage_contract.py` one check or more per row of `storage-provider.md` "What the contract checks cover", and add `replace_file_content` to the list in `test_the_interface_has_the_documented_operations`. Confirm they fail
- [X] T007 [P] [US6] Add to `tests/test_gdrive_provider.py` the five checks in `storage-provider.md` "Google Drive provider": the order `files.get` (for `headRevisionId`), `revisions.update` with `keepForever`, `files.update`; the replace sends a media body and changes neither name nor parents and never calls `files.create`; a failed pin stops the replace; HTTP 404 from any of the three calls raises `StorageFileNotFoundError`; `keeps_versions` is declared. Confirm they fail

### Implementation for User Story 6

- [X] T008 [US6] Declare `replace_file_content(file_id, data, mime_type) -> StoredFile` in the `StorageProvider` protocol in `app/storage.py` with the behavior in `storage-provider.md` "New required operation", and document the `keeps_versions` capability in the protocol's docstring (R1, R2)
- [X] T009 [US6] Implement `replace_file_content` in `FakeStorage` in `tests/fakes.py` (R13): swap `data`, append the earlier bytes to a `versions` list on the file's dictionary, raise `StorageFileNotFoundError` for a missing file, raise when a new `fail_replace` flag is set. Give `FakeStorage` a constructor argument for whether it has `keeps_versions` (default yes; without it, `versions` stays empty), and add a second entry to `STORAGE_FACTORIES` that builds one without
- [X] T010 [US6] Implement `replace_file_content` in `GoogleDriveStorage` in `app/gdrive_service.py` per R3: find the head revision, set `keepForever` on it, then replace the content with a media body, in that order; map HTTP 404 to `StorageFileNotFoundError`; when Drive refuses the pin because the file has reached its keep-forever limit, raise an error that says so. Add `keeps_versions` to `capabilities`
- [X] T011 [US6] Prove a check catches a break (`quickstart.md` step 2): temporarily make `replace_file_content` in `tests/fakes.py` give the file a new ID, confirm a contract check fails, and restore it

**Checkpoint**: the conformance test sees the same signature in the protocol, the fake, and the Google provider.

---

## Phase 4: User Story 1 - Merge one scan into another (Priority: P1) 🎯 MVP

**Goal**: The user merges one PDF scan into another; the target has both documents' pages,
and the source is in Trash and no longer a scan.

**Independent Test**: With two PDF scans in the index, `POST /api/scans/{source}/merge`
returns 200; the target's stored file has the pages of both in order under the same ID; the
source's record is gone and its file is trashed.

### Tests for User Story 1

- [X] T012 [P] [US1] Write `tests/test_merge_scans.py` covering spec US1 scenarios 1 to 7 and 9 through the route in `api-changes.md`: page count and order of the stored file (re-open it with `pypdf`); same `drive_file_id`, `drive_web_url`, `drive_path`, filename, folder, status, and descriptive fields; data-model.md `Target.page_count`, `Target.file_size`, `Target.file_hash`, and `Target.extracted_text` match the combined document; a word only in the source finds the target by search; the source returns 404 and its file is trashed; `GET /api/scans/{target}/file` returns the combined document; filed and review scans work as either side and the target's status does not change; the source's notes are appended per data-model.md `Target.notes`, including when either side is empty; the response has the shape in `api-changes.md`; the classifier stub received no request (FR-011). Confirm it fails

### Implementation for User Story 1

- [X] T013 [US1] In `app/processor.py`, add `CombineRefusedError` and `CombineInProgressError` (data-model.md "Errors") and a private shared step that takes a target record, the added document's bytes, its text, its label, and a position, and performs steps 3 to 6 of R5: download the target fresh from storage, combine with the helpers from T004, call `replace_file_content`, update the record fields in data-model.md "Target, after either action", and write the combined bytes to the preview cache. Text is joined per R7
- [X] T014 [US1] In `app/processor.py`, add `merge_scans(source_id, target_id, position)` per R5: run the checks in data-model.md "Rules that decide whether an action is allowed", download the source fresh, call the shared step with the source's stored text, append the source's notes, then trash the source's file and delete its record and cache entry. Return the combine result in data-model.md "Combine result"
- [X] T015 [US1] In `app/main.py`, add `POST /api/scans/{scan_id}/merge` with the request body and 200 response in `api-changes.md`, and map `CombineRefusedError` and `PdfUnreadableError` to 400, `CombineInProgressError` to 409, and any other storage failure to 502 with the "Storage failure" sentence
- [X] T016 [US1] In `app/static/index.html`, `app/static/app.js`, and `app/static/styles.css`, add the "Merge into…" inspector action and its dialog per R9: a search box listing matching PDF scans other than the open one (from `GET /api/scans`), the chosen target, a position choice defaulting to "At the end", and a confirmation sentence that names both documents and says the source will stop being a separate scan (FR-006). Hide the action when the open scan is not a PDF. On success, show the target in the inspector, reload the list, and show the `warning` if there is one. Show a refusal's `detail` in the dialog

**Checkpoint**: a merge works end to end through the route and in the browser.

---

## Phase 5: User Story 4 - A failed or refused attempt changes nothing (Priority: P1)

**Goal**: Every refusal and failure leaves both stored files, Trash, and both records exactly
as they were, apart from the one defined partial result.

**Independent Test**: For each refusal reason, the stored bytes of both files, their trashed
state, and every field of both records are identical before and after the attempt.

### Tests for User Story 4

- [X] T017 [P] [US4] Add to `tests/test_merge_scans.py` one test per row of the merge error table in `api-changes.md`, each asserting the status, the exact `detail` from "Messages", and that nothing changed (a helper snapshots both files' bytes, names, parents, and trashed state, and both records): same scan; image source; image target; unreadable source; unreadable target; password-protected document; storage not connected; unknown source; unknown target; source's file gone; target's file gone; `fail_replace` set (502); bad `position` (422). Add the partial result: with `fail_trash` set, the response is 200 with `source_removed` false and the `warning` sentence, the target's record and file describe the combined document, and the source is still a scan with its file untrashed (FR-021 to FR-023). Add the repeat: a second identical request after success returns 404 and the target's page count has not grown (FR-024). Confirm the ones not already satisfied by Phase 4 fail

### Implementation for User Story 4

- [X] T018 [US4] In `app/processor.py`, make `merge_scans` satisfy T017: every check and both downloads and the combine happen before `replace_file_content`; a failed trash returns the partial result with the `warning` and leaves the source's record and cache alone; the "not connected" refusal uses the sentence in `api-changes.md`
- [X] T019 [US4] In `app/processor.py`, guard both scan IDs with the existing in-progress set for the whole of `merge_scans` (R6), releasing them in a `finally`; add a test to `tests/test_merge_scans.py` that marks a scan in progress and gets 409 with the "In progress" sentence, and that the guard is released after a refusal and after a success

**Checkpoint**: SC-004 and SC-005 hold for the merge.

---

## Phase 6: User Story 5 - The earlier version of a document can be recovered (Priority: P2)

**Goal**: After a merge, the target's earlier content is still held by the provider, and the
user is told whether it was kept.

**Independent Test**: After a merge, the fake's `versions` list for the target holds the
pre-merge bytes; with a fake that lacks `keeps_versions`, the merge still succeeds and
reports that the earlier version was not kept.

- [X] T020 [P] [US5] Add to `tests/test_merge_scans.py`: after a merge the target's `versions` in the fake holds exactly the pre-merge bytes and `previous_version_kept` is true; with the app built on a fake without `keeps_versions`, the merge returns 200 with `previous_version_kept` false (FR-027); the trashed source's bytes are intact in the fake (spec US5 scenario 4). Add a fixture argument or a second fixture in `tests/conftest.py` for the fake without the capability
- [X] T021 [US5] In `app/processor.py`, set `previous_version_kept` in the combine result from `"keeps_versions" in storage.capabilities`; in `app/static/app.js`, after a successful merge or add, show one line saying the earlier version was kept in the provider's version history, or that it was not kept when the flag is false

**Checkpoint**: US1, US4, and US5 are complete. This is the MVP.

---

## Phase 7: User Story 2 - Add pages from a file (Priority: P2)

**Goal**: The user uploads a PDF and its pages are added to the open scan, without the file
becoming a scan.

**Independent Test**: `POST /api/scans/{id}/pages` with a PDF returns 200; the target's
stored file ends with the uploaded pages; the number of scans and the number of stored files
are unchanged and nothing is in Trash.

### Tests for User Story 2

- [X] T022 [P] [US2] Write `tests/test_add_pages.py` covering spec US2 scenarios 1 to 5 and the pages error table in `api-changes.md`: page count and order; the scan count, the fake's file count, and its trashed files are unchanged; the same field assertions as T012 for the target; text from the uploaded file's own text layer is searchable; the classifier stub received no request; each refusal returns its status and exact `detail` and changes nothing (empty file, name not ending in `.pdf`, image target, unreadable upload, unreadable target, not connected, unknown target, target's file gone, `fail_replace`, bad `position`, in progress); `previous_version_kept` is reported. Confirm it fails

### Implementation for User Story 2

- [X] T023 [US2] In `app/processor.py`, add `add_pages(scan_id, filename, data, position)`: run the checks in data-model.md "Rules that decide whether an action is allowed" that apply to a target and an added file, read the upload's text with `extract_pdf_info_bytes`, guard the target with the in-progress set, and call the shared step from T013 with the label "The uploaded file". The upload is held only in memory (FR-015)
- [X] T024 [US2] In `app/main.py`, add `POST /api/scans/{scan_id}/pages` as a multipart route with `file` and `position` per `api-changes.md`, refusing an empty file and a name not ending in `.pdf` before calling the workflow, with the same error mapping as T015
- [X] T025 [US2] In `app/static/index.html`, `app/static/app.js`, and `app/static/styles.css`, add the "Add pages" inspector action and its dialog per R9: a file chooser limited to PDF and the same position choice. Hide it when the open scan is not a PDF. On success, refresh the inspector and the preview

**Checkpoint**: both actions work independently.

---

## Phase 8: User Story 3 - Choose whether new pages go first or last (Priority: P3)

**Goal**: "At the beginning" puts the new pages, and their text, before the target's.

**Independent Test**: Merging a 1-page source into a 2-page target with `"start"` gives a
document whose first page is the source's.

- [X] T026 [P] [US3] Add to `tests/test_merge_scans.py` and `tests/test_add_pages.py` tests for `position` `"start"` (spec US3 scenarios 2 and 3): the added pages come first in their own order, followed by the target's in theirs; the added text precedes the target's text in `extracted_text`; omitting `position` behaves as `"end"`
- [X] T027 [US3] Fix whatever T026 shows in `app/processor.py` or `app/file_ops.py`, and confirm in `app/static/app.js` that both dialogs offer "At the end" and "At the beginning" with "At the end" selected and send the chosen value (spec US3 scenario 1)

---

## Phase 9: Polish & Cross-Cutting Concerns

- [X] T028 [P] Update `README.md` (FR-032): describe "Merge into…" and "Add pages", say only PDFs can be combined, and explain how to get back the earlier version (Drive's "Manage versions") and the merged source (Drive's Trash). Add a line under "Things to know" that a merge cannot be undone inside ScanDesk
- [X] T029 [P] Update `CONTRIBUTING.md` (FR-033): add `replace_file_content` to the storage operations table, replace "There are none yet" under "Optional operations" with the `keeps_versions` capability and what it guarantees, and mention the second fake in the "Check that a storage provider is correct" section
- [X] T030 [P] Add a note to the "Gate" section of `specs/002-close-baseline-gaps/tasks.md` carrying R12: when US6 (changes made in storage) is built, a content change or a trashed file that ScanDesk itself caused is not reported as a change observed in storage
- [X] T031 Run `quickstart.md` steps 1 to 4 and 7, including the "prove a check catches a break" step, and confirm with `tests/test_provider_boundaries.py` that no provider library is imported outside its module
- [X] T032 Run `quickstart.md` step 5 in a browser against the app, and fix what it shows in `app/static/`
- [ ] T033 On the server, run `quickstart.md` step 6 against the real Google Drive account: after a merge, the target's earlier version is in "Manage versions" with "Keep forever" set, the source is in Trash, and a link saved before the merge still opens the target. If "Keep forever" is not set, correct `replace_file_content` in `app/gdrive_service.py` before the feature is relied on

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: none.
- **Foundational (Phase 2)**: after Setup. Blocks every story.
- **US6 (Phase 3)**: after Foundational. Blocks US1 and US2, which call the operation.
- **US1 (Phase 4)**: after US6.
- **US4 (Phase 5)**: after US1 (it hardens the merge US1 builds).
- **US5 (Phase 6)**: after US1. Independent of US4.
- **US2 (Phase 7)**: after US1, because it reuses the shared step from T013. Its in-progress
  guard reuses T019.
- **US3 (Phase 8)**: after US1 and US2 (it tests a parameter both already accept).
- **Polish (Phase 9)**: last. T033 needs the branch deployed to the server.

### Within Each Story

- Tests are written first and seen to fail.
- Interface before implementations; implementations and fake in the same change.
- Workflow before route; route before the dialog.

### Parallel Opportunities

- T003 and T005 (different files).
- T006 and T007 (different test files).
- US4 and US5 after US1: T017 and T020 are both in `tests/test_merge_scans.py`, so write them
  one after the other, but T018/T019 and T021 touch different parts of the workflow.
- T022 can be written while US4 and US5 are in progress.
- T028, T029, and T030.

## Parallel Example: after User Story 1

```text
Task: "Refusal and failure tests for the merge route in tests/test_merge_scans.py"   (US4, T017)
Task: "Tests for the pages route in tests/test_add_pages.py"                          (US2, T022)
Task: "Update CONTRIBUTING.md with the operation and the capability"                  (T029)
```

## Implementation Strategy

### MVP (US6, US1, US4, US5)

Phases 1 to 6 deliver a safe merge of two scans: the operation, the merge, every refusal, and
the kept earlier version. Do not ship US1 without US4 and US5; a merge that can half-apply or
that cannot be recovered is worse than no merge. Stop after Phase 6, deploy the branch, and
run T033 on the real account.

### Incremental Delivery

1. Phases 1 to 3: the storage operation, with nothing using it yet. Shippable.
2. Phases 4 to 6: merge one scan into another. Shippable; this is the MVP.
3. Phase 7: add pages from a file.
4. Phase 8: pages at the beginning, tested.
5. Phase 9: docs and the checks on the real account.

## Notes

- Build this on a branch or in a worktree (`docs/BUILD.md`, "Working with Git worktrees") and
  try the branch on the server before merging, because T033 can only be done there.
- The one assumption that cannot be tested offline is how Drive keeps the earlier version
  (R3). T007 checks the requests sent; T033 checks the result.
- Commit after each phase.

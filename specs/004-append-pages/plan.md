# Implementation Plan: Append Pages to a Scan

**Branch**: `004-append-pages` (spec directory only; no branch was created) | **Date**: 2026-12-07 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/004-append-pages/spec.md`

## Summary

Let the user make one scan's pages part of another ("Merge into…"), or add the pages of an
uploaded PDF to a scan ("Add pages"), with the new pages at the end or the beginning.

The approach, from [research.md](research.md):

- One new required storage operation, `replace_file_content`, which swaps a file's content
  and keeps its ID, name, and folder. A new capability, `keeps_versions`, says the provider
  keeps the earlier content recoverable.
- The Google provider pins the file's current revision as keep-forever, then replaces the
  content, in that order, so a failure leaves nothing changed.
- Three pure PDF helpers in `app/file_ops.py` combine documents in memory from an explicit
  page order. `pypdf` is already a dependency; nothing is added.
- Two workflow methods share one sequence: check, download fresh, combine, replace, update
  the record, and only then (for a merge) trash the source and delete its record. Every
  refusal happens before the replace.
- Two routes, `POST /api/scans/{id}/merge` and `POST /api/scans/{id}/pages`, and two small
  dialogs in the scan inspector.

No table, column, or setting is added.

## Technical Context

**Language/Version**: Python 3.12

**Primary Dependencies**: FastAPI, Uvicorn, Pydantic v2, pypdf, google-api-python-client. No
dependency is added.

**Storage**: SQLite with FTS5 (`scandesk.db`). No schema change. `file_hash` becomes
writable through `update_scan`.

**Testing**: pytest with FastAPI TestClient, `FakeStorage`, and `StubClassifier` from
`tests/fakes.py`. The storage contract checks gain the new operation. The Google provider is
tested offline against a stub client.

**Target Platform**: Linux container (Docker Compose) on a home server

**Project Type**: Web service with a static frontend (plain HTML, CSS, and JavaScript)

**Performance Goals**: A merge of two few-page documents completes in a few seconds, bounded
by two downloads and one upload to storage. SC-001: under 30 seconds and four interactions
for the user.

**Constraints**: No document is written to the server; combining is in memory. The index
never describes content storage does not hold. PDF only. No AI call. No build step for the
frontend.

**Scale/Scope**: One household. Changes six application modules and three static files, and
adds two test modules. The suite is at 143 tests before this feature.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

Checked against constitution v2.0.2.

| Principle | Check | Result |
|-----------|-------|--------|
| I. The storage provider is the only document store | Documents are combined in memory and never written to the data directory; the only bytes on disk are the existing size-capped preview cache. The target is changed in place, not re-uploaded as a new file. The source is deleted through the provider's Trash, never permanently. Every refusal precedes the first change to storage, and the record is updated only after storage has the new content. The source's record is deleted because the user asked, not because of something observed in storage. | Pass |
| II. Uncertain scans go to a human | The AI is not called. The target's status, folder, and confidence do not change, so nothing is auto-filed by this feature. | Pass |
| III. One container, one household, no build step | No new process or dependency. The dialogs are plain JavaScript in `app/static/`. | Pass |
| IV. Secrets stay local and masked | No secret is read, stored, or shown. The Drive scope already in use covers revisions and content updates. | Pass |
| V. Tests run offline against fakes | `FakeStorage` gains the operation in the same change as the interface and passes the new contract checks, with and without the capability. The Google provider's requests are tested against a stub client. No schema change. | Pass |
| VI. Providers sit behind interfaces | The workflow reaches storage only through `StorageProvider`. The new operation is declared in the protocol first. The optional guarantee uses the capability mechanism. `tests/test_provider_boundaries.py` continues to enforce the import rule. | Pass |
| Error mapping | 400 for a request the user can fix, 404 for a missing scan or file, 409 for an overlapping request, 502 for a storage failure. | Pass |
| Naming | New names are neutral: `replace_file_content`, `keeps_versions`, `/merge`, `/pages`. No existing name is renamed. | Pass |
| Module boundaries | PDF helpers go in `file_ops`, the sequence in `processor`, routes in `main`, Drive calls in the Google module. | Pass |
| Docs | `README.md` gains the two actions and the recovery steps; `CONTRIBUTING.md` gains the operation and the capability (FR-032, FR-033). | Pass |

**Post-design re-check (after Phase 1)**: unchanged. One accepted gap is recorded in
Complexity Tracking: an index write that fails after storage has been changed.

**Constitution follow-up, optional** (a separate commit, MINOR): Principle I covers renaming,
moving, and deleting, but says nothing about changing a document's content, because nothing
did before this feature. A rule could be added: "Changing a stored document's content MUST
keep the earlier version recoverable where the provider can, and MUST be refused when the
provider that can keep it fails to." The feature already behaves this way; the amendment
would make it binding on later features such as page reordering.

## Project Structure

### Documentation (this feature)

```text
specs/004-append-pages/
├── plan.md              # This file
├── research.md          # 13 design decisions
├── data-model.md        # Record fields written, in-memory values, errors
├── quickstart.md        # How to confirm the feature is complete
├── contracts/
│   ├── storage-provider.md   # The new operation, the capability, and their checks
│   └── api-changes.md        # The two new routes and their messages
├── checklists/
│   └── requirements.md
└── tasks.md             # Created by /speckit-tasks, not by this command
```

### Source Code (repository root)

```text
app/
├── storage.py           # CHANGED: replace_file_content in the protocol; keeps_versions documented
├── gdrive_service.py    # CHANGED: replace_file_content (pin revision, then replace); capability
├── file_ops.py          # CHANGED: read_pdf, page_order, combine_pdf_pages, PdfUnreadableError
├── processor.py         # CHANGED: merge_scans, add_pages, shared combine step, two error types
├── database.py          # CHANGED: file_hash writable through update_scan
├── main.py              # CHANGED: two routes, two error handlers
├── static/
│   ├── index.html       # CHANGED: two inspector actions, two dialogs
│   ├── app.js           # CHANGED: dialog logic, target search, calls to the two routes
│   └── styles.css       # CHANGED: dialog and result-list styles
└── (classifier, providers, gemini_service, watcher, config: unchanged)

tests/
├── fakes.py                  # CHANGED: replace_file_content, versions, fail_replace, second factory
├── conftest.py               # CHANGED: make_pdf_bytes can make several pages
├── test_storage_contract.py  # CHANGED: checks for the new operation
├── test_gdrive_provider.py   # CHANGED: pin-then-replace, error mapping
├── test_file_ops.py          # CHANGED: the three PDF helpers
├── test_merge_scans.py       # NEW: US1, US3, US4, US5 through the merge route
└── test_add_pages.py         # NEW: US2, US3, US4 through the pages route

CONTRIBUTING.md          # CHANGED: the operation and the capability
README.md                # CHANGED: the two actions, PDF only, how to recover
```

**Structure Decision**: the existing single-package layout is kept. No module is added to
`app/`: the PDF helpers belong to `file_ops` by the constitution's own description of it, and
the sequence belongs to the workflow.

## Implementation Order

Each step leaves the test suite passing. This is guidance for `/speckit-tasks`.

1. **Storage operation (US6)**. Declare `replace_file_content` in the protocol, implement it
   in `FakeStorage` and `GoogleDriveStorage` in the same change, add the contract checks and
   the Google provider tests. The conformance test fails until all three agree.
2. **PDF helpers**. `read_pdf`, `page_order`, `combine_pdf_pages` in `app/file_ops.py`, with
   unit tests that check page count, page order, and that text survives.
3. **Merge (US1, US4, US5)**. The workflow sequence, the merge route, and its tests,
   including every refusal and the partial result. This is the MVP.
4. **Add pages (US2)**. The second workflow method and route, reusing step 3's shared step.
5. **Position (US3)**. Already in the routes from steps 3 and 4 as a parameter; this step is
   its tests for `"start"`, including text order.
6. **Interface**. The two inspector actions and dialogs. Checked in a browser.
7. **Docs (FR-032, FR-033)**. `README.md` and `CONTRIBUTING.md`.

## Risks

| Risk | How it is handled |
|------|-------------------|
| Drive's revision behavior differs from what R3 assumes, and the earlier version is not kept | The pin is its own call, made before the replace, and its failure stops the merge. The assumption is confirmed by hand on a real account in [quickstart.md](quickstart.md) step 6 before the feature is relied on. |
| A merge is half-applied | Every refusal precedes the replace. The record is updated straight after it. The source is trashed only then. Tests assert stored bytes, Trash, and both records for each failure point (SC-004). |
| The wrong documents are merged | Confirmation names both documents. The earlier version is kept and the source goes to Trash, so both are recoverable (US5). |
| Pages are added twice by a double click or a retry | The in-progress guard returns 409 for an overlapping request; a repeat after completion returns 404 because the source is gone. The partial-result warning tells the user not to merge again. |
| `pypdf` writes a combined file that a viewer rejects | Unit tests re-open the combined bytes and read every page. The browser check in quickstart step 5 opens a real combined document. |
| A stale preview is shown after a merge | The combined bytes are written to the preview cache under the target's ID, and the preview address includes `updated_at`. |
| Feature 002 Part B later treats ScanDesk's own change as an outside change | Recorded in research R12. When 002 US6 is built, a content change or trash that ScanDesk made must not be reported as observed in storage. |
| A large added file exhausts memory | Not handled beyond today's behavior: the ordinary upload has no limit either (research R10). |

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| Principle I says the index must not disagree with storage. If the index write fails after the content was replaced, the target's page count, size, and fingerprint are stale. | The content replace and the index write cannot be one atomic step; they are in two systems. | Restoring the old content when the index write fails: it needs a second storage write that can itself fail, in response to a local write that almost never does. The gap is logged, and any later change to the record does not repair it; re-running the action would add pages twice, so the log message says to check the scan. |

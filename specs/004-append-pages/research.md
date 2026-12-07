# Research: Append Pages to a Scan

**Feature**: 004-append-pages | **Date**: 2026-12-07

Each entry records a design decision, why it was made, and what was rejected. Every question
was answered from the existing code and the Google Drive API's documented behavior. One item
(R3) rests on Drive behavior that can only be confirmed against a real account; it is marked,
and [quickstart.md](quickstart.md) has the check.

## R1. The new storage operation

- **Decision**: one required operation on `StorageProvider`:
  `replace_file_content(file_id, data, mime_type) -> StoredFile`. It swaps the file's content
  and leaves its ID, name, and folder alone. It raises `StorageFileNotFoundError` when the
  file does not exist. The returned `StoredFile` carries the new size.
- **Rationale**: the spec requires the target to keep its identity and link (FR-007).
  Uploading a new file and trashing the old one would change both, and would break links
  saved outside ScanDesk (SC-003). It is required, not optional, because every storage
  service that can upload a file can overwrite one.
- **Alternatives considered**: upload the combined file as new and trash both originals
  (changes the ID and link; rejected by FR-007); a general "update file" operation that also
  renames and moves (wider than anything needs, and `move_file` already covers that).

## R2. Keeping the earlier version

- **Decision**: a capability name, `keeps_versions`, in the provider's `capabilities` set. A
  provider that has it guarantees that after `replace_file_content` the previous content is
  still recoverable through the provider's own tools and is exempt from automatic cleanup.
  The workflow does not branch on it; it reports it in the response so the interface can tell
  the user whether the earlier version was kept. No operation for listing or restoring
  versions is added.
- **Rationale**: FR-025 to FR-027 and FR-029. Recovery is through the provider's own tools
  (spec, Out of Scope: no undo in ScanDesk), so ScanDesk never needs to read versions. The
  capability mechanism from feature 003 (research R13) was written for optional operations;
  here it marks an optional guarantee of a required operation, which is the same idea with
  nothing to call.
- **Alternatives considered**: an optional `list_versions` operation, so the contract checks
  could observe the kept version through the interface (adds an operation no workflow uses);
  no declaration at all (the interface could not tell the user the truth about recovery on a
  provider without versions).
- **How it is checked**: the contract checks cover `replace_file_content` with and without
  the capability. That the Google provider really pins the version is checked in its own
  offline tests (R3), and `FakeStorage` records earlier content in a `versions` list that the
  HTTP tests read.

## R3. How the Google provider keeps the earlier version

- **Decision**: before replacing content, the provider finds the file's current head revision
  (`files.get` with `headRevisionId`) and sets `keepForever` on it (`revisions.update`). Then it
  replaces the content with `files.update` and a media body. If pinning fails, the content is
  not replaced and the error propagates.
- **Rationale**: Drive keeps earlier revisions of a binary file for 30 days or 100 revisions
  unless a revision is marked keep-forever. The `keepRevisionForever` parameter of
  `files.update` pins the *new* head revision, not the one being replaced, so it does not do
  what FR-026 asks. Pinning the old head first is the only order in which a failure leaves
  nothing changed.
- **Limit**: Drive allows 200 keep-forever revisions per file. A document would need 200
  merges to reach it; the error then says so and the merge is refused.
- **To confirm on a real account** (cannot be tested offline): after a merge, Drive's "Manage
  versions" for the target shows the earlier version with "Keep forever" set.
- **Alternatives considered**: `keepRevisionForever=true` on the update (pins the wrong
  revision); pinning after the replace (a failure there would leave the content changed and
  the old version unpinned); downloading the old content and uploading it as a separate
  backup file (clutters the user's archive and duplicates what revisions already do).

## R4. Where documents are combined

- **Decision**: three pure helpers in `app/file_ops.py`, using `pypdf`, which is already a
  dependency:
  - `read_pdf(data, label)` opens PDF bytes and raises `PdfUnreadableError(label)` when the
    bytes are not a PDF, are damaged, or are password-protected;
  - `page_order(target_pages, added_pages, position)` returns the explicit order for
    `"end"` or `"start"` as a list of `(document, page)` pairs;
  - `combine_pdf_pages(documents, order)` writes the pages named by `order` into one PDF and
    returns its bytes.
- **Rationale**: FR-005 asks for one combining operation defined by an explicit page order,
  so that free reordering later needs only a new way to produce the order. The constitution
  already names `file_ops` as the home of pure PDF helpers. Everything happens in memory, so
  no document is written to the server (Principle I, FR-015, SC-009).
- **What is preserved**: each page's content, size, rotation, and text layer (FR-004).
  Document-level items of the added file (bookmarks, form fields, metadata) are not carried
  over; scanned documents do not have them. The target's document-level metadata is kept.
- **Password-protected PDFs**: refused whenever the file is marked encrypted, even with an
  empty password. This is the simplest rule that satisfies FR-018.
- **Alternatives considered**: a new `pdf_ops` module (the constitution's module list would
  need changing for three functions); `PdfWriter.append` per document (keeps bookmarks but
  works in whole documents or page ranges, not an arbitrary order).

## R5. The order of steps, and what a failure leaves behind

- **Decision**: one method on the workflow for each action, both ending in a shared private
  step.

  1. Check without touching storage: the scans exist, they differ, both are PDFs.
  2. Refuse if storage is not connected.
  3. Download the target fresh from storage (not from the preview cache). For a merge,
     download the source the same way.
  4. Combine in memory. Any unreadable document refuses here.
  5. `replace_file_content` on the target. **Nothing before this step changes anything.**
  6. Update the target's record and write the combined bytes to the preview cache.
  7. Merge only: trash the source's file. If that fails, stop and report a partial result.
  8. Merge only: delete the source's record and its cache entry.

- **Rationale**: FR-016 to FR-023 and constitution Principle I ("an operation that cannot
  reach storage is refused, not half-applied"). Every refusal happens before step 5. After
  step 5 the record is brought to match storage at once (FR-022), so the index and storage
  agree whether or not steps 7 and 8 succeed.
- **Why fresh downloads**: the preview cache can hold content from before a change made in
  Drive. Combining from it would silently drop that change.
- **Partial result** (step 7 fails): the response is a success that says the pages were added
  and the source is still present (FR-023). The user deletes the source by hand. A second
  merge of the same source would add its pages again; the message says not to.
- **Accepted gap**: if the index write in step 6 fails after step 5 succeeded, the record's
  page count, size, and fingerprint are stale until the next change. The index is a local
  file and this write has no network in it; adding a compensating "restore the old content"
  step would be more failure-prone than the gap it closes.
- **Alternatives considered**: trash the source first (a failed replace would then lose track
  of a document); update the record first (the index would describe content storage does not
  hold).

## R6. Repeated and overlapping requests

- **Decision**: the workflow's existing in-progress set guards both actions. While a merge or
  add is running for a scan, another merge or add that involves the same scan (as target or
  source) is refused with 409. A repeat after completion finds no source record and gets 404.
- **Rationale**: FR-024. A double click must not add the pages twice.
- **Alternatives considered**: a request token the client sends and the server remembers
  (more state than a single-user app needs).

## R7. Searchable text and notes

- **Decision**: the target's stored `extracted_text` and the added pages' text are joined
  with a blank line, in page order (`"start"` puts the added text first). For a merge, the
  added text is the source record's stored text. For an added file, it is read from the
  file's own text layer with the existing `extract_pdf_info_bytes`. The combined document is
  not re-read. The source's notes are appended to the target's notes after a blank line.
- **Rationale**: FR-010 and FR-014. A scan with no text layer has text only because the AI
  transcribed it; re-reading the combined PDF would discard that (spec, Edge Cases).
- **Alternatives considered**: re-extract from the combined PDF (loses transcriptions, and
  the 40-page extraction limit would then cut text the index already holds).

## R8. HTTP routes

- **Decision**: two routes. Details are in [contracts/api-changes.md](contracts/api-changes.md).
  - `POST /api/scans/{scan_id}/merge` with JSON `{target_id, position}`. `scan_id` is the
    source.
  - `POST /api/scans/{scan_id}/pages` as a multipart upload with `file` and `position`.
    `scan_id` is the target.

  Both return the updated target record plus `previous_version_kept`. The merge also returns
  `source_removed` and, when false, a `warning`.
- **Rationale**: both actions are things done *to* a scan, so they sit under the scan like
  `approve` and `reanalyze`. The source is in the path for a merge because that is the scan
  the user has open when they choose "Merge into…".
- **Error mapping** follows the constitution: 400 for a request the user can fix (not a PDF,
  unreadable, same scan, not connected), 404 for a missing scan or file, 409 for an
  overlapping request, 502 for a storage failure.
- **Alternatives considered**: one route taking either a source ID or a file (two different
  body types on one route); `PUT /api/scans/{id}/file` (suggests replacing the document
  outright, which is not offered).

## R9. The interface

- **Decision**: two link actions in the scan inspector next to "Re-analyze": "Merge into…"
  and "Add pages". Each opens a small dialog built with the existing modal styles.
  - Merge: a search box that lists matching PDF scans (using `GET /api/scans`), the chosen
    target, a position choice, and a confirmation sentence naming both documents.
  - Add pages: a file chooser limited to PDF, and the same position choice.

  Both actions are hidden when the open scan is not a PDF. After success the inspector shows
  the target and the list reloads. Plain JavaScript in `app/static/`, no library.
- **Rationale**: SC-001 (four interactions: open the action, pick the target, confirm; the
  position has a default). Constitution Principle III rules out a build step.
- **Alternatives considered**: drag one row onto another in the list (not discoverable, and
  there is no drag support to build on); multi-select in the list with a "merge" button (the
  list has no selection model today).

## R10. No size limit is added

- **Decision**: no new limit on an added file. The spec's edge case said "the existing upload
  size limit applies"; there is none in ScanDesk today, and the spec is corrected to say so.
- **Rationale**: the ordinary upload route has no limit, and adding one only here would be
  inconsistent. Documents are a few pages; the whole file is already held in memory by the
  existing upload and preview paths.

## R11. Index changes

- **Decision**: no table or column is added. `file_hash` is added to the set of fields
  `ScanDatabase.update_scan` may write; today it can be set only when a record is created.
- **Rationale**: FR-009 requires the fingerprint to match the combined document. The search
  index follows `extracted_text` and `notes` through the existing triggers.

## R12. Effect on feature 002, Part B

Part B is not implemented yet. Two of its stories touch what this feature adds, and each is
noted in [plan.md](plan.md) under Risks so the note is carried into 002 when it is built:

| 002 story | Interaction |
|-----------|-------------|
| US6, changes made in storage are detected | A content change or a trashed file that ScanDesk itself caused is not a change "observed in storage". The source's record is already gone, and the target's fingerprint and size are already current. |
| US9, identical documents are detected | It compares fingerprints. A target's fingerprint after a merge is that of the combined document, which is what FR-009 stores. |

## R13. Test doubles

- **Decision**: `FakeStorage.replace_file_content` swaps `data`, keeps the earlier bytes in a
  `versions` list on the file's dictionary, and declares `keeps_versions`. A second factory in
  `STORAGE_FACTORIES` builds a fake without the capability, so the contract checks run both
  ways. A `fail_replace` flag, like the existing `fail_trash`, lets tests simulate a storage
  failure at step 5.
- **Rationale**: constitution Principle V (the fake changes in the same change as the
  interface) and FR-027, FR-030.

# Feature Specification: Append Pages to a Scan

**Feature Branch**: `004-append-pages` (spec directory only; no branch was created)

**Created**: 2026-12-07

**Status**: Implemented (2026-12-07, commit `0f1b321`)

**Input**: User description: "Append pages to an existing scan. Let the user combine documents so that, for example, a receipt becomes extra pages of an invoice already in ScanDesk. Two entry points sharing one append routine: 'Merge into…' on any scan, and 'Add pages' by uploading a PDF. Pages go at the end (default) or the beginning. The target's stored file is changed in place and its previous version stays recoverable. PDF only. Depends on feature 003."

## About This Document

Today every scan in ScanDesk is one stored file and one record, and there is no way to join
two. A household that scans an invoice and later gets the receipt for it ends up with two
separate documents. This feature lets them make the receipt extra pages of the invoice.

It is the first operation in ScanDesk that changes what is *inside* a stored document, not
just its name or location. Most of the requirements below exist to make that safe: the
earlier version stays recoverable, the removed scan goes to Trash and not to permanent
deletion, and the index never says something the stored file does not match.

In this document, **target** means the scan that receives pages and survives, **source**
means the scan whose pages are added and which then stops existing as its own scan, and
**combined document** means the target's document after pages have been added.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Merge one scan into another (Priority: P1)

Someone has an invoice in ScanDesk. The receipt for it is also in ScanDesk as its own scan:
either it just arrived from the scanner, or it was filed weeks ago. They open the receipt,
choose "Merge into…", pick the invoice, and confirm. The invoice now has the receipt's pages
after its own. The receipt is no longer listed as a separate scan, and its file is in the
storage provider's Trash.

**Why this priority**: Documents reach ScanDesk mainly through the scanner, so pages that
belong together usually arrive as two scans. This story covers both "new scan" and "already
in ScanDesk", which are two of the three cases the owner asked for.

**Independent Test**: With two PDF scans in the index, merge one into the other and confirm:
the target's document has the pages of both in the right order, the target keeps its storage
identity and link, the source is gone from the list, and the source's file is in Trash.

**Acceptance Scenarios**:

1. **Given** a 2-page target and a 1-page source, both PDFs, **When** the user merges the
   source into the target with the default position, **Then** the target's document has 3
   pages: its own 2 followed by the source's 1.
2. **Given** a completed merge, **Then** the target has the same storage file identity and
   the same link as before, and its filename, folder, status, vendor, amount, date, and tags
   are unchanged.
3. **Given** a completed merge, **Then** the target's page count, file size, and file
   fingerprint match the combined document.
4. **Given** a completed merge, **When** the user searches for a word that appeared only in
   the source, **Then** the target is found.
5. **Given** a completed merge, **Then** the source no longer appears in any list or search,
   and its stored file is in the storage provider's Trash, from which it can be restored.
6. **Given** a completed merge, **When** the user opens the target's preview, **Then** it
   shows the combined document, not the earlier version.
7. **Given** the merge dialog, **Then** the user can pick a target that is filed or in review,
   and the source can be filed or in review; the target's status does not change.
8. **Given** the merge dialog, **Then** before anything happens the user is told that the
   source will stop being a separate scan and is asked to confirm.
9. **Given** a source with notes written by the user, **When** it is merged, **Then** those
   notes are added to the end of the target's notes and are not lost.

---

### User Story 2 - Add pages from a file (Priority: P2)

Someone has a PDF on their computer that belongs with a scan already in ScanDesk. They open
that scan, choose "Add pages", pick the file, and its pages are added. The file never appears
as a scan of its own and is not stored anywhere separately.

**Why this priority**: It is the third case the owner asked for. It reuses everything Story 1
needs and saves the user from uploading a file only to merge it away a moment later. Story 1
alone is already a usable feature, since such a file could be uploaded and then merged.

**Independent Test**: Open a PDF scan, add pages from a PDF file, and confirm the scan's
document now ends with the file's pages, the number of scans in the index has not changed,
and no new file exists in storage.

**Acceptance Scenarios**:

1. **Given** a 2-page PDF scan and a 3-page PDF file, **When** the user adds the file's pages
   with the default position, **Then** the scan's document has 5 pages, its own first.
2. **Given** a completed add, **Then** the number of scans is unchanged, no new file has been
   created in storage, and nothing has been sent to Trash.
3. **Given** a completed add, **Then** everything in Story 1's scenarios 2, 3, 4, and 6 holds
   for the scan.
4. **Given** a file whose pages contain readable text, **When** it is added, **Then** that
   text is searchable on the scan.
5. **Given** the AI service, **When** pages are added, **Then** it is not called.

---

### User Story 3 - Choose whether new pages go first or last (Priority: P3)

When merging or adding pages, the user can choose "at the end" (the default) or "at the
beginning". A receipt goes after its invoice; a cover letter goes before the document it
introduces.

**Why this priority**: The default covers the case the owner described. Putting pages first
is a small addition that avoids the most common reason to want page reordering, which is out
of scope.

**Independent Test**: Merge a 1-page source into a 2-page target choosing "at the
beginning", and confirm the combined document's first page is the source's page.

**Acceptance Scenarios**:

1. **Given** the merge dialog or the add-pages dialog, **Then** it offers "at the end" and
   "at the beginning", with "at the end" selected.
2. **Given** "at the beginning", **When** the operation completes, **Then** the new pages
   come first, in their own original order, followed by the target's pages in their order.
3. **Given** "at the beginning", **Then** the searchable text of the new pages comes before
   the target's own text.

---

### User Story 4 - A failed or refused attempt changes nothing (Priority: P1)

Someone tries to merge or add pages and it cannot be done: storage is disconnected, one of
the documents is not a PDF, the PDF is damaged or password-protected, or storage rejects the
change. They get a message that says why. Both scans, both stored files, and the index are
exactly as they were.

**Why this priority**: This feature rewrites irreplaceable documents and removes a scan. A
half-applied merge (source gone but target not updated, or the index describing a document
that storage does not hold) is the worst outcome the feature can have. The constitution's
first principle forbids it.

**Independent Test**: For each refusal reason, attempt the operation and confirm the stored
bytes of both documents, the contents of Trash, and every field of both records are identical
to before.

**Acceptance Scenarios**:

1. **Given** storage is not connected, **When** the user merges or adds pages, **Then** the
   operation is refused with a message telling them to reconnect, and nothing is changed.
2. **Given** a target or a source that is an image (JPG or PNG), **When** the user merges or
   adds pages, **Then** it is refused with a message saying only PDFs can be combined.
3. **Given** a PDF that cannot be read or is password-protected, **Then** the operation is
   refused with a message naming which document is the problem.
4. **Given** a scan, **When** the user tries to merge it into itself, **Then** it is refused,
   and the merge dialog does not offer the scan as its own target.
5. **Given** storage rejects the change to the target's content, **Then** the target's
   record is unchanged, the source's file is not in Trash, and the source is still a scan.
6. **Given** the target's file or the source's file no longer exists in storage, **Then** the
   operation is refused with the standard not-found response and nothing is changed.
7. **Given** the target's content has been replaced but sending the source's file to Trash
   then fails, **Then** the target's record describes the combined document, the source
   remains a scan, and the user is told that the pages were added but the source could not be
   removed.

---

### User Story 5 - The earlier version of a document can be recovered (Priority: P2)

Someone merges the wrong receipt into an invoice. Using their storage provider's own tools,
they can get back the invoice as it was before the merge, and they can restore the receipt
from Trash.

**Why this priority**: ScanDesk has no undo. Without this, a wrong merge would permanently
alter a record the household cannot re-create. It depends on what the storage provider
offers, which is why it is its own story.

**Independent Test**: After a merge, use the storage provider's version history to open the
target's pre-merge version and confirm it is the original document; restore the source from
Trash and confirm it is intact.

**Acceptance Scenarios**:

1. **Given** a storage provider that keeps earlier versions of a file, **When** a target's
   content is replaced, **Then** the pre-merge version is available in that provider's
   version history.
2. **Given** such a provider can exempt a version from automatic cleanup, **Then** the
   pre-merge version is exempted, so it is not removed after the provider's default period.
3. **Given** a storage provider that keeps no earlier versions, **Then** merging and adding
   pages still work, and the user guide says the earlier version is not recoverable there.
4. **Given** a merged source restored from Trash by the user, **Then** it is an ordinary
   file in storage; ScanDesk does not re-create its record automatically.

---

### User Story 6 - Storage providers gain one defined operation (Priority: P2)

A contributor maintaining a storage provider finds one new operation in the storage
definition from feature 003: replace the content of an existing file, keeping its identity.
It has automated checks, and the in-memory test double passes them.

**Why this priority**: Feature 003 exists so that new storage needs are added once, in a
defined way. This feature is the first to add one after 003, and must follow that pattern or
003's guarantees stop holding.

**Independent Test**: Run the storage checks against the in-memory test double and see the
new operation's checks pass; make the test double change the file's identity on replace and
see a check fail.

**Acceptance Scenarios**:

1. **Given** the storage definition, **Then** it includes replacing a file's content in
   place, and states that the file's identity, name, and location are unchanged by it.
2. **Given** the storage checks, **Then** at least one exercises the new operation: content
   read back afterwards is the new content, identity and name are unchanged, and a missing
   file is reported in the defined not-found way.
3. **Given** the ability to keep the earlier version, **Then** it is marked optional in the
   storage definition, and the workflow works without it.
4. **Given** the filing workflow, **When** it combines documents, **Then** it refers to no
   storage vendor.

---

### Edge Cases

- **Text beyond the existing limit**: searchable text is taken from a bounded number of
  pages today. The same bound applies to added pages; pages past it are in the document but
  may not be searchable.
- **A target whose text came from the AI's transcription** (a scan with no text layer): that
  text is kept and the new pages' text is added to it. It is not thrown away by re-reading
  the combined document.
- **An added file with no readable text**: its pages are added and nothing is added to the
  searchable text. The user can run re-analyze on the scan.
- **A source or file identical to the target** (the same document twice): allowed. The user
  may really have two copies of a page.
- **A very large combined document**: ScanDesk has no upload size limit today, and this
  feature adds none (plan research R10).
- **The AI's view of the scan after a merge**: the stored summary, vendor, amount, and
  suggestion describe the target as it was. They are left alone; re-analyze remains available
  and is the user's choice.
- **Merging while the source is being ingested**: only scans that already have a record can
  be a source or a target. A file still in the inbox cannot.
- **The source's file appearing in Trash**: this is a deletion the user asked for. It must
  not be reported as an unexpected change by any storage-observation feature.
- **The same merge requested twice** (double click, retry after a timeout): the second
  request finds no source and is refused; the pages are not added twice.

## Requirements *(mandatory)*

### Functional Requirements

**Combining**

- **FR-001**: Users MUST be able to merge one scan (the source) into another (the target), so
  that the target's document contains the pages of both.
- **FR-002**: Users MUST be able to add the pages of an uploaded PDF file to an existing
  scan, without that file becoming a scan or being stored separately.
- **FR-003**: Both actions MUST let the user choose whether the new pages go at the end or at
  the beginning of the target's document, with "at the end" as the default.
- **FR-004**: Pages MUST keep their original order within each document, and each page's
  content and readable text layer MUST be preserved.
- **FR-005**: Both actions MUST be built on one combining operation that is defined by an
  explicit order of pages, of which "at the end" and "at the beginning" are two cases, so
  that arbitrary page ordering can later be offered without changing how documents are
  combined or stored.
- **FR-006**: A merge MUST require the user's confirmation, and the confirmation MUST state
  that the source will stop being a separate scan.

**What happens to the target**

- **FR-007**: The target's stored file MUST be changed in place. Its storage identity, link,
  name, and folder MUST be the same after the operation as before.
- **FR-008**: The target MUST keep its filename, folder, status, document date, vendor,
  title, amount, tax year, tags, summary, and AI suggestion.
- **FR-009**: The target's page count, file size, and file fingerprint MUST be updated to
  match the combined document.
- **FR-010**: The target's searchable text MUST include the text of the added pages, placed
  in the same order as the pages.
- **FR-011**: The AI service MUST NOT be called by either action.
- **FR-012**: After either action, the target's preview and download MUST show the combined
  document.

**What happens to the source**

- **FR-013**: After a successful merge, the source's stored file MUST be sent to the storage
  provider's recoverable Trash and the source's record MUST be removed.
- **FR-014**: The source's user-written notes, if any, MUST be added to the target's notes.
  The source's other details are discarded with its record.
- **FR-015**: An uploaded file used to add pages MUST NOT be kept on the server after the
  operation ends, whether it succeeded or not.

**Refusals and consistency**

- **FR-016**: Both actions MUST be refused, with nothing changed, when storage is not
  connected.
- **FR-017**: Both actions MUST be refused, with nothing changed, when the target, the
  source, or the uploaded file is not a PDF. The message MUST say only PDFs can be combined.
- **FR-018**: Both actions MUST be refused, with nothing changed, when a document involved
  cannot be read as a PDF or is password-protected. The message MUST identify which one.
- **FR-019**: A scan MUST NOT be merged into itself.
- **FR-020**: When a stored file involved no longer exists, the action MUST be refused with
  the provider-neutral not-found response and nothing changed.
- **FR-021**: The source's file MUST NOT be sent to Trash, and its record MUST NOT be
  removed, until the target's content has been replaced successfully.
- **FR-022**: The target's record MUST be updated only after its content has been replaced
  successfully, and MUST then describe the combined document, even if removing the source
  subsequently fails.
- **FR-023**: When the target was updated but the source could not be removed, the user MUST
  be told that the pages were added and that the source is still present.
- **FR-024**: A repeated request for a merge that has already completed MUST NOT add the
  pages a second time.

**Recoverability**

- **FR-025**: Where the storage provider keeps earlier versions of a file, the target's
  pre-change version MUST remain available there after either action.
- **FR-026**: Where the storage provider can exempt a version from automatic cleanup, the
  pre-change version MUST be exempted.
- **FR-027**: Where the storage provider keeps no earlier versions, both actions MUST still
  work.

**Storage definition**

- **FR-028**: The storage definition from feature 003 MUST gain one operation: replace the
  content of an existing file, keeping its identity, name, and location.
- **FR-029**: Keeping the earlier version MUST be an optional ability in that definition.
- **FR-030**: The new operation MUST have automated storage checks, the in-memory test double
  MUST support it and pass them, and the Google Drive provider MUST have offline tests for
  what the test double cannot show.
- **FR-031**: The workflow that combines documents MUST reach storage only through the
  storage definition.

**Documentation**

- **FR-032**: The user-facing documentation MUST describe both actions, state that only PDFs
  can be combined, and explain how to recover the earlier version and the merged source.
- **FR-033**: The provider guide from feature 003 MUST list the new operation and its
  optional ability.

### Out of Scope

- Reordering pages freely, including page thumbnails and drag-and-drop.
- Deleting or rotating individual pages.
- Splitting a document into several scans.
- Combining images, or converting an image to PDF.
- An undo action inside ScanDesk. Recovery is through the storage provider's own tools.
- Merging more than one source in a single action.
- Re-running the AI automatically on the combined document.
- Re-creating a scan record when the user restores a merged source from Trash.

### Key Entities

- **Target**: the scan that receives pages. It keeps its identity, place in storage, and
  descriptive details; its size, page count, fingerprint, searchable text, and possibly its
  notes change.
- **Source**: a scan whose pages are added to a target. After a merge its file is in Trash
  and it has no record.
- **Added file**: a PDF supplied by the user only to contribute pages. It is never a scan.
- **Combined document**: the target's document after the operation: the target's pages and
  the new pages in the chosen order.
- **Earlier version**: the target's document as it was before the operation, held by the
  storage provider where it offers version history.
- **Replace-content operation**: the new storage operation that swaps a stored file's
  content while leaving its identity, name, and location alone.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A user can make a receipt part of an invoice already in ScanDesk in under 30
  seconds and no more than four interactions from opening either scan.
- **SC-002**: After any successful merge or add, the combined document's page count equals
  the sum of the two documents' page counts, with every page in the chosen order.
- **SC-003**: After any successful merge or add, links to the target saved before the
  operation still open it.
- **SC-004**: In every refusal and failure case listed in Story 4, scenarios 1 to 6, the
  stored content of both documents, the contents of Trash, and both records are identical to
  before the attempt.
- **SC-005**: At no point during or after a merge does the index describe a document that
  differs from what storage holds for that scan.
- **SC-006**: With Google Drive as the provider, the pre-merge version of a target can still
  be opened from Drive's version history 60 days after the merge.
- **SC-007**: A word that appears only in the added pages finds the target by search
  immediately after the operation.
- **SC-008**: No test of this feature contacts a real storage or AI service, and every
  storage check passes against the in-memory test double.
- **SC-009**: The server holds no document file after either action, apart from the existing
  size-capped preview cache.

## Assumptions

- Feature 003 (provider interfaces) is implemented first. This feature adds to the storage
  definition, the storage checks, and the in-memory test double that 003 produces.
- The household's scans are PDFs. Image scans exist in ScanDesk but are not combined; this
  was confirmed by the owner on 2026-12-07.
- Adding pages at the end or the beginning is enough for now; free reordering was discussed
  and deferred on 2026-12-07 because nearly all of its cost is a page-thumbnail interface.
- One person uses ScanDesk at a time, as in the baseline. Two people changing the same scan
  at the same moment is not handled beyond FR-024.
- The source's notes are worth keeping because the user wrote them; its AI-derived details
  are not, because the target's own details describe the combined document well enough and
  re-analyze is available. This is a default chosen here, not something the owner specified.
- Exempting the earlier version from automatic cleanup uses storage space in the user's
  account. For household documents of a few pages this is accepted.
- No new dependency is needed, because only PDFs are combined.
- The existing limit on pages read for searchable text applies unchanged.

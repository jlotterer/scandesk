# Feature Specification: ScanDesk Baseline

**Feature Branch**: `001-scandesk-baseline` (spec directory only; no branch was created)

**Created**: 2026-12-05

**Status**: Baseline (describes the system as shipped at commit `0d86167`)

**Input**: User description: "Baseline specification of ScanDesk as it exists today (documenting the shipped system, not a new feature). ScanDesk is a self-hosted web app for one household that automatically names, files, and indexes paper documents scanned on a ScanSnap iX1500. The scanner uploads PDFs to a Google Drive inbox folder via ScanSnap Cloud. ScanDesk watches that inbox, reads each document with Gemini to extract date, vendor, title, amount, tax year, tags and a summary, picks one of the user's fixed destination folders, and renames and moves the file inside Google Drive. High-confidence scans are filed automatically; low-confidence or failed ones are held in a _NeedsReview folder until the user approves them. A three-pane web UI lets the user browse scans, preview the document or its extracted text, edit metadata, rename, refile, re-analyze, delete to Drive Trash, upload files directly, and full-text search everything. Settings cover connecting Google Drive via OAuth, choosing inbox and archive folders, the Gemini key and model, the auto-file confidence threshold, the filename pattern, and the list of destination folders with descriptions. No scan files are stored on the server; only a search index, config and OAuth token."

## About This Document

This is a baseline specification. It records what ScanDesk does today so that later features
can be specified as changes against a known starting point. Every requirement below was read
from the running code, not proposed. Where current behavior looks unintended, it is still
recorded as-is and listed under [Known Gaps](#known-gaps-in-current-behavior).

**The user** throughout is the single household member who owns the scanner, the Google
account, and the server.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Scan a document and have it filed without touching a computer (Priority: P1)

The user feeds a paper document into the scanner and taps a profile on its touchscreen. The
scanner's cloud service drops a PDF into an inbox folder in the user's Google Drive. Within
one polling interval ScanDesk notices the new file, reads it, works out what it is, gives it
a descriptive name, and moves it into the matching destination folder in Google Drive. The
user does nothing else.

**Why this priority**: This is the product. Everything else exists to support or correct it.

**Independent Test**: With Drive connected and an AI key configured, place a clearly
identifiable PDF (for example a W-2) in the inbox folder. Confirm that it leaves the inbox,
appears in the correct destination folder under a `date_vendor_title` name, and shows in the
scan list as Filed with extracted metadata.

**Acceptance Scenarios**:

1. **Given** Drive is connected, an AI key is set, and auto-filing is on, **When** a new
   supported file appears in the inbox and the AI returns a confidence at or above the
   threshold, **Then** the file is renamed to the suggested name, moved to the suggested
   destination folder, and recorded with status Filed.
2. **Given** the same setup, **When** the AI returns a confidence below the threshold,
   **Then** the file is renamed to the suggested name, moved to the review folder, and
   recorded with status Needs Review with the suggestion pre-filled.
3. **Given** a file has already been recorded, **When** the inbox is checked again, **Then**
   the file is not processed a second time.
4. **Given** a file's suggested name already exists in the target folder, **When** it is
   moved there, **Then** it receives a numeric suffix (`_2`, `_3`, ...) and no existing file
   is overwritten.
5. **Given** the user presses Sync Now, **When** the inbox contains new files, **Then** they
   are processed immediately and the number processed is reported.

---

### User Story 2 - Review and approve what the AI was unsure about (Priority: P1)

The user opens ScanDesk, switches to the Needs Review tab, and works through the queue. For
each scan they see the document, the AI's suggested folder, name, and metadata, its
confidence, and a one-sentence reason. They correct anything that is wrong and press
Approve & File. The file moves from the review folder to its destination in Google Drive and
the next scan in the queue is selected.

**Why this priority**: Auto-filing is only trustworthy because uncertain scans are held for a
person. Without this the product would misfile important papers silently.

**Independent Test**: Put a scan in Needs Review, change its folder and filename, approve it,
and confirm the Drive file moved and was renamed, the status is Filed, and the review count
dropped by one.

**Acceptance Scenarios**:

1. **Given** a scan in Needs Review, **When** the user approves it with an edited folder,
   filename, and note, **Then** the Drive file is renamed and moved to that folder, the
   status becomes Filed, any recorded error is cleared, and the note is saved.
2. **Given** the Needs Review tab is active, **When** a scan is approved, **Then** the next
   scan in the queue is selected, or the panes clear if the queue is empty.
3. **Given** a scan in Needs Review, **When** the user presses Save Draft, **Then** the edits
   are saved and the file is renamed if the name changed, but it stays in the review folder.
4. **Given** the user has unsaved edits, **When** they select another scan, **Then** they are
   asked to confirm discarding the edits.
5. **Given** a scan is selected, **When** the user presses Ctrl+S (Cmd+S), **Then** the scan
   is approved if it needs review, or saved if it is already filed.

---

### User Story 3 - Connect Google Drive and configure filing (Priority: P1)

On first run the user opens Settings. The Google Drive tab walks them through creating their
own Google sign-in credentials, uploading them, signing in, and pasting the redirected
address back into ScanDesk. They pick the inbox folder the scanner uploads to and the archive
folder to file into. On the Gemini & Filing tab they enter an AI key, choose a model, set the
confidence threshold, and adjust the filename pattern. On the Fixed Folders tab they edit the
list of destination folders and the descriptions that guide classification.

**Why this priority**: Nothing works until Drive is connected, and classification quality
depends on the folder list.

**Independent Test**: Start with an empty data directory, complete the connection steps, save
settings, and confirm the archive folder, the review folder, and one subfolder per configured
destination exist in Google Drive and the status indicator shows connected.

**Acceptance Scenarios**:

1. **Given** no credentials are stored, **When** the user uploads a Google client credentials
   file or enters a client ID and secret, **Then** they are saved and shown back only in
   masked form.
2. **Given** credentials are stored, **When** the user starts sign-in, approves access, and
   pastes back either the full redirected address or the bare authorization code, **Then**
   the account is connected, its email is shown, the archive folder structure is created,
   and an inbox check starts immediately.
3. **Given** Drive is connected, **When** the user browses Drive folders for the inbox or
   archive setting, **Then** they can navigate folders and choose one, and that exact folder
   is used even if another folder shares its name.
4. **Given** the user edits the destination folder list and saves, **Then** names are cleaned
   of characters that are invalid in folder names, duplicates (ignoring case) and any entry
   equal to the review folder name are dropped, and missing folders are created in Drive.
5. **Given** the user saves an empty destination folder list, **Then** the default list of
   eight folders is restored.
6. **Given** an AI key is supplied by the server environment, **When** the user saves a key
   in Settings, **Then** the saved key is used; **When** they clear it, **Then** the
   environment key is used again.
7. **Given** Drive is connected, **When** the user disconnects, **Then** the stored sign-in
   token is removed, the client credentials are kept, and scanning stops until reconnection.

---

### User Story 4 - Find any document later (Priority: P2)

The user types into the search box: a vendor, a tax year, a word they remember from the body
of a letter, a control number. Results appear as they type, ranked by relevance, with the
matching passage highlighted. They narrow by status, folder, or tax year, and change the sort
order.

**Why this priority**: Filing is half the value; retrieval is the other half. It depends on
documents having been ingested first.

**Independent Test**: Ingest two documents with distinct body text, search for a string that
appears only in the body of one, and confirm exactly that document is returned.

**Acceptance Scenarios**:

1. **Given** indexed scans, **When** the user searches for words that appear in a document's
   body text, filename, vendor, title, folder, tags, summary, notes, date, or tax year,
   **Then** matching scans are returned ranked by relevance with a highlighted excerpt from
   the body text.
2. **Given** a search term that is the beginning of a word, **Then** scans containing words
   starting with that term match.
3. **Given** a search that finds nothing by word matching, **Then** a plain substring match
   is tried across the same fields plus amount.
4. **Given** the user sets status, folder, and tax-year filters together with a search,
   **Then** only scans satisfying all of them are returned.
5. **Given** the user chooses a sort order (last scanned, document date newest or oldest,
   amount highest, vendor A–Z, confidence lowest first), **Then** the list is ordered that
   way with scans missing that value placed last.
6. **Given** the user presses `/` outside a text field, **Then** the search box is focused.

---

### User Story 5 - Preview, correct, and refile a document that is already filed (Priority: P2)

The user selects a filed scan. The middle pane shows the document itself; a toggle switches
to its extracted text, which can be copied. The right pane shows folder, filename, date, tax
year, vendor, title, amount, tags, summary, and personal notes. The user changes the folder
or filename and saves; the file moves or is renamed in Google Drive. They can also send a
filed scan back to review, rebuild the filename from the metadata fields, or ask the AI to
analyze the document again.

**Why this priority**: Corrects mistakes after the fact and keeps metadata useful, but the
core loop works without it.

**Independent Test**: Select a filed scan, change its folder and filename, save, and confirm
the Drive file is in the new folder with the new name and the preview still loads.

**Acceptance Scenarios**:

1. **Given** a filed scan, **When** the user changes folder or filename and saves, **Then**
   the Drive file is moved or renamed to match and the displayed Drive path updates.
2. **Given** a filed scan, **When** the user chooses Move to Review, **Then** the Drive file
   moves to the review folder and its status becomes Needs Review.
3. **Given** a selected scan, **When** the user opens the document view, **Then** the
   original PDF or image is displayed, and can be downloaded under its current filename.
4. **Given** a selected scan, **When** the user opens the extracted-text view, **Then** the
   indexed text is shown and can be copied.
5. **Given** a scan in Needs Review, **When** the user re-analyzes it, **Then** the metadata
   and suggestion are replaced with the new result, the file is renamed to the new
   suggestion, and it is filed automatically if the new confidence meets the threshold.
6. **Given** a filed scan, **When** the user re-analyzes it, **Then** its metadata is
   refreshed and the file is not renamed or moved.
7. **Given** no AI key is configured, **When** the user re-analyzes, **Then** they are told
   to add a key in Settings and nothing changes.
8. **Given** the user presses the up or down arrow outside a text field, **Then** the
   previous or next scan in the list is selected.

---

### User Story 6 - Add a document that did not come from the scanner (Priority: P3)

The user has a PDF or photo from email. They drag it onto the ScanDesk window, or use the
upload button, selecting one or several files. Each is analyzed, named, and stored directly
in the correct Google Drive folder, exactly as a scanned document would be.

**Why this priority**: Convenient, but the scanner path covers the main use.

**Independent Test**: Upload the same PDF twice and confirm both appear in Drive, the second
with a `_2` suffix, and both appear in the scan list.

**Acceptance Scenarios**:

1. **Given** Drive is connected, **When** the user uploads a PDF, JPEG, or PNG, **Then** it
   is analyzed and stored in its destination folder (or the review folder) and recorded.
2. **Given** the user uploads a file of another type, or an empty file, **Then** it is
   rejected with a message naming the accepted types.
3. **Given** Drive is not connected, **When** the user uploads, **Then** they are told to
   connect Drive first and nothing is stored.

---

### User Story 7 - Remove a scan (Priority: P3)

The user selects a scan, presses delete, and confirms. The file is moved to Google Drive
Trash, where Google keeps it recoverable, and the scan disappears from ScanDesk.

**Why this priority**: Housekeeping for duplicates and misfeeds.

**Independent Test**: Delete a scan and confirm the Drive file is in Trash and the scan no
longer appears in the list or in search.

**Acceptance Scenarios**:

1. **Given** a selected scan, **When** the user confirms deletion, **Then** the Drive file is
   moved to Trash and the record and its search entry are removed.
2. **Given** the user cancels the confirmation, **Then** nothing changes.

---

### User Story 8 - See at a glance whether the system is healthy (Priority: P3)

Without opening Settings the user can tell whether Drive is connected, whether syncing is
working, whether an AI key is present, and how many scans are waiting for review. A banner
appears when setup is incomplete, with a button that opens the relevant settings tab. Counts
refresh on their own every few seconds, so newly scanned documents appear without reloading.

**Why this priority**: Reduces confusion when something is misconfigured; not needed when
everything works.

**Independent Test**: Remove the AI key and confirm the banner appears and links to the
Gemini settings; disconnect Drive and confirm the sync indicator shows a problem state.

**Acceptance Scenarios**:

1. **Given** Drive is not connected or no AI key is set, **Then** a banner explains what is
   missing and offers a button to configure it.
2. **Given** the last inbox check failed, **Then** the sync indicator shows a problem state
   and the error text is available.
3. **Given** the app is open, **When** a new scan is ingested in the background, **Then** the
   status-tab counts update within a few seconds without a page reload.
4. **Given** an operator or container runtime queries the health check, **Then** it reports
   whether Drive is connected, whether the watcher is running, the time of the last sync,
   whether an AI key is present, and which model is configured.

---

### Edge Cases

- **AI analysis fails** (service error, invalid response, empty response): the scan is still
  recorded, moved to the review folder under its original filename, and the error message is
  stored on the record. It can be re-analyzed or approved by hand.
- **No AI key configured**: scans are still ingested and indexed from their embedded text,
  moved to the review folder under their original filename, with a note explaining that a key
  is needed.
- **AI names a folder that is not in the configured list**: the name is matched ignoring
  case, then by one name containing the other. If nothing matches, the scan is assigned to
  "Personal" if that folder exists, otherwise the last configured folder, and its confidence
  is capped at 0.15 below the threshold so it cannot be auto-filed.
- **Scan has little or no embedded text** (fewer than 80 characters): the AI is asked to
  transcribe the document, and that transcription becomes the searchable text.
- **Very large file** (over 18 MB): the file itself is not sent to the AI. If it has embedded
  text, classification uses the text alone; if not, analysis fails and the scan goes to
  review.
- **Long PDF**: embedded text is read from the first 40 pages only, and only the first 12,000
  characters are sent to the AI as reference. The page count reflects the whole document.
- **File still uploading**: during background checks, a file modified less than 4 seconds ago
  is skipped until the next check. A manual Sync Now does not skip it.
- **Inbox contains unsupported files**: anything that is not a PDF, JPEG, or PNG, and any
  file whose name starts with `.` or `~`, is ignored and left in the inbox.
- **Inbox or archive folder does not exist**: it is created, including intermediate folders
  for a path such as `Scans/Inbox`.
- **A chosen inbox or archive folder is later trashed or deleted in Drive**: the stored
  folder identity is no longer valid, so the folder is looked up or recreated by its name.
- **Filename problems**: characters invalid in filenames are replaced with hyphens, runs of
  spaces become a hyphen, repeated separators collapse, the name is limited to 140 characters
  before the extension, names reserved by Windows get `_scan` appended, and an empty name
  becomes `Scanned_Document`. The original file extension is always kept.
- **Metadata out of range**: dates not in `YYYY-MM-DD` form are discarded, a tax year outside
  1990–2100 is discarded, tags are lower-cased and hyphenated and limited to eight.
- **Saved settings file is unreadable or invalid**: defaults are used and the app still
  starts.
- **Sign-in is refused or the pasted address has no code**: the user sees the specific reason
  and can retry.
- **Drive access expires**: it is renewed automatically. If renewal fails, the app behaves as
  disconnected until the user signs in again.
- **Drive is unreachable during an edit**: the user sees an error and the record is not
  changed.

### Known Gaps in Current Behavior

These are recorded so they are not mistaken for requirements. Each is a candidate for a
future feature spec.

- **Re-analyzing a filed scan changes its recorded folder without moving the file.** The
  record's folder is set to the new suggestion while the file stays where it was, so the
  folder shown in ScanDesk can disagree with Google Drive until the user saves the scan.
- **Editing a scan while Drive is disconnected updates the record only.** The filename or
  folder in ScanDesk can then disagree with Drive.
- **Changes made directly in Google Drive are not detected.** A file renamed, moved, or
  trashed in Drive keeps its old details in ScanDesk; preview fails for a file that no longer
  exists.
- **Renaming or removing a destination folder in Settings does not move files or update
  existing records.** Scans filed under the old name keep it.
- **At most 50 inbox files are seen per check**, and at most 100 folders are listed when
  browsing. A larger backlog is worked through over successive checks because processed files
  leave the inbox.
- **Identical documents are not detected.** A content fingerprint is stored for each scan but
  is not used to warn about or prevent duplicates.
- **Deleting when the Drive file cannot be trashed still removes the record.** The failure is
  logged, not shown.
- **There is no sign-in to ScanDesk itself.** Anyone who can reach the address can read and
  change every scan and setting.
- **The sign-in result page shows account and error text without escaping it.**
- **Amounts are always treated as US dollars.**
- **The filename pattern is a hint given to the AI**, not a template the system enforces.
- **The setup guide and README name one specific LAN address** (`192.168.1.13`).
- **The three model choices are fixed in the settings screen**; a different model can only be
  set through the server environment.

## Requirements *(mandatory)*

### Functional Requirements

**Ingestion**

- **FR-001**: System MUST check the configured Drive inbox folder for new files on a repeating
  interval the user can set between 5 and 600 seconds (default 15), and on demand.
- **FR-002**: System MUST accept PDF, JPEG, and PNG files and ignore all others.
- **FR-003**: System MUST process each Drive file at most once, identified by its Drive file
  identity, including when a background check and a manual sync overlap.
- **FR-004**: System MUST start an inbox check immediately after Drive is connected and after
  settings are saved.
- **FR-005**: System MUST extract embedded text and page count from PDFs for indexing.
- **FR-006**: Users MUST be able to upload one or more supported files through the web UI,
  by file picker or drag and drop, and have them processed the same way as inbox files.

**Classification**

- **FR-007**: System MUST obtain for each document: document date, vendor, title, suggested
  filename, destination folder, confidence (0–1), amount, tax year, up to eight tags, a short
  summary, and a one-sentence reason for the choice.
- **FR-008**: System MUST constrain the destination to the user's configured folder list and
  supply each folder's description to guide the choice.
- **FR-009**: System MUST request a text transcription when a document has fewer than 80
  characters of embedded text, and use it as the searchable text.
- **FR-010**: System MUST validate and normalize all returned metadata before storing it.
- **FR-011**: System MUST build a filename from date, vendor, and title when no filename is
  suggested.

**Filing**

- **FR-012**: System MUST auto-file a scan only when auto-filing is enabled, an AI key is
  configured, analysis succeeded, and confidence is at or above the threshold (default 0.80).
- **FR-013**: System MUST place every other scan in the review folder with status Needs
  Review.
- **FR-014**: System MUST rename and move files within Google Drive in place, without
  re-uploading them.
- **FR-015**: System MUST never overwrite an existing file; name collisions in the target
  folder get a numeric suffix.
- **FR-016**: System MUST create the archive folder, the review folder, and every configured
  destination folder in Drive when they are missing.
- **FR-017**: System MUST sanitize every filename and folder name it writes to Drive and
  preserve the file's extension.

**Review and editing**

- **FR-018**: Users MUST be able to approve a scan, optionally with edits, which files it and
  clears any recorded error.
- **FR-019**: Users MUST be able to edit folder, filename, document date, tax year, vendor,
  title, amount, tags, summary, and personal notes, and save without approving.
- **FR-020**: Users MUST be able to move a filed scan back to review.
- **FR-021**: Users MUST be able to re-run analysis on a scan using the current folder list
  and settings.
- **FR-022**: Users MUST be able to rebuild a filename from the current metadata fields.
- **FR-023**: Users MUST be able to delete a scan, which moves the Drive file to Trash and
  removes the record.
- **FR-024**: System MUST warn before discarding unsaved edits.

**Browsing and search**

- **FR-025**: System MUST list scans with counts for All, Needs Review, and Filed.
- **FR-026**: System MUST provide full-text search across filename, original filename,
  folder, vendor, title, tags, summary, notes, extracted text, document date, and tax year,
  matching word prefixes, ranked by relevance, with a highlighted excerpt.
- **FR-027**: System MUST fall back to substring matching, including amount, when word
  matching finds nothing.
- **FR-028**: Users MUST be able to filter by status, folder, and tax year, and sort by last
  scanned, document date, amount, vendor, or confidence.
- **FR-029**: Users MUST be able to view the original document inline, download it, and view
  and copy its extracted text.
- **FR-030**: System MUST show each scan's confidence, the AI's reason, and its location in
  Drive.
- **FR-031**: System MUST support keyboard use: `/` to search, arrow keys to move through the
  list, Ctrl/Cmd+S to save or approve, Escape to close panels.

**Setup and settings**

- **FR-032**: Users MUST be able to provide Google sign-in client credentials by uploading
  the credentials file or entering the client ID and secret.
- **FR-033**: Users MUST be able to complete Google sign-in from any device on the network by
  pasting back the redirected address or the authorization code.
- **FR-034**: Users MUST be able to browse their Drive folders to choose the inbox and
  archive folders, or type a folder name or path.
- **FR-035**: Users MUST be able to set the AI key, AI model, auto-file switch, confidence
  threshold, filename pattern, polling interval, review folder name, and the destination
  folder list with descriptions.
- **FR-036**: Users MUST be able to disconnect Google Drive.
- **FR-037**: System MUST persist settings across restarts and start with defaults when
  stored settings are missing or invalid.
- **FR-038**: System MUST provide in-app setup instructions for Google credentials and for
  configuring the scanner's cloud profile.

**Data handling and security**

- **FR-039**: System MUST NOT keep scan files on the server beyond a temporary, size-limited
  preview cache that can be discarded at any time.
- **FR-040**: System MUST store only the search index, settings, and Google credentials and
  token in its data directory.
- **FR-041**: System MUST NOT return the AI key, client secret, or token in full to the
  browser; keys and client IDs are shown masked.
- **FR-042**: System MUST restrict credential files to their owner where the host allows.

**Operations**

- **FR-043**: System MUST report Drive connection state, sync activity, last sync time, last
  sync error, and AI key presence in the UI and through a health check.
- **FR-044**: System MUST keep running and keep serving the UI when Drive or the AI service is
  unavailable, and resume syncing when they return.
- **FR-045**: System MUST report failures to the user with a readable message that
  distinguishes invalid input, a missing scan, and a failure in Drive or the AI service.

### Key Entities

- **Scan**: one document known to ScanDesk. It has an identity in Google Drive, an original
  and a current filename, a status (Needs Review or Filed), a current folder, the AI's
  suggested folder and filename, confidence and reason, document metadata (date, vendor,
  title, amount, currency, tax year, tags, summary), the user's notes, the extracted text,
  size, page count, file type, a content fingerprint, any error from analysis, and the times
  it was scanned and last updated.
- **Destination Folder**: a named subfolder of the archive with a description of what belongs
  in it. The list is fixed by the user; scans can only be filed into these.
- **Settings**: inbox folder, archive folder, review folder name, polling interval, AI key,
  AI model, confidence threshold, auto-file switch, filename pattern, and the destination
  folder list.
- **Drive Connection**: the user's Google sign-in client credentials and the access granted
  by signing in, with the connected account's email.
- **Classification**: the AI's result for one document, before validation: suggested folder,
  filename, metadata, confidence, reason, and an optional transcription.

## Success Criteria *(mandatory)*

These describe what the system is meant to achieve. They have not been measured; they are the
yardstick for future changes.

### Measurable Outcomes

- **SC-001**: A document placed in the inbox is named, filed, and searchable within one
  minute at the default polling interval, with no user action.
- **SC-002**: A first-time user completes Drive connection and settings in under ten minutes
  using only the in-app instructions.
- **SC-003**: At least 80% of clearly labeled household documents (bills, statements, tax
  forms) are filed automatically into the correct folder.
- **SC-004**: No document is auto-filed below the user's confidence threshold, and no
  document is lost or left in the inbox when analysis fails.
- **SC-005**: Reviewing and approving a held scan takes one action when the suggestion is
  right, and under 30 seconds when the folder or name needs correcting.
- **SC-006**: A document can be found by any distinctive word from its body text, with
  results appearing as the user types, for an archive of at least 10,000 scans.
- **SC-007**: No existing file in Google Drive is ever overwritten or permanently deleted by
  ScanDesk.
- **SC-008**: Removing the server and its data directory loses no documents; every scan
  remains in Google Drive under its filed name.

## Assumptions

- One user, one Google account, one scanner. There are no roles, sharing, or per-user views.
- ScanDesk runs on a home server reachable only from a trusted home network; it has no
  sign-in of its own for that reason.
- The scanner (or any other source) delivers files to a Google Drive folder independently;
  ScanDesk does not talk to the scanner.
- Documents are mostly English-language US household paperwork: the default folders, the
  tax-year concept, and the dollar currency reflect that.
- The user is willing to create their own Google Cloud sign-in credentials and AI key; none
  are supplied with the product.
- The scanner is set to produce searchable PDFs, so most documents arrive with embedded text.
- Google Drive and the AI service are available most of the time; ScanDesk does not queue
  work for long outages beyond leaving files in the inbox.
- Google Drive is the system of record. The search index can be lost without losing
  documents, though rebuilding it from Drive is not currently supported.
- The user reaches ScanDesk through a desktop browser; the three-pane layout is designed for
  that.

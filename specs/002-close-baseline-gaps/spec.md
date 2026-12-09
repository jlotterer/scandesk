# Feature Specification: Close Baseline Gaps

**Feature Branch**: `002-close-baseline-gaps` (spec directory only; no branch was created)

**Created**: 2026-12-05

**Status**: Part A implemented (tasks T001–T015, commit `9b4165c`). Part B (T016–T072) is ready for implementation; its gate, feature 003, is complete.

**Input**: User description: "Create a plan and tasks to address each of the 13 known gaps recorded in the baseline specification."

## About This Document

The baseline specification ([../001-scandesk-baseline/spec.md](../001-scandesk-baseline/spec.md))
lists 13 places where ScanDesk's current behavior is probably unintended. This feature closes
each one. Every gap is its own user story so it can be built, tested, and released on its
own.

| Baseline gap | Story | Priority |
|--------------|-------|----------|
| 1. Re-analyzing a filed scan changes its recorded folder without moving the file | US1 | P1 |
| 2. Editing while Drive is disconnected updates the record only | US2 | P1 |
| 7. Deleting when the Drive file cannot be trashed still removes the record | US3 | P1 |
| 9. The sign-in result page shows text without escaping it | US4 | P1 |
| 5. At most 50 inbox files and 100 folders are seen | US5 | P2 |
| 3. Changes made directly in Google Drive are not detected | US6 | P2 |
| 4. Renaming or removing a destination folder does not move files or update records | US7 | P2 |
| 8. There is no sign-in to ScanDesk itself | US8 | P2 |
| 6. Identical documents are not detected | US9 | P3 |
| 11. The filename pattern is only a hint to the AI | US10 | P3 |
| 10. Amounts are always treated as US dollars | US11 | P3 |
| 13. The model choices are fixed in the settings screen | US12 | P3 |
| 12. The setup guide and README name one specific LAN address | US13 | P3 |

Several gaps could reasonably be closed in more than one way. The choice made for each is
listed under [Decisions](#decisions). The owner accepted all eight on 2026-12-05.

**Order of work**: US1 to US4 can be built on the code as it stands. US5 onward adds storage
operations and waits for feature `003-provider-interfaces`, so those operations are written
once, against the provider-neutral storage interface (constitution Principle VI).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Re-analyzing a filed scan never misreports where it is (Priority: P1)

The user re-analyzes a document that is already filed, perhaps after improving a folder
description. The AI's metadata and its new suggestion are refreshed. The folder ScanDesk
shows for the document still matches where the file is in Google Drive. If the new suggestion
differs from the current folder, the user is shown that and can choose to move it.

**Why this priority**: Today this silently makes ScanDesk disagree with Drive. The user
believes a tax document is in one folder when it is in another.

**Independent Test**: File a scan in one folder, re-analyze it with the AI returning a
different folder, and confirm the recorded folder and the Drive location are unchanged while
the suggestion shows the new folder.

**Acceptance Scenarios**:

1. **Given** a filed scan, **When** it is re-analyzed and the AI suggests a different folder,
   **Then** the scan's folder, filename, and Drive location do not change, and the suggested
   folder and filename are updated.
2. **Given** a filed scan whose suggested folder differs from its folder, **When** the user
   views it, **Then** the difference is shown with a one-step way to select the suggested
   folder. The file moves only when the user saves. The filename is not changed by this.
3. **Given** a scan in review, **When** it is re-analyzed, **Then** behavior is unchanged
   from the baseline.

---

### User Story 2 - Edits that cannot reach Drive are refused, not half-applied (Priority: P1)

Google Drive is disconnected. The user renames a scan or changes its folder and saves.
ScanDesk tells them Drive must be reconnected first and changes nothing. Edits that do not
touch the file, such as notes or tags, still save.

**Why this priority**: Same harm as US1: the record and the file drift apart with no warning.

**Independent Test**: Disconnect Drive, attempt a rename, and confirm an error is shown and
the record is unchanged; then edit only the notes and confirm that saves.

**Acceptance Scenarios**:

1. **Given** Drive is disconnected, **When** the user changes a scan's filename, folder, or
   status, or approves it, **Then** the request is refused with a message to reconnect Drive
   and no field is changed.
2. **Given** Drive is disconnected, **When** the user changes only metadata (date, vendor,
   title, amount, tax year, tags, summary, notes), **Then** the change is saved.

---

### User Story 3 - A failed delete does not lose track of the file (Priority: P1)

The user deletes a scan. If Google Drive cannot move the file to Trash, ScanDesk reports the
failure and keeps the scan in its list so the user can try again. If the file is already gone
from Drive, the scan is removed as normal.

**Why this priority**: Today a failed delete leaves an untracked file in Drive that the user
believes was removed.

**Independent Test**: Make Drive reject the trash request, delete a scan, and confirm an
error is shown and the scan is still listed.

**Acceptance Scenarios**:

1. **Given** Drive rejects the trash request, **When** the user deletes a scan, **Then** an
   error is shown and the scan remains.
2. **Given** the file no longer exists in Drive, **When** the user deletes the scan, **Then**
   the scan is removed without error.
3. **Given** Drive is disconnected, **When** the user deletes a scan, **Then** the request is
   refused with a message to reconnect Drive.

---

### User Story 4 - The sign-in result page cannot be used to inject content (Priority: P1)

When Google redirects back after sign-in, the result page shows the account email or the
error text as plain text, whatever characters they contain.

**Why this priority**: A crafted link to the callback address can currently place script in
the page. It is a one-line class of fix.

**Independent Test**: Request the callback address with an error value containing markup and
confirm the page shows it as literal text.

**Acceptance Scenarios**:

1. **Given** the callback is requested with markup in any parameter, **Then** the response
   contains that markup only in escaped form.

---

### User Story 5 - A large backlog is fully seen (Priority: P2)

After a holiday the user scans 120 documents in one sitting, or returns to an inbox that has
filled up while the server was off. Every file is picked up, in batches, without the user
doing anything and without the app becoming unresponsive while it works. When browsing Drive to choose a
folder, every folder is listed, however many there are. Name-collision checks see every file
in a large destination folder.

**Why this priority**: The 50-file limit only delays work today, but the 500-file limit on
collision checks can produce a duplicate filename in a large folder.

**Independent Test**: Present more files than one page from Drive and confirm all are
returned.

**Acceptance Scenarios**:

1. **Given** the inbox holds more files than Drive returns in one page, **When** it is
   checked, **Then** every supported file is seen, at most 25 are processed in one pass, and
   the next pass starts immediately until none remain.
4. **Given** the user presses Sync Now, **Then** the request returns at once, and progress is
   visible as the counts change and as a count of files still waiting.
2. **Given** a Drive location with more folders than one page, **When** the user browses it,
   **Then** all folders are listed.
3. **Given** a destination folder with more files than one page, **When** a file is moved
   into it, **Then** the name-collision check considers all of them.

---

### User Story 6 - Changes made in Google Drive show up in ScanDesk (Priority: P2)

The user renames a filed document in the Google Drive app, drags another to a different
folder, and deletes a third. Within one polling interval ScanDesk shows the new name, the new
folder, and marks the third as missing from Drive. Nothing is removed from ScanDesk without
the user asking.

**Why this priority**: Drive is the system of record and the user will work in it directly.
ScanDesk's index is only useful if it stays true.

**Independent Test**: Rename, move, and trash three indexed files directly in Drive, wait one
check, and confirm each scan reflects the change.

**Acceptance Scenarios**:

1. **Given** an indexed file is renamed in Drive, **Then** the scan's filename and displayed
   path update.
2. **Given** an indexed file is moved to another configured destination folder, **Then** the
   scan's folder updates and its status is Filed.
3. **Given** an indexed file is moved to the review folder, **Then** its status becomes Needs
   Review.
4. **Given** an indexed file is moved somewhere outside the archive, **Then** the scan is
   kept, marked as being outside the archive, and still opens.
5. **Given** an indexed file is trashed or deleted in Drive, **Then** the scan is kept and
   marked Missing from Drive, its preview explains why it cannot be shown, and the user can
   remove it from ScanDesk without Drive being contacted.
9. **Given** a scan marked Missing from Drive, **When** the user edits only its metadata,
   **Then** the edit is saved; **When** they rename, refile, approve, or re-analyze it,
   **Then** the request is refused with a message that the file is no longer in Drive.
6. **Given** a missing file is restored from Drive Trash, **Then** the marker clears.
7. **Given** ScanDesk has been offline or this is the first run after upgrade, **Then** one
   full comparison against Drive brings every scan up to date.
8. **Given** the count of missing scans is above zero, **Then** it is visible without opening
   each scan.

---

### User Story 7 - Renaming or removing a destination folder keeps everything consistent (Priority: P2)

In Settings the user renames "Receipts" to "Purchases". The folder is renamed in Google Drive
and every scan filed there now shows "Purchases". Later they try to remove "Legal", which
still holds documents; ScanDesk refuses and says how many scans must be refiled first.

**Why this priority**: Today a rename creates a second, empty folder in Drive and strands the
old one; scans keep a folder name that no longer exists in Settings.

**Independent Test**: Rename a folder that holds scans and confirm the Drive folder was
renamed (not duplicated) and the scans show the new name.

**Acceptance Scenarios**:

1. **Given** a destination folder with filed scans, **When** it is renamed in Settings,
   **Then** the existing Drive folder is renamed, no new folder is created, and those scans
   show the new folder name and path.
2. **Given** the new name is already used by another folder, **Then** the save is refused
   with an explanation and nothing changes.
3. **Given** a destination folder with filed scans, **When** the user removes it, **Then** the
   save is refused with the number of scans to refile first.
4. **Given** a destination folder with no filed scans, **When** it is removed, **Then** it
   leaves Settings, the Drive folder is left in place, and scans in review that pointed to it
   are pointed at the fallback folder.
5. **Given** the Drive rename fails, **Then** settings and scans are left unchanged.
6. **Given** a destination folder is renamed directly in Google Drive, **Then** ScanDesk keeps
   filing into that same folder, the name in Settings and on its scans changes to match, and
   no second folder is created.

---

### User Story 8 - ScanDesk can be protected with a password (Priority: P2)

The owner sets a password when deploying. From then on, opening ScanDesk shows a sign-in
page, and nothing can be read or changed without signing in. A household that does not set a
password sees no change.

**Why this priority**: ScanDesk holds tax, medical, and legal papers and a token with full
access to the owner's Drive. Any device on the home network can currently reach all of it.

**Independent Test**: Start with a password set, confirm every page and data request is
refused until sign-in, sign in, and confirm normal use; restart without a password and
confirm no sign-in is asked for.

**Acceptance Scenarios**:

1. **Given** a password is configured, **When** an unauthenticated visitor opens ScanDesk,
   **Then** they see only a sign-in page and no scan, setting, or document is served.
2. **Given** the correct password is entered, **Then** the visitor stays signed in on that
   browser for 30 days or until they sign out.
3. **Given** five wrong passwords from one network address within five minutes, **Then**
   further attempts from that address are refused until the five minutes have passed, and
   every wrong attempt is answered after a short fixed delay.
4. **Given** no password is configured, **Then** ScanDesk behaves as in the baseline and shows
   no sign-in or sign-out controls.
5. **Given** a password is configured, **Then** the container health check still works
   without credentials and reveals nothing beyond the fact that the service is up.
6. **Given** a password is configured, **When** the server restarts, **Then** existing
   sign-ins remain valid.

---

### User Story 9 - The same document scanned twice is flagged (Priority: P3)

The user feeds a bill through the scanner that they already scanned last week, or uploads the
same PDF twice. The second copy is held for review with a note naming the original, instead
of being filed beside it with a `_2` suffix.

**Why this priority**: Duplicates clutter the archive and inflate totals, but nothing is lost.

**Independent Test**: Ingest the same file twice and confirm the second is in review, marked
as a possible duplicate of the first.

**Acceptance Scenarios**:

1. **Given** an indexed scan, **When** a byte-identical file is ingested from the inbox or
   uploaded, **Then** the new scan is placed in review regardless of confidence and names the
   original.
2. **Given** a flagged duplicate, **When** the user views it, **Then** they can jump to the
   original, delete the duplicate, or approve it to keep both.
3. **Given** a flagged duplicate is approved, **Then** the flag is cleared.
4. **Given** the original has since been deleted, **Then** the flag no longer points anywhere
   and the scan behaves as an ordinary review item.
5. **Given** a flagged duplicate, **When** the user re-analyzes it, **Then** its metadata is
   refreshed and it stays in review whatever the confidence.

---

### User Story 10 - The filename pattern is followed exactly (Priority: P3)

The user sets the filename pattern to `{tax_year}_{vendor}_{title}`. Every scan filed from
then on is named that way, built from the scan's metadata. "Build from metadata" in the
inspector uses the same pattern. A pattern containing an unknown placeholder is rejected when
saving settings.

**Why this priority**: The setting currently only influences the AI, which may ignore it, and
the fallback ignores it entirely.

**Independent Test**: Change the pattern, ingest a document, and confirm the filename matches
the pattern applied to its metadata.

**Acceptance Scenarios**:

1. **Given** a pattern, **When** a scan is classified, **Then** its suggested filename is the
   pattern filled from its date, vendor, title, tax year, and amount (written with two
   decimal places), then sanitized.
2. **Given** a metadata value is empty, **Then** its placeholder and the separator beside it
   are left out.
3. **Given** every placeholder in the pattern is empty for a scan, **Then** the original
   filename is used.
4. **Given** a pattern with an unknown placeholder or none at all, **When** settings are
   saved, **Then** the save is refused naming the allowed placeholders.
5. **Given** the user edits metadata and chooses "Build from metadata", **Then** the filename
   field is filled using the configured pattern.

---

### User Story 11 - Amounts carry their currency (Priority: P3)

A household outside the United States sets its default currency to euros. Scanned bills show
amounts in euros. When a document is in another currency, the AI records that and the user
can correct it.

**Why this priority**: Wrong only for non-dollar documents; cosmetic for the current owner.

**Independent Test**: Set the default currency to EUR, ingest a document, and confirm the
amount displays in euros; ingest one the AI identifies as GBP and confirm it displays in
pounds.

**Acceptance Scenarios**:

1. **Given** a default currency in Settings, **When** a scan is classified without a
   recognizable currency, **Then** the default is recorded.
2. **Given** the AI identifies a currency, **Then** that currency is recorded.
3. **Given** a scan, **When** the user changes its currency in the inspector, **Then** it is
   saved and the list shows the amount in that currency.
4. **Given** a currency code that is not three letters, **Then** it is rejected. A valid code
   is accepted in any letter case and stored in upper case.
5. **Given** existing scans, **Then** they remain in US dollars.

---

### User Story 12 - Any AI model can be chosen in Settings (Priority: P3)

A new model is released. The user types its name into Settings and saves, without editing
server configuration. The three current models remain available as suggestions.

**Why this priority**: A convenience; the server environment already allows it.

**Independent Test**: Enter a model name that is not in the suggestion list, save, reopen
Settings, and confirm it is kept and used.

**Acceptance Scenarios**:

1. **Given** the settings screen, **When** the user enters any well-formed model name,
   **Then** it is saved and used for the next analysis.
2. **Given** a blank or malformed model name, **Then** the save is refused.
3. **Given** the model name is not accepted by the AI service, **When** a scan is analyzed,
   **Then** the scan goes to review with the service's error, as any analysis failure does.

---

### User Story 13 - Setup instructions work on any server address (Priority: P3)

Someone else installs ScanDesk on their own server. The README and the in-app guide refer to
"your server's address" and, inside the app, show the address they are actually using.

**Why this priority**: Documentation only.

**Independent Test**: Search the repository for the original LAN address and find none; open
the in-app guide from a different address and see that address.

**Acceptance Scenarios**:

1. **Given** the repository, **Then** no file names a specific private network address.
2. **Given** the in-app guide, **Then** it shows the address the browser is using.

---

### Edge Cases

- **Change detection, first run or lost position**: a full comparison runs once; it must not
  mark everything missing if Drive is unreachable part-way through.
- **Change detection, different Google account connected**: the saved position is discarded
  and scans whose files are not visible to the new account are marked missing, not removed.
- **Change detection, file with two parent folders**: the first parent that is a known
  ScanDesk folder decides the scan's folder.
- **Change detection racing with a ScanDesk edit**: a change ScanDesk itself made must not be
  re-applied as an external change in a way that alters the result.
- **Folder rename where only letter case changes** (`taxes` to `Taxes`): treated as a rename,
  not a conflict with itself.
- **Folder rename and removal in the same save**: validated together; nothing is applied
  unless all of it can be.
- **Password changed in deployment**: existing sign-ins made with the old password stop
  working.
- **Sign-in behind a shared address**: when several devices reach ScanDesk through one
  address (some container network setups do this), the attempt limit is shared between them.
  ScanDesk does not trust forwarded-address headers.
- **Password set, and the Google sign-in redirect**: completing Drive connection must still
  work for a signed-in user, by pasting the redirected address.
- **Duplicate of a scan that is itself missing from Drive**: still flagged.
- **Pattern produces a name longer than the limit**: truncated by the existing naming rules.
- **Currency the display cannot format**: shown as the amount followed by the code.

## Requirements *(mandatory)*

### Functional Requirements

**Consistency with Drive**

- **FR-001**: Re-analysis of a filed scan MUST NOT change its folder, filename, or status; it
  MUST update suggestion and metadata fields only.
- **FR-002**: System MUST show when a filed scan's suggested folder differs from its folder
  and let the user apply the suggestion.
- **FR-003**: System MUST refuse any edit or approval that requires renaming or moving the
  Drive file while Drive is disconnected, leaving the record unchanged.
- **FR-004**: System MUST still save metadata-only edits while Drive is disconnected.
- **FR-005**: System MUST keep a scan when moving its file to Drive Trash fails, and report
  the failure.
- **FR-006**: System MUST treat "file not found in Drive" during delete as success.
- **FR-007**: Users MUST be able to remove a scan from ScanDesk without touching Drive when it
  is marked missing. (Delivered with US6.)
- **FR-008**: System MUST retrieve every page of results when listing inbox files, browsing
  folders, and checking for filename collisions.
- **FR-035**: System MUST process the inbox in passes of at most 25 files, continuing without
  delay while files remain, and MUST return from a manual sync request without waiting for
  the work to finish.
- **FR-036**: System MUST report whether a sync is in progress and how many inbox files are
  still waiting.
- **FR-037**: System MUST refuse rename, refile, approve, and re-analyze on a scan marked
  missing, with a message saying the file is no longer in storage, and MUST still save
  metadata-only edits.
- **FR-038**: System MUST identify each destination folder by its identity in storage, so
  that a folder renamed in Drive is still used and its new name is adopted.
- **FR-009**: System MUST detect, within one polling interval, when an indexed file is
  renamed, moved, trashed, deleted, or restored in Drive, and update the scan accordingly.
- **FR-010**: System MUST NOT delete a scan record because of a change detected in Drive.
- **FR-011**: System MUST record for each scan whether its file is in the archive, outside
  the archive, or missing, and show this in the list and inspector.
- **FR-012**: System MUST perform one full comparison against Drive on first run and whenever
  its saved position is unusable.
- **FR-013**: System MUST report the number of scans missing from Drive.
- **FR-014**: System MUST rename the existing Drive folder and update affected scans when a
  destination folder is renamed in Settings.
- **FR-015**: System MUST refuse to remove a destination folder that contains filed scans,
  stating how many.
- **FR-016**: System MUST apply a settings save that renames or removes folders completely or
  not at all.

**Security**

- **FR-017**: System MUST escape all dynamic text in the Google sign-in result page.
- **FR-018**: System MUST support an optional password, supplied through deployment
  configuration, that when set is required before any page, document, or data is served.
- **FR-019**: System MUST keep a browser signed in for 30 days across server restarts and
  MUST provide sign-out.
- **FR-020**: System MUST refuse sign-in from a network address after five failed attempts in
  five minutes, MUST delay its answer to every failed attempt, and MUST NOT trust
  forwarded-address headers.
- **FR-021**: System MUST keep the health check usable without sign-in while exposing no
  account or configuration details to unauthenticated callers.
- **FR-022**: System MUST behave exactly as the baseline when no password is configured.
- **FR-023**: System MUST NOT store the password in the data directory or return it to the
  browser.

**Duplicates**

- **FR-024**: System MUST detect when an ingested or uploaded file is byte-identical to an
  indexed scan, place it in review, and record which scan it duplicates.
- **FR-025**: System MUST show the duplicate flag with a link to the original, and clear it
  when the scan is approved.
- **FR-039**: System MUST NOT file a flagged duplicate automatically, including after
  re-analysis.

**Naming, currency, model, documentation**

- **FR-026**: System MUST build suggested filenames by filling the configured pattern from
  scan metadata, supporting `{date}`, `{vendor}`, `{title}`, `{tax_year}`, and `{amount}`
  (two decimal places).
- **FR-027**: System MUST reject a pattern with no placeholder or an unknown placeholder.
- **FR-028**: "Build from metadata" MUST use the configured pattern.
- **FR-029**: Users MUST be able to set a default currency; system MUST record a currency for
  each scan from the AI's result or that default, and let the user edit it.
- **FR-030**: System MUST display each amount in its scan's currency.
- **FR-031**: Users MUST be able to enter any well-formed AI model name in Settings.
- **FR-032**: Repository documentation and in-app guidance MUST NOT name a specific private
  network address.

**Compatibility**

- **FR-033**: An existing data directory MUST keep working after upgrade with no manual steps;
  existing scans, settings, and the Drive connection are preserved.
- **FR-034**: Every behavior change MUST be covered by an automated test that runs offline,
  including a test that opens a database and settings file created by the baseline version.
- **FR-040**: Everything this feature adds (stored fields, settings, state, and API fields)
  MUST be named without reference to a particular storage or AI provider.

### Key Entities

- **Scan** (changed): gains a file state (in archive, outside archive, missing) and an
  optional reference to the scan it duplicates. Its currency becomes meaningful.
- **Destination Folder** (changed): gains a stable identity so a rename can be told apart
  from a removal plus an addition, and remembers which folder in storage it is.
- **Settings** (changed): gains a default currency. The filename pattern becomes binding. The
  model name becomes free text.
- **Storage sync position** (new): the saved point from which the next check for changes in
  Drive resumes.
- **Session** (new): proof that a browser has signed in, valid for 30 days.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: After any sequence of edits, re-analyses, deletes, and settings changes in
  ScanDesk, every scan's recorded name and folder match its file in Google Drive.
- **SC-002**: A rename, move, or deletion made directly in Google Drive is reflected in
  ScanDesk within one minute at the default polling interval.
- **SC-003**: A backlog of 500 files in the inbox is fully processed without manual action.
- **SC-004**: With a password set, an unauthenticated visitor can obtain no document, scan
  detail, setting, or account information.
- **SC-005**: With no password set, a household upgrading from the baseline notices no change
  in how they open or use ScanDesk.
- **SC-006**: Scanning the same page twice never results in two filed copies without the user
  choosing that.
- **SC-007**: Every automatically generated filename matches the configured pattern.
- **SC-008**: A new user can follow the README on a server at any address without editing an
  address in the instructions.
- **SC-009**: All 13 baseline gaps are closed, each demonstrated by a passing automated test
  or, for documentation, by inspection.

## Decisions

Each of these was chosen as the option with the least risk to the user's documents. The owner
accepted all eight on 2026-12-05. Changing one later changes the tasks for that story only.

| # | Story | Decision taken | Main alternative |
|---|-------|----------------|------------------|
| D1 | US6 | A file deleted in Drive is kept in ScanDesk and marked missing | Remove the scan automatically |
| D2 | US6 | A file moved outside the archive is kept and marked | Remove it, or ignore the move |
| D3 | US7 | Removing a folder that has filed scans is refused | Move its scans to another folder automatically |
| D4 | US8 | One shared password set in deployment configuration; optional | Per-user accounts; a password set in the app; rely on a reverse proxy |
| D5 | US9 | An exact duplicate is held in review, and reuses the original's metadata without a new AI call | Reject the duplicate outright; or file it and only show a warning |
| D6 | US10 | The server builds the filename from the pattern; the AI no longer writes filenames | Keep the AI's filename and only validate it against the pattern |
| D7 | US11 | A default currency setting plus per-scan currency | Leave everything in US dollars and close the gap as "won't fix" |
| D8 | US12 | Free-text model name with suggestions | Fetch the list of available models from the AI service |

## Assumptions

- The deployment model is unchanged: one household, one container, one data directory.
- "Identical" means byte-identical. Two separate scans of the same paper produce different
  files and are not detected; that would need content comparison and is out of scope.
- Change detection covers files ScanDesk has already indexed. Files a user adds straight into
  an archive folder, bypassing the inbox, are not imported.
- The password protects against other people and devices on the home network. It does not
  make ScanDesk safe to expose to the internet without HTTPS in front of it.
- Removing a destination folder from Settings never deletes anything in Drive.
- Constitution v2.0.0 (2026-12-05) allows optional sign-in and requires provider-neutral
  naming and interfaces. This spec was revised against it.
- `{folder}` is deliberately not a filename placeholder: a name containing the folder goes
  stale when the scan is refiled, and the folder is already where the file is.
- A destination folder trashed or deleted in Drive is recreated by name the next time it is
  needed, as in the baseline.
- US5 to US12 are built on the storage and classifier interfaces from feature
  `003-provider-interfaces`.

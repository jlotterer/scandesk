# Feature Specification: Provider Interfaces

**Feature Branch**: `003-provider-interfaces` (spec directory only; no branch was created)

**Created**: 2026-12-05

**Status**: Implemented (2026-12-07, commit `a42793e`)

**Input**: User description: "I want this to be a robust solution that may grow in the future to be used by more than just Gemini and Google Drive. There is no immediate need for expansion, but let's keep options open. I want the repo to be a good basis for others to use."

## About This Document

ScanDesk works with one storage service (Google Drive) and one AI service (Gemini), and the
code that does the filing knows both by name. This feature separates the two: the filing
workflow talks to "storage" and "a classifier", and Google Drive and Gemini become the first
implementation of each.

**Nothing a household sees or does changes.** No setting, screen, file location, or behavior
is different after this feature. Its users are the people who maintain ScanDesk and anyone
who later wants to add another storage or AI service.

It sits between the two halves of feature 002: after the four urgent fixes, and before the
stories that add new storage operations, so those operations are written once against the
neutral interface. Constitution v2.0.0, Principle VI, requires it.

In this document, **contributor** means someone changing ScanDesk's code, and **provider**
means one storage service or one AI service that ScanDesk can use.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - The filing workflow does not know which storage service it uses (Priority: P1)

A contributor reads the code that ingests, files, renames, previews, and deletes documents.
It refers to storage only through one defined set of operations. Everything specific to
Google Drive is in one place. To support another storage service, they would write one new
unit that offers the same operations, and change nothing in the workflow.

**Why this priority**: Storage is the larger and more entangled of the two dependencies, and
feature 002 is about to add eight more storage operations. Every one added before this
separation is one more thing to untangle later.

**Independent Test**: Run the full existing test suite with storage replaced by the in-memory
test double, supplied only through the defined operations, and see every test pass; inspect
the workflow code and find no reference to Google Drive.

**Acceptance Scenarios**:

1. **Given** the completed feature, **When** the workflow, polling, and scan-handling code
   are inspected, **Then** none of it refers to Google Drive or to Google's libraries.
2. **Given** the completed feature, **When** every existing automated test is run, **Then**
   all pass, with assertions unchanged (only how the test double is supplied may change).
3. **Given** an existing installation's data directory, **When** this version starts on it,
   **Then** the Drive connection, settings, and all scans work with no action by the owner.
4. **Given** the storage operations, **When** one is not available from every conceivable
   storage service, **Then** it is marked optional and the workflow has a path without it.

---

### User Story 2 - The filing workflow does not know which AI service it uses (Priority: P1)

A contributor reads the code that decides where a document goes. It asks "a classifier" for
a result and receives a result in a form that names no AI vendor. Everything specific to
Gemini (how the request is worded, how the reply is parsed) is in one place.

**Why this priority**: AI services change faster than storage services. This is the more
likely of the two to be swapped, and the cheaper to separate.

**Independent Test**: Run the existing tests with the classifier replaced by a stub that
returns prepared results, and see every test pass; inspect the workflow code and find no
reference to Gemini.

**Acceptance Scenarios**:

1. **Given** the completed feature, **When** the workflow code is inspected, **Then** it
   refers to no AI vendor and to no AI vendor's library.
2. **Given** a classification result, **Then** its name and its fields are vendor-neutral.
3. **Given** the validation and normalization rules from the baseline (folder matching and
   the confidence cap, date, tag, and tax-year cleanup), **Then** they are applied to every
   result whichever classifier produced it, not inside the Gemini-specific code.
4. **Given** the classifier is unavailable or fails, **Then** behavior is exactly as in the
   baseline: the scan goes to review with the error recorded.

---

### User Story 3 - A written-down, runnable definition of what a storage provider must do (Priority: P2)

A contributor adding a storage service wants to know when they are done. There is one set of
automated checks that states what every storage provider must do: create a folder only once,
never overwrite on a name collision, move a file in place, report a missing file in a defined
way, and so on. The in-memory test double passes it. A new provider is correct when it passes
it too.

**Why this priority**: The interface says which operations exist; this says how they must
behave. It is what makes a second provider a bounded task, and it stops the test double from
drifting away from the real thing. It depends on US1.

**Independent Test**: Run the storage checks against the in-memory test double and see them
pass; deliberately break one behavior in the test double (for example, allow an overwrite)
and see a check fail.

**Acceptance Scenarios**:

1. **Given** the storage checks, **Then** every storage operation is exercised by at least
   one of them.
2. **Given** the in-memory test double, **When** the checks are run, **Then** all pass.
3. **Given** the checks, **Then** they can be pointed at any storage provider by changing one
   thing, without copying them.
4. **Given** the Google Drive provider, **Then** its own behavior that the test double cannot
   show (for example, following result pages) has offline tests of its own.

---

### User Story 4 - An installation records which providers it uses (Priority: P2)

Someone opens the data directory of an installation, or queries its health check, and can
see which storage provider and which AI provider it is using. Today the answer is always
Google Drive and Gemini, but it is written down, so a future version that offers a choice can
tell an existing installation's data apart from a new one's.

**Why this priority**: It costs almost nothing now and avoids guessing later. It is not
needed for the separation itself.

**Independent Test**: Start on an existing data directory and confirm the settings now record
both providers with the current values and the health check reports them.

**Acceptance Scenarios**:

1. **Given** an existing installation, **When** this version first starts, **Then** its
   settings record Google Drive as the storage provider and Gemini as the AI provider,
   without the owner doing anything.
2. **Given** the health check, **Then** it reports both providers.
3. **Given** settings naming a provider this version does not have, **When** the app starts,
   **Then** it stops with a message naming the unknown provider and the ones available. It
   does not fall back silently to a different provider.
4. **Given** the settings screen, **Then** it offers no choice of provider.

---

### User Story 5 - A short guide to adding a provider (Priority: P3)

A contributor finds one document that explains the two interfaces, where the Google Drive
and Gemini implementations live, what the storage checks are and how to run them against a
new provider, and what is deliberately not supported yet.

**Why this priority**: The code can be read without it, but the owner wants the repository to
be a sound base for other people.

**Independent Test**: A reader who has not seen the code can name, from the guide alone, the
operations a storage provider must offer and the command that tells them whether theirs is
correct.

**Acceptance Scenarios**:

1. **Given** the guide, **Then** it lists every required and optional operation of both
   interfaces with a one-line description of each.
2. **Given** the guide, **Then** it states plainly that the interfaces are internal and may
   change, and that there is no way to load a provider without changing ScanDesk's code.
3. **Given** the README, **Then** it links to the guide.

---

### Edge Cases

- **Connecting an account** is different for every storage service (Google's sign-in steps
  are its own). The connection screens and their addresses stay specific to Google Drive and
  are not made neutral by this feature.
- **Names already in use** that mention a provider (stored fields, settings, and web
  addresses containing "drive" or "gemini") are not renamed. Renaming them would change the
  stored data format and the API for no present benefit.
- **A storage service with no change notifications, no recoverable delete, or no stable
  folder identity**: each such ability is optional in the interface. Feature 002 adds the
  operations that rely on them and must provide the path that works without.
- **Errors**: "storage is not connected" and "the file does not exist" are reported the same
  way whichever provider is in use, so the rest of the application can respond to them
  without knowing the provider.
- **An AI service that cannot read a PDF or an image directly**, or that has a different size
  limit: the size limit and what is sent belong to the provider, not the workflow.
- **Two providers at once** (for example, filing to two storage services): not supported.

## Requirements *(mandatory)*

### Functional Requirements

**Separation**

- **FR-001**: The filing workflow, the polling loop, and the scan and settings handling MUST
  reach storage only through one defined set of storage operations.
- **FR-002**: The same code MUST reach AI classification only through one defined classifier
  operation.
- **FR-003**: Everything specific to Google Drive MUST be in one unit, and everything
  specific to Gemini in another. No other part of the application may use Google's or
  Gemini's libraries.
- **FR-004**: The classification result MUST be defined once, with a vendor-neutral name and
  fields.
- **FR-005**: Validation and normalization of a classification result MUST be applied
  outside the provider-specific code, so every provider's results are treated alike.
- **FR-006**: "Not connected" and "file does not exist" MUST each be reported in one defined,
  provider-neutral way.
- **FR-007**: Each storage ability that not every service has MUST be marked optional.
- **FR-008**: The choice of provider MUST be made in exactly one place in the application.

**No change in behavior**

- **FR-009**: Every behavior described in the baseline specification MUST be unchanged, with
  one accepted exception (decided 2026-12-07): when a scan's file no longer exists in storage,
  previewing, renaming, moving, approving, or re-analyzing it reports 404 (not found) where the
  code reported 502. This is the documented error mapping, which the code did not follow.
- **FR-010**: The HTTP API MUST be unchanged except for the two provider names added to the
  health check and the settings response.
- **FR-011**: An existing data directory MUST work without any manual step.
- **FR-012**: Existing stored field names, setting names, and web addresses MUST NOT be
  renamed.
- **FR-013**: Every existing automated test MUST pass with its assertions unchanged.

**Definition of a storage provider**

- **FR-014**: There MUST be one set of automated checks describing the required behavior of
  every storage operation, runnable against any storage provider.
- **FR-015**: The in-memory test double MUST offer exactly the defined storage operations and
  MUST pass those checks.
- **FR-016**: The Google Drive provider MUST have offline tests for behavior the test double
  cannot show.
- **FR-017**: There MUST be an automated check that fails if provider-specific libraries are
  used outside the provider's own unit.

**Self-description**

- **FR-018**: Settings MUST record the storage provider and the AI provider, defaulting to
  Google Drive and Gemini, including for installations created before this feature.
- **FR-019**: The health check MUST report both.
- **FR-020**: The application MUST refuse to start with a clear message when settings name a
  provider that does not exist.

**Documentation**

- **FR-021**: The repository MUST contain a guide to the two interfaces and to adding a
  provider, linked from the README.

### Out of Scope

- A second storage provider or a second AI provider.
- Loading providers from outside ScanDesk's own code (plugins).
- Letting the user choose a provider in the settings screen.
- Renaming existing stored fields, settings, or web addresses.
- Making the account-connection steps provider-neutral.
- Any of the behavior changes in feature 002.

### Key Entities

- **Storage provider**: something that can hold the user's documents and offers the storage
  operations: report connection state, find and create folders, list the inbox, read a file,
  rename and move a file in place, add a file, and delete recoverably.
- **Classifier**: something that, given a document and the user's folder list, returns a
  classification.
- **Classification**: the vendor-neutral result: folder, confidence, reason, document date,
  vendor, title, amount, tax year, tags, summary, and an optional transcription.
- **Storage checks**: the automated statement of how every storage operation must behave.
- **Provider settings**: the recorded names of the storage and AI providers in use.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A household upgrading to this version notices no difference, apart from the
  not-found exception in FR-009.
- **SC-002**: All existing automated tests pass with no assertion changed.
- **SC-003**: Outside the two provider units, the application contains no use of Google's or
  Gemini's libraries, and an automated check enforces that.
- **SC-004**: Adding a storage provider requires writing one new unit and changing one
  existing place where the provider is chosen, and nothing else in the application.
- **SC-005**: Every storage operation is covered by at least one storage check, and breaking
  any one behavior in the test double makes at least one check fail.
- **SC-006**: A contributor can tell from one command whether a storage provider they have
  written behaves correctly.
- **SC-007**: After this feature, each new storage operation in feature 002 is added in one
  place per provider plus the checks, with no change to how the workflow reaches storage.

## Assumptions

- This is done after feature 002's tasks T001 to T015 and before T016. It therefore starts
  from a codebase that already has `tests/conftest.py` with the shared test double, and the
  two neutral error types from 002's task T003.
- The interfaces are shaped by what Google Drive and Gemini need today. They will be partly
  wrong for some future provider. They are internal, are expected to change when a second
  provider is really written, and no compatibility promise is made about them.
- One storage provider and one AI provider are in use at a time (constitution Principle III).
- The storage operations defined here are the ones that exist at the baseline. The eight
  further operations feature 002 needs (change listing, file lookup, folder lookup and
  rename, and so on) are added by 002's own tasks, each with its check.
- The names feature 002's tasks assume for what this feature produces are listed in 002's
  tasks.md under "Gate". Planning this feature either confirms them or 002's tasks are
  adjusted.
- No new dependency is needed.

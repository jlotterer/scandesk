# Implementation Plan: Close Baseline Gaps

**Branch**: `002-close-baseline-gaps` (spec directory only; no branch was created) | **Date**: 2026-12-05 (revised after analysis) | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/002-close-baseline-gaps/spec.md`

## Summary

Close the 13 gaps recorded in the baseline spec. Each gap is one user story and one
independently releasable slice. The work falls into four groups:

- **Keep the index true to storage** (US1, US2, US3, US5, US6, US7): stop the three code
  paths that update the index without updating storage, paginate every listing and bound each
  sync pass, read the provider's change feed on each poll, and identify destination folders
  by their identity in storage so renames are real renames.
- **Security** (US4, US8): escape the OAuth callback page; add an optional shared password
  with a signed session cookie.
- **Filing quality** (US9, US10, US11, US12): flag byte-identical duplicates, build filenames
  from the pattern on the server, carry a currency per scan, accept any model name.
- **Documentation** (US13): remove the hard-coded LAN address.

No new runtime dependency and no new external service is introduced. All schema changes are
additive. Everything added is named provider-neutrally. Design choices are in
[research.md](research.md).

## Sequencing

The work is in two parts with another feature between them.

| Part | Stories | Builds on |
|------|---------|-----------|
| A | US1, US2, US3, US4 (tasks T001–T015) | The code as it stands. These stories change behavior of existing storage methods but add none. |
| Gate | Feature `003-provider-interfaces` | A refactor with no behavior change that introduces the `StorageProvider` and `Classifier` interfaces, the `FakeStorage` test double, and the storage contract tests. |
| B | US5 to US13 (tasks T016–T072) | Those interfaces. US5, US6, and US7 add eight storage operations; each is declared on the interface, implemented for Google Drive and for the fake, and covered by a contract test in one task. |

The module and class names Part B relies on are listed in tasks.md under "Gate". They are
assumptions until 003 is planned and must be checked against its plan.

## Technical Context

**Language/Version**: Python 3.12; browser JavaScript (ES2020, no transpilation)

**Primary Dependencies**: unchanged from the baseline (FastAPI, Uvicorn, Pydantic v2, pypdf,
google-genai, google-api-python-client, google-auth-oauthlib). Sign-in uses only the standard
library (`hmac`, `hashlib`, `secrets`, `html`).

**Storage**: SQLite. Two new columns on `scans` (`file_state`, `duplicate_of`), two new
indexes, one new table (`app_state`). `config.json` gains `default_currency` and, per folder,
`id` and `storage_folder_id`. One new file in the data directory, `session_secret`.

**Testing**: pytest with FastAPI `TestClient`. Part A moves the fake and the app fixture into
`tests/conftest.py`. Part B extends the fake and the contract tests from 003. Google Drive
pagination is tested against a stubbed client object. A dedicated test opens a database and
settings file in the baseline format. Test packages are declared in `requirements-dev.txt`.

**Target Platform**: unchanged (Linux container under Docker Compose; also `python run.py`).

**Project Type**: Web service with an embedded static frontend (single deployable).

**Performance Goals**: change detection adds one change-listing call per poll when nothing
has changed. A sync pass handles at most 25 inbox files, so no single pass or request runs
unbounded. A full comparison lists each archive folder once and makes one extra call per scan
not found there. Duplicate lookup is one indexed query.

**Constraints**: an existing `/data` directory must work after upgrade with no manual step
(FR-033). With no password configured, behavior is identical to the baseline (FR-022). No
scan record is ever deleted as a result of something observed in storage (FR-010). Nothing
added is named after a provider (FR-040).

**Scale/Scope**: 13 user stories, 72 tasks. One new module in Part A (`app/storage.py`, error
types only), one in Part B (`app/auth.py`), one new static page (`login.html`), 5 new and 14
changed API operations.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

Checked against `.specify/memory/constitution.md` **v2.0.0**. (The first version of this plan
was checked against v1.0.0 and needed an amendment for sign-in; v2.0.0 includes it.)

| Principle | Status | Notes |
|-----------|--------|-------|
| I. The User's Storage Provider Is the Only Document Store | Pass | Nothing new is stored on the server except metadata. Folder rename is in place. US2 and US3 implement "refused, not half-applied". US6 implements "a record is updated or marked, never deleted". |
| II. Uncertain Scans Go to a Human | Pass | Duplicates are held in review and cannot be auto-filed, including by re-analysis (FR-039). US10 implements "computed by the system, not taken from the AI" for filenames. US1 removes the one path that changed a filed scan's folder unreviewed. |
| III. One Container, One Household, No Build Step | Pass | No new process, service, or dependency. Sign-in is optional and off by default. The README states the plain-HTTP limit. |
| IV. Secrets Stay Local and Masked | Pass | The password is read only from the environment and is never written or returned (tested in T040). The session secret and `config.json` are owner-only. US4 escapes external text in HTML. |
| V. Tests Run Offline Against Fakes | Pass | Every story has a test through the HTTP API. Each task that adds a storage operation also updates the fake and the contract tests. T068 opens a baseline-format database. |
| VI. Providers Sit Behind Interfaces | Pass, by sequencing | Part A adds no storage or classifier method. Part B waits for 003 and adds each operation to the interface first. The change feed is optional (`supports_change_feed`) and the full comparison works without it. |

Technology constraints: schema changes are additive and applied at startup; error statuses
follow the v2.0.0 mapping (400, 401, 404, 422, 429, 502); every new name is provider-neutral.
Docs rule: each story that changes user-visible behavior carries its own README task.

**Gate result**: Pass.

**Post-design re-check**: Pass. The design in `data-model.md` and `contracts/` adds no
dependency, service, or non-additive schema change, and no provider-specific name.

## Project Structure

### Documentation (this feature)

```text
specs/002-close-baseline-gaps/
├── spec.md
├── plan.md              # This file
├── research.md          # Design choices for each gap
├── data-model.md        # Schema and settings changes
├── quickstart.md        # How to verify each story
├── contracts/
│   └── api-changes.md   # New and changed HTTP operations
├── checklists/
│   └── requirements.md
└── tasks.md             # 72 tasks grouped by user story
```

### Source Code (repository root)

Paths marked † come from feature 003 and are assumed.

```text
app/
├── storage.py           # NEW (Part A: error types). † 003 adds StorageProvider here.
│                        # CHG   US6 change feed and lookups, US7 folder lookup and rename
├── classifier.py        # †     CHG US10 drop suggested_filename, US11 currency
├── auth.py              # NEW   US8: password check, session cookie, attempt limiter
├── config.py            # CHG   US7 folder identity, US10 pattern validation, US11 currency, 0600
├── database.py          # CHG   US6 file_state + app_state, US7 folder rename, US9 duplicate_of
├── file_ops.py          # CHG   US10 render and validate filename pattern
├── gdrive_service.py    # CHG   US3 trash result, US5 pagination, US6 changes, US7 rename
├── gemini_service.py    # CHG   US10 prompt, US11 currency
├── processor.py         # CHG   US1, US2, US3, US5 batches, US6 reconcile, US7, US9, US10, US11
├── watcher.py           # CHG   US5 continue while files remain, US6 reconcile after sync
├── main.py              # CHG   routes, middleware, error mapping
└── static/
    ├── login.html       # NEW   US8
    ├── index.html       # CHG   US1, US6, US8, US9, US10, US11, US12, US13
    ├── app.js           # CHG   same, plus US5 and US7
    └── styles.css       # CHG   badges, notices, login

tests/
├── conftest.py              # NEW   Part A: shared fake and app fixture
├── fakes.py                 # †     CHG in Part B with each new storage operation
├── test_storage_contract.py # †     CHG in Part B with each new storage operation
├── test_scandesk.py         # CHG   uses conftest; sync calls and filename expectations updated
├── test_reanalyze.py        # NEW   US1
├── test_drive_consistency.py# NEW   US2, US3
├── test_oauth_callback.py   # NEW   US4
├── test_gdrive_pagination.py# NEW   US5
├── test_sync_batches.py     # NEW   US5
├── test_drive_changes.py    # NEW   US6
├── test_folder_changes.py   # NEW   US7
├── test_auth.py             # NEW   US8
├── test_duplicates.py       # NEW   US9
├── test_filename_pattern.py # NEW   US10
├── test_settings_fields.py  # NEW   US11, US12
└── test_upgrade.py          # NEW   baseline-format database and settings

requirements-dev.txt     # NEW
README.md                # CHG   in US5 to US13, each with its own story
.env.example             # CHG   US8, US13
docker-compose.yml       # CHG   US8 (pass SCANDESK_PASSWORD through)
```

**Structure Decision**: Single project, unchanged. Sign-in gets its own module because it is
a new responsibility. Everything else extends the module that already owns that concern.

## Complexity Tracking

No constitution violation. The amendment that the first version of this plan depended on is
in constitution v2.0.0.

One deliberate cost is recorded here because it will be asked about:

| Choice | Why | Simpler alternative rejected because |
|--------|-----|-------------------------------------|
| `POST /api/drive/sync` changes its default response from the processed items to `202 {"started": true}` | With pagination, one synchronous sync could run for many minutes on a large backlog | Keeping it synchronous keeps the request open for as long as the backlog takes. `wait=true` preserves a synchronous single pass for tests and scripts. The only existing caller is ScanDesk's own UI. |

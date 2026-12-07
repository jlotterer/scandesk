---

description: "Task list for putting storage and AI classification behind provider interfaces"
---

# Tasks: Provider Interfaces

**Input**: Design documents from `/specs/003-provider-interfaces/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/](contracts/), [quickstart.md](quickstart.md)

**Tests**: Included. The spec requires them (FR-013 to FR-017) and so does constitution
Principle V.

**Organization**: One phase per user story. The stories are implemented in the order the
plan gives ("Implementation Order"), which puts US2 before US1 because the classifier is the
smaller change and removes the patching that would get in the way of the storage work.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel with other [P] tasks in the same phase (different files, no
  dependency on an unfinished task)
- **[Story]**: The user story the task belongs to
- Paths are relative to the repository root
- `data-model.md` means `specs/003-provider-interfaces/data-model.md`; fields are cited as
  `Entity.field`
- `R1` to `R16` are the decisions in `research.md`

## Rules for every task

- `python -m pytest -q` passes after each task. The count before this feature is **19 passed**.
- No `assert` line in `tests/test_scandesk.py`, `tests/test_reanalyze.py`,
  `tests/test_drive_consistency.py`, or `tests/test_oauth_callback.py` is edited (FR-013).
- Every sentence a user or API client sees is moved, not retyped (R6, plan Risks).

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: A known starting point and the file the test doubles will live in.

- [X] T001 Run `python -m pytest -q` and confirm 19 passed; this is the baseline for FR-013 and `quickstart.md` step 1
- [X] T002 Create `tests/fakes.py` and move `FakeGoogleDriveService` into it unchanged from `tests/conftest.py`; `tests/conftest.py` imports it from there and keeps `make_pdf_bytes` and the `isolated_drive_app` fixture

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Pin today's wording before any of it is moved, and add the one shared helper.

**⚠️ CRITICAL**: Finish this phase before starting any user story.

- [X] T003 [P] Write `tests/test_provider_messages.py` pinning the user-facing sentences that will move (plan Risks, row 1): the stored `ai_reasoning` when no API key is set, the 400 `detail` of re-analyze without a key, the 502 `detail` prefix when classification fails on re-analyze, the `drive_path` format of a filed and a review scan, the 400 `detail` of `/api/drive/sync` and `/api/drive/folders` when disconnected, and the 400 `detail` of an upload while disconnected. These must pass now and after every later task
- [X] T004 [P] Add `unique_name(desired, existing_names)` to `app/file_ops.py` per R4: returns `desired` when it is free, otherwise the next free `_2`, `_3` name, comparing without case; add its tests to `tests/test_file_ops.py`

**Checkpoint**: suite passes; no behavior has changed.

---

## Phase 3: User Story 2 - The filing workflow does not know which AI service it uses (Priority: P1)

**Goal**: The workflow asks "a classifier" and gets a vendor-neutral result; everything about
Gemini is in `app/gemini_service.py`.

**Independent Test**: The suite passes with `StubClassifier` supplying results, and
`app/processor.py` contains no reference to Gemini.

### Tests for User Story 2

- [X] T005 [P] [US2] Write `tests/test_classifier.py` covering each rule in `contracts/classifier.md` "Normalization": folder exact match, containment match, `Personal` fallback, last-folder fallback, the confidence cap (data-model.md `Classification.confidence`), date (`Classification.document_date`), tags (`Classification.tags`), and tax year (`Classification.tax_year`). Confirm it fails because `app/classifier.py` does not exist

### Implementation for User Story 2

- [X] T006 [US2] Create `app/classifier.py`: move the model from `app/gemini_service.py` as `Classification` with the same fields, defaults, limits, and field descriptions (data-model.md `Classification`); add the frozen dataclass `ClassificationRequest` (data-model.md `ClassificationRequest`); declare the `Classifier` protocol with the attributes and two operations in `contracts/classifier.md`; move the four normalization rules into `normalize_classification(result, folders, confidence_threshold)` (R8)
- [X] T007 [US2] In `app/gemini_service.py`, replace `analyze_document_with_gemini` with class `GeminiClassifier` constructed with the config getter (R7): `name`, `display_name`, `not_configured_note`, `not_configured_detail` carrying today's two sentences exactly, `is_configured()`, and `classify(request)` holding only the prompt, the call, the size limit, and parsing. It reads `gemini_api_key` and `gemini_model` itself and does no normalization. Remove `GeminiClassification`
- [X] T008 [US2] Add `StubClassifier` to `tests/fakes.py` (returns a prepared `Classification` or raises a prepared error; `is_configured()` follows a `configured` flag; same four attributes as Gemini's so messages match) and a `classifier_returns(result)` context manager in `tests/conftest.py` that sets the stub's next result (R9)
- [X] T009 [US2] Change `ScanProcessor` in `app/processor.py` to take a classifier in its constructor: build a `ClassificationRequest`, call `classify`, then `normalize_classification`; use `is_configured()` in place of every `cfg.effective_api_key()` check; take the "not configured" reason from `not_configured_note`. Remove the import of `app.gemini_service`. Auto-file conditions are unchanged (constitution Principle II)
- [X] T010 [US2] In `app/main.py`, build the classifier in `AppState` and pass it to `ScanProcessor`; in the re-analyze route use `classifier.is_configured()`, `not_configured_detail`, and "`display_name` analysis failed: …" per `contracts/classifier.md` "Workflow behavior". Update the `isolated_drive_app` fixture in `tests/conftest.py` to build the processor with the stub
- [X] T011 [US2] In `tests/test_scandesk.py`, `tests/test_reanalyze.py`, and `tests/test_drive_consistency.py`, change only the import (`Classification` from `app.classifier`) and each `with patch("app.processor.analyze_document_with_gemini", …)` line to `with classifier_returns(…)`. No `assert` line changes

**Checkpoint**: 19 earlier tests pass with assertions unchanged, plus T003 to T005.

---

## Phase 4: User Story 1 - The filing workflow does not know which storage service it uses (Priority: P1) 🎯 MVP

**Goal**: The workflow, the polling loop, and the routes reach storage only through
`StorageProvider`; everything about Google Drive is in `app/gdrive_service.py`.

**Independent Test**: The suite passes with `FakeStorage` supplied through the interface, and
the import check in `tests/test_provider_boundaries.py` passes.

### Tests for User Story 1

- [X] T012 [P] [US1] Write `tests/test_provider_boundaries.py` (FR-017, `quickstart.md` step 2): parse every module under `app/` and fail if a Google or Gemini library (`google`, `googleapiclient`, `google_auth_oauthlib`) is imported outside `app/gdrive_service.py` and `app/gemini_service.py`, or if either of those modules is imported outside `app/providers.py`. Confirm it fails today
- [X] T013 [P] [US1] Add to `tests/test_drive_consistency.py` new tests (no existing line changed) for `contracts/api-changes.md` "Scan routes when the file is gone": with a filed scan whose file is removed from the fake and from the preview cache, `GET /api/scans/{id}/file`, a renaming `PATCH`, `approve` of a review scan, and `reanalyze` each return 404. Confirm they fail today

### Implementation for User Story 1

- [X] T014 [US1] In `app/storage.py`, add the frozen dataclasses `StoredFile` (data-model.md `StoredFile.id`, `.name`, `.parent_id`, `.mime_type`, `.size`, `.modified_at`, `.web_url`) and `StoredFolder`, and declare the `StorageProvider` protocol with the three attributes and ten required operations of `contracts/storage-provider.md`, including the `capabilities` frozen set (R13)
- [X] T015 [US1] In `app/gdrive_service.py`, rename the class to `GoogleDriveStorage` and its operations to the contract's names (R14): `list_folders` returns `StoredFolder`; `resolve_folder_path` replaces `ensure_folder_path`; `list_files(folder_id)` replaces `list_inbox_files` and no longer filters by type or reads settings; `download_file`; `move_file(file_id, name, folder_id)` and `upload_file(name, data, mime_type, folder_id)` return `StoredFile`, no longer sanitize, and build the suffix with `unique_name`; `web_url` is always filled, with the fallback address moved here from the workflow (R3); `download_file` and `move_file` raise `StorageFileNotFoundError` on HTTP 404 (R11); a folder ID of `""` means the top. Add `name`, `display_name`, `capabilities`, `account_label()`, and `connection_details()` (today's `get_status`). Remove `ensure_archive_structure`
- [X] T016 [US1] In `tests/fakes.py`, rename the fake to `FakeStorage` and give it exactly the contract's operations with the same behavior as T015, keeping its `files`, `folders`, `connected`, `fail_trash`, and `drop_into_inbox` members and the dictionary keys existing assertions read (R9). A missing file raises `StorageFileNotFoundError`. Keep the connection methods the route tests use
- [X] T017 [US1] In `app/processor.py`: rename `drive` to `storage`; add `ensure_archive_structure()` built from `resolve_folder_path` and `ensure_folder` with the same number of storage calls (R2); filter `list_files` results to supported types in the workflow; read `StoredFile` fields in place of Google's key names; sanitize names before calling storage (R4); compose the displayed path and every message that names the provider from `storage.display_name` so the text is byte-for-byte the same (R6). Remove the import of `app.gdrive_service`
- [X] T018 [P] [US1] In `app/watcher.py`, use `processor.storage`, and take the provider's name in log lines from `display_name`
- [X] T019 [US1] In `app/gdrive_service.py`, add `build_connection_router(get_storage, get_config, get_watcher, ensure_structure)` returning an `APIRouter` with the seven connection routes moved unchanged from `app/main.py`, with their two request models (R5). The router reads the current storage object through the getter on every request
- [X] T020 [US1] Create `app/providers.py`: `build_storage(name)`, `build_classifier(name, config_getter)`, and `build_connection_router(name, …)`, each a plain `if` per known name, raising `UnknownProviderError` that names the setting, the value, and the available values (R12, data-model.md "Errors"). This is the only module that imports `app.gdrive_service` or `app.gemini_service`
- [X] T021 [US1] In `app/main.py`: build storage, classifier, and the connection router through `app/providers.py`; rename `AppState.drive` to `storage`; remove the seven connection routes and their request models; make `/api/drive/folders`, `/api/drive/sync`, and every scan and settings route use the neutral operations and take the provider's name in messages from `display_name`; map an empty or `root` `parent_id` to `""`. Remove the import of `app.gdrive_service`. Update the fixture in `tests/conftest.py` to set `state.storage`

**Checkpoint**: 19 earlier tests pass with assertions unchanged; T012 and T013 pass; `app/processor.py`, `app/watcher.py`, and `app/main.py` import no provider module.

---

## Phase 5: User Story 3 - A written-down, runnable definition of what a storage provider must do (Priority: P2)

**Goal**: One set of checks states how every storage operation must behave, and runs against
any provider.

**Independent Test**: `python -m pytest -q tests/test_storage_contract.py` passes against
`FakeStorage`; breaking one behavior in the fake makes a check fail.

- [X] T022 [US3] Add `STORAGE_FACTORIES` to `tests/fakes.py` (a list of named factories, each returning a connected provider and a way to disconnect it) and write `tests/test_storage_contract.py` with a `storage` fixture parametrized over it (R10). One check or more per row of `contracts/storage-provider.md` "What the contract checks cover", written only with interface operations
- [X] T023 [US3] Add to `tests/test_storage_contract.py` a conformance test comparing each implementation's public method names and signatures with the `StorageProvider` protocol (R1), run for `FakeStorage` and `GoogleDriveStorage`; add the same for `Classifier` against `StubClassifier` and `GeminiClassifier` in `tests/test_classifier.py`
- [X] T024 [US3] Fix whatever T022 and T023 show `FakeStorage` in `tests/fakes.py` gets wrong (FR-015)
- [X] T025 [P] [US3] Write `tests/test_gdrive_provider.py` against a stub Google client injected into `GoogleDriveStorage` (R10, FR-016): the move request adds and removes parents and uploads nothing; the collision query excludes the file itself; quotes and backslashes are escaped in queries; a missing connection raises `StorageNotConnectedError`; HTTP 404 from download and move raises `StorageFileNotFoundError`; trash returns normally on 404; `web_url` is filled when Google returns no link
- [X] T026 [US3] Prove the checks catch a break (`quickstart.md` step 3): temporarily make `upload_file` in `tests/fakes.py` skip the collision suffix, confirm a contract check fails, and restore it

**Checkpoint**: every operation in the contract is exercised by at least one check (SC-005).

---

## Phase 6: User Story 4 - An installation records which providers it uses (Priority: P2)

**Goal**: Settings and the health check name the storage and AI providers; an unknown name
stops startup.

**Independent Test**: `python -m pytest -q tests/test_provider_settings.py` passes.

- [X] T027 [P] [US4] Write `tests/test_provider_settings.py` per `quickstart.md` step 4: a `config.json` written before this feature gains both keys and every other key and value in it is untouched; a malformed `config.json` still falls back to defaults; `GET /api/health` and `GET /api/settings` report both; `PUT /api/settings` sending either key does not change the stored value; a valid config naming an unknown provider raises `UnknownProviderError` whose message names the value and the available ones. Confirm it fails
- [X] T028 [US4] In `app/config.py`, add `storage_provider` and `ai_provider` to `AppConfig` (data-model.md `Settings.storage_provider`, `Settings.ai_provider`); make `load_config` add a missing key to the parsed JSON of an existing file and write that back without going through `save_config` (data-model.md "Upgrade", plan Risks row 4)
- [X] T029 [US4] In `app/main.py`: pass the two settings to `app/providers.py` when building `AppState`; add `storage_provider` and `ai_provider` to `GET /api/health` (keeping the `storage` key) and `GET /api/settings`; carry the current values forward in `PUT /api/settings` (`contracts/api-changes.md`)

**Checkpoint**: an existing data directory starts with no manual step (FR-011).

---

## Phase 7: User Story 5 - A short guide to adding a provider (Priority: P3)

**Goal**: One document explains both interfaces and how to tell a new provider is correct.

**Independent Test**: A reader can name, from `CONTRIBUTING.md` alone, the operations a
storage provider must offer and the command that checks one.

- [X] T030 [P] [US5] Write `CONTRIBUTING.md` (R15): setup and running the tests; every required operation of both interfaces with a one-line description; where the Google Drive and Gemini implementations live; the storage checks and how to add a provider to `STORAGE_FACTORIES`; the optional-capability mechanism; a plain statement that the interfaces are internal and may change, and that there is no way to load a provider without changing ScanDesk's code
- [X] T031 [US5] In `README.md`, link to `CONTRIBUTING.md` and add a line on the two settings

---

## Phase 8: Polish & Cross-Cutting Concerns

- [X] T032 Amend `.specify/memory/constitution.md` as the plan's "Constitution follow-up" lists (PATCH): remove the Transition note under Governance; add `providers`, `classifier`, and `storage` to the module-boundaries list; update the version line and sync report
- [X] T033 [P] Confirm the "Gate" note in `specs/002-close-baseline-gaps/tasks.md` matches the names this feature produced (R16) and correct it if not
- [X] T034 Run every step of `quickstart.md` that can run offline, including the two "prove it catches a break" steps, and `git diff` the four earlier test files to confirm no `assert` line changed

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: none.
- **Foundational (Phase 2)**: after Setup. Blocks every story.
- **US2 (Phase 3)**: after Foundational.
- **US1 (Phase 4)**: after US2. US1 does not need US2 in principle, but both rewrite
  `app/processor.py`, `app/main.py`, and `tests/conftest.py`, and the plan orders them this way.
- **US3 (Phase 5)**: after US1 (it checks the interface US1 declares).
- **US4 (Phase 6)**: after US1 (it wires settings into `app/providers.py`).
- **US5 (Phase 7)**: after US3 and US4, so the guide describes what exists.
- **Polish (Phase 8)**: last.

### Within Each Story

- Tests are written first and seen to fail.
- Interface before implementation; implementation and fake in the same change (Principle V).

### Parallel Opportunities

- T003 and T004.
- T012 and T013 with each other; T018 alongside T017.
- US3 and US4 can be done in parallel once US1 is complete; within them T025 and T027 are
  independent of everything else in their phases.
- T030 and T033.

## Parallel Example: after User Story 1

```text
Task: "Write tests/test_storage_contract.py against STORAGE_FACTORIES"      (US3, T022)
Task: "Write tests/test_gdrive_provider.py against a stub Google client"    (US3, T025)
Task: "Write tests/test_provider_settings.py"                               (US4, T027)
```

## Implementation Strategy

### MVP (US2 + US1)

Phases 1 to 4 deliver the separation itself: the workflow names neither provider, the import
check enforces it, and the household sees no difference apart from the 404 in FR-009. Stop
there and the product is shippable.

### Incremental Delivery

1. Phases 1 to 3: the classifier is separated. Shippable.
2. Phase 4: storage is separated. Shippable; this is the MVP.
3. Phase 5: the storage checks. Makes feature 002 Part B and feature 004 safe to build.
4. Phase 6: providers recorded.
5. Phases 7 and 8: guide, constitution, final verification.

## Notes

- Feature 002 Part B (T016 onward) and feature 004 both add storage operations. Each is added
  to the protocol, the Google provider, the fake, and the contract checks in one change.
- Commit after each phase.

# Implementation Plan: Provider Interfaces

**Branch**: `003-provider-interfaces` (spec directory only; no branch was created) | **Date**: 2026-12-05 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/003-provider-interfaces/spec.md`

## Summary

Put storage and AI classification behind two internal interfaces, with Google Drive and
Gemini as the first implementation of each, and change nothing the household sees.

The approach, from [research.md](research.md):

- `StorageProvider` (ten operations) in `app/storage.py` and `Classifier` (two operations)
  in `app/classifier.py`, declared as protocols.
- The workflow receives both through its constructor. `app/providers.py` is the one place
  that reads the two new settings and builds the objects.
- Google's account-connection routes move, unchanged, into a router owned by the Google
  module, so no other module refers to it.
- Normalization of AI results moves out of the Gemini module and is applied to every result.
- One contract test suite states what a storage provider must do. The in-memory fake passes
  it. An import check keeps provider libraries inside the two provider modules.

There is one observable difference, accepted by the owner: a file that has gone from storage
is reported as 404 where the code returned 502. See Complexity Tracking.

## Technical Context

**Language/Version**: Python 3.12

**Primary Dependencies**: FastAPI, Uvicorn, Pydantic v2, google-api-python-client,
google-auth-oauthlib, google-genai, pypdf. No dependency is added.

**Storage**: SQLite with FTS5 (`scandesk.db`) and `config.json` in the data directory. No
schema change. Two keys are added to `config.json`.

**Testing**: pytest with FastAPI TestClient, an in-memory storage fake, and a stub
classifier. Dependencies in `requirements-dev.txt`.

**Target Platform**: Linux container (Docker Compose) on a home server

**Project Type**: Web service with a static frontend. The frontend is not touched.

**Performance Goals**: No change. The refactor adds no network calls: the archive structure
is built with the same number of storage requests as today.

**Constraints**: No behavior change apart from the one in Complexity Tracking. Existing data
directories work without a manual step. Existing stored names, setting names, and web
addresses are not renamed. Existing test assertions are not edited.

**Scale/Scope**: One household. About 2,200 lines of Python across ten modules; this
feature changes eight of them, adds two, and adds six test modules.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

Checked against constitution v2.0.1.

| Principle | Check | Result |
|-----------|-------|--------|
| I. The storage provider is the only document store | No file is persisted on the server. `move_file` is defined as an in-place change that never uploads. The no-overwrite rule and recoverable delete are part of the storage contract and have contract checks. Sanitizing is done once by the workflow. | Pass |
| II. Uncertain scans go to a human | The auto-file conditions are unchanged. Normalization now runs on every provider's result, outside provider code. A failed or unconfigured classifier still sends the scan to review with the reason recorded. | Pass |
| III. One container, one household, no build step | No new process, dependency, or frontend tooling. One storage provider and one AI provider at runtime. | Pass |
| IV. Secrets stay local and masked | Token and credential files, their permissions, and key masking are unchanged. The connection routes keep the escaping added in feature 002. The new settings are not secrets. | Pass |
| V. Tests run offline against fakes | The fake moves to `tests/fakes.py` and changes in the same change as the interface. It passes the new contract tests. The Google provider gets offline tests against a stub client. No schema change; the config upgrade has a test that loads a file from before the change. | Pass |
| VI. Providers sit behind interfaces | This feature implements the principle. No plugin loader, no registry, no second provider. Optional abilities have a defined mechanism. | Pass |
| Configuration: invalid config falls back to defaults; an unknown provider stops startup | Unreadable or malformed config still falls back. A valid config naming an unknown provider stops startup, as v2.0.1 states. | Pass |
| Error mapping: 404 for a missing file | The code now follows it. | Pass (was a deviation) |
| Naming: new names are neutral, old names are kept | `storage_provider`, `ai_provider`, `StoredFile`, `storage` attributes. No existing name is renamed. | Pass |
| Docs: README updated in the same change | README gains the link to `CONTRIBUTING.md` and a line on the two settings. | Pass |

**Post-design re-check (after Phase 1)**: unchanged. The design adds routes to a provider
module (research R5). The constitution says `main` holds only routes; it does not say only
`main` may hold them, and Principle VI allows provider-specific routes. No violation.

**Constitution follow-up when this feature is implemented** (a separate commit, PATCH):

1. Remove the Transition note under Governance.
2. Add `providers` (provider selection) and `classifier`/`storage` (interfaces) to the
   module-boundaries list.

## Project Structure

### Documentation (this feature)

```text
specs/003-provider-interfaces/
├── plan.md              # This file
├── research.md          # 16 design decisions
├── data-model.md        # Two settings, five in-memory types, errors
├── quickstart.md        # How to confirm the feature is complete
├── contracts/
│   ├── storage-provider.md   # The ten storage operations and the checks that cover them
│   ├── classifier.md         # The classifier operations and the normalization rules
│   └── api-changes.md        # The three HTTP responses that change
├── checklists/
│   └── requirements.md
└── tasks.md             # Created by /speckit-tasks, not by this command
```

### Source Code (repository root)

```text
app/
├── storage.py           # CHANGED: adds StorageProvider, StoredFile, StoredFolder (errors already here)
├── classifier.py        # NEW: Classifier, Classification, ClassificationRequest, normalize_classification
├── providers.py         # NEW: the one place that builds providers from settings; UnknownProviderError
├── gdrive_service.py    # CHANGED: GoogleDriveStorage implements StorageProvider; owns the connection router
├── gemini_service.py    # CHANGED: GeminiClassifier implements Classifier; prompt, call, and parsing only
├── processor.py         # CHANGED: takes storage and classifier; owns ensure_archive_structure
├── watcher.py           # CHANGED: one attribute rename
├── main.py              # CHANGED: builds state through providers.py; connection routes removed
├── config.py            # CHANGED: two settings; upgrade of an existing config.json
├── file_ops.py          # CHANGED: adds unique_name
├── database.py          # unchanged
└── static/              # unchanged

tests/
├── fakes.py                     # NEW: FakeStorage, StubClassifier, STORAGE_FACTORIES
├── conftest.py                  # CHANGED: fixture builds the app from the fakes
├── test_storage_contract.py     # NEW: what every storage provider must do
├── test_gdrive_provider.py      # NEW: Google provider against a stub client
├── test_classifier.py           # NEW: normalization rules
├── test_provider_boundaries.py  # NEW: import check
├── test_provider_settings.py    # NEW: recorded providers, upgrade, unknown provider
├── test_scandesk.py             # CHANGED: how the classifier result is supplied; no assertion
├── test_reanalyze.py            # CHANGED: same
├── test_drive_consistency.py    # CHANGED: same
└── test_oauth_callback.py       # unchanged or import only

CONTRIBUTING.md          # NEW: setup, tests, and the provider guide
README.md                # CHANGED: link to the guide
```

**Structure Decision**: the existing single-package layout is kept. Each provider stays in
its existing module, and the two interfaces get one module each. No sub-packages: with one
provider of each kind, a `providers/` package would be structure with nothing in it.

## Implementation Order

Each step leaves the test suite passing. This is guidance for `/speckit-tasks`.

1. **Classifier first (US2)**. It is the smaller change and removes the patching that would
   otherwise get in the way of every later step. Create `app/classifier.py`, move
   normalization, turn the Gemini function into `GeminiClassifier`, give the processor a
   classifier, add `StubClassifier`, and switch the four test files to it.
2. **Storage interface (US1)**. Declare the protocol and the two dataclasses. Rename the
   Google class and its methods to the contract's names, return `StoredFile`, and move the
   archive-structure logic and the type filter into the processor. Move the fake to
   `tests/fakes.py` in the same change. Rename `drive` attributes to `storage`.
3. **Connection router and provider selection (US1, US4)**. Move the seven connection routes
   into `build_connection_router`. Add `app/providers.py` and the two settings. Add the
   import check.
4. **Contract tests (US3)**. Write `tests/test_storage_contract.py` and
   `tests/test_gdrive_provider.py`. Fix whatever the fake gets wrong.
5. **Guide and constitution (US5)**. Write `CONTRIBUTING.md`, update the README, and amend
   the constitution as listed above.

## Risks

| Risk | How it is handled |
|------|-------------------|
| A message changes by a character and a stored value or a client match breaks | Messages are moved, not retyped. The existing tests match two of them; add assertions for the rest before moving them. |
| Normalization now applies to results the tests prepare | Checked in research R8: the prepared results are already in normalized form. Run the suite before and after step 1. |
| The connection router loses access to the fake in tests | The router takes a getter for the current storage object, not the object. `tests/test_oauth_callback.py` covers it. |
| `load_config` rewriting `config.json` damages a hand-edited file | It adds the two keys to the parsed JSON and writes that back. It does not go through `save_config`, which also cleans the folder list. |
| Feature 002 Part B refers to names that changed | Three details are noted in 002's tasks.md under "Gate" (research R16). |

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| One observable change in a refactoring feature: a missing file returns 404 where it returned 502 (accepted by the owner on 2026-12-07; recorded in spec FR-009) | FR-006 requires one neutral way to report a missing file. Once providers raise the neutral error, the handler added in feature 002 answers 404. | Catching the neutral error and turning it back into 502: that would add code to preserve behavior that contradicts the documented error mapping. |

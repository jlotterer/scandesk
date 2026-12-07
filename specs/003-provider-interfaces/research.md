# Research: Provider Interfaces

**Feature**: 003-provider-interfaces | **Date**: 2026-12-05

Each entry records a design decision, why it was made, and what was rejected. Nothing in the
Technical Context needed outside research; every question was answered from the existing code.

## R1. How the interfaces are declared

- **Decision**: `typing.Protocol` classes: `StorageProvider` in `app/storage.py` and
  `Classifier` in `app/classifier.py`. A conformance test compares each implementation's
  method names and signatures with the protocol.
- **Rationale**: the in-memory fake lives in `tests/` and should not have to inherit from
  application code to count as a provider. A protocol plus a signature test gives the same
  safety as an abstract base class.
- **Alternatives considered**: abstract base classes (fail at construction when a method is
  missing, but force inheritance and invite shared behavior to creep into the base); no
  declaration at all, only the contract tests (nothing for a reader or a type checker to
  look at).

## R2. Size of the storage interface

- **Decision**: ten required operations built from primitives. Two things the Google class
  does today move out of the provider and into the workflow:
  - building the archive structure (archive root, review folder, one folder per rule) becomes
    `ScanProcessor.ensure_archive_structure()`, written with `resolve_folder_path` and
    `ensure_folder`;
  - filtering the inbox listing to supported file types is done by the workflow on the result
    of `list_files`.
- **Rationale**: neither needs anything from Google. Left in the provider, every new provider
  would have to reimplement them, and they would read `drive_…` settings from inside the
  provider. A smaller interface is a smaller job for the next provider (SC-004).
- **Alternatives considered**: keeping today's eleven public methods as the interface
  unchanged (least work now, but it carries `AppConfig` into the provider and duplicates
  workflow logic per provider).

## R3. What storage operations return

- **Decision**: two small frozen dataclasses, `StoredFile` and `StoredFolder`, defined in
  `app/storage.py`. The fallback web address (`https://drive.google.com/file/d/…`) moves from
  the workflow into the Google provider, which always fills `web_url`.
- **Rationale**: today the workflow reads Google's own key names (`webViewLink`, `mimeType`,
  `modifiedTime`) from plain dictionaries and builds a Google address itself. Those are the
  references US1 says must go.
- **Alternatives considered**: dictionaries with neutral keys (no help from a type checker,
  and a typo fails silently); Pydantic models (validation is not needed for values the
  application creates itself).

## R4. Who sanitizes names and who avoids collisions

- **Decision**: the workflow sanitizes a filename before calling storage. The provider
  guarantees no overwrite: if the name is taken in the target folder it stores the file under
  the next free `_2`, `_3` name and returns the name it used. The suffix rule is one shared
  helper, `unique_name(desired, existing_names)` in `app/file_ops.py`, used by every provider.
- **Rationale**: sanitizing needs no storage access, so doing it once treats every provider
  alike. Finding a free name needs a listing, which each provider does in its own cheapest
  way, but the naming rule itself must not differ between providers.
- **Alternatives considered**: all of it in the provider (today's arrangement; each provider
  repeats the sanitizing call); all of it in the workflow using `list_files` (costlier for
  Google, which can ask for names only).

## R5. Where the account-connection routes live

- **Decision**: the seven connection routes (`/api/drive/status`, `/credentials`,
  `/credentials/upload`, `/auth/start`, `/auth/finish`, `/callback`, `/disconnect`) move
  unchanged into an `APIRouter` built by `build_connection_router(...)` in
  `app/gdrive_service.py`. `app/main.py` includes whatever router the provider selection
  returns. `/api/drive/folders` and `/api/drive/sync` are workflow routes; they stay in
  `main.py` and use the neutral interface. No address or response changes.
- **Rationale**: the spec leaves connecting an account specific to Google. If the routes
  stayed in `main.py`, `main.py` would keep calling Google-only methods and FR-003 ("everything
  specific to Google Drive in one unit") would not hold. The router reads the current storage
  object through a getter, so the tests that swap in the fake keep working.
- **Alternatives considered**: a neutral "account connection" protocol (the spec rules it
  out, and one provider is not enough to know its shape); leaving the routes in `main.py`
  calling methods outside the protocol (works, but leaves Google-specific code in the route
  module and makes the import check weaker).
- **Constitution note**: the workflow section says `main` holds HTTP routes only. It does not
  say only `main` may hold routes, and Principle VI allows provider-specific routes. No
  deviation.

## R6. Messages that name a provider

- **Decision**: each provider carries its own user-facing wording: `display_name` on both
  interfaces, and on the classifier the two existing "not configured" sentences. The workflow
  composes messages from those. Every sentence a user or API client sees stays byte-for-byte
  the same.
- **Rationale**: the workflow currently contains strings such as "Gemini API key not
  configured yet…" and "Google Drive / Scans Archive / …". They must leave the workflow
  (US1, US2) without changing (FR-009), because some are stored on scan records and one is
  matched by a test.
- **Alternatives considered**: rewording them neutrally (a visible change, ruled out by
  SC-001).
- **Not covered**: text in `app/static/` still says Google Drive and Gemini. The spec keeps
  the screens provider-specific.

## R7. Shape of the classifier interface

- **Decision**: `Classifier.classify(request) -> Classification`, with a
  `ClassificationRequest` holding the bytes, MIME type, extracted text, folder rules, filename
  pattern, and whether a transcription is wanted. `Classifier.is_configured()` replaces the
  workflow's direct check of the API key. The Gemini classifier is constructed with the
  config getter and reads its own `gemini_api_key` and `gemini_model` settings.
- **Rationale**: the workflow should pass what any classifier needs and nothing else.
  Passing the whole `AppConfig` would hand a future provider Gemini's settings.
- **Alternatives considered**: keeping the function signature `(bytes, mime, text, cfg)`
  (simplest, but the provider then decides what "the folder list" means by reading config).

## R8. Where normalization happens

- **Decision**: `normalize_classification(result, folders, confidence_threshold)` in
  `app/classifier.py`, called by the workflow on every result. It holds the four baseline
  rules unchanged: folder matching with the confidence cap, date cleanup, tag cleanup (at most
  eight), and the tax-year range. The Gemini module keeps only the prompt, the call, and
  parsing.
- **Rationale**: FR-005 and constitution Principle II ("AI output MUST be validated and
  normalized before it is stored or used").
- **Risk checked**: the existing tests replace the whole Gemini function, so today their
  prepared results skip normalization. After this change the stub's results pass through it.
  All prepared results in the four test files use exact folder names, valid dates, lowercase
  tags, and in-range years, so normalization leaves them as they are. The implementation must
  confirm this by running the suite before and after.

## R9. How tests supply the doubles

- **Decision**: `tests/fakes.py` holds `FakeStorage` (renamed from `FakeGoogleDriveService`)
  and a new `StubClassifier`. The `isolated_drive_app` fixture keeps its name and its
  `(client, fake_drive, cfg)` result, and the fake keeps its `files`, `folders`, `connected`,
  `fail_trash`, and `drop_into_inbox` members, because existing assertions read them. Tests
  stop patching `app.processor.analyze_document_with_gemini`; a small helper in
  `tests/conftest.py` sets the stub's next result instead.
- **Rationale**: FR-013 allows changing how a double is supplied but not the assertions.
- **Alternatives considered**: keeping `analyze_document_with_gemini` as a patchable function
  (would force the workflow to keep importing the Gemini module).

## R10. How one set of checks runs against any storage provider

- **Decision**: `tests/test_storage_contract.py` takes a `storage` fixture parametrized over
  a list of factories, `STORAGE_FACTORIES`, in `tests/fakes.py`. Adding a provider to the
  checks means adding one factory to that list. The checks use only the interface: they put
  files in place with `upload_file` and observe with `list_files` and `download_file`.
- **Rationale**: SC-006 and US3 scenario 3 ("pointed at any provider by changing one thing").
  Using only interface operations means the checks need no knowledge of a provider's insides.
- **Alternatives considered**: a base test class each provider subclasses (works, but spreads
  the list of providers across files).
- **Google provider**: it cannot run the contract checks offline, because they need a working
  store. Its own tests (`tests/test_gdrive_provider.py`) inject a stub client and check what
  the fake cannot show: the in-place move request (parents added and removed, no upload), the
  collision query, query escaping, and the mapping of "not connected" and HTTP 404 to the
  neutral errors. Following result pages is added with its test by feature 002 (T016, T017).

## R11. Reporting a missing file

- **Decision**: both providers raise `StorageFileNotFoundError` from `download_file` and
  `move_file` when the file does not exist. `trash_file` keeps returning normally for a file
  that is already gone (feature 002, US3).
- **Rationale**: FR-006.
- **Consequence, the one observable difference in this feature**: today, previewing or editing
  a scan whose file was deleted in Google Drive returns **502**, because Google's own error
  type falls into the general handler. After this change it returns **404**, through the
  handler feature 002 registered in T004. This matches the error mapping in the constitution
  and in the baseline contract ("404 for a missing scan or file"), which the code did not
  follow. The owner accepted this on 2026-12-07, and the spec records it in FR-009 and SC-001.

## R12. Recording and choosing providers

- **Decision**: two new settings, `storage_provider` (default `google_drive`) and
  `ai_provider` (default `gemini`). `load_config` adds them to an existing `config.json` that
  lacks them, changing nothing else in the file. `app/providers.py` is the only place that
  turns the two names into objects, with a plain `if` per known name, and raises
  `UnknownProviderError` naming the bad value and the available ones. `GET /api/settings` and
  `GET /api/health` report both. `PUT /api/settings` does not accept them and carries the
  current values forward.
- **Rationale**: FR-008, FR-018 to FR-020. A plain `if` is not a registry (Principle VI).
- **Health check naming**: `/api/health` already returns `"storage": "google_drive"`. That key
  is kept, and `storage_provider` and `ai_provider` are added.
- **Config fallback**: the constitution said invalid or unreadable config falls back to
  defaults, and the spec says an unknown provider name stops startup. Constitution v2.0.1
  (2026-12-07) now states the exception. The two cases are kept apart like this: a
  `config.json` that cannot be read or fails validation still falls back to defaults, as
  today; a `config.json` that is valid and names a provider this version lacks stops startup.
  Falling back there would silently point a different provider at the user's data.

## R13. Optional abilities

- **Decision**: every provider has a `capabilities` attribute, a frozen set of names. An
  operation that not every service can offer is declared in the protocol, documented as
  optional, and tied to one capability name; the workflow checks the set before calling it.
  This feature defines the mechanism and no capability names, because every baseline
  operation is required.
- **Rationale**: FR-007 and Principle VI. Feature 002 adds the first optional operations
  (the change feed and folder rename) and their names.
- **Alternatives considered**: `hasattr` checks (silent when a method is misspelled);
  raising `NotImplementedError` (discovered only when the call fails).

## R14. Names

- **Decision**: classes become `GoogleDriveStorage` and `GeminiClassifier`; their modules keep
  the names `app/gdrive_service.py` and `app/gemini_service.py`. `AppState.drive` and
  `ScanProcessor.drive` become `storage`. Stored columns (`drive_file_id`, `drive_folder_id`,
  `drive_web_url`, `drive_path`), settings (`drive_…`, `gemini_…`), database helpers named after those
  columns, and web addresses are not renamed (FR-012).
- **Rationale**: the constitution's naming rule: new names are neutral, existing ones are not
  renamed piecemeal. Feature 002's tasks already refer to both module paths.

## R15. Where the contributor guide goes

- **Decision**: `CONTRIBUTING.md` at the repository root, with a short setup-and-test section
  and the provider guide, linked from `README.md`.
- **Rationale**: `.gitignore` now excludes everything under `docs/` except the screenshots, so
  a guide under `docs/` would not be published. A root `CONTRIBUTING.md` is also where
  hosting sites and new contributors look first.
- **Alternatives considered**: `docs/providers.md` with another `.gitignore` exception.

## R16. Effect on feature 002, Part B

The names 002 assumed under "Gate" are all confirmed: `StorageProvider` in `app/storage.py`,
the Google implementation in `app/gdrive_service.py`, `FakeStorage` in `tests/fakes.py`,
`tests/test_storage_contract.py`, `Classifier` and `Classification` in `app/classifier.py`,
and the Gemini implementation in `app/gemini_service.py`.

Three details differ from what some Part B tasks say, and are noted in 002's tasks.md:

| 002 task | Says | After 003 |
|----------|------|-----------|
| T016, T017 | `GoogleDriveService`, `list_inbox_files` | `GoogleDriveStorage`, `list_files` |
| T034 | `ensure_archive_structure`, reached through `StorageProvider` | `ScanProcessor.ensure_archive_structure()` in `app/processor.py` |
| any task reading file metadata | dictionaries with Google keys | `StoredFile` fields |

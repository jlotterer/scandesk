# ScanDesk Constitution

## Core Principles

### I. The User's Storage Provider Is the Only Document Store

Scanned documents live in the user's own cloud storage and nowhere else. Google Drive is the
storage provider today.

- The server MUST NOT persist scan files. The data directory holds only the search index,
  settings, provider credentials and tokens, and small state files.
- Document bytes MAY be held in a preview cache only if that cache is outside the data
  directory, is size-capped, evicts oldest-first, and can be deleted at any time without
  losing information.
- Renaming and refiling MUST be done by changing the existing stored file in place. A file
  MUST NOT be re-uploaded to move it.
- Filenames written to storage MUST be sanitized and MUST NOT overwrite an existing file in
  the target folder; collisions get a numeric suffix (`_2`, `_3`, ...).
- Deleting a scan MUST use the provider's recoverable delete (Trash or equivalent) where one
  exists, never a permanent delete.
- The index MUST NOT be changed in a way the stored file does not match. An operation that
  cannot reach storage is refused, not half-applied.
- Something observed in storage (a file renamed, moved, or deleted there) MUST NOT cause a
  scan record to be deleted. The record is updated or marked.

Rationale: the product promise is "no scan files stored on your server". The index is
metadata; the documents are the user's irreplaceable records and stay under their own
account's control and recovery tools. An index that disagrees with storage is worse than no
index.

### II. Uncertain Scans Go to a Human

Automation files a document only when it is confident; everything else waits for review.

- A scan MUST be auto-filed only when all of these hold: auto-filing is enabled, an AI
  provider is configured, analysis completed without error, confidence is at or above the
  configured threshold, and nothing has flagged the scan for attention (for example as a
  duplicate). Otherwise it MUST be placed in the review folder with status `needs_review`.
- The destination folder MUST be one of the user's configured folders. If the AI returns a
  folder that is not an exact match, confidence MUST be capped below the threshold so the
  scan is reviewed.
- A failed or unavailable analysis MUST NOT lose or block a scan. The scan is still indexed,
  moved to the review folder, and the error is recorded on the record.
- AI output MUST be validated and normalized before it is stored or used. Anything the system
  can compute deterministically from validated fields (such as a filename) MUST be computed
  by the system, not taken from the AI.
- The AI's reasoning and confidence MUST be stored and shown so the user can judge the
  suggestion.

Rationale: these are tax, medical, and legal papers. A misfiled document that nobody looked
at is worse than one that waits in a review queue. Computing what can be computed keeps
behavior the same whichever AI provider is in use.

### III. One Container, One Household, No Build Step

ScanDesk is a single self-hosted process for one household.

- The application MUST run as one container with one mounted data volume. It MUST NOT
  require a separate database server, message queue, or worker process.
- Persistence MUST be SQLite (with FTS5 for search) and files in the data directory.
- The web UI MUST be static HTML, CSS, and JavaScript served by the application itself, with
  no frontend framework and no build or bundling step.
- Background work MUST run in-process (threads), and shared state MUST be guarded by locks.
- At runtime the application talks to exactly one storage provider and one AI provider.
  Adding an implementation of either is ordinary feature work. Adding a different kind of
  external service requires a constitution amendment.
- Sign-in is optional and off by default. A password MUST be set before the application is
  exposed beyond a trusted home network, and plain HTTP MUST NOT be exposed to the internet.
- A new runtime dependency MUST be justified in the plan that adds it.

Rationale: the target is a home server that deploys with `docker compose up` and can be
maintained by one person. Every added moving part costs more than it returns at this scale.

### IV. Secrets Stay Local and Masked

- API keys, OAuth client secrets, OAuth tokens, and signing secrets MUST be stored only in
  the data directory or in environment variables, never in the repository. `.env` and
  `data/` MUST remain git-ignored and Docker-ignored.
- The sign-in password MUST come only from the environment. It MUST NOT be written to disk.
- Files holding secrets MUST be written with owner-only permissions where the platform
  allows.
- API responses MUST NOT return a secret in full. Keys and client IDs are returned masked,
  with a boolean indicating presence.
- Secrets MUST NOT be written to logs.
- Text that came from outside the application MUST be escaped before it is placed in HTML.

Rationale: the storage token grants access to all of the user's documents. It is the most
sensitive thing the application holds.

### V. Tests Run Offline Against Fakes

- Tests MUST NOT call a real storage or AI service. Storage is replaced by an in-memory fake;
  the AI is replaced by a stub returning prepared results.
- Tests MUST run with the background watcher disabled and with the data directory and
  database redirected to a temporary path.
- A change to ingest, auto-filing, review, rename/move, search, upload, delete, sync, or
  sign-in behavior MUST be covered by a test exercised through the HTTP API.
- A change to the storage interface MUST update the in-memory fake in the same change.
- The in-memory fake MUST pass the same storage contract tests that describe what any
  storage provider must do. A real provider MUST have offline tests against a stubbed client.
- Schema changes MUST have a test that opens a database created by the previous schema.
- `pytest` MUST pass before a change is merged.

Rationale: the value is in the interaction between storage, the classifier, and the index.
Testing that through the API with fakes catches regressions without credentials, network, or
cost, and the contract tests tell the next contributor exactly what a provider must do.

### VI. Providers Sit Behind Interfaces

- Storage and AI classification MUST each be reached through one interface. Workflow code
  (ingest, filing, review, sync, search, routes for scans and settings) MUST depend on the
  interface, not on a provider's module or SDK.
- A provider's SDK MUST be imported only inside that provider's own module.
- The classification result MUST be a provider-neutral model.
- A capability that not every provider has (for example a change feed) MUST be optional in
  the interface, and the workflow MUST have a path that works without it.
- Connecting an account is provider-specific. Its screens and routes MAY be specific to the
  provider and are not part of the neutral interface.
- These interfaces are internal and MAY change. The project MUST NOT add a plugin loader, a
  provider registry, or a second provider until someone actually needs one.

Rationale: the owner wants to keep the option of other storage and AI services open without
paying for it now. Two small interfaces and a contract test suite keep the option open; a
plugin system would be cost with no user.

## Technology & Deployment Constraints

- **Runtime**: Python 3.12, FastAPI on Uvicorn, Pydantic v2 for all request, settings, and
  AI-output schemas.
- **Storage of the index**: SQLite in WAL mode with an FTS5 index kept in sync by triggers.
  Schema changes MUST be additive and applied automatically at startup so an existing
  database keeps working.
- **Current providers**: Google Drive API v3 via OAuth 2.0 Desktop-app flow with the pasted
  redirect URL; Gemini via `google-genai` with a structured JSON response schema.
- **Supported inputs**: PDF, JPEG, and PNG.
- **Deployment**: Docker Compose, port 8765, container drops privileges to `PUID`/`PGID`,
  and exposes `/api/health` for the container health check.
- **Configuration**: environment variables for deployment-level values (`SCANDESK_*`,
  `GEMINI_API_KEY`, `PUID`, `PGID`, `TZ`); everything the user tunes at runtime is in
  Settings and persisted to `config.json`. Invalid or unreadable config MUST fall back to
  defaults rather than prevent startup. The one exception: a readable, valid config that names
  a storage or AI provider this version does not have MUST stop startup with a message naming
  the unknown provider and the available ones. Falling back there would silently point a
  different provider at the user's documents.
- **Error mapping**: 400 for an unmet precondition (for example storage not connected), 401
  for a missing or invalid session, 404 for a missing scan or file, 422 for a request that
  fails field validation, 429 for too many sign-in attempts, and 502 for a storage or AI
  service failure. Each carries a human-readable `detail`.
- **Naming**: new columns, settings, state keys, and API paths MUST use provider-neutral
  names (`storage_…`, `file_…`, `ai_…`). Existing provider-specific names (`drive_…`,
  `gemini_…`, `/api/drive/…`) are kept as they are until a dedicated migration; they MUST NOT
  be renamed piecemeal.

## Development Workflow & Quality Gates

- **Module boundaries**: `config` (settings), `database` (index and search), `file_ops`
  (pure filename, MIME, and PDF helpers), one module per storage provider, one module per AI
  provider, `processor` (workflow orchestration), `watcher` (polling loop), `auth`
  (sign-in), `main` (HTTP routes only). Routes MUST delegate to the processor or services.
- **Style**: `from __future__ import annotations`, type hints on public functions, a module
  docstring stating the module's purpose, and a named `scandesk.<module>` logger.
- **Dependencies**: runtime dependencies are listed in `requirements.txt`; test-only
  dependencies in `requirements-dev.txt`.
- **Specs**: features are specified, planned, and tasked with Spec Kit under `specs/`. Plans
  MUST include a Constitution Check against the six principles.
- **Docs**: a change that alters setup, settings, or user-visible behavior MUST update
  `README.md` or the relevant file under `docs/` in the same change.
- **Deploy**: `git pull` then `docker compose up -d --build` on the host, as recorded in
  `docs/BUILD.md`.

## Governance

This constitution takes precedence over other project conventions. Where existing code
conflicts with it, the conflict is recorded as a known deviation and fixed or the
constitution is amended; it is not silently ignored.

- **Amendments**: change this file in a commit of its own, with the reason in the commit
  message, and update the version line below. The repository owner approves amendments.
- **Versioning**: semantic. MAJOR for removing or redefining a principle, MINOR for adding a
  principle or section or materially expanding one, PATCH for clarifications and wording.
- **Compliance**: every Spec Kit plan checks the feature against these principles before
  design and again before implementation. A violation MUST be either removed or justified in
  the plan's Complexity Tracking table.
- **Runtime guidance**: day-to-day instructions for coding agents belong in `CLAUDE.md`,
  which MUST NOT contradict this file.
- **Transition**: Principle VI and the contract-test rule in Principle V describe interfaces
  introduced by feature `003-provider-interfaces`. Until that feature is complete, the
  existing `GoogleDriveService` method surface and `analyze_document_with_gemini` function
  are treated as the interfaces, and work that would add methods to either waits for it. This
  note is removed when 003 is done.

**Version**: 2.0.1 | **Ratified**: 2026-12-05 | **Last Amended**: 2026-12-07

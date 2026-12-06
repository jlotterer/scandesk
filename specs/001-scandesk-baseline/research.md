# Research: ScanDesk Baseline

**Date**: 2026-12-05 | **Plan**: [plan.md](plan.md)

This file records the design decisions embodied in the code. Nothing here was open: each
decision was read from the implementation. The **Rationale** lines come from code comments,
docstrings, and the README where they state a reason; where the code is silent the rationale
is marked *(inferred)*. **Alternatives** are the options the code visibly chose against; the
repository keeps no record of what was actually weighed at the time.

There were no `NEEDS CLARIFICATION` items in the Technical Context.

## 1. Documents live only in Google Drive

- **Decision**: Never store scan files on the server. Download bytes into memory to classify
  them, then rename and move the original Drive file.
- **Rationale**: Stated in the README and `docker-compose.yml`: "no Samba shares and no scan
  files stored on your server". The database migration comment in `database.py` ("upgrading
  from local-disk v1 schema") shows an earlier version did store files locally and this was
  changed on purpose.
- **Alternatives**: A local archive with a network share (the v1 design); two-way sync
  between local disk and Drive.

## 2. Polling, not push notifications

- **Decision**: A daemon thread lists the inbox folder every `poll_interval_seconds` (5–600,
  default 15). `trigger_now()` wakes it early after sign-in and after settings are saved.
- **Rationale** *(inferred)*: Drive push notifications need a public HTTPS endpoint, which a
  LAN-only home server does not have. Polling one folder is cheap at this scale.
- **Alternatives**: Drive `changes.watch` webhooks; the Drive Changes API with a saved page
  token.
- **Consequence**: The inbox listing requests one page of 50 files and does not paginate. A
  larger backlog drains over successive polls because processed files leave the inbox.

## 3. Skip files that were modified in the last four seconds

- **Decision**: During background polls, ignore a file whose `modifiedTime` is under 4 seconds
  old. Manual sync does not apply this.
- **Rationale** *(inferred)*: Avoids reading a file ScanSnap Cloud is still writing.
- **Alternatives**: Compare size across two polls; no guard.

## 4. De-duplicate by Drive file ID

- **Decision**: A file is "already processed" if a row has its `drive_file_id`. An in-memory
  set of in-progress IDs, guarded by a lock, stops the poller and a manual sync from handling
  the same file at once.
- **Rationale** *(inferred)*: The Drive file ID survives rename and move, so it is a stable
  key. A SHA-256 of the content is stored but not consulted.
- **Alternatives**: De-duplicate by content hash, which would also catch the same paper
  scanned twice.

## 5. OAuth Desktop-app flow with a pasted redirect URL

- **Decision**: The user supplies their own Google Cloud OAuth client of type "Desktop app".
  The redirect URI is fixed at `http://127.0.0.1:8765/api/drive/callback`. After consenting,
  the user copies the redirected URL from the browser's address bar and pastes it into
  ScanDesk, which extracts `code` and `state`. A bare code is also accepted. If the browser
  happens to be on the server itself, the callback route completes the flow automatically.
- **Rationale**: Docstring on `start_oauth_flow`: "Desktop App flow, works on LAN IPs without
  HTTPS". Google rejects plain-HTTP redirect URIs on non-loopback hosts, and the server is
  reached at a LAN IP.
- **Alternatives**: A "Web application" client (needs HTTPS and a registered domain); the
  device-code flow (Google does not allow the full Drive scope on it); a service account (cannot own files in a
  personal My Drive).

## 6. Full `drive` scope

- **Decision**: Request `https://www.googleapis.com/auth/drive`.
- **Rationale** *(inferred)*: ScanDesk must read and move files that another application
  (ScanSnap Cloud) created. The narrower `drive.file` scope only covers files the app itself
  created or opened.
- **Alternatives**: `drive.file`, which would break inbox ingestion.

## 7. Store folder IDs alongside folder names

- **Decision**: Settings hold both a name or path and an optional Drive folder ID for the
  inbox and the archive. The ID is used when it still points at a live folder; otherwise the
  path is walked from My Drive root, creating segments as needed.
- **Rationale** *(inferred)*: Drive allows several folders with the same name. The ID pins
  the one the user picked in the folder browser; the name keeps a typed setting working and
  recovers if the folder is deleted.
- **Alternatives**: Name only (ambiguous); ID only (cannot be typed, cannot self-heal).

## 8. Gemini with a structured response schema

- **Decision**: Send the file bytes and a prompt in one `generate_content` call with
  `response_mime_type="application/json"`, `response_schema=GeminiClassification`, and
  `temperature=0.1`. Parse the response with the same Pydantic model.
- **Rationale** *(inferred)*: One multimodal call replaces separate OCR, entity extraction,
  and classification steps, and the schema removes free-text parsing.
- **Alternatives**: Local OCR plus a rules engine; a text-only model fed extracted text; a
  separate call per field.

## 9. Use the scanner's OCR first, the model's second

- **Decision**: Extract embedded text with pypdf (first 40 pages). Pass the first 12,000
  characters to Gemini as reference. Only if under 80 characters were found, ask Gemini to
  fill `transcribed_text` and index that.
- **Rationale**: Prompt text: "Embedded OCR text is already available; leave
  `transcribed_text` as an empty string." ScanSnap produces searchable PDFs, so transcribing
  every document would spend output tokens for nothing.
- **Alternatives**: Always transcribe; never transcribe (images and non-searchable PDFs would
  be unsearchable).

## 10. Eighteen-megabyte inline limit

- **Decision**: Attach the file inline only when it is 18 MB or smaller. Above that, classify
  from extracted text alone, or fail if there is none.
- **Rationale**: Code comment: "18 MB safe margin under Gemini's 20 MB inline limit".
- **Alternatives**: The Gemini Files API for large uploads.

## 11. Confidence threshold with a penalty for off-list folders

- **Decision**: Auto-file only when auto-filing is on, a key exists, analysis succeeded, and
  confidence ≥ threshold (default 0.80). The returned folder is matched to the configured
  list case-insensitively, then by substring. If neither matches, fall back to `Personal` (or
  the last folder) and cap confidence at `threshold − 0.15`.
- **Rationale** *(inferred)*: A model that names a folder the user does not have has not
  understood the constraint, so its confidence should not be trusted. The cap guarantees
  review.
- **Alternatives**: Reject the result outright; create the folder the model named.

## 12. A fixed folder list with descriptions

- **Decision**: The user maintains a list of destination folders, each with a description up
  to 400 characters. Both go into the prompt. Eight defaults ship: Taxes, Medical, Receipts,
  Utilities, Banking, Insurance, Legal, Personal.
- **Rationale**: Settings UI text: "Gemini will strictly file documents into one of these...
  Clear descriptions help Gemini file tricky documents with high confidence."
- **Alternatives**: Let the model invent folders; nested folder hierarchies; year subfolders.

## 13. The filename pattern is a prompt hint

- **Decision**: `filename_template` (default `{date}_{vendor}_{title}`) is inserted into the
  prompt. The model writes the filename. The server only sanitizes it. When the model returns
  none, `build_filename_from_metadata` assembles date, vendor, and title in that fixed order
  regardless of the template.
- **Rationale** *(inferred)*: Lets the model abbreviate and tidy vendor names instead of
  mechanically substituting fields.
- **Alternatives**: Server-side template substitution, which would be deterministic and would
  honor a changed pattern in the fallback path.

## 14. A review folder in Drive, not only a status flag

- **Decision**: Scans awaiting review are physically moved to `_NeedsReview` under the archive
  root.
- **Rationale** *(inferred)*: The inbox empties, so "inbox is empty" means "everything was
  seen", and the review queue is visible in Drive itself if ScanDesk is down.
- **Alternatives**: Leave unreviewed files in the inbox and track them only in the index.

## 15. SQLite with an FTS5 external-content index

- **Decision**: One `scans` table. A `scans_fts` FTS5 table with `content='scans'` is kept in
  step by insert, update, and delete triggers. Queries turn each of the first 12 tokens into
  a quoted prefix term, rank by `bm25`, and return a `snippet` from the extracted-text column.
  When FTS finds nothing, a `LIKE` scan over the same columns plus amount runs instead.
- **Rationale** *(inferred)*: Full-text search with ranking and snippets, no extra service
  (Principle III). The `LIKE` fallback catches substrings inside tokens and numbers that the
  tokenizer splits, such as amounts.
- **Alternatives**: `LIKE` only; an external search engine; Drive's own full-text search.

## 16. A fresh SQLite connection per operation behind one lock

- **Decision**: `ScanDatabase` opens a connection for each call inside a process-wide `RLock`,
  with WAL mode and a 30-second busy timeout.
- **Rationale** *(inferred)*: SQLite connections are not shared safely across threads by
  default; the poller thread and request threads both write. One lock is the simplest correct
  option at one-user load.
- **Alternatives**: A connection pool; an async driver; a thread-local connection.

## 17. Additive schema migration at startup

- **Decision**: `_init_schema` runs `CREATE ... IF NOT EXISTS`, then adds any of four Drive
  columns that are missing with `ALTER TABLE`.
- **Rationale**: Code comment: "Safe migration if upgrading from local-disk v1 schema".
- **Alternatives**: A migration tool with versioned scripts.

## 18. Settings in a JSON file, with environment defaults

- **Decision**: `AppConfig` is persisted to `config.json`. Environment variables supply the
  default model and poll interval and a fallback Gemini key. A key saved in the UI overrides
  the environment. An unreadable file yields defaults.
- **Rationale** *(inferred)*: Everything the user tunes is editable in the browser without
  restarting the container, while a key can still be injected through `.env`.
- **Alternatives**: Environment variables only; a settings table in SQLite.

## 19. Serialize every Drive call behind one lock

- **Decision**: Every public `GoogleDriveService` method takes the same `RLock`.
- **Rationale** *(inferred)*: The `googleapiclient` service object and its HTTP transport are
  not thread-safe, and credential refresh mutates shared state.
- **Alternatives**: One service object per thread.
- **Consequence**: A slow download blocks other Drive operations, including status checks.

## 20. Temp-directory preview cache

- **Decision**: After a download, write the bytes to
  `<tempdir>/scandesk_preview_cache/<file-id>.bin`. Trim oldest-first when the total passes
  120 MB. Touch on read. Remove on delete.
- **Rationale**: Section comment: "files live permanently ONLY on Google Drive". Repeated
  previews should not re-download; the cache is outside `/data` so it is not backed up or
  mistaken for an archive.
- **Alternatives**: No cache; proxy a Drive streaming response; redirect the browser to Drive.

## 21. Static frontend with no framework and no build

- **Decision**: One HTML file, one stylesheet, one JavaScript IIFE, served from `/static`.
  State is a plain object; rendering is direct DOM manipulation. Counts refresh on a 5-second
  timer.
- **Rationale** *(inferred)*: Nothing to install or compile; the image is built from Python
  alone (Principle III).
- **Alternatives**: A component framework with a bundler; server-rendered templates.

## 22. Synchronous route handlers

- **Decision**: Almost all routes are plain `def`, so FastAPI runs them in its thread pool.
  Only the two file-upload routes are `async`, to await the upload body.
- **Rationale** *(inferred)*: The Drive, Gemini, and SQLite clients in use are blocking.
- **Alternatives**: Async clients throughout.
- **Consequence**: The `async` upload route calls the blocking processor directly, so a large
  upload holds the event loop while it is classified and sent to Drive.

## 23. Container drops privileges at start

- **Decision**: `docker_entrypoint.py` starts as root, makes `/data` owned by `PUID:PGID`,
  calls `setgid` and `setuid`, then `exec`s the server.
- **Rationale**: Docstring: "ensures /data ownership matches PUID/PGID, then drops
  privileges". Files in the bind-mounted `./data` are then owned by the host user.
- **Alternatives**: A fixed non-root `USER` in the image; running as root.

## 24. End-to-end test through the HTTP API with a fake Drive

- **Decision**: One workflow test drives ingest, review, search, approve, refile, preview,
  upload, collision numbering, and delete through `TestClient`, against an in-memory Drive
  that implements the same methods, with Gemini patched to return prepared classifications.
- **Rationale** *(inferred)*: The behavior worth protecting is the interaction between
  components; the fake makes that testable with no credentials, network, or cost.
- **Alternatives**: Recorded HTTP fixtures; unit tests per module with mocks.

## 25. No authentication

- **Decision**: The API and UI have no login.
- **Rationale** *(inferred)*: Single user on a trusted home network; the README addresses it
  by LAN IP.
- **Alternatives**: HTTP basic auth; a reverse proxy with authentication; a session login.
- **Consequence**: Anyone on the network can read every document and change every setting.
  The constitution requires authentication before any exposure beyond the LAN.

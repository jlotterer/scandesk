# Implementation Plan: ScanDesk Baseline

**Branch**: `001-scandesk-baseline` (spec directory only; work is on `main`) | **Date**: 2026-12-05 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/001-scandesk-baseline/spec.md`

**Note**: This is a baseline plan. It documents the architecture already implemented at commit
`0d86167`; it does not propose new work. There is no `tasks.md` for this feature because
there is nothing to build.

## Summary

ScanDesk is a single-process web application that watches a Google Drive inbox folder,
classifies each new PDF or image with Gemini, renames and moves it within Drive, and keeps a
local full-text index so the user can review, correct, and search their documents from a
browser.

The technical approach is deliberately small: one FastAPI process serves both the JSON API
and a static three-pane frontend; a daemon thread polls Drive; SQLite with FTS5 holds the
index; a JSON file holds settings. Document bytes never rest on the server apart from a
capped temp-directory preview cache. Design decisions and their reasons are in
[research.md](research.md).

## Technical Context

**Language/Version**: Python 3.12 (container image `python:3.12-slim`); browser JavaScript
(ES2020, no transpilation)

**Primary Dependencies**: FastAPI ≥ 0.115, Uvicorn ≥ 0.32, Pydantic ≥ 2.9, pypdf ≥ 5.0,
google-genai ≥ 1.0, google-api-python-client ≥ 2.140, google-auth-oauthlib ≥ 1.2.1,
google-auth-httplib2 ≥ 0.2, python-multipart ≥ 0.0.12

**Storage**: SQLite (WAL mode) with an FTS5 external-content index at `<data>/scandesk.db`;
`<data>/config.json` for settings; `<data>/gdrive_client.json` and `<data>/gdrive_token.json`
for OAuth. Documents are stored only in Google Drive.

**Testing**: pytest with FastAPI `TestClient`, an in-memory `FakeGoogleDriveService`, and
Gemini patched via `unittest.mock`. Test-only packages (pytest, httpx, reportlab) are not
declared in `requirements.txt`.

**Target Platform**: Linux container under Docker Compose on a home-lab host; also runs
directly with `python run.py` on any OS with Python 3.12.

**Project Type**: Web service with an embedded static frontend (single deployable).

**Performance Goals**: New inbox file filed within one poll interval (default 15 s) plus one
Gemini call; UI counts refresh every 5 s; search results returned per keystroke for an
archive of 10,000+ scans.

**Constraints**: No scan files persisted on the server; preview cache capped at 120 MB;
inline Gemini payload capped at 18 MB; PDF text extraction limited to the first 40 pages;
Drive calls serialized by one lock; unauthenticated API, trusted LAN only; OAuth redirect URI
fixed at `http://127.0.0.1:8765/api/drive/callback`.

**Scale/Scope**: One user, one Google account, one scanner. Roughly 2,500 lines of Python
across 8 modules, 3,300 lines of static frontend, 23 HTTP operations on 20 paths, one
database table plus its FTS index.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

Checked against `.specify/memory/constitution.md` v1.0.0. Because the constitution was
derived from this codebase, the check confirms the derivation and surfaces the places where
the code falls short of its own rules.

| Principle | Status | Evidence |
|-----------|--------|----------|
| I. Google Drive Is the Only Document Store | Pass | `processor.py` holds bytes only in memory and in `tempfile.gettempdir()/scandesk_preview_cache`, trimmed oldest-first at 120 MB. `gdrive_service.move_and_rename_file` updates name and parents in place. `_resolve_unique_drive_name` adds `_N` suffixes. `trash_file` sets `trashed: true`. |
| II. Uncertain Scans Go to a Human | Pass, with one deviation | `processor._classify_bytes` computes `should_auto_file` from all four conditions. `gemini_service` caps confidence at `threshold - 0.15` on a non-matching folder and normalizes dates, tags, and tax year. Analysis errors are caught and recorded. **Deviation**: `reanalyze_scan` on a filed scan rewrites `folder` in the index without moving the Drive file. |
| III. One Container, One User, No Build Step | Pass | One `Dockerfile`, one service in `docker-compose.yml`, one `./data` volume. SQLite and JSON only. `app/static/` is hand-written HTML, CSS, and JS. `DriveSyncWatcher` is a daemon thread; `ScanDatabase`, `GoogleDriveService`, and `AppState` each hold an `RLock`. |
| IV. Secrets Stay Local and Masked | Pass, with one deviation | `.gitignore` and `.dockerignore` exclude `.env` and `data/`. Token and client files are `chmod 0o600`. `GET /api/settings` returns `gemini_api_key_masked`; `get_status` returns `client_id_masked`. **Deviation**: `config.json`, which holds the Gemini key, is not written with owner-only permissions. |
| V. Tests Run Offline Against Fakes | Pass | `tests/test_scandesk.py` sets `SCANDESK_DISABLE_WATCHER=1`, redirects `DATA_DIR` and the database to `tmp_path`, substitutes `FakeGoogleDriveService`, and patches `analyze_document_with_gemini`. `2 passed` on 2026-12-05. |

**Gate result**: Pass. The two deviations are existing behavior, not introduced by this plan.
They are recorded in Complexity Tracking and in the spec's Known Gaps so a later feature can
close them.

**Post-design re-check**: Phase 1 produced documentation only. No design changed, so the
result stands.

## Project Structure

### Documentation (this feature)

```text
specs/001-scandesk-baseline/
├── spec.md              # What the system does, as user stories and requirements
├── plan.md              # This file
├── research.md          # Design decisions found in the code, with reasons
├── data-model.md        # SQLite schema, settings model, classification model, state
├── quickstart.md        # Run, test, and verify the system end to end
├── contracts/
│   ├── http-api.md      # Human-readable HTTP API reference
│   └── openapi.json     # Generated from the FastAPI app
└── checklists/
    └── requirements.md  # Spec quality checklist
```

### Source Code (repository root)

```text
app/
├── __init__.py
├── config.py            # AppConfig and FolderRule models, defaults, load/save, key masking
├── database.py          # ScanDatabase: schema, FTS5 triggers, CRUD, search, stats
├── file_ops.py          # Pure helpers: filename sanitizing, MIME, SHA-256, PDF text
├── gdrive_service.py    # GoogleDriveService: OAuth flow and every Drive API call
├── gemini_service.py    # GeminiClassification schema, prompt, call, normalization
├── processor.py         # ScanProcessor: ingest, classify, file, edit, reanalyze, delete
├── watcher.py           # DriveSyncWatcher: polling thread with wake-on-demand
├── main.py              # FastAPI app, AppState, request schemas, all routes
└── static/
    ├── index.html       # Three-pane shell, settings modal, setup guide
    ├── app.js           # All UI state and behavior (one IIFE, no framework)
    ├── styles.css
    └── favicon.svg

tests/
└── test_scandesk.py     # Filename sanitizing test and one end-to-end workflow test

run.py                   # Local entry point: parses host/port, starts Uvicorn
docker_entrypoint.py     # Fixes /data ownership, drops to PUID/PGID, execs the command
Dockerfile
docker-compose.yml
requirements.txt
.env.example
docs/
└── BUILD.md             # Deploy and Spec Kit install commands
```

**Structure Decision**: Single project. The frontend is static files inside the Python
package and is served by the same process, so there is no separate frontend project. Module
responsibilities follow the boundaries in the constitution's Development Workflow section:
routes in `main`, orchestration in `processor`, and each external service behind exactly one
module.

### Runtime Flow

```text
Scanner ──ScanSnap Cloud──▶ Drive inbox folder
                                  │
          DriveSyncWatcher (every poll interval, or woken by trigger_now)
                                  │
                    ScanProcessor.sync_drive_inbox
                                  │  for each unseen file
                    ScanProcessor.ingest_drive_file
                      ├─ GoogleDriveService.download_file_bytes
                      ├─ file_ops.extract_pdf_info_bytes
                      ├─ gemini_service.analyze_document_with_gemini
                      ├─ GoogleDriveService.move_and_rename_file
                      └─ ScanDatabase.insert_scan  ──▶ FTS5 triggers
                                  │
Browser ◀──static UI + JSON API── FastAPI routes (main.py)
```

Web uploads enter at `ScanProcessor.ingest_upload`, which classifies first and then uploads
straight into the target folder. Edits, approvals, and re-analysis go through
`ScanProcessor.update_scan_and_file` and `reanalyze_scan`.

## Complexity Tracking

No principle is violated by design. The entries below are existing deviations found during
the Constitution Check, listed so they are tracked and not silently accepted.

| Deviation | Where | Suggested resolution |
|-----------|-------|----------------------|
| Re-analysis of a filed scan changes the indexed folder without moving the Drive file, so the index and Drive disagree | `processor.reanalyze_scan` | For filed scans, update `suggested_folder` only and leave `folder` alone |
| `config.json` holds the Gemini key but is not restricted to its owner | `config.save_config` | `chmod 0o600` after writing, as the Drive token and client files already do |
| OAuth callback page interpolates the account email and exception text into HTML without escaping | `main.drive_oauth_callback` | Escape both values |
| Test dependencies are undeclared | repository root | Add a `requirements-dev.txt` listing pytest, httpx, and reportlab |

# HTTP API Contract: ScanDesk Baseline

**Date**: 2026-12-05 | **Plan**: [../plan.md](../plan.md)

Read from `app/main.py`. The machine-readable form is [openapi.json](openapi.json), generated
from the application with `app.openapi()`; regenerate it with the command in
[quickstart.md](../quickstart.md#regenerate-the-api-contract) when routes change.

## Conventions

- **Base URL**: `http://<host>:8765`. All API paths start with `/api`.
- **Authentication**: none. See research decision 25.
- **Bodies**: JSON, except the two upload routes, which take `multipart/form-data` with one
  part named `file`.
- **Errors**: `{"detail": "<message>"}` with one of these statuses:

  | Status | Meaning |
  |--------|---------|
  | 400 | Bad input, or a precondition is unmet (Drive not connected, no API key, unsupported file type) |
  | 404 | The scan, or its Drive file, does not exist |
  | 422 | The request failed schema validation (FastAPI default; `detail` is a list) |
  | 502 | Google Drive or Gemini failed |

- **Scan object**: every column in [data-model.md](../data-model.md#scan), with `tags` as an
  array. Single-scan responses add `file_available` (boolean: has a Drive file ID and Drive
  is connected).

## Frontend

| Method | Path | Returns |
|--------|------|---------|
| GET | `/` | `index.html` |
| GET | `/static/{file}` | `app.js`, `styles.css`, `favicon.svg` |
| GET | `/favicon.ico` | The SVG favicon |

## Health

### GET `/api/health`

Used by the container health check.

```json
{
  "ok": true,
  "storage": "google_drive",
  "drive_connected": true,
  "drive_user": "user@example.com",
  "drive_inbox_folder": "ScanSnap",
  "drive_archive_folder": "Scans Archive",
  "watcher_active": true,
  "last_sync_at": "2026-12-05T20:07:39.120000+00:00",
  "has_api_key": true,
  "model": "gemini-2.5-flash"
}
```

`ok` is always `true` when the process answers. `last_sync_at` is an empty string until the
first successful poll.

## Google Drive

### GET `/api/drive/status`

```json
{
  "has_client_credentials": true,
  "client_id_masked": "1234567890…usercontent.com",
  "connected": true,
  "user_email": "user@example.com",
  "redirect_uri": "http://127.0.0.1:8765/api/drive/callback",
  "drive_inbox_folder": "ScanSnap",
  "drive_archive_folder": "Scans Archive",
  "last_sync_at": "…",
  "last_error": ""
}
```

The first five fields are the **Drive status object** returned by several routes below.

### POST `/api/drive/credentials`

Body: `{"client_id": "…", "client_secret": "…"}`. Returns the Drive status object. 400 if
either is blank.

### POST `/api/drive/credentials/upload`

Multipart `file`: a Google Cloud OAuth client JSON (`installed` or `web` type). Returns the
Drive status object. 400 if it is not valid JSON or lacks `client_id` and `client_secret`.

### POST `/api/drive/auth/start`

No body. Returns `{"auth_url": "…", "state": "…", "redirect_uri": "…"}`. The caller opens
`auth_url` in a browser. 400 if no client credentials are stored.

### POST `/api/drive/auth/finish`

Body: `{"redirect_url_or_code": "…"}`: the full redirected URL, a query string containing
`code=`, or the bare authorization code. Returns the Drive status object, creates the archive
folder structure, and triggers an inbox check. 400 if the value is empty or has no code; 502
if Google rejects the exchange.

### GET `/api/drive/callback`

The OAuth redirect target. Completes sign-in from the query string and returns a small HTML
page (200 on success, 400 on failure). Only reachable when the browser runs on the server
itself, because the redirect URI is `127.0.0.1`.

### POST `/api/drive/disconnect`

Deletes the stored token and returns the Drive status object. Client credentials are kept.

### GET `/api/drive/folders?parent_id=root`

Returns `{"parent_id": "…", "folders": [{"id": "…", "name": "…"}]}`: up to 100 non-trashed
folders directly under `parent_id`, ordered by name. 400 if Drive is not connected; 502 on a
Drive error.

### POST `/api/drive/sync`

Checks the inbox now, without the recent-file guard. Returns
`{"processed_count": 1, "items": [<scan>, …]}`. 400 if Drive is not connected; 502 on a Drive
error.

## Scans

### GET `/api/scans/stats`

```json
{
  "total": 42,
  "needs_review": 3,
  "filed": 39,
  "processing": 0,
  "error": 0,
  "by_folder": {"Taxes": 12, "Medical": 9},
  "tax_years": [2026, 2025],
  "watcher_active": true,
  "drive_connected": true,
  "drive_user_email": "user@example.com",
  "drive_inbox_folder": "ScanSnap",
  "drive_archive_folder": "Scans Archive",
  "last_sync_at": "…",
  "last_sync_error": "",
  "has_api_key": true,
  "configured_folders": [{"name": "Taxes", "description": "…"}],
  "confidence_threshold": 0.8
}
```

The UI polls this every 5 seconds.

### GET `/api/scans`

| Query | Default | Values |
|-------|---------|--------|
| `q` | `""` | Search text. First 12 alphanumeric tokens, each matched as a prefix. |
| `status` | `all` | `all`, `needs_review`, `filed` |
| `folder` | `all` | `all` or an exact folder name |
| `tax_year` | none | Integer |
| `sort` | `scanned_desc` | `scanned_desc`, `scanned_asc`, `doc_date_desc`, `doc_date_asc`, `amount_desc`, `vendor_asc`, `confidence_asc`. Unknown values fall back to the default. |
| `limit` | `200` | 1–500 |
| `offset` | `0` | ≥ 0 |

Returns `{"items": [<scan>, …], "total": <count before limit>}`. In list items,
`extracted_text` is removed and replaced by `has_extracted_text` (boolean), and
`text_snippet` holds an excerpt with matches wrapped in `<mark>` (empty when there is no
search or the substring fallback was used). With a search, results are ordered by relevance
first, then by `sort`.

### GET `/api/scans/{scan_id}`

Returns the scan, including `extracted_text`. 404 if unknown.

### GET `/api/scans/{scan_id}/file?download=false`

Returns the document bytes with the scan's MIME type and
`Content-Disposition: inline` (or `attachment` when `download=true`) using the current
filename. Served from the preview cache when present, otherwise fetched from Drive. 404 if
the scan is unknown or has no Drive file ID; 502 on a Drive error.

### PATCH `/api/scans/{scan_id}`

Body: any subset of

```json
{
  "current_filename": "2026-03-01_Bayview-Dental_Statement.pdf",
  "folder": "Medical",
  "status": "needs_review",
  "document_date": "2026-03-01",
  "vendor": "Bayview Dental",
  "title": "Dental Statement",
  "amount": 245.5,
  "tax_year": 2026,
  "tags": ["dental"],
  "summary": "…",
  "notes": "…"
}
```

Saves the fields supplied. If filename, folder, or status changed and Drive is connected, the
Drive file is renamed and moved to match. `status` accepts `filed` or `needs_review`; other
values are ignored. Returns the updated scan. 404 if unknown; 502 on a Drive error.

### POST `/api/scans/{scan_id}/approve`

Body: optional, same shape as PATCH. Applies the edits, sets status to `filed`, moves the
file to its destination folder, and clears `error_message`. Returns the updated scan. 404 if
unknown; 502 on a Drive error.

### POST `/api/scans/{scan_id}/reanalyze`

No body. Runs classification again with current settings. For a `needs_review` scan, the file
is renamed to the new suggestion and filed if the new confidence meets the threshold. For a
`filed` scan, metadata is refreshed and the file is not touched. Returns the updated scan.
400 if no API key is configured; 404 if the scan or its file is missing; 502 if analysis
fails.

### DELETE `/api/scans/{scan_id}?trash_in_drive=true`

Moves the Drive file to Trash (unless `trash_in_drive=false`), removes the cached preview and
the record. Returns `{"deleted": true, "id": <scan_id>}`. 404 if unknown.

### POST `/api/scans/upload`

Multipart `file`: one PDF, JPEG, or PNG. Classifies it and uploads it into its destination or
review folder. Returns the new scan with `file_available: true`. 400 for an unsupported
extension, an empty file, or when Drive is not connected; 502 on a Drive error. The UI sends
one request per file.

## Settings

### GET `/api/settings`

```json
{
  "drive_inbox_folder": "ScanSnap",
  "drive_inbox_folder_id": "",
  "drive_archive_folder": "Scans Archive",
  "drive_archive_folder_id": "",
  "review_subfolder": "_NeedsReview",
  "poll_interval_seconds": 15,
  "gemini_api_key_masked": "AIza••••••6789",
  "has_api_key": true,
  "using_env_api_key": false,
  "gemini_model": "gemini-2.5-flash",
  "confidence_threshold": 0.8,
  "auto_file_enabled": true,
  "filename_template": "{date}_{vendor}_{title}",
  "folders": [{"name": "Taxes", "description": "…"}],
  "drive": { "…Drive status object…": "" }
}
```

The API key is never returned in full.

### PUT `/api/settings`

Replaces all settings. Body:

| Field | Type | Default if omitted | Constraint |
|-------|------|--------------------|------------|
| `drive_inbox_folder` | string | `ScanSnap` | Blank becomes the default |
| `drive_inbox_folder_id` | string | `""` | |
| `drive_archive_folder` | string | `Scans Archive` | Blank becomes the default |
| `drive_archive_folder_id` | string | `""` | |
| `review_subfolder` | string | `_NeedsReview` | Blank becomes the default |
| `poll_interval_seconds` | integer | `15` | 5–600 |
| `gemini_api_key` | string or null | null | Null or blank keeps the stored key |
| `clear_api_key` | boolean | `false` | `true` removes the stored key |
| `gemini_model` | string | `gemini-2.5-flash` | Blank becomes the default |
| `confidence_threshold` | number | `0.8` | 0.0–1.0 |
| `auto_file_enabled` | boolean | `true` | |
| `filename_template` | string | `{date}_{vendor}_{title}` | Blank becomes the default |
| `folders` | array of `{name, description}` | **required** | `name` 1–80 characters, `description` up to 400 |

Folder names are sanitized and de-duplicated on save (see the data model). If Drive is
connected, missing folders are created and an inbox check is triggered. Returns the same
shape as GET.

## Not Part of the Contract

- FastAPI's own `/docs`, `/redoc`, and `/openapi.json` are served but the UI does not use
  them.
- There are no webhooks, no server-sent events, and no WebSocket; the UI polls.

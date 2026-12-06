# Data Model: ScanDesk Baseline

**Date**: 2026-12-05 | **Plan**: [plan.md](plan.md)

Taken from `app/database.py`, `app/config.py`, `app/gemini_service.py`, and
`app/gdrive_service.py`. Everything below is stored under the data directory
(`SCANDESK_DATA_DIR`, `/data` in the container, `./data` on the host) unless noted.

| Store | File | Holds |
|-------|------|-------|
| Index | `scandesk.db` | `scans` table and `scans_fts` search index |
| Settings | `config.json` | One `AppConfig` document |
| OAuth client | `gdrive_client.json` | Google client ID and secret (mode `0600`) |
| OAuth token | `gdrive_token.json` | Access and refresh token (mode `0600`) |
| Preview cache | `<tempdir>/scandesk_preview_cache/` | Disposable copies of document bytes, outside the data directory |

## Scan

Table `scans`. One row per document known to ScanDesk.

| Column | Type | Default | Notes |
|--------|------|---------|-------|
| `id` | INTEGER PK AUTOINCREMENT | | The scan ID used by the API |
| `drive_file_id` | TEXT NOT NULL | `''` | Google Drive file ID. Used to detect already-processed files. Not declared unique. |
| `drive_folder_id` | TEXT NOT NULL | `''` | Drive ID of the folder the file is in |
| `drive_web_url` | TEXT NOT NULL | `''` | Drive "view" link |
| `original_filename` | TEXT NOT NULL | | Name the file arrived with. Never changed. |
| `current_filename` | TEXT NOT NULL | | Name in Drive now, including extension |
| `drive_path` | TEXT NOT NULL | `''` | Display string: `Google Drive / <archive> / <folder or review> / <filename>` |
| `file_hash` | TEXT NOT NULL | `''` | SHA-256 of the content at ingest. Stored, not used for de-duplication. |
| `file_size` | INTEGER NOT NULL | `0` | Bytes |
| `page_count` | INTEGER NOT NULL | `1` | From the PDF; `1` for images |
| `mime_type` | TEXT NOT NULL | `'application/pdf'` | `application/pdf`, `image/jpeg`, or `image/png` |
| `status` | TEXT NOT NULL | `'needs_review'` | See [Status](#status) |
| `folder` | TEXT NOT NULL | `''` | Destination folder name. For a scan in review, the folder it would be filed to. |
| `suggested_folder` | TEXT NOT NULL | `''` | Model's folder choice after matching to the configured list |
| `suggested_filename` | TEXT NOT NULL | `''` | Model's filename after sanitizing, with extension |
| `confidence` | REAL NOT NULL | `0.0` | 0.0–1.0, rounded to three places |
| `document_date` | TEXT NOT NULL | `''` | `YYYY-MM-DD` or empty |
| `vendor` | TEXT NOT NULL | `''` | |
| `title` | TEXT NOT NULL | `''` | |
| `amount` | REAL | NULL | |
| `currency` | TEXT NOT NULL | `'USD'` | Always written as `USD` |
| `tax_year` | INTEGER | NULL | 1990–2100 when set by the model; the API does not range-check user edits |
| `tags` | TEXT NOT NULL | `'[]'` | JSON array of strings; returned to callers as a list |
| `summary` | TEXT NOT NULL | `''` | Model's summary; user-editable |
| `notes` | TEXT NOT NULL | `''` | User's own notes |
| `extracted_text` | TEXT NOT NULL | `''` | Embedded PDF text, or the model's transcription |
| `ai_reasoning` | TEXT NOT NULL | `''` | Model's one-sentence reason, or a message explaining why there is none |
| `error_message` | TEXT NOT NULL | `''` | Analysis error text; cleared on approve and on successful re-analysis |
| `scanned_at` | TEXT NOT NULL | | ISO 8601 UTC, set at insert |
| `updated_at` | TEXT NOT NULL | | ISO 8601 UTC, set on every update |

**Indexes**: `drive_file_id`, `status`, `folder`, `scanned_at DESC`, `document_date DESC`,
`tax_year`.

**Fields the update path accepts**: `drive_file_id`, `drive_folder_id`, `drive_web_url`,
`current_filename`, `drive_path`, `status`, `folder`, `suggested_folder`,
`suggested_filename`, `confidence`, `document_date`, `vendor`, `title`, `amount`, `currency`,
`tax_year`, `tags`, `summary`, `notes`, `extracted_text`, `ai_reasoning`, `error_message`,
`page_count`, `file_size`. Any other key is ignored. `original_filename`, `file_hash`,
`mime_type`, and `scanned_at` are immutable.

**Fields a user can edit through the API**: `current_filename`, `folder`, `status`,
`document_date`, `vendor`, `title`, `amount`, `tax_year`, `tags`, `summary`, `notes`.

### Status

```text
              ingest, auto-file conditions met
   (new) ────────────────────────────────────────▶ filed
     │                                               ▲ │
     │ ingest, otherwise                     approve │ │ edit with
     ▼                                               │ │ status=needs_review
 needs_review ───────────────────────────────────────┘ │
     ▲                                                 │
     └─────────────────────────────────────────────────┘

 either state ── delete ──▶ (row removed, Drive file trashed)
```

- `filed`: the Drive file is in `<archive>/<folder>/`.
- `needs_review`: the Drive file is in `<archive>/<review_subfolder>/`.
- Auto-file conditions: `auto_file_enabled`, an effective API key, no analysis error, and
  `confidence >= confidence_threshold`.
- Re-analysis of a `needs_review` scan moves it to `filed` when auto-filing is on and the new
  confidence meets the threshold.
- An edit that supplies any other status value keeps the current status.
- The statistics query also counts `processing` and `error`. No code path writes either
  value, so both counts are always zero.

### Search index

Virtual table `scans_fts` (FTS5, `content='scans'`, `content_rowid='id'`, tokenizer
`unicode61 remove_diacritics 2`).

Indexed columns, in order: `current_filename`, `original_filename`, `folder`, `vendor`,
`title`, `tags`, `summary`, `notes`, `extracted_text`, `document_date`, `tax_year`.

Three triggers on `scans` (`scans_ai`, `scans_ad`, `scans_au`) keep it in step. `tags` is
indexed as its raw JSON text. `tax_year` is cast to text, empty when null. Snippets are taken
from column 8, `extracted_text`.

## Settings

`AppConfig`, stored as `config.json`.

| Field | Type | Default | Constraint |
|-------|------|---------|------------|
| `drive_inbox_folder` | string | `ScanSnap` | Name or `/`-separated path from My Drive root |
| `drive_inbox_folder_id` | string | `''` | Optional Drive folder ID; wins over the name while it resolves to a live folder |
| `drive_archive_folder` | string | `Scans Archive` | Name or path |
| `drive_archive_folder_id` | string | `''` | As above |
| `review_subfolder` | string | `_NeedsReview` | Created under the archive root |
| `poll_interval_seconds` | integer | `15` (or `SCANDESK_POLL_SECONDS`) | 5–600 |
| `gemini_api_key` | string | `''` | When empty, `GEMINI_API_KEY` then `GOOGLE_API_KEY` from the environment are used |
| `gemini_model` | string | `gemini-2.5-flash` (or `SCANDESK_GEMINI_MODEL`) | Free text; the UI offers three choices |
| `confidence_threshold` | float | `0.80` | 0.0–1.0; the UI slider covers 0.50–1.00 in steps of 0.05 |
| `auto_file_enabled` | boolean | `true` | |
| `filename_template` | string | `{date}_{vendor}_{title}` | Passed to the model as a hint |
| `folders` | list of Destination Folder | Eight defaults | At least one after cleaning |

**On save**: each folder name is sanitized; duplicates (case-insensitive) and any name equal
to `review_subfolder` are dropped; an empty result is replaced with the defaults.

**On load**: a missing file creates defaults and writes them; an unreadable or invalid file
yields defaults in memory without overwriting the file.

### Destination Folder

`FolderRule`, embedded in `AppConfig.folders`.

| Field | Type | Constraint |
|-------|------|------------|
| `name` | string | 1–80 characters. Characters `< > : " / \ | ? *` and control characters become `-`; leading and trailing spaces and dots are stripped; an empty result becomes `Personal`. |
| `description` | string | Up to 400 characters. Sent to the model as the classification hint. |

Defaults: Taxes, Medical, Receipts, Utilities, Banking, Insurance, Legal, Personal.

A scan refers to its folder by name. There is no foreign key: renaming or removing a folder
in settings does not touch existing scans or Drive files.

## Classification

`GeminiClassification`. The model's structured response for one document. It is not stored as
its own record; after normalization its values are copied onto the Scan.

| Field | Type | Normalization |
|-------|------|---------------|
| `document_date` | string or null | Kept only if it starts with `YYYY-MM-DD`; otherwise empty |
| `vendor` | string | Trimmed |
| `title` | string | Trimmed; falls back to the original filename stem |
| `suggested_filename` | string | Sanitized, extension added; if empty, built from date, vendor, title |
| `folder` | string | Matched to the configured list (exact ignoring case, then substring). No match: `Personal` if configured, else the last folder. |
| `confidence` | float 0–1 | On a failed folder match, capped at `max(0, threshold − 0.15)` |
| `amount` | float or null | |
| `tax_year` | integer or null | Null unless 1990–2100 |
| `tags` | list of strings | Lower-cased, whitespace to `-`, empties dropped, first eight kept |
| `summary` | string | Trimmed |
| `reasoning` | string | Trimmed; stored as `ai_reasoning` |
| `transcribed_text` | string | Used as `extracted_text` only when embedded text is under 80 characters |

## Drive Connection

Two files, written by `GoogleDriveService`.

- **`gdrive_client.json`**: `{"installed": {client_id, client_secret, auth_uri, token_uri,
  auth_provider_x509_cert_url, redirect_uris}}`. A `web`-type credentials file is accepted
  and rewritten into this shape. Kept on disconnect.
- **`gdrive_token.json`**: the authorized-user credentials for scope
  `https://www.googleapis.com/auth/drive`. Rewritten whenever the access token is refreshed.
  Deleted on disconnect.

In memory only: pending OAuth flows keyed by `state`, the connected account's email, and the
Drive service object.

## Drive Folder Layout

Not stored locally; created and maintained in the user's Google Drive.

```text
My Drive/
├── <drive_inbox_folder>/        # written by ScanSnap Cloud, emptied by ScanDesk
└── <drive_archive_folder>/
    ├── <review_subfolder>/      # scans with status needs_review
    ├── <folders[0].name>/       # scans with status filed
    ├── <folders[1].name>/
    └── ...
```

## File Naming Rules

Applied by `file_ops.sanitize_filename` to every name written to Drive.

1. Strip a trailing supported extension (`.pdf`, `.jpg`, `.jpeg`, `.png`).
2. Replace `< > : " / \ | ? *` and control characters with `-`.
3. Replace each run of whitespace with `-`.
4. Collapse runs of `_` or `-` to their first character.
5. Trim leading and trailing spaces, dots, hyphens, and underscores.
6. Empty becomes `Scanned_Document`.
7. A Windows reserved name (`CON`, `PRN`, `AUX`, `NUL`, `COM1`–`COM9`, `LPT1`–`LPT9`) gets
   `_scan` appended.
8. Truncate to 140 characters and trim again.
9. Append the file's own extension.

If the result already exists in the target folder (ignoring case), `_2`, `_3`, ... is
inserted before the extension.

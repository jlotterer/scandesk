# Data Model: Provider Interfaces

**Feature**: 003-provider-interfaces | **Date**: 2026-12-05

This feature adds no table and no column. It adds two settings and five in-memory types. The
operations of the two interfaces are in [contracts/](contracts/).

## Settings (persisted in `config.json`)

Two fields are added to `AppConfig` in `app/config.py`. No existing field changes.

| Field | Type | Default | Rules |
|-------|------|---------|-------|
| `storage_provider` | string | `google_drive` | Must name a storage provider this version has. Not editable through the API. |
| `ai_provider` | string | `gemini` | Must name an AI provider this version has. Not editable through the API. |

**Upgrade**: when `config.json` exists and lacks either field, `load_config` writes the
missing field with its default and leaves every other key and value as it was. A file that
cannot be read or fails validation falls back to defaults in memory, as it does today.

**Unknown value**: startup stops with `UnknownProviderError`. The message names the setting,
the value found, and the values available.

## In-memory types

### StoredFile (`app/storage.py`, frozen dataclass)

What storage reports about one file.

| Field | Type | Notes |
|-------|------|-------|
| `id` | string | The provider's identifier. Stored in the existing `drive_file_id` column. |
| `name` | string | The name the file has in storage, after any collision suffix. |
| `parent_id` | string | The folder that holds it. |
| `mime_type` | string | Empty when the provider does not report one. |
| `size` | integer or none | Bytes. |
| `modified_at` | timezone-aware datetime or none | Used to skip files still being written. |
| `web_url` | string | Address that opens the file for the user. The provider always fills it. |

### StoredFolder (`app/storage.py`, frozen dataclass)

| Field | Type |
|-------|------|
| `id` | string |
| `name` | string |

### Classification (`app/classifier.py`, Pydantic model)

The vendor-neutral result. It has the same fields, defaults, and limits as today's
`GeminiClassification`, which it replaces.

| Field | Type | Default | After normalization |
|-------|------|---------|---------------------|
| `folder` | string | empty | Exactly one configured folder name |
| `confidence` | number, 0 to 1 | 0.5 | Capped at threshold minus 0.15 when the folder was not a match |
| `reasoning` | string | empty | Unchanged |
| `document_date` | string or none | none | `YYYY-MM-DD` or empty |
| `vendor` | string | empty | Unchanged |
| `title` | string | `Scanned Document` | Unchanged |
| `suggested_filename` | string | empty | Unchanged (the workflow sanitizes it) |
| `amount` | number or none | none | Unchanged |
| `tax_year` | integer or none | none | None unless 1990 to 2100 |
| `tags` | list of strings | empty | Lowercase, spaces to hyphens, blanks dropped, at most 8 |
| `summary` | string | empty | Unchanged |
| `transcribed_text` | string | empty | Unchanged |

The field descriptions stay on the model, because the Gemini provider sends the model as its
response schema.

### ClassificationRequest (`app/classifier.py`, frozen dataclass)

| Field | Type | Notes |
|-------|------|-------|
| `data` | bytes | The document |
| `mime_type` | string | |
| `extracted_text` | string | Text already found in the PDF; may be empty |
| `folders` | list of `FolderRule` | Name and description of each allowed folder |
| `filename_pattern` | string | The user's `filename_template` setting |
| `want_transcription` | boolean | True when the extracted text is under 80 characters |

### Capabilities

`capabilities` on a storage provider is a frozen set of strings. It is empty for both
providers in this feature. Feature 002 adds the first names with its optional operations.

## Errors

| Error | Module | Meaning | HTTP |
|-------|--------|---------|------|
| `StorageNotConnectedError` | `app/storage.py` (exists) | No usable connection to storage | 400 |
| `StorageFileNotFoundError` | `app/storage.py` (exists) | The file is not in storage | 404 |
| `UnknownProviderError` | `app/providers.py` (new) | Settings name a provider this version lacks | none; startup stops |

Any other exception from a provider is a service failure and maps to 502, as today.

## Unchanged, on purpose

- Database: `scans` columns `drive_file_id`, `drive_folder_id`, `drive_web_url`, and
  `drive_path` keep their names and meaning.
- Settings: `drive_inbox_folder`, `drive_inbox_folder_id`, `drive_archive_folder`,
  `drive_archive_folder_id`, `gemini_api_key`, `gemini_model`.
- Data directory files: `gdrive_client.json`, `gdrive_token.json`, `config.json`,
  `scandesk.db`.

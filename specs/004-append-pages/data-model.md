# Data Model: Append Pages to a Scan

**Feature**: 004-append-pages | **Date**: 2026-12-07

This feature adds no table, no column, and no setting. It changes which fields of an existing
scan record an operation writes, adds one storage operation and one capability name, and adds
a few in-memory values. Routes are in [contracts/api-changes.md](contracts/api-changes.md);
the storage operation is in [contracts/storage-provider.md](contracts/storage-provider.md).

## Scan record (existing `scans` table)

### Target, after either action

| Field | Change | Rule |
|-------|--------|------|
| `page_count` | Rewritten | Target pages plus added pages |
| `file_size` | Rewritten | Size in bytes of the combined document |
| `file_hash` | Rewritten | SHA-256 of the combined document. `update_scan` gains permission to write this field (research R11) |
| `extracted_text` | Rewritten | Target's text and the added text joined by a blank line, in page order. An empty side adds no blank line |
| `notes` | Rewritten only by a merge whose source has notes | Target's notes, a blank line, the source's notes. An empty side adds no blank line |
| `updated_at` | Rewritten | Set by `update_scan`; the preview address includes it, so the browser reloads the document |
| Every other field | Unchanged | Includes `drive_file_id`, `drive_folder_id`, `drive_web_url`, `drive_path`, `current_filename`, `folder`, `status`, `mime_type`, `document_date`, `vendor`, `title`, `amount`, `tax_year`, `tags`, `summary`, `suggested_folder`, `suggested_filename`, `confidence`, `ai_reasoning`, `error_message`, `original_filename`, `scanned_at` |

### Source, after a merge

The record is deleted, after its file has been trashed. If trashing fails, the record is left
exactly as it was.

### Rules that decide whether an action is allowed

| Rule | Checked against | Refusal |
|------|-----------------|---------|
| Target exists | `scans.id` | 404 |
| Source exists (merge) | `scans.id` | 404 |
| Source and target differ (merge) | `scans.id` | 400 |
| Target is a PDF | `scans.mime_type` equals `application/pdf` | 400 |
| Source is a PDF (merge) | `scans.mime_type` equals `application/pdf` | 400 |
| Added file is a PDF | Filename ends in `.pdf`, and the bytes open as a PDF | 400 |
| Every document opens and is not password-protected | The bytes | 400, naming the document |
| Target and source have a stored file | `scans.drive_file_id` is not empty | 404 |
| No other merge or add involves the same scan | In-progress set | 409 |

## In-memory values

### Position

A string, `"end"` or `"start"`. Default `"end"`. Any other value is refused with 422 by
request validation.

### Page order (`app/file_ops.py`)

A list of `(document, page)` pairs, both counted from zero. `document` is `0` for the target
and `1` for the added document. `"end"` on a 2-page target and a 1-page addition is
`[(0, 0), (0, 1), (1, 0)]`; `"start"` is `[(1, 0), (0, 0), (0, 1)]`.

`combine_pdf_pages` requires every pair to name an existing page. It does not require every
page to be used, or used once; a later reordering or page-removal feature relies on that.

### PdfUnreadableError (`app/file_ops.py`)

Raised when bytes are not a PDF, are damaged, or are password-protected. Subclass of
`ValueError`. It carries `label`, the user's name for the document ("the scan you are adding
to", "the scan you are merging", "the uploaded file"), which the message uses.

### Combine result (`app/processor.py`)

What the workflow returns to the route.

| Field | Type | Notes |
|-------|------|-------|
| `target` | scan record | After the update |
| `previous_version_kept` | boolean | True when the provider has `keeps_versions` |
| `source_removed` | boolean | Merge only. False when the source's file could not be trashed |
| `warning` | string | Merge only. Empty unless `source_removed` is false |

## Storage

| Addition | Where | Notes |
|----------|-------|-------|
| `replace_file_content(file_id, data, mime_type)` | `StorageProvider` | Required operation |
| `keeps_versions` | `capabilities` | Present for Google Drive and for the default fake |

## Errors

| Error | Module | Meaning | HTTP |
|-------|--------|---------|------|
| `PdfUnreadableError` | `app/file_ops.py` (new) | A document cannot be read as a PDF | 400 |
| `CombineRefusedError` | `app/processor.py` (new) | The action is not allowed: same scan, or a document is not a PDF | 400 |
| `CombineInProgressError` | `app/processor.py` (new) | Another merge or add involves the same scan | 409 |
| `StorageNotConnectedError` | `app/storage.py` (exists) | No usable connection | 400 |
| `StorageFileNotFoundError` | `app/storage.py` (exists) | A stored file is gone | 404 |

Any other exception from storage is a service failure and maps to 502, as today.

## Unchanged, on purpose

- No field records that a scan was merged or what it was merged from. The provider's version
  history and Trash are the record (spec, Out of Scope: no undo inside ScanDesk).
- `original_filename` and `scanned_at` of the target keep describing its first arrival.

# Contract: HTTP API Changes

**Feature**: 004-append-pages | **Baseline**: [../../001-scandesk-baseline/contracts/http-api.md](../../001-scandesk-baseline/contracts/http-api.md)

Two routes are added. No existing route, status code, or response changes.

## POST /api/scans/{scan_id}/merge

Adds the pages of scan `scan_id` (the source) to another scan (the target), then removes the
source.

**Request body** (JSON):

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `target_id` | integer | Yes | The scan that receives the pages |
| `position` | `"end"` or `"start"` | No | Where the source's pages go. Default `"end"` |

**200 response**:

```json
{
  "target": { "id": 12, "page_count": 3, "...": "the full scan record, as GET /api/scans/{id} returns it" },
  "previous_version_kept": true,
  "source_removed": true,
  "warning": ""
}
```

- `target.file_available` is included, as in the other scan routes.
- `previous_version_kept` is true when the storage provider keeps the target's earlier
  version recoverable.
- `source_removed` is false when the pages were added but the source's file could not be sent
  to Trash. The source is then still a scan, and `warning` explains this in one sentence that
  names the source and tells the user to delete it by hand and not to merge it again.

**Errors**:

| Status | When | Nothing was changed |
|--------|------|---------------------|
| 400 | `target_id` equals `scan_id` | Yes |
| 400 | The source or the target is not a PDF. The detail says only PDFs can be combined | Yes |
| 400 | A document cannot be read as a PDF or is password-protected. The detail names which | Yes |
| 400 | Storage is not connected | Yes |
| 404 | The source or the target scan does not exist | Yes |
| 404 | The source's or the target's file is no longer in storage | Yes |
| 409 | Another merge or add involving either scan is in progress | Yes |
| 422 | The body is malformed or `position` is not one of the two values | Yes |
| 502 | Storage failed while reading a file or replacing the target's content | Yes |

## POST /api/scans/{scan_id}/pages

Adds the pages of an uploaded PDF to scan `scan_id` (the target). The uploaded file does not
become a scan and is not stored separately.

**Request body** (multipart form):

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `file` | file | Yes | A PDF. Its name must end in `.pdf` |
| `position` | `"end"` or `"start"` | No | Default `"end"` |

**200 response**:

```json
{
  "target": { "id": 12, "page_count": 5, "...": "the full scan record" },
  "previous_version_kept": true
}
```

**Errors**:

| Status | When | Nothing was changed |
|--------|------|---------------------|
| 400 | The uploaded file is empty | Yes |
| 400 | The uploaded file's name does not end in `.pdf`, or the target is not a PDF | Yes |
| 400 | A document cannot be read as a PDF or is password-protected. The detail names which | Yes |
| 400 | Storage is not connected | Yes |
| 404 | The target scan does not exist, or its file is no longer in storage | Yes |
| 409 | Another merge or add involving the target is in progress | Yes |
| 422 | `position` is not one of the two values | Yes |
| 502 | Storage failed while reading the target or replacing its content | Yes |

## Behavior both routes share

- The AI service is not called.
- The target keeps its storage file ID, link, name, folder, status, and descriptive fields.
  Its `page_count`, `file_size`, `file_hash`, `extracted_text`, and `updated_at` change. A
  merge may also extend its `notes`. See [../data-model.md](../data-model.md).
- After a 200, `GET /api/scans/{target}/file` returns the combined document.
- After a merge with `source_removed` true, `GET /api/scans/{scan_id}` returns 404.

## Messages

New user-facing sentences. `{provider}` is the storage provider's display name.

| Situation | Detail |
|-----------|--------|
| Same scan | "A scan cannot be merged into itself." |
| Not a PDF | "Only PDFs can be combined. {which} is not a PDF." |
| Unreadable | "{which} could not be read as a PDF. It may be damaged or password-protected." |
| Not connected | "{provider} is not connected, so pages cannot be added. Reconnect it in Settings → {provider} and try again." |
| In progress | "Pages are already being added to one of these scans. Wait for that to finish." |
| Storage failure | "Could not add the pages in {provider}, so nothing was changed: {error}" |
| Source not removed | "The pages were added, but \"{source name}\" could not be moved to {provider} Trash: {error}. Delete it yourself, and do not merge it again." |

`{which}` is one of "The scan you are adding to", "The scan you are merging", or "The
uploaded file".

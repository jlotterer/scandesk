# Contract: HTTP API Changes

**Feature**: 003-provider-interfaces | **Baseline**: [../../001-scandesk-baseline/contracts/http-api.md](../../001-scandesk-baseline/contracts/http-api.md)

No route is added, removed, or renamed. Three responses change.

## GET /api/health

Two keys are added. The existing `storage` key is kept.

```json
{
  "ok": true,
  "storage": "google_drive",
  "storage_provider": "google_drive",
  "ai_provider": "gemini"
}
```

(Other existing keys are not shown and do not change.)

## GET /api/settings

Two keys are added: `storage_provider` and `ai_provider`, with the same values as above.

`PUT /api/settings` does not accept either key. If a client sends them, they are ignored, and
the stored values stay as they were.

## Scan routes when the file is gone from storage

| Route | Before | After |
|-------|--------|-------|
| `GET /api/scans/{id}/file` | 502 | 404 |
| `PATCH /api/scans/{id}` (when it renames or moves) | 502 | 404 |
| `POST /api/scans/{id}/approve` | 502 | 404 |
| `POST /api/scans/{id}/reanalyze` | 502 | 404 |

The `detail` text says the file was not found in storage. This brings the code in line with
the documented error mapping; see research.md, R11.

## Everything else

Every other route, status code, response body, and message is unchanged, including all
routes under `/api/drive/`.

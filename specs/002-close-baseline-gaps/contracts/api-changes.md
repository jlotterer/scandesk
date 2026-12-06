# HTTP API Changes: Close Baseline Gaps

**Date**: 2026-12-05 (revised after analysis) | **Plan**: [../plan.md](../plan.md)

Changes relative to
[../../001-scandesk-baseline/contracts/http-api.md](../../001-scandesk-baseline/contracts/http-api.md).
Anything not listed is unchanged. After implementation, regenerate `openapi.json` for the
baseline contract with the command in the baseline quickstart.

## Conventions

Error statuses, as in constitution v2.0.0:

| Status | Meaning |
|--------|---------|
| 400 | A precondition is unmet (storage not connected, folder still has scans, no API key) |
| 401 | A password is configured and the request carries no valid session |
| 404 | The scan does not exist, or its file is no longer in storage |
| 422 | A field failed validation (pattern, currency code, model name). `detail` is FastAPI's list form. |
| 429 | Too many failed sign-in attempts from this address |
| 502 | The storage or AI service failed |

When a password is configured, every path returns 401 (API) or redirects to `/login` (pages)
without a valid `scandesk_session` cookie, except: `/login`, `POST /api/auth/login`,
`GET /api/auth/status`, `GET /api/health`, `/favicon.ico`, `/static/styles.css`,
`/static/favicon.svg`.

New fields and parameters use provider-neutral names. Existing `/api/drive/…` paths and
`drive_…` fields are unchanged.

## New operations

### GET `/login` (US8)

The sign-in page. Redirects to `/` when no password is configured or the visitor is already
signed in.

### GET `/api/auth/status` (US8)

```json
{"auth_required": true, "authenticated": false}
```

### POST `/api/auth/login` (US8)

Body: `{"password": "…"}`. On success returns `{"authenticated": true}` and sets the session
cookie. 401 on a wrong password, sent after a one-second delay; 429 after five failures from
one peer address in five minutes; 400 when no password is configured.

### POST `/api/auth/logout` (US8)

Clears the cookie. Returns `{"authenticated": false}`.

### POST `/api/filename/render` (US10)

Body: any subset of

```json
{
  "document_date": "2026-11-15",
  "vendor": "PG&E",
  "title": "Electric Bill",
  "tax_year": 2026,
  "amount": 142.8,
  "ext": ".pdf",
  "fallback": "20261115_001"
}
```

Returns `{"filename": "2026-11-15_PG&E_Electric-Bill.pdf"}` using the configured pattern.
`{amount}` renders as `142.80`.

## Changed operations

### GET `/api/health` (US8)

With a password configured and no valid session, returns only `{"ok": true}`. Otherwise
unchanged.

### GET `/api/drive/callback` (US4)

Response HTML escapes the account email and any error text. Behavior otherwise unchanged.

### POST `/api/drive/sync` (US5, US6)

New query parameter `wait` (boolean, default `false`).

- `wait=false`: wakes the background sync and returns **202** `{"started": true}` at once.
- `wait=true`: runs one pass in the request (at most 25 inbox files, then change detection)
  and returns 200:

  ```json
  {"processed_count": 25, "items": [], "remaining": 95, "reconciled_count": 2}
  ```

  `remaining` is the number of supported inbox files not yet processed. `reconciled_count` is
  the number of scans updated from changes seen in storage.

This is a breaking change to the default response. The only caller is ScanDesk's own UI.

### POST `/api/drive/disconnect` (US6)

Also discards the saved storage change position.

### GET `/api/drive/folders` (US5)

Returns every folder under `parent_id`, not the first 100.

### Scan object (US6, US9, US11)

Adds:

| Field | Type | Notes |
|-------|------|-------|
| `file_state` | `ok`, `external`, or `missing` | |
| `duplicate_of` | integer or null | |
| `duplicate_of_filename` | string | Single-scan responses only; empty when there is no original |

`currency` is now meaningful. `file_available` is false when `file_state` is `missing`.

### GET `/api/scans` (US6)

New query parameter `file_state` (`all` default, `ok`, `external`, `missing`).

### GET `/api/scans/stats` (US5, US6)

Adds `missing` and `external` counts, `sync_in_progress` (boolean), and `inbox_remaining`
(integer).

### GET `/api/scans/{scan_id}/file` (US6)

Returns 404 with an explanatory `detail` when `file_state` is `missing`, without calling
storage.

### PATCH `/api/scans/{scan_id}` and POST `/api/scans/{scan_id}/approve` (US2, US6, US11)

- Body accepts `currency`: three letters in any case, stored upper case; 422 otherwise.
- **400** when the request needs a rename or move and storage is not connected. Nothing is
  saved. (Baseline: saved to the index only.)
- **404** when the request needs a rename or move and the scan's `file_state` is `missing`.
  Nothing is saved.
- A metadata-only PATCH succeeds in both of those situations.
- Approve clears `duplicate_of`.

### POST `/api/scans/{scan_id}/reanalyze` (US1, US6, US9)

- For a `filed` scan, `folder`, `current_filename`, and `status` are never changed.
  `suggested_folder` and `suggested_filename` carry the new suggestion.
- A scan with `duplicate_of` set is never moved to `filed` by re-analysis.
- **404** when `file_state` is `missing`.

### DELETE `/api/scans/{scan_id}` (US3)

| Case | Baseline | Now |
|------|----------|-----|
| Storage rejects the trash request | 200, record removed | **502**, record kept |
| File not found in storage | 200 | 200 |
| `trash_in_drive=true`, storage disconnected, scan has a file ID | 200, record removed, file untouched | **400**, record kept |
| `trash_in_drive=false` | 200 | 200 |

Deleting a scan also clears `duplicate_of` on scans that pointed to it.

### POST `/api/scans/upload` (US9)

A byte-identical upload is stored in the review folder with `duplicate_of` set. Still 200.

### GET `/api/settings` (US7, US11)

Adds `default_currency`. Each entry in `folders` adds `id`. `storage_folder_id` is not
returned.

### PUT `/api/settings` (US7, US10, US11, US12)

| Field | Change |
|-------|--------|
| `folders[].id` | Optional. Send back the `id` received from GET to rename a folder; omit for a new one. |
| `default_currency` | New, optional, default `USD`. Three letters in any case; **422** otherwise. |
| `filename_template` | **422** if it has no known placeholder or has an unknown one; the message lists the allowed placeholders |
| `gemini_model` | **422** if it does not match the allowed pattern |

New error cases:

| Status | When |
|--------|------|
| 400 | A renamed folder's new name is already used by another folder in Settings or in the archive |
| 400 | A removed folder still has filed scans; `detail` gives the folder name and count |
| 400 | A folder is renamed or removed while storage is disconnected and it has scans |
| 502 | Storage failed while renaming a folder; settings and scans are unchanged |

On success with a rename, the folder is renamed in place in storage and affected scans are
updated before the response is returned.

## Removed

No operation is removed. Internally, the AI no longer returns `suggested_filename`.

# Data Model Changes: Close Baseline Gaps

**Date**: 2026-12-05 (revised after analysis) | **Plan**: [plan.md](plan.md)

Changes relative to the baseline model in
[../001-scandesk-baseline/data-model.md](../001-scandesk-baseline/data-model.md). All are
additive. Existing rows and files keep working without a manual step.

**Naming**: everything added here uses provider-neutral names (`file_…`, `storage_…`), as
constitution v2.0.0 requires. Existing `drive_…` and `gemini_…` names are not renamed.

Tasks cite fields from this file as `Entity.field`.

## Scan (table `scans`)

| Field | Type | Default | Story | Constraint |
|-------|------|---------|-------|------------|
| `Scan.file_state` | TEXT NOT NULL | `'ok'` | US6 | One of `ok`, `external`, `missing`. `ok`: the file is in the review folder or a destination folder. `external`: the file exists but is outside the archive. `missing`: the file is trashed or deleted in storage. |
| `Scan.duplicate_of` | INTEGER, nullable | NULL | US9 | `id` of the scan this one is byte-identical to. Not a foreign key. Set to NULL when that scan is deleted and when this scan is approved. |
| `Scan.currency` | TEXT NOT NULL (existing column) | `'USD'` | US11 | Exactly three letters A–Z, stored upper case. Input is accepted in any case. From the AI's result when valid, else `AppConfig.default_currency`. Existing rows stay `USD`. |

`Scan.file_state` and `Scan.duplicate_of` are added by the startup migration with
`ALTER TABLE ... ADD COLUMN` when absent.

**New indexes**: `idx_scans_file_hash` on `file_hash` (US9); `idx_scans_file_state` on
`file_state` (US6).

**Changed meaning**:

- `suggested_filename` (US10): built by the server from `AppConfig.filename_template`, not
  returned by the AI.
- `folder` (US1): no longer changed by re-analysis when `status = 'filed'`.

**Fields a user can edit through the API**: adds `currency`.

**Update allow-list** in `ScanDatabase.update_scan`: adds `file_state`, `duplicate_of`.

### File state transitions

```text
            trashed or deleted in storage
   ok ───────────────────────────────────▶ missing
    ▲ ◀───────────────────────────────────    │
    │        restored into the archive        │ restored outside the archive
    │                                         ▼
    │        moved outside the archive     external
    └──────────────────────────────────── ◀───┘
             moved back into the archive
```

`file_state` is independent of `status`. A `missing` scan keeps its last known status and
folder. Only change detection and the full comparison write `file_state`.

**Operations by file state**:

| Operation | `ok` | `external` | `missing` |
|-----------|------|------------|-----------|
| Metadata-only edit | allowed | allowed | allowed |
| Rename, refile, approve | allowed | allowed (moves it back into the archive) | refused, 404 |
| Re-analyze | allowed | allowed | refused, 404 |
| Preview and download | allowed | allowed | refused, 404 |
| Delete with trash | allowed | allowed | not offered |
| Remove from ScanDesk only | allowed | allowed | allowed |

### Status transitions

Unchanged, with three additions:

- A scan ingested as a duplicate is always `needs_review`, whatever its confidence.
- Re-analysis never moves a scan to `filed` while `Scan.duplicate_of` is set.
- A change observed in storage can move a scan between `filed` and `needs_review` according
  to the folder the file is now in.

### New queries

| Method | Purpose | Story |
|--------|---------|-------|
| `find_by_file_hash(file_hash, exclude_drive_file_id)` | Oldest scan with this hash | US9 |
| `clear_duplicate_refs(scan_id)` | NULL `duplicate_of` where it equals `scan_id` | US9 |
| `list_file_refs()` | `id`, `drive_file_id` for every scan, for the full comparison | US6 |
| `find_by_drive_file_ids(ids)` | Scans matching a batch of changed file IDs | US6 |
| `count_filed_in_folder(name)` | Guard for folder removal | US7 |
| `rename_folder(old, new, path_prefix)` | Update `folder`, `suggested_folder`, `drive_path` | US7 |
| `repoint_review_folder(old, new)` | Update `folder` on review scans | US7 |
| `get_state(key)`, `set_state(key, value)`, `delete_state(key)` | Access `app_state` | US6 |

`get_stats` adds `missing` and `external` counts. `list_scans` accepts a `file_state` filter.

## App state (new table `app_state`)

```sql
CREATE TABLE IF NOT EXISTS app_state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
```

| Key | Value | Story |
|-----|-------|-------|
| `AppState.storage_changes_cursor` | Opaque position from which the next change listing resumes | US6 |
| `AppState.storage_changes_account` | Account identifier the cursor belongs to | US6 |

Both keys are deleted on disconnect. A missing cursor triggers the full comparison. The
cursor is opaque to everything except the storage provider that issued it.

## Settings (`AppConfig`, `config.json`)

| Field | Type | Default | Story | Constraint |
|-------|------|---------|-------|------------|
| `AppConfig.default_currency` | string | `USD` | US11 | Exactly three letters A–Z; accepted in any case, stored upper case |
| `AppConfig.filename_template` | string (existing) | `{date}_{vendor}_{title}` | US10 | Must contain at least one of `{date}`, `{vendor}`, `{title}`, `{tax_year}`, `{amount}` and no other `{...}` placeholder. `{amount}` renders with two decimal places. |
| `AppConfig.gemini_model` | string (existing) | unchanged | US12 | Matches `^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$` |

`config.json` is written with mode `0600` where the platform allows.

### Destination Folder (`FolderRule`)

| Field | Type | Default | Story | Constraint |
|-------|------|---------|-------|------------|
| `FolderRule.id` | string | generated | US7 | 12 lowercase hex characters, unique within the list. Generated for rules that lack one or that arrive with a duplicate. When `load_config` generates any, it saves the file so IDs are stable from the first run after upgrade. |
| `FolderRule.storage_folder_id` | string | `''` | US7 | The folder's identifier in storage. Filled in the first time the folder is found or created. Resolution order: this ID if it still names a live folder, otherwise the name under the archive root (then the ID is refreshed). Never sent by the browser; the server keeps it by matching `FolderRule.id`. |

Identity is by `FolderRule.id`; `name` remains unique ignoring case. A folder renamed in
storage is detected because `FolderRule.storage_folder_id` now carries a different name; the
rule's `name` and its scans are updated to match.

## Classification

| Field | Change | Story |
|-------|--------|-------|
| `Classification.suggested_filename` | Removed from the schema and the prompt | US10 |
| `Classification.currency` | Added. Optional string: "three-letter currency code of the amount, or null". Normalized to three upper-case letters, else `AppConfig.default_currency`. | US11 |

(The model is named `GeminiClassification` in the baseline and becomes the provider-neutral
`Classification` in feature 003.)

## Session (US8)

Nothing is stored per session.

| Item | Where | Constraint |
|------|-------|------------|
| `Session.password` | `SCANDESK_PASSWORD` environment variable | Never written to disk or returned. Empty or unset means sign-in is off. |
| `Session.secret` | `<data>/session_secret` | 32 random bytes, hex-encoded, mode `0600`, created on first use |
| `Session.cookie` | Browser, name `scandesk_session` | `<expiry-epoch>.<hex HMAC-SHA256(secret, expiry + ":" + sha256(password))>`; `HttpOnly`, `SameSite=Lax`, `Max-Age` 30 days |
| `Session.failed_attempts` | Memory | Keyed by the direct peer address (forwarded headers are ignored). Five failures within five minutes refuse further attempts until the oldest ages out. Every failure is answered after a fixed one-second delay. |

## Sync progress (US5)

In memory only, reported through the stats endpoint.

| Item | Constraint |
|------|------------|
| `SyncProgress.batch_limit` | 25 files per pass (a module constant) |
| `SyncProgress.in_progress` | True while a pass is running |
| `SyncProgress.inbox_remaining` | Supported inbox files seen but not yet processed after the last pass |

## Data directory after this feature

| File | Change |
|------|--------|
| `scandesk.db` | New columns, indexes, and table |
| `config.json` | New fields; mode `0600` |
| `gdrive_client.json`, `gdrive_token.json` | Unchanged |
| `session_secret` | New (only when a password is configured) |

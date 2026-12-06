# Research: Close Baseline Gaps

**Date**: 2026-12-05 (revised after analysis) | **Plan**: [plan.md](plan.md)

One entry per design choice. D-numbers refer to the "Decisions" table in [spec.md](spec.md);
the owner accepted all eight on 2026-12-05.

Two things shape every entry since the first version: the owner wants the project to stay
open to other storage and AI services (constitution v2.0.0, Principle VI), and everything new
is named provider-neutrally. Entries 5 to 7 add storage operations and are built on the
`StorageProvider` interface from feature 003.

## 1. Re-analysis of a filed scan (US1)

- **Decision**: For a filed scan, `reanalyze_scan` writes `suggested_folder`,
  `suggested_filename`, `confidence`, the metadata fields, `ai_reasoning`, and
  `extracted_text`. It no longer writes `folder`. The inspector shows a notice when
  `suggested_folder != folder` with an "Apply" control that sets the folder select only; the
  move happens only when the user saves. The filename is left alone because the inspector
  already has "Build from metadata" for that.
- **Rationale**: The baseline bug is one line (`"folder": info["suggested_folder"]` applied to
  filed scans). Moving the file automatically would refile a document the user may have
  placed deliberately, against Principle II.
- **Alternatives**: Move the file to the new suggestion automatically; ignore the new
  suggestion entirely.

## 2. Refusing storage-affecting edits while disconnected (US2)

- **Decision**: Add `StorageNotConnectedError(RuntimeError)` in a new `app/storage.py`, raised
  by `_get_service`. (The same module gets `StorageFileNotFoundError`, and in feature 003 the
  storage interface itself.) `update_scan_and_file` raises it when a rename, move, or status
  change is needed and storage is not connected, before writing anything. Routes map it to
  400.
- **Rationale**: A typed error lets every route distinguish "reconnect storage" (400, the
  user's to fix) from "storage failed" (502) without string matching. Naming it neutrally now
  avoids a rename when the interface arrives.
- **Alternatives**: Queue the change and apply it on reconnect, which adds a pending-state
  machine for a rare case.

## 3. Delete that cannot trash (US3)

- **Decision**: `trash_file` stops swallowing errors. It returns normally when the file is
  trashed or when the provider says it does not exist, and raises otherwise. `delete_scan`
  removes the record only after `trash_file` returns, and no longer skips the call when
  storage is disconnected (it lets `StorageNotConnectedError` through, giving 400).
  `trash_in_drive=false` skips storage and is what the UI uses for scans marked missing.
- **Rationale**: "Does not exist" means the goal (file not in the archive) is already met.
  Any other failure means the file is still there and must stay tracked.
- **Alternatives**: Keep the record but mark it "delete pending" and retry in the poller.

## 4. Escaping the OAuth callback page (US4)

- **Decision**: Pass the email and exception text through `html.escape` before interpolating.
- **Rationale**: Smallest correct fix; no templating engine is warranted for two strings.
- **Alternatives**: Serve a static page and pass the result in the URL fragment.

## 5. Pagination and bounded sync passes (US5)

- **Decision**: One private helper in the Google implementation, `_list_all(**list_kwargs)`,
  loops on `nextPageToken` and is used by `list_inbox_files`, `list_folders`,
  `_resolve_unique_drive_name`, and the new archive listing. Page size 200.

  Seeing every file must not mean processing every file in one go. A sync pass handles at
  most 25 inbox files; the watcher starts the next pass immediately while files remain.
  `POST /api/drive/sync` returns 202 at once by default and wakes the watcher; `wait=true`
  runs one pass in the request. Stats report `sync_in_progress` and `inbox_remaining`.
- **Rationale**: Three call sites had three different silent limits (50, 100, 500). Removing
  them without a pass limit would let one request run for the length of the backlog (one AI
  call per file). A bounded pass also suits providers with rate limits.
- **Alternatives**: Raise the page sizes, which moves the limit without removing it; a job
  queue with progress records, which is a new moving part for one user.

## 6. Detecting changes made in storage (US6, D1, D2)

- **Decision**: Add a change feed to the storage interface as an optional capability:
  `get_changes_cursor()`, `list_changes(cursor)`, and a `supports_change_feed` flag. The
  Google implementation uses the Drive Changes API. Store the opaque cursor in a new
  `app_state` table. On each poll, after the inbox pass, list changes from the stored cursor
  (all pages), and for each change whose file ID matches a scan:

  | Observed | Result |
  |----------|--------|
  | Removed, or trashed | `file_state = 'missing'` |
  | Parent is the review folder | `status = needs_review`, `file_state = 'ok'` |
  | Parent is a configured destination folder | `status = filed`, `folder = <name>`, `file_state = 'ok'` |
  | Any other parent | `file_state = 'external'`; status and folder unchanged |
  | Several parents | The first that is a known ScanDesk folder decides |
  | Always | `current_filename`, `drive_folder_id`, `drive_web_url`, `drive_path` refreshed |

  A full comparison runs when there is no cursor, when the provider rejects the cursor, when
  the connected account differs from the one stored with the cursor, or when the provider has
  no change feed at all. It records a fresh cursor first, lists every file under the review
  folder and each destination folder, and calls `get_file_meta` for scans not found there
  ("does not exist" means missing). It collects all results before writing, and writes
  nothing if any storage call fails.

  A scan marked `missing` still accepts metadata edits. Anything that needs the file (rename,
  refile, approve, re-analyze, preview) raises `StorageFileNotFoundError`, which the API
  returns as 404.

- **Rationale**: The change feed costs one call per poll when idle and reports renames,
  moves, trashing, and restores in one mechanism. Making the full comparison the path every
  provider must support, and the feed an optimization, means a future provider without a feed
  still works. Taking the cursor before the full listing means a change during the listing is
  replayed afterwards, not lost. Changes that ScanDesk itself made come back through the feed
  and are applied idempotently, since each change carries the file's current state.
- **Alternatives**: One lookup per scan on every poll (thousands of calls); check only when a
  scan is opened (stale list and search); push notifications (need public HTTPS).
- **D1/D2**: Records are marked, never deleted, so a mistaken trash in storage followed by a
  restore loses no metadata or notes.

## 7. Folder identity, rename, and removal (US7, D3)

- **Decision**: `FolderRule` gains `id` (12 hex characters, generated when absent) and
  `storage_folder_id` (the folder's identifier in storage, filled on first use). Destination
  folders are resolved by `storage_folder_id` first and by name second, the same way the
  inbox and archive settings already work. A folder renamed directly in storage is therefore
  still the right folder; change detection sees its new name and updates the rule and its
  scans to match.

  The settings screen sends each row's `id` back (never `storage_folder_id`, which stays on
  the server). On save, compare old and new lists by `id`:
  - same `id`, different name: **rename**. If a different folder in the archive already has
    the new name, refuse. Rename the folder in place, then update `folder`,
    `suggested_folder`, and `drive_path` on affected scans.
  - `id` gone: **removal**. Refuse if any filed scan has that folder. Otherwise repoint
    review scans to the fallback folder (`Personal`, else the last one in the new list).
    Leave the folder in storage alone.
  - new `id` or none: **addition**, as today.

  Validate everything first. Apply storage renames, then the database, then `config.json`. If
  a storage rename fails, rename back the ones already done and report 502.
- **Rationale**: Without `id`, "Receipts became Purchases" is indistinguishable from
  "Receipts removed, Purchases added", which is what the baseline does. Without the storage
  ID, a folder renamed in storage would be replaced by a new empty folder under the old name
  and every scan in it would be marked "Outside archive". Identity by ID with the name as a
  label is also how every storage service models folders.
- **Alternatives**: Match by list position (breaks on reorder); a separate "rename folder"
  action outside the settings form; names only, with storage-side renames documented as
  unsupported.
- **D3**: Refusing removal avoids choosing a new home for the user's documents.

## 8. Optional password (US8, D4)

- **Decision**: `SCANDESK_PASSWORD` in the environment turns sign-in on. An HTTP middleware
  in `main.py` checks a `scandesk_session` cookie on every request except `/login`,
  `/api/auth/login`, `/api/auth/status`, `/api/health`, `/favicon.ico`, and the static files
  the login page needs. Unauthenticated API calls get 401; page requests are redirected to
  `/login`.

  The cookie value is `<expiry>.<hex HMAC-SHA256>` over the expiry and a SHA-256 of the
  password, keyed by 32 random bytes kept in `<data>/session_secret` (mode `0600`). It is
  `HttpOnly`, `SameSite=Lax`, 30 days. Passwords are compared with `hmac.compare_digest`.

  Five failures from one address within five minutes return 429 until the window clears.
  Every failure is answered after a fixed one-second delay. The counter is in memory and is
  keyed by the direct peer address; `X-Forwarded-For` and similar headers are ignored because
  nothing guarantees a trusted proxy set them. With sign-in on, `/api/health` returns only
  `{"ok": true}` to unauthenticated callers.
- **Rationale**: A signed cookie needs no session store and survives restarts (FR-019).
  Including the password digest in the signature invalidates sessions when the password
  changes. `SameSite=Lax` blocks cross-site state-changing requests, all of which are
  non-GET. No dependency is added (Principle III).
- **Alternatives**: HTTP Basic (browsers offer no sign-out and resend the password on every
  request); server-side sessions in SQLite; a password stored hashed in `config.json` and
  managed in the UI (needs a first-run setup flow and a reset path).
- **Limits**: over plain HTTP the password and cookie are readable on the network. This
  protects against casual access from other devices, not an attacker who can capture LAN
  traffic. Where several devices reach ScanDesk through one address (some container network
  setups), they share one attempt limit, which fails safe: too strict, never too loose. The
  README will say both.

## 9. Duplicate detection (US9, D5)

- **Decision**: Index `file_hash`. Before classifying, look for another scan with the same
  hash. If found: skip the AI call, copy the original's metadata and extracted text, set
  `status = needs_review`, `duplicate_of = <original id>`, and a reasoning line naming the
  original. Approval clears `duplicate_of`. Deleting the original nulls it on its duplicates.
  Re-analysis refreshes a flagged duplicate's metadata but never files it: only an explicit
  approval does.
- **Rationale**: The hash is already computed and stored. A byte-identical file would get the
  same classification, so the call is wasted money. Review, not rejection, because the user
  may want both (Principle II). Without the re-analysis rule, pressing Re-analyze on a
  confident duplicate would file it and clear the flag, which is the outcome the story exists
  to prevent.
- **Alternatives**: Leave the file in the inbox (breaks "inbox empty means all seen"); trash
  it automatically; text-similarity matching to catch rescans (out of scope).

## 10. Server-built filenames (US10, D6)

- **Decision**: `file_ops.render_filename(template, fields, ext, fallback_stem)` substitutes
  `{date}`, `{vendor}`, `{title}`, `{tax_year}`, and `{amount}` (two decimal places), replaces
  whitespace inside values with `-`, then runs the existing `sanitize_filename`, which
  already collapses the doubled separators that empty values leave. If every placeholder is
  empty the fallback stem is used. `validate_filename_template` rejects unknown or absent
  placeholders; it runs as a field validator on the settings request, so a bad pattern is a
  422 like any other malformed field. `suggested_filename` is removed from the classification
  model and from the prompt. A new `POST /api/filename/render` serves the inspector's "Build
  from metadata".

  `{folder}` is deliberately not offered: a name containing the folder goes stale when the
  scan is refiled, and the folder is already where the file is.
- **Rationale**: Deterministic, testable, and honors a changed pattern everywhere, including
  the path where the model returned nothing. Filenames no longer depend on how a particular
  AI model formats text, so they stay the same if the AI provider changes (Principle II). One
  implementation on the server avoids a second copy of the rules in JavaScript.
- **Alternatives**: Keep the model's filename and check it against the pattern (cannot be
  verified reliably).
- **Consequence**: Names change slightly. The model wrote `Form-W2` for the title "Form
  W-2"; the server will write `Form-W-2`. Existing files are not renamed.

## 11. Currency (US11, D7)

- **Decision**: `AppConfig.default_currency` (three letters, accepted in any case and stored
  upper case, default `USD`). The classification model gains an optional `currency`.
  Normalization keeps a three-letter code, upper-cased, else uses the default. The existing
  `scans.currency` column stores it; no schema change. The inspector gets a currency field
  beside the amount. Display uses `Intl.NumberFormat` with the scan's code and falls back to
  `<amount> <code>` if the browser rejects the code.
- **Rationale**: The column already exists and is already written; only its value was fixed.
  Others who adopt the project will not all be in the United States.
- **Alternatives**: A fixed list of currencies; conversion to a home currency.

## 12. Free-text model name (US12, D8)

- **Decision**: Replace the `<select>` with a text input bound to a `<datalist>` of the three
  current models. The server accepts names matching `^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$`.
- **Rationale**: New models appear more often than this UI will be edited, and a fixed list
  is tied to one provider. A wrong name already fails safely: the scan goes to review with
  the service's error.
- **Alternatives**: Query the service for available models (extra call, key needed before
  the list can show).

## 13. Server address in documentation (US13)

- **Decision**: Replace `192.168.1.13` with `<server-address>` in `README.md` and
  `.env.example`. In the in-app guide, fill a span from `window.location.host`.
- **Rationale**: The browser already knows the address the user reached the app on.

## 14. Supporting changes

- **`tests/conftest.py`**: the fake and the fixture are shared by every test file, so they
  move out of `test_scandesk.py` first. Feature 003 then turns the fake into `FakeStorage`
  with a contract test suite.
- **`tests/test_upgrade.py`**: builds a database and settings file in the baseline format and
  opens them with the new code, so FR-033 is checked on every run, not only by hand.
- **README with each story**: the constitution requires documentation in the same change as
  the behavior, so there is no single documentation task at the end.
- **`requirements-dev.txt`**: `-r requirements.txt`, `pytest`, `httpx`, `reportlab`.
- **`config.json` permissions**: `chmod 0o600` after writing, matching the token files.
- **Schema migration**: the existing "add column if missing" loop is extended; `app_state`
  and the new indexes use `IF NOT EXISTS`.

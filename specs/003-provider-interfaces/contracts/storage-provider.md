# Contract: StorageProvider

**Declared in**: `app/storage.py` | **Checked by**: `tests/test_storage_contract.py`

Internal interface. It may change, and it will probably change when a second provider is
written. Types are described in [../data-model.md](../data-model.md).

## Attributes

| Attribute | Example | Use |
|-----------|---------|-----|
| `name` | `google_drive` | The value of the `storage_provider` setting |
| `display_name` | `Google Drive` | Used in messages and in the displayed file path |
| `capabilities` | empty set | Names of the optional operations this provider offers |

## Rules for every operation

- When storage is not connected, every operation except `is_connected`, `account_label`, and
  `connection_details` raises `StorageNotConnectedError`.
- Operations are safe to call from several threads.
- A folder ID of `""` means the top of the user's storage.
- Any failure that is not one of the two named errors may be raised as any exception; callers
  treat it as a service failure.

## Required operations

| Operation | Returns | Required behavior |
|-----------|---------|-------------------|
| `is_connected()` | boolean | True only when operations can be expected to work. Never raises. |
| `account_label()` | string | The connected account, for display; empty when not connected. Never raises. |
| `connection_details()` | dictionary | Facts for the provider's own connection screen. The workflow passes it through without reading it. Never raises. |
| `list_folders(parent_id="")` | list of `StoredFolder` | Folders directly inside the parent, sorted by name. Deleted folders are left out. |
| `ensure_folder(name, parent_id="")` | folder ID | Returns the existing folder of that name in the parent, or creates it. Calling it twice returns the same ID and creates one folder. |
| `resolve_folder_path(path, known_id="")` | folder ID | If `known_id` is an existing folder, returns it. Otherwise walks the `/`-separated path from the top, creating missing folders. `path` is not empty. |
| `list_files(folder_id)` | list of `StoredFile` | Files directly inside the folder, oldest first. Folders and deleted files are left out. |
| `download_file(file_id)` | bytes | The file's content. Raises `StorageFileNotFoundError` when the file does not exist. |
| `move_file(file_id, name, folder_id)` | `StoredFile` | Renames and moves the existing file in one step, keeping its ID. Does not upload. If another file in the target folder has that name (compared without case), stores it under the next free `_2`, `_3` name and returns that name. A file keeps its own name without a suffix when it is already in the folder. Raises `StorageFileNotFoundError` when the file does not exist. |
| `upload_file(name, data, mime_type, folder_id)` | `StoredFile` | Adds a new file. Same collision rule as `move_file`. |
| `trash_file(file_id)` | nothing | Deletes recoverably where the service can. Returns normally when the file is already gone or the ID is empty. Raises on any other failure. Afterward the file is not in `list_files`. |

The caller sanitizes `name` before calling. A provider stores the name it is given, apart
from the collision suffix, which it builds with `unique_name` from `app/file_ops.py`.

## Optional operations

None in this feature. An optional operation is declared in the protocol, marked optional in
its docstring, and tied to one capability name. The workflow checks
`name in storage.capabilities` before calling it and has a path that works without it.

## What the contract checks cover

Each row is at least one check in `tests/test_storage_contract.py`, written only with the
operations above.

| Behavior | Operations exercised |
|----------|----------------------|
| A folder is created once | `ensure_folder`, `list_folders` |
| A path is walked and created; a known ID wins; a stale ID falls back to the path | `resolve_folder_path` |
| Folder listing is sorted and limited to direct children | `list_folders` |
| An uploaded file can be listed and read back | `upload_file`, `list_files`, `download_file` |
| Listing is oldest first and leaves out folders | `list_files`, `ensure_folder` |
| A move keeps the ID, changes folder and name, and empties the old folder | `move_file`, `list_files` |
| A rename within the same folder does not collide with itself | `move_file` |
| A name collision gets `_2`, then `_3`, compared without case | `upload_file`, `move_file` |
| A missing file is reported the defined way | `download_file`, `move_file` |
| Trash removes the file from the listing; a second trash and an unknown ID return normally | `trash_file`, `list_files` |
| Every operation raises the defined error when not connected; the three status operations do not | all |

## Outside this contract

Connecting an account. The Google provider supplies its own routes through
`build_connection_router` in `app/gdrive_service.py`, and its own methods behind them
(`save_client_json`, `save_client_credentials`, `start_oauth_flow`, `finish_oauth_flow`,
`disconnect`). `FakeStorage` implements the ones the route tests use.

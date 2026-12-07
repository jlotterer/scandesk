# Contract: StorageProvider Additions

**Feature**: 004-append-pages | **Adds to**: [../../003-provider-interfaces/contracts/storage-provider.md](../../003-provider-interfaces/contracts/storage-provider.md)

**Declared in**: `app/storage.py` | **Checked by**: `tests/test_storage_contract.py`

Everything in the 003 contract still holds. This feature adds one required operation and one
capability name.

## New required operation

| Operation | Returns | Required behavior |
|-----------|---------|-------------------|
| `replace_file_content(file_id, data, mime_type)` | `StoredFile` | Replaces the content of an existing file. The file's ID, name, and folder are the same afterward, and `download_file` returns `data`. The returned `StoredFile` has the new size. Never creates a file. Raises `StorageFileNotFoundError` when the file does not exist, and then changes nothing. Raises `StorageNotConnectedError` when not connected. On any other failure it raises, and the content is either fully replaced or not replaced at all. |

## New capability

| Name | Meaning |
|------|---------|
| `keeps_versions` | After `replace_file_content`, the content the file had before is still recoverable through the provider's own tools, and is exempt from the provider's automatic cleanup of old versions. If the provider cannot guarantee this for a particular call, that call fails and the content is not replaced. |

A provider without `keeps_versions` still offers `replace_file_content`; the earlier content
is then gone. The workflow does not branch on the capability. It reports it to the user.

There is no operation for listing or restoring versions. Recovery is done in the provider's
own interface.

## What the contract checks cover

Each row is at least one check, written only with interface operations, and run against every
entry in `STORAGE_FACTORIES` (which now includes a fake with and a fake without
`keeps_versions`).

| Behavior | Operations exercised |
|----------|----------------------|
| Replaced content is what is read back | `upload_file`, `replace_file_content`, `download_file` |
| ID, name, and folder are unchanged, and the file is listed once | `replace_file_content`, `list_files` |
| The returned `StoredFile` has the same ID and name and the new size | `replace_file_content` |
| Other files in the folder are untouched | `replace_file_content`, `download_file` |
| A missing file is reported the defined way and nothing is created | `replace_file_content`, `list_files` |
| The defined error is raised when not connected | `replace_file_content` |
| The operation works whether or not the provider has `keeps_versions` | `replace_file_content` |
| The conformance test sees the new operation with the same signature in every provider | all |

## Google Drive provider (`tests/test_gdrive_provider.py`, offline, stub client)

What the fake cannot show:

| Behavior | Check |
|----------|-------|
| The earlier version is pinned before the content is replaced | `files.get` for `headRevisionId`, then `revisions.update` with `keepForever` on that revision, then `files.update`, in that order. A file with no head revision is not replaced |
| The replace sends content and changes nothing else | `files.update` is called with a media body, with no name in the body and no parent changes; `files.create` is not called |
| A failed pin stops the replace | When `revisions.update` fails, `files.update` is not called and the error propagates |
| A missing file maps to the neutral error | HTTP 404 from any of the three calls raises `StorageFileNotFoundError` |
| The provider declares the capability | `keeps_versions` is in `GoogleDriveStorage.capabilities` |

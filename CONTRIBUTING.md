# Contributing to ScanDesk

This guide covers how to set up and test ScanDesk, and how its storage and AI providers are
put together. Read [.specify/memory/constitution.md](.specify/memory/constitution.md) first:
it holds the rules every change follows.

## Set up and run the tests

You need Python 3.12.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m pytest -q
```

The tests run offline. Storage is an in-memory fake and the AI is a stub, both in
[tests/fakes.py](tests/fakes.py). No test contacts Google or needs an API key.

## How providers fit in

ScanDesk files documents with the help of two outside services: one that stores the documents
and one that reads them. Each sits behind an interface.

| | Interface | First implementation |
|---|---|---|
| Storage | `StorageProvider` in [app/storage.py](app/storage.py) | `GoogleDriveStorage` in [app/gdrive_service.py](app/gdrive_service.py) |
| AI | `Classifier` in [app/classifier.py](app/classifier.py) | `GeminiClassifier` in [app/gemini_service.py](app/gemini_service.py) |

The filing workflow ([app/processor.py](app/processor.py)), the polling loop
([app/watcher.py](app/watcher.py)), and the routes ([app/main.py](app/main.py)) use only the
interfaces. [app/providers.py](app/providers.py) is the one place that reads the
`storage_provider` and `ai_provider` settings and builds the objects.

Two rules are enforced by [tests/test_provider_boundaries.py](tests/test_provider_boundaries.py):

- A provider's library is imported only in that provider's own module.
- A provider's module is imported only by `app/providers.py`.

### What is not supported

- **The interfaces are internal.** They were shaped by what Google Drive and Gemini need.
  Expect them to change when a second provider is written. No compatibility is promised.
- **There is no plugin loading.** The only way to add a provider is to change ScanDesk's own
  code, as described below.
- **One provider of each kind runs at a time.** The settings screen offers no choice.
- **Connecting an account is not part of the interface.** Each storage service signs in
  differently, so a storage provider supplies its own routes and screens.
- **Existing names are kept.** Stored columns (`drive_file_id`), settings (`drive_inbox_folder`,
  `gemini_api_key`), and addresses (`/api/drive/…`) keep their names whichever provider is in
  use. New names are neutral.

## The storage interface

A storage provider has three attributes:

| Attribute | Example | Use |
|---|---|---|
| `name` | `google_drive` | The value of the `storage_provider` setting |
| `display_name` | `Google Drive` | Used in messages and in the displayed file path |
| `capabilities` | `frozenset()` | Names of the optional operations it offers |

It offers these operations. All are required.

| Operation | What it does |
|---|---|
| `is_connected()` | Says whether operations can be expected to work. Never raises. |
| `account_label()` | Returns the connected account for display, or an empty string. Never raises. |
| `connection_details()` | Returns facts for the provider's own connection screen. The workflow passes it through unread. Never raises. |
| `list_folders(parent_id="")` | Lists the folders directly inside a folder, sorted by name. |
| `ensure_folder(name, parent_id="")` | Returns the ID of a folder, creating it only if it does not exist. |
| `resolve_folder_path(path, known_id="")` | Returns `known_id` if that folder exists; otherwise walks a `/`-separated path from the top, creating what is missing. |
| `list_files(folder_id)` | Lists the files directly inside a folder, oldest first. |
| `download_file(file_id)` | Returns a file's content. |
| `move_file(file_id, name, folder_id)` | Renames and moves a file in place, keeping its ID. Never uploads. |
| `upload_file(name, data, mime_type, folder_id)` | Adds a new file. |
| `replace_file_content(file_id, data, mime_type)` | Replaces a file's content in place. The ID, name, folder, and link stay the same. |
| `trash_file(file_id)` | Deletes recoverably. Returns normally if the file is already gone. |

Rules that apply to every operation:

- A folder ID of `""` means the top of the user's storage.
- When storage is not connected, every operation except the first three raises
  `StorageNotConnectedError`.
- `download_file`, `move_file`, and `replace_file_content` raise `StorageFileNotFoundError`
  when the file does not exist.
- `replace_file_content` replaces the content fully or not at all. A provider that declares
  `keeps_versions` fails the call, and leaves the content as it was, if it cannot keep the
  earlier version.
- A file is never overwritten. If the name is taken in the target folder, `move_file` and
  `upload_file` store the file under the next free `_2`, `_3` name and return that name. Build
  the name with `unique_name` from [app/file_ops.py](app/file_ops.py), so the rule is the same
  for every provider.
- The workflow sanitizes a filename before it calls storage. A provider stores the name it is
  given.
- Operations are safe to call from several threads.

Storage operations return `StoredFile` and `StoredFolder` objects, defined next to the
interface. `StoredFile.web_url` is always filled.

### Optional operations

There are no optional operations yet. There is one optional guarantee, declared the same
way:

| Name in `capabilities` | Guarantee |
|---|---|
| `keeps_versions` | `replace_file_content` leaves the content the file had before recoverable in the storage service, for as long as the service allows. |

A provider without `keeps_versions` still replaces content. The workflow then tells the user
that the earlier version was not kept.

When a storage service cannot offer an operation that another can:

1. Declare the operation in `StorageProvider` and say in its docstring that it is optional.
2. Tie it to one name, and add that name to `capabilities` in each provider that offers it.
3. In the workflow, check `name in storage.capabilities` before calling it, and provide a
   path that works without it.

## The classifier interface

A classifier has four attributes:

| Attribute | Use |
|---|---|
| `name` | The value of the `ai_provider` setting |
| `display_name` | Used in the "analysis failed" message |
| `not_configured_note` | Stored as the reason on a scan that was not analyzed |
| `not_configured_detail` | The response when re-analysis is requested and the classifier is not configured |

It offers two operations:

| Operation | What it does |
|---|---|
| `is_configured()` | Says whether the provider has what it needs to run, such as an API key. Never raises. |
| `classify(request)` | Reads the document in a `ClassificationRequest` and returns a `Classification`. Raises on any failure. |

The provider owns how the request is worded and sent, how the reply is parsed, its own size
limits, and reading its own settings.

The provider does not validate the result. The workflow passes every result through
`normalize_classification` in `app/classifier.py`, which matches the folder to the configured
list, caps confidence when no folder matched, and cleans the date, tags, and tax year. This
way every provider's results are treated alike, and a scan is auto-filed only on a validated
result.

## Check that a storage provider is correct

[tests/test_storage_contract.py](tests/test_storage_contract.py) states how every storage
operation must behave. It uses only the interface, so it runs against any provider.

```bash
python -m pytest -q tests/test_storage_contract.py
```

A provider is correct when it passes. To run the checks against a new provider, add one entry
to `STORAGE_FACTORIES` in [tests/fakes.py](tests/fakes.py). An entry is a name and a function
that returns a connected provider and a function that disconnects it.

The list has two fakes: one that declares `keeps_versions` and one that does not. Every check
runs against both, so a check must not assume the capability.

The checks need a working store, so the Google Drive provider does not run them. Its own
offline tests are in [tests/test_gdrive_provider.py](tests/test_gdrive_provider.py). They
inject a stub client and check what the fake cannot show: the requests sent, query escaping,
and how Google's errors map to the two neutral errors.

## Add a storage provider

1. Write a class in a new module under `app/` that offers every operation above. Import the
   service's library only there.
2. Add the provider's name to `STORAGE_PROVIDERS` in `app/providers.py` and a branch to
   `build_storage`. If the service needs account-connection routes, return them from
   `build_connection_router`.
3. Add a factory to `STORAGE_FACTORIES`, or write offline tests against a stub client if the
   provider cannot run without its service.
4. Run the full suite. `tests/test_provider_boundaries.py` and the conformance tests in
   `tests/test_storage_contract.py` check the new module too.

Adding an AI provider follows the same steps with `AI_PROVIDERS`, `build_classifier`, and the
conformance test in [tests/test_classifier.py](tests/test_classifier.py).

## Change an interface

When an operation is added or changed, change these together, in one commit:

- the protocol in `app/storage.py` or `app/classifier.py`;
- every provider;
- the fake or stub in `tests/fakes.py`;
- the contract checks;
- the tables in this guide.

## Specs

Features are specified, planned, and tasked with
[Spec Kit](https://github.com/github/spec-kit) under [specs/](specs/). The provider interfaces
are feature [003-provider-interfaces](specs/003-provider-interfaces/). Feature
[004-append-pages](specs/004-append-pages/) added `replace_file_content` and the
`keeps_versions` guarantee. The [README](README.md#development) lists every feature and its
state.

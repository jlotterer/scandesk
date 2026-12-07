"""The storage interface: what the filing workflow needs from a document store.

The workflow knows only this module. Each storage service is one class elsewhere that offers
these operations. `tests/test_storage_contract.py` states how each operation must behave.

Internal interface. It may change when a second storage provider is written.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, FrozenSet, List, Optional, Protocol


class StorageNotConnectedError(RuntimeError):
    """The storage provider has no usable connection; the user must connect or reconnect it."""


class StorageFileNotFoundError(FileNotFoundError):
    """The file a scan refers to no longer exists in storage."""


@dataclass(frozen=True)
class StoredFile:
    """What storage reports about one file."""

    id: str
    name: str
    parent_id: str = ""
    mime_type: str = ""
    size: Optional[int] = None
    modified_at: Optional[datetime] = None
    web_url: str = ""


@dataclass(frozen=True)
class StoredFolder:
    """What storage reports about one folder."""

    id: str
    name: str


class StorageProvider(Protocol):
    """One service that holds the user's documents.

    Rules for every operation:

    - When storage is not connected, every operation except `is_connected`, `account_label`,
      and `connection_details` raises `StorageNotConnectedError`.
    - Operations are safe to call from several threads.
    - A folder ID of `""` means the top of the user's storage.
    - The caller sanitizes a filename before passing it. A provider stores the name it is
      given, apart from a collision suffix built with `file_ops.unique_name`.

    An operation that not every service can offer is declared here, marked optional in its
    docstring, and tied to one name in `capabilities`. The workflow checks
    `name in storage.capabilities` before calling it and has a path that works without it.
    There are no optional operations yet.

    A capability can also name a guarantee that not every service can give:

    - `keeps_versions`: after `replace_file_content`, the content the file had before is
      still recoverable through the provider's own tools, and is exempt from the provider's
      automatic cleanup of old versions.
    """

    name: str
    """The value of the `storage_provider` setting."""

    display_name: str
    """Used in messages and in the displayed file path."""

    capabilities: FrozenSet[str]
    """Names of the optional operations this provider offers."""

    def is_connected(self) -> bool:
        """True only when operations can be expected to work. Never raises."""
        ...

    def account_label(self) -> str:
        """The connected account, for display; empty when not connected. Never raises."""
        ...

    def connection_details(self) -> Dict[str, Any]:
        """Facts for the provider's own connection screen. Never raises.

        The workflow passes this through without reading it.
        """
        ...

    def list_folders(self, parent_id: str = "") -> List[StoredFolder]:
        """Folders directly inside the parent, sorted by name, leaving out deleted ones."""
        ...

    def ensure_folder(self, name: str, parent_id: str = "") -> str:
        """Return the ID of the folder of that name in the parent, creating it if needed.

        Calling it twice returns the same ID and creates one folder.
        """
        ...

    def resolve_folder_path(self, path: str, known_id: str = "") -> str:
        """Return a folder ID for a `/`-separated path from the top.

        If `known_id` is an existing folder, it is returned. Otherwise the path is walked,
        creating missing folders. `path` is not empty.
        """
        ...

    def list_files(self, folder_id: str) -> List[StoredFile]:
        """Files directly inside the folder, oldest first. Leaves out folders and deleted files."""
        ...

    def download_file(self, file_id: str) -> bytes:
        """The file's content. Raises `StorageFileNotFoundError` when the file does not exist."""
        ...

    def move_file(self, file_id: str, name: str, folder_id: str) -> StoredFile:
        """Rename and move an existing file in one step, keeping its ID. Never uploads.

        If another file in the target folder has that name (compared without case), the file
        is stored under the next free `_2`, `_3` name, which is returned. A file already in
        the folder keeps its own name without a suffix. Raises `StorageFileNotFoundError`
        when the file does not exist.
        """
        ...

    def upload_file(self, name: str, data: bytes, mime_type: str, folder_id: str) -> StoredFile:
        """Add a new file. Same collision rule as `move_file`."""
        ...

    def replace_file_content(self, file_id: str, data: bytes, mime_type: str) -> StoredFile:
        """Replace the content of an existing file, keeping its ID, name, and folder.

        Afterward `download_file` returns `data`, and the returned `StoredFile` has the new
        size. Never creates a file. Raises `StorageFileNotFoundError` when the file does not
        exist, and then changes nothing. On any other failure it raises, and the content is
        either fully replaced or not replaced at all.

        A provider with the `keeps_versions` capability keeps the earlier content
        recoverable. If it cannot guarantee that for this call, the call fails and the
        content is not replaced.
        """
        ...

    def trash_file(self, file_id: str) -> None:
        """Delete recoverably where the service can.

        Returns normally when the file is already gone or the ID is empty. Raises on any
        other failure. Afterward the file is not in `list_files`.
        """
        ...

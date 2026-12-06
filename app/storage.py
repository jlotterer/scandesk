"""Provider-neutral storage error types shared by the workflow and every storage provider."""

from __future__ import annotations


class StorageNotConnectedError(RuntimeError):
    """The storage provider has no usable connection; the user must connect or reconnect it."""


class StorageFileNotFoundError(FileNotFoundError):
    """The file a scan refers to no longer exists in storage."""

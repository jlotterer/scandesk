"""Test doubles for the two provider interfaces: an in-memory store and a stub classifier.

`FakeStorage` offers exactly the `StorageProvider` operations and passes
`tests/test_storage_contract.py`. It changes in the same change as the interface.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Tuple

from app.classifier import Classification, ClassificationRequest
from app.config import AppConfig
from app.file_ops import unique_name
from app.storage import (
    StorageFileNotFoundError,
    StorageNotConnectedError,
    StorageProvider,
    StoredFile,
    StoredFolder,
)

ROOT = "root"  # the fake's own ID for the top of storage; callers pass ""


class FakeStorage:
    """In-memory storage provider.

    Tests read `files` and `folders` directly. Each file is a dictionary with `id`, `name`,
    `parent`, `data`, `mimeType`, `trashed`, `webViewLink`, and `versions` (the content the
    file had before each `replace_file_content`, oldest first).

    Built with `keeps_versions=False`, it stands in for a provider that cannot keep earlier
    content: `versions` then stays empty.
    """

    name = "fake"
    display_name = "Google Drive"  # the HTTP tests pin today's wording, which names it
    capabilities: FrozenSet[str] = frozenset({"keeps_versions"})

    def __init__(self, data_dir: Optional[Path] = None, keeps_versions: bool = True) -> None:
        self.data_dir = data_dir
        if not keeps_versions:
            self.capabilities = frozenset()
        self.fail_replace = False
        self.connected = True
        self.user_email = "owner@example.com"
        self.client_saved = False
        self.fail_trash = False
        self._seq = 0
        self.folders: Dict[str, Dict[str, str]] = {ROOT: {"id": ROOT, "name": "My Drive", "parent": ""}}
        self.files: Dict[str, Dict[str, Any]] = {}

    # ─── Helpers ──────────────────────────────────────────────────────────────

    def _next_id(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}_{self._seq}"

    def _require_connected(self) -> None:
        if not self.connected:
            raise StorageNotConnectedError(
                "Google Drive is not connected. Open Settings → Google Drive to sign in."
            )

    def _require_file(self, file_id: str) -> Dict[str, Any]:
        if file_id not in self.files:
            raise StorageFileNotFoundError(
                "This file was not found in Google Drive. "
                "It may have been deleted or moved to Trash there."
            )
        return self.files[file_id]

    def _names_in(self, folder_id: str, exclude_id: str = "") -> List[str]:
        return [
            f["name"]
            for f in self.files.values()
            if f["parent"] == folder_id and not f["trashed"] and f["id"] != exclude_id
        ]

    def _stored(self, f: Dict[str, Any]) -> StoredFile:
        return StoredFile(
            id=f["id"],
            name=f["name"],
            parent_id=f["parent"],
            mime_type=f["mimeType"],
            size=len(f["data"]),
            modified_at=None,
            web_url=f["webViewLink"],
        )

    def _add_file(self, name: str, data: bytes, mime_type: str, parent: str) -> Dict[str, Any]:
        fid = self._next_id("file")
        self.files[fid] = {
            "id": fid,
            "name": name,
            "parent": parent,
            "data": data,
            "mimeType": mime_type,
            "trashed": False,
            "webViewLink": f"https://drive.google.com/file/d/{fid}/view",
            "versions": [],
        }
        return self.files[fid]

    def drop_into_inbox(self, cfg: AppConfig, name: str, data: bytes) -> str:
        """Test helper: simulate the scanner's cloud service placing a file in the inbox."""
        inbox_id = self.resolve_folder_path(cfg.drive_inbox_folder, cfg.drive_inbox_folder_id)
        return self._add_file(name, data, "application/pdf", inbox_id)["id"]

    # ─── StorageProvider operations ───────────────────────────────────────────

    def is_connected(self) -> bool:
        return self.connected

    def account_label(self) -> str:
        return self.user_email if self.connected else ""

    def connection_details(self) -> Dict[str, Any]:
        return self.get_status()

    def list_folders(self, parent_id: str = "") -> List[StoredFolder]:
        self._require_connected()
        parent = parent_id or ROOT
        found = [
            StoredFolder(id=f["id"], name=f["name"])
            for f in self.folders.values()
            if f["parent"] == parent
        ]
        return sorted(found, key=lambda folder: folder.name)

    def ensure_folder(self, name: str, parent_id: str = "") -> str:
        self._require_connected()
        parent = parent_id or ROOT
        for fid, f in self.folders.items():
            if f["name"] == name and f["parent"] == parent:
                return fid
        fid = self._next_id("fld")
        self.folders[fid] = {"id": fid, "name": name, "parent": parent}
        return fid

    def resolve_folder_path(self, path: str, known_id: str = "") -> str:
        self._require_connected()
        if known_id and known_id in self.folders:
            return known_id
        parent = ""
        for seg in [s.strip() for s in path.replace("\\", "/").split("/") if s.strip()]:
            parent = self.ensure_folder(seg, parent)
        return parent

    def list_files(self, folder_id: str) -> List[StoredFile]:
        self._require_connected()
        parent = folder_id or ROOT
        return [
            self._stored(f)
            for f in self.files.values()  # insertion order is oldest first
            if f["parent"] == parent and not f["trashed"]
        ]

    def download_file(self, file_id: str) -> bytes:
        self._require_connected()
        return self._require_file(file_id)["data"]

    def move_file(self, file_id: str, name: str, folder_id: str) -> StoredFile:
        self._require_connected()
        f = self._require_file(file_id)
        parent = folder_id or ROOT
        f["name"] = unique_name(name, self._names_in(parent, exclude_id=file_id))
        f["parent"] = parent
        return self._stored(f)

    def upload_file(self, name: str, data: bytes, mime_type: str, folder_id: str) -> StoredFile:
        self._require_connected()
        parent = folder_id or ROOT
        final_name = unique_name(name, self._names_in(parent))
        return self._stored(self._add_file(final_name, data, mime_type, parent))

    def replace_file_content(self, file_id: str, data: bytes, mime_type: str) -> StoredFile:
        self._require_connected()
        f = self._require_file(file_id)
        if self.fail_replace:
            raise RuntimeError("Simulated Google Drive failure while replacing the file's content")
        if "keeps_versions" in self.capabilities:
            f["versions"].append(f["data"])
        f["data"] = data
        f["mimeType"] = mime_type
        return self._stored(f)

    def trash_file(self, file_id: str) -> None:
        """Trash a file. A file that no longer exists counts as done; any other failure raises."""
        if not file_id:
            return
        self._require_connected()
        if self.fail_trash:
            raise RuntimeError("Simulated Google Drive failure while trashing the file")
        if file_id in self.files:
            self.files[file_id]["trashed"] = True

    # ─── Connection methods the route tests use (outside the contract) ────────

    def get_status(self) -> Dict[str, Any]:
        return {
            "has_client_credentials": self.client_saved,
            "client_id_masked": "test-client…apps" if self.client_saved else "",
            "connected": self.connected,
            "user_email": self.user_email if self.connected else "",
            "redirect_uri": "http://127.0.0.1:8765/api/drive/callback",
        }

    def save_client_credentials(self, client_id: str, client_secret: str) -> Dict[str, Any]:
        self.client_saved = bool(client_id.strip() and client_secret.strip())
        return self.get_status()


class StubClassifier:
    """A classifier that returns a prepared result or raises a prepared error."""

    name = "stub"
    display_name = "Gemini"  # the HTTP tests pin today's wording, which names it
    not_configured_note = (
        "Gemini API key not configured yet — add it in Settings → Gemini & Filing to enable automatic AI naming & filing."
    )
    not_configured_detail = "Gemini API key is not configured. Add it in Settings → Gemini & Filing first."

    def __init__(self) -> None:
        self.configured = True
        self.result: Optional[Classification] = None
        self.error: Optional[Exception] = None
        self.requests: List[ClassificationRequest] = []

    def is_configured(self) -> bool:
        return self.configured

    def classify(self, request: ClassificationRequest) -> Classification:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        if self.result is None:
            raise RuntimeError("StubClassifier has no prepared result")
        return self.result


# ─── Providers the storage contract checks run against ───────────────────────
#
# Each factory returns a connected provider and a function that disconnects it. To run the
# checks against a new provider, add one entry here.


def _fake_storage_factory(tmp_path: Path) -> Tuple[StorageProvider, Callable[[], None]]:
    storage = FakeStorage(tmp_path)

    def disconnect() -> None:
        storage.connected = False

    return storage, disconnect


def _fake_storage_without_versions_factory(tmp_path: Path) -> Tuple[StorageProvider, Callable[[], None]]:
    storage = FakeStorage(tmp_path, keeps_versions=False)

    def disconnect() -> None:
        storage.connected = False

    return storage, disconnect


STORAGE_FACTORIES: List[Tuple[str, Callable[[Path], Tuple[StorageProvider, Callable[[], None]]]]] = [
    ("fake", _fake_storage_factory),
    ("fake-without-versions", _fake_storage_without_versions_factory),
]

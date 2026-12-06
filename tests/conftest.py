"""Shared test helpers: an in-memory storage fake and an isolated app fixture."""

from __future__ import annotations

import io
import os
from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

os.environ["SCANDESK_DISABLE_WATCHER"] = "1"

from app.config import AppConfig, FolderRule  # noqa: E402
from app.database import ScanDatabase  # noqa: E402
from app.file_ops import sanitize_filename  # noqa: E402
from app.main import app, state  # noqa: E402
from app.processor import ScanProcessor  # noqa: E402
from app.storage import StorageNotConnectedError  # noqa: E402


def make_pdf_bytes(lines: List[str]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    y = 750
    for line in lines:
        c.drawString(72, y, line)
        y -= 20
    c.save()
    return buf.getvalue()


class FakeGoogleDriveService:
    """In-memory Google Drive simulator verifying folder creation, atomic moves, uploads, and trash."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.connected = True
        self.user_email = "owner@example.com"
        self.client_saved = False
        self.fail_trash = False
        self._seq = 0
        self.folders: Dict[str, Dict[str, str]] = {"root": {"id": "root", "name": "My Drive", "parent": ""}}
        self.files: Dict[str, Dict[str, Any]] = {}

    def _next_id(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}_{self._seq}"

    def _require_connected(self) -> None:
        if not self.connected:
            raise StorageNotConnectedError(
                "Google Drive is not connected. Open Settings → Google Drive to sign in."
            )

    def is_connected(self) -> bool:
        return self.connected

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

    def ensure_folder(self, name: str, parent_id: str = "root") -> str:
        self._require_connected()
        for fid, f in self.folders.items():
            if f["name"] == name and f["parent"] == parent_id:
                return fid
        fid = self._next_id("fld")
        self.folders[fid] = {"id": fid, "name": name, "parent": parent_id}
        return fid

    def ensure_folder_path(self, folder_path: str, explicit_id: str = "") -> str:
        self._require_connected()
        if explicit_id and explicit_id in self.folders:
            return explicit_id
        parent = "root"
        for seg in [s.strip() for s in folder_path.split("/") if s.strip()]:
            parent = self.ensure_folder(seg, parent)
        return parent

    def ensure_archive_structure(self, cfg: AppConfig) -> Dict[str, Any]:
        self._require_connected()
        archive_id = self.ensure_folder_path(cfg.drive_archive_folder, cfg.drive_archive_folder_id)
        review_id = self.ensure_folder(cfg.review_subfolder, archive_id)
        folder_ids = {r.name: self.ensure_folder(r.name, archive_id) for r in cfg.folders}
        return {"archive_id": archive_id, "review_id": review_id, "folder_ids": folder_ids}

    def list_folders(self, parent_id: str = "root") -> List[Dict[str, str]]:
        self._require_connected()
        return [
            {"id": f["id"], "name": f["name"]}
            for f in self.folders.values()
            if f["parent"] == parent_id
        ]

    def drop_into_inbox(self, cfg: AppConfig, name: str, data: bytes) -> str:
        """Test helper: simulate ScanSnap Cloud placing a file in the inbox."""
        inbox_id = self.ensure_folder_path(cfg.drive_inbox_folder, cfg.drive_inbox_folder_id)
        fid = self._next_id("file")
        self.files[fid] = {
            "id": fid,
            "name": name,
            "parent": inbox_id,
            "data": data,
            "mimeType": "application/pdf",
            "trashed": False,
            "webViewLink": f"https://drive.google.com/file/d/{fid}/view",
        }
        return fid

    def list_inbox_files(self, cfg: AppConfig) -> List[Dict[str, Any]]:
        self._require_connected()
        inbox_id = self.ensure_folder_path(cfg.drive_inbox_folder, cfg.drive_inbox_folder_id)
        return [
            {
                "id": f["id"],
                "name": f["name"],
                "mimeType": f["mimeType"],
                "size": len(f["data"]),
                "webViewLink": f["webViewLink"],
            }
            for f in self.files.values()
            if f["parent"] == inbox_id and not f["trashed"]
        ]

    def download_file_bytes(self, file_id: str) -> bytes:
        self._require_connected()
        return self.files[file_id]["data"]

    def _unique_name(self, parent_id: str, desired: str, exclude_id: str = "") -> str:
        existing = {
            f["name"].lower()
            for f in self.files.values()
            if f["parent"] == parent_id and not f["trashed"] and f["id"] != exclude_id
        }
        if desired.lower() not in existing:
            return desired
        stem, ext = Path(desired).stem, Path(desired).suffix
        n = 2
        while f"{stem}_{n}{ext}".lower() in existing:
            n += 1
        return f"{stem}_{n}{ext}"

    def move_and_rename_file(self, file_id: str, desired_name: str, target_folder_id: str, ext: str = ".pdf") -> Dict[str, Any]:
        self._require_connected()
        sanitized = sanitize_filename(desired_name, expected_ext=ext)
        unique = self._unique_name(target_folder_id, sanitized, exclude_id=file_id)
        f = self.files[file_id]
        f["parent"] = target_folder_id
        f["name"] = unique
        return {"id": file_id, "name": unique, "webViewLink": f["webViewLink"]}

    def upload_file_bytes(self, desired_name: str, data: bytes, mime_type: str, target_folder_id: str, ext: str = ".pdf") -> Dict[str, Any]:
        self._require_connected()
        sanitized = sanitize_filename(desired_name, expected_ext=ext)
        unique = self._unique_name(target_folder_id, sanitized)
        fid = self._next_id("file")
        self.files[fid] = {
            "id": fid,
            "name": unique,
            "parent": target_folder_id,
            "data": data,
            "mimeType": mime_type,
            "trashed": False,
            "webViewLink": f"https://drive.google.com/file/d/{fid}/view",
        }
        return {"id": fid, "name": unique, "webViewLink": self.files[fid]["webViewLink"]}

    def trash_file(self, file_id: str) -> None:
        """Trash a file. A file that no longer exists counts as done; any other failure raises."""
        if not file_id:
            return
        self._require_connected()
        if self.fail_trash:
            raise RuntimeError("Simulated Google Drive failure while trashing the file")
        if file_id in self.files:
            self.files[file_id]["trashed"] = True


@pytest.fixture()
def isolated_drive_app(tmp_path: Path, monkeypatch):
    import app.config as cfg_mod

    data_dir = tmp_path / "data"
    monkeypatch.setattr(cfg_mod, "DATA_DIR", data_dir)
    monkeypatch.setattr(cfg_mod, "CONFIG_PATH", data_dir / "config.json")

    cfg = AppConfig(
        drive_inbox_folder="ScanSnap",
        drive_archive_folder="Scans Archive",
        gemini_api_key="AIzaSyTestFakeKey123456789",
        confidence_threshold=0.80,
        auto_file_enabled=True,
        folders=[
            FolderRule(name="Taxes", description="Tax forms and IRS notices"),
            FolderRule(name="Medical", description="Medical bills and EOBs"),
            FolderRule(name="Utilities", description="Electric and gas bills"),
            FolderRule(name="Banking", description="Bank statements"),
        ],
    )
    fake_drive = FakeGoogleDriveService(data_dir)

    state._cfg = cfg
    state.db = ScanDatabase(db_path=tmp_path / "test.db")
    state.drive = fake_drive
    state.processor = ScanProcessor(state.db, fake_drive, state.get_config)

    with TestClient(app) as client:
        yield client, fake_drive, cfg

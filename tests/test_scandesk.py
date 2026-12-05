"""End-to-end tests for ScanDesk (Google Drive Edition)."""

from __future__ import annotations

import io
import os
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

os.environ["SCANDESK_DISABLE_WATCHER"] = "1"

from app.config import AppConfig, FolderRule  # noqa: E402
from app.database import ScanDatabase  # noqa: E402
from app.file_ops import sanitize_filename  # noqa: E402
from app.gemini_service import GeminiClassification  # noqa: E402
from app.main import app, state  # noqa: E402
from app.processor import ScanProcessor  # noqa: E402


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
        self.user_email = "jeffrey@example.com"
        self.client_saved = False
        self._seq = 0
        self.folders: Dict[str, Dict[str, str]] = {"root": {"id": "root", "name": "My Drive", "parent": ""}}
        self.files: Dict[str, Dict[str, Any]] = {}

    def _next_id(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}_{self._seq}"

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
        for fid, f in self.folders.items():
            if f["name"] == name and f["parent"] == parent_id:
                return fid
        fid = self._next_id("fld")
        self.folders[fid] = {"id": fid, "name": name, "parent": parent_id}
        return fid

    def ensure_folder_path(self, folder_path: str, explicit_id: str = "") -> str:
        if explicit_id and explicit_id in self.folders:
            return explicit_id
        parent = "root"
        for seg in [s.strip() for s in folder_path.split("/") if s.strip()]:
            parent = self.ensure_folder(seg, parent)
        return parent

    def ensure_archive_structure(self, cfg: AppConfig) -> Dict[str, Any]:
        archive_id = self.ensure_folder_path(cfg.drive_archive_folder, cfg.drive_archive_folder_id)
        review_id = self.ensure_folder(cfg.review_subfolder, archive_id)
        folder_ids = {r.name: self.ensure_folder(r.name, archive_id) for r in cfg.folders}
        return {"archive_id": archive_id, "review_id": review_id, "folder_ids": folder_ids}

    def list_folders(self, parent_id: str = "root") -> List[Dict[str, str]]:
        return [
            {"id": f["id"], "name": f["name"]}
            for f in self.folders.values()
            if f["parent"] == parent_id
        ]

    def drop_into_inbox(self, cfg: AppConfig, name: str, data: bytes) -> str:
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
        sanitized = sanitize_filename(desired_name, expected_ext=ext)
        unique = self._unique_name(target_folder_id, sanitized, exclude_id=file_id)
        f = self.files[file_id]
        f["parent"] = target_folder_id
        f["name"] = unique
        return {"id": file_id, "name": unique, "webViewLink": f["webViewLink"]}

    def upload_file_bytes(self, desired_name: str, data: bytes, mime_type: str, target_folder_id: str, ext: str = ".pdf") -> Dict[str, Any]:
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


def test_filename_sanitization():
    assert sanitize_filename('2026-01-15: PG&E / Bill?.pdf', '.pdf') == "2026-01-15-PG&E-Bill.pdf"
    assert sanitize_filename("CON", ".pdf") == "CON_scan.pdf"


def test_google_drive_end_to_end_workflow(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app

    # 1. ScanSnap Cloud drops W-2 into Google Drive 'ScanSnap' inbox -> auto-filed to 'Taxes'
    w2_bytes = make_pdf_bytes([
        "FORM W-2 Wage and Tax Statement 2025",
        "Employer: Northstar Robotics Inc.",
        "Control Number: NR-992847-X",
        "Box 1 Wages: $118,450.00",
    ])
    w2_drive_id = fake_drive.drop_into_inbox(cfg, "20260201_001.pdf", w2_bytes)

    high_conf = GeminiClassification(
        document_date="2026-01-31",
        vendor="Northstar Robotics",
        title="Form W-2",
        suggested_filename="2026-01-31_Northstar-Robotics_Form-W2",
        folder="Taxes",
        confidence=0.96,
        amount=118450.00,
        tax_year=2025,
        tags=["w2", "employer"],
        summary="2025 Form W-2 wage statement.",
        reasoning="Clearly labeled Form W-2.",
    )
    with patch("app.processor.analyze_document_with_gemini", return_value=high_conf):
        r_sync = client.post("/api/drive/sync")

    assert r_sync.status_code == 200
    assert r_sync.json()["processed_count"] == 1
    rec1 = r_sync.json()["items"][0]
    assert rec1["status"] == "filed"
    assert rec1["drive_file_id"] == w2_drive_id
    assert fake_drive.files[w2_drive_id]["name"] == "2026-01-31_Northstar-Robotics_Form-W2.pdf"
    assert fake_drive.folders[fake_drive.files[w2_drive_id]["parent"]]["name"] == "Taxes"

    # 2. ScanSnap Cloud drops ambiguous dental bill -> held in '_NeedsReview' on Google Drive
    dental_bytes = make_pdf_bytes([
        "Bayview Dental Studio",
        "Procedure: Crown prep and digital X-ray",
        "Patient Balance Due: $245.50",
    ])
    dental_id = fake_drive.drop_into_inbox(cfg, "20260302_002.pdf", dental_bytes)
    low_conf = GeminiClassification(
        document_date="2026-03-01",
        vendor="Bayview Dental",
        title="Dental Statement",
        suggested_filename="2026-03-01_Bayview-Dental_Statement",
        folder="Medical",
        confidence=0.68,
        amount=245.50,
        tax_year=2026,
        tags=["dental"],
        summary="Dental statement for $245.50.",
        reasoning="Could be Medical or Receipts.",
    )
    with patch("app.processor.analyze_document_with_gemini", return_value=low_conf):
        r_sync2 = client.post("/api/drive/sync")

    assert r_sync2.json()["processed_count"] == 1
    rec2 = r_sync2.json()["items"][0]
    assert rec2["status"] == "needs_review"
    assert fake_drive.folders[fake_drive.files[dental_id]["parent"]]["name"] == "_NeedsReview"

    # 3. Full-text search inside PDF body text
    assert client.get("/api/scans", params={"q": "NR-992847-X"}).json()["total"] == 1
    assert client.get("/api/scans", params={"q": "Crown"}).json()["total"] == 1

    # 4. Approve dental scan with edited name & folder -> moves inside Google Drive to 'Medical'
    r_approve = client.post(
        f"/api/scans/{rec2['id']}/approve",
        json={
            "folder": "Medical",
            "current_filename": "2026-03-01_Bayview-Dental_Crown-Bill.pdf",
            "notes": "Paid via HSA card",
        },
    )
    assert r_approve.status_code == 200
    assert r_approve.json()["status"] == "filed"
    assert fake_drive.files[dental_id]["name"] == "2026-03-01_Bayview-Dental_Crown-Bill.pdf"
    assert fake_drive.folders[fake_drive.files[dental_id]["parent"]]["name"] == "Medical"
    assert client.get("/api/scans", params={"q": "HSA card"}).json()["total"] == 1

    # 5. Move already-filed W-2 to Banking & rename in Google Drive
    r_patch = client.patch(
        f"/api/scans/{rec1['id']}",
        json={"folder": "Banking", "current_filename": "2026-01-31_Northstar_W2-Final.pdf"},
    )
    assert r_patch.status_code == 200
    assert fake_drive.files[w2_drive_id]["name"] == "2026-01-31_Northstar_W2-Final.pdf"
    assert fake_drive.folders[fake_drive.files[w2_drive_id]["parent"]]["name"] == "Banking"

    # 6. Inline PDF preview streams directly from Google Drive
    r_file = client.get(f"/api/scans/{rec1['id']}/file")
    assert r_file.status_code == 200
    assert r_file.headers["content-type"].startswith("application/pdf")
    assert r_file.content.startswith(b"%PDF")

    # 7. Upload directly via Web UI -> uploads to Google Drive + collision numbering (_2) + trash delete
    bill_bytes = make_pdf_bytes(["PG&E Electric Bill", "Total Due: $142.80"])
    util_ai = GeminiClassification(
        document_date="2026-11-15",
        vendor="PG&E",
        title="Electric Bill",
        suggested_filename="2026-11-15_PG-E_Electric-Bill",
        folder="Utilities",
        confidence=0.94,
        amount=142.80,
        tags=["electric"],
        summary="Monthly PG&E bill.",
        reasoning="Utility bill.",
    )
    with patch("app.processor.analyze_document_with_gemini", return_value=util_ai):
        r_up1 = client.post("/api/scans/upload", files={"file": ("a.pdf", bill_bytes, "application/pdf")})
        r_up2 = client.post("/api/scans/upload", files={"file": ("b.pdf", bill_bytes, "application/pdf")})

    assert r_up1.status_code == 200
    assert r_up2.status_code == 200
    assert r_up1.json()["current_filename"] == "2026-11-15_PG-E_Electric-Bill.pdf"
    assert r_up2.json()["current_filename"] == "2026-11-15_PG-E_Electric-Bill_2.pdf"

    # Trash duplicate in Google Drive
    dup_scan_id = r_up2.json()["id"]
    dup_drive_id = r_up2.json()["drive_file_id"]
    r_del = client.delete(f"/api/scans/{dup_scan_id}")
    assert r_del.status_code == 200
    assert fake_drive.files[dup_drive_id]["trashed"] is True

    # 8. Drive folder listing, OAuth credential saving & frontend assets
    assert client.get("/api/drive/folders").status_code == 200
    assert client.post("/api/drive/credentials", json={"client_id": "abc", "client_secret": "xyz"}).status_code == 200
    assert client.get("/").status_code == 200
    assert client.get("/static/app.js").status_code == 200

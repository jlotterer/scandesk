"""Helpers shared by the tests for merging scans and adding pages."""

from __future__ import annotations

import copy
import io
from typing import Any, Dict, List

from pypdf import PdfReader, PdfWriter

from conftest import classifier_returns, make_pdf_pages

from app.classifier import Classification
from app.main import state

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64

MSG_SAME = "A scan cannot be merged into itself."
MSG_NOT_PDF = "Only PDFs can be combined. {which} is not a PDF."
MSG_UNREADABLE = "{which} could not be read as a PDF. It may be damaged or password-protected."
MSG_NOT_CONNECTED = (
    "Google Drive is not connected, so pages cannot be added. "
    "Reconnect it in Settings → Google Drive and try again."
)
MSG_IN_PROGRESS = "Pages are already being added to one of these scans. Wait for that to finish."
MSG_STORAGE = "Could not add the pages in Google Drive, so nothing was changed: {error}"
MSG_FILE_GONE = (
    "This file was not found in Google Drive. It may have been deleted or moved to Trash there."
)

TARGET = "The scan you are adding to"
SOURCE = "The scan you are merging"
UPLOAD = "The uploaded file"

# Fields of the target that a merge or an add must leave exactly as they were.
KEPT_FIELDS = [
    "drive_file_id",
    "drive_web_url",
    "drive_path",
    "drive_folder_id",
    "original_filename",
    "current_filename",
    "folder",
    "status",
    "vendor",
    "title",
    "amount",
    "document_date",
    "tags",
    "summary",
    "confidence",
    "ai_reasoning",
    "mime_type",
]


def classification(folder: str = "Utilities", confidence: float = 0.95, title: str = "Invoice") -> Classification:
    return Classification(
        document_date="2026-05-03",
        vendor="Northwind Power",
        title=title,
        suggested_filename=f"2026-05-03_Northwind-Power_{title}",
        folder=folder,
        confidence=confidence,
        amount=120.5,
        tags=["invoice"],
        summary="An invoice.",
        reasoning="Looks like a bill.",
    )


def ingest_pdf(client, name: str, pages: List[List[str]], **kwargs) -> Dict[str, Any]:
    """Upload a PDF with one page per entry and return its scan record."""
    with classifier_returns(classification(**kwargs)):
        resp = client.post(
            "/api/scans/upload",
            files={"file": (name, make_pdf_pages(pages), "application/pdf")},
        )
    assert resp.status_code == 200, resp.text
    return resp.json()


def ingest_image(client, name: str = "photo.png") -> Dict[str, Any]:
    with classifier_returns(classification(title="Photo")):
        resp = client.post("/api/scans/upload", files={"file": (name, PNG_BYTES, "image/png")})
    assert resp.status_code == 200, resp.text
    return resp.json()


def page_texts(data: bytes) -> List[str]:
    """The text of each page, in order."""
    return [(page.extract_text() or "").strip() for page in PdfReader(io.BytesIO(data)).pages]


def encrypted_pdf(pages: List[List[str]]) -> bytes:
    writer = PdfWriter()
    for page in PdfReader(io.BytesIO(make_pdf_pages(pages))).pages:
        writer.add_page(page)
    writer.encrypt("secret")
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def snapshot(fake_drive) -> Dict[str, Any]:
    """Everything a refused attempt must leave alone: stored files, Trash, and records."""
    items, _total = state.db.list_scans(limit=500)
    return {
        "files": copy.deepcopy(fake_drive.files),
        "records": {item["id"]: state.db.get_scan(item["id"]) for item in items},
    }


def nothing_in_progress() -> bool:
    return not {key for key in state.processor._in_progress_ids if str(key).startswith("combine:")}


def assert_refused(fake_drive, resp, before, status: int, detail: str) -> None:
    """The attempt was refused with this status and sentence, and nothing changed."""
    assert resp.status_code == status, resp.text
    assert resp.json()["detail"] == detail
    assert snapshot(fake_drive) == before
    assert nothing_in_progress()

"""US1: re-analyzing a filed scan never changes where ScanDesk says the file is."""

from __future__ import annotations

from unittest.mock import patch

from conftest import make_pdf_bytes

from app.gemini_service import GeminiClassification


def _classification(folder: str, confidence: float, title: str = "Statement") -> GeminiClassification:
    return GeminiClassification(
        document_date="2026-04-02",
        vendor="Harbor Credit Union",
        title=title,
        suggested_filename=f"2026-04-02_Harbor-Credit-Union_{title}",
        folder=folder,
        confidence=confidence,
        amount=18.25,
        tags=["statement"],
        summary="Monthly statement.",
        reasoning=f"Looks like {folder}.",
    )


def _ingest(client, fake_drive, cfg, classification: GeminiClassification) -> dict:
    fake_drive.drop_into_inbox(cfg, "scan_001.pdf", make_pdf_bytes(["Harbor Credit Union", "Statement"]))
    with patch("app.processor.analyze_document_with_gemini", return_value=classification):
        resp = client.post("/api/drive/sync")
    assert resp.status_code == 200
    return resp.json()["items"][0]


def test_reanalyze_filed_scan_keeps_folder_and_location(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest(client, fake_drive, cfg, _classification("Banking", 0.95))
    assert scan["status"] == "filed"
    assert scan["folder"] == "Banking"
    file_id = scan["drive_file_id"]
    parent_before = fake_drive.files[file_id]["parent"]
    name_before = fake_drive.files[file_id]["name"]

    second_opinion = _classification("Taxes", 0.97, title="Interest-Statement")
    with patch("app.processor.analyze_document_with_gemini", return_value=second_opinion):
        resp = client.post(f"/api/scans/{scan['id']}/reanalyze")

    assert resp.status_code == 200
    updated = resp.json()
    # Where the file is, and what ScanDesk says about it, must not move.
    assert updated["folder"] == "Banking"
    assert updated["status"] == "filed"
    assert updated["current_filename"] == name_before
    assert updated["drive_path"] == scan["drive_path"]
    assert fake_drive.files[file_id]["parent"] == parent_before
    assert fake_drive.files[file_id]["name"] == name_before
    # The new suggestion and metadata are recorded.
    assert updated["suggested_folder"] == "Taxes"
    assert updated["suggested_filename"] == "2026-04-02_Harbor-Credit-Union_Interest-Statement.pdf"
    assert updated["confidence"] == 0.97
    assert updated["title"] == "Interest-Statement"
    assert updated["ai_reasoning"] == "Looks like Taxes."

    # The list filter agrees with storage: still under Banking, not under Taxes.
    assert client.get("/api/scans", params={"folder": "Banking"}).json()["total"] == 1
    assert client.get("/api/scans", params={"folder": "Taxes"}).json()["total"] == 0


def test_reanalyze_review_scan_still_renames_and_files(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest(client, fake_drive, cfg, _classification("Banking", 0.55))
    assert scan["status"] == "needs_review"
    file_id = scan["drive_file_id"]

    confident = _classification("Taxes", 0.93, title="Form-1099-INT")
    with patch("app.processor.analyze_document_with_gemini", return_value=confident):
        resp = client.post(f"/api/scans/{scan['id']}/reanalyze")

    assert resp.status_code == 200
    updated = resp.json()
    assert updated["status"] == "filed"
    assert updated["folder"] == "Taxes"
    assert updated["current_filename"] == "2026-04-02_Harbor-Credit-Union_Form-1099-INT.pdf"
    assert fake_drive.folders[fake_drive.files[file_id]["parent"]]["name"] == "Taxes"
    assert fake_drive.files[file_id]["name"] == "2026-04-02_Harbor-Credit-Union_Form-1099-INT.pdf"


def test_reanalyze_review_scan_below_threshold_stays_in_review(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest(client, fake_drive, cfg, _classification("Banking", 0.55))
    file_id = scan["drive_file_id"]

    still_unsure = _classification("Medical", 0.6)
    with patch("app.processor.analyze_document_with_gemini", return_value=still_unsure):
        resp = client.post(f"/api/scans/{scan['id']}/reanalyze")

    assert resp.status_code == 200
    updated = resp.json()
    assert updated["status"] == "needs_review"
    assert updated["folder"] == "Medical"
    assert fake_drive.folders[fake_drive.files[file_id]["parent"]]["name"] == "_NeedsReview"

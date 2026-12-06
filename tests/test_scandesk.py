"""End-to-end tests for ScanDesk (Google Drive Edition)."""

from __future__ import annotations

from unittest.mock import patch

from conftest import make_pdf_bytes

from app.file_ops import sanitize_filename
from app.gemini_service import GeminiClassification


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

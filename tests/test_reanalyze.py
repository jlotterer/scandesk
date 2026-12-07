"""US1: re-analyzing a filed scan never changes where ScanDesk says the file is."""

from __future__ import annotations

from conftest import classifier_raises, classifier_returns, make_pdf_bytes

from app.classifier import Classification


def _classification(folder: str, confidence: float, title: str = "Statement") -> Classification:
    return Classification(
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


def _ingest(client, fake_drive, cfg, classification: Classification) -> dict:
    fake_drive.drop_into_inbox(cfg, "scan_001.pdf", make_pdf_bytes(["Harbor Credit Union", "Statement"]))
    with classifier_returns(classification):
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
    with classifier_returns(second_opinion):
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
    with classifier_returns(confident):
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
    with classifier_returns(still_unsure):
        resp = client.post(f"/api/scans/{scan['id']}/reanalyze")

    assert resp.status_code == 200
    updated = resp.json()
    assert updated["status"] == "needs_review"
    assert updated["folder"] == "Medical"
    assert fake_drive.folders[fake_drive.files[file_id]["parent"]]["name"] == "_NeedsReview"


# ─── Re-analyzing a review scan replaces everything the AI said about it ──────


def _ingest_with_failed_analysis(client, fake_drive, cfg) -> dict:
    fake_drive.drop_into_inbox(cfg, "scan_002.pdf", make_pdf_bytes(["Harbor Credit Union", "Statement"]))
    with classifier_raises(RuntimeError("503 UNAVAILABLE. The model is overloaded.")):
        resp = client.post("/api/drive/sync")
    scan = resp.json()["items"][0]
    assert scan["status"] == "needs_review"
    assert scan["ai_reasoning"] == "AI analysis error: 503 UNAVAILABLE. The model is overloaded."
    assert scan["error_message"] == "503 UNAVAILABLE. The model is overloaded."
    return scan


def test_reanalyze_after_a_failed_analysis_replaces_the_error_when_it_files(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest_with_failed_analysis(client, fake_drive, cfg)

    with classifier_returns(_classification("Banking", 0.95)):
        resp = client.post(f"/api/scans/{scan['id']}/reanalyze")

    assert resp.status_code == 200
    updated = resp.json()
    assert updated["status"] == "filed"
    assert updated["ai_reasoning"] == "Looks like Banking."
    assert updated["error_message"] == ""
    assert updated["confidence"] == 0.95
    assert updated["suggested_folder"] == "Banking"
    assert updated["suggested_filename"] == "2026-04-02_Harbor-Credit-Union_Statement.pdf"
    assert client.get(f"/api/scans/{scan['id']}").json()["ai_reasoning"] == "Looks like Banking."


def test_reanalyze_after_a_failed_analysis_replaces_the_error_when_it_stays_in_review(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest_with_failed_analysis(client, fake_drive, cfg)

    with classifier_returns(_classification("Medical", 0.6)):
        resp = client.post(f"/api/scans/{scan['id']}/reanalyze")

    assert resp.status_code == 200
    updated = resp.json()
    assert updated["status"] == "needs_review"
    assert updated["ai_reasoning"] == "Looks like Medical."
    assert updated["error_message"] == ""
    assert updated["confidence"] == 0.6
    assert updated["suggested_folder"] == "Medical"


def test_reanalyze_review_scan_that_cannot_be_moved_keeps_the_old_analysis(isolated_drive_app):
    """If the file cannot be moved, nothing about the record changes, including the AI fields."""
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest_with_failed_analysis(client, fake_drive, cfg)
    before = client.get(f"/api/scans/{scan['id']}").json()

    fake_drive.move_file = lambda *_args, **_kw: (_ for _ in ()).throw(RuntimeError("storage is down"))
    with classifier_returns(_classification("Banking", 0.95)):
        resp = client.post(f"/api/scans/{scan['id']}/reanalyze")

    assert resp.status_code == 502
    assert client.get(f"/api/scans/{scan['id']}").json() == before

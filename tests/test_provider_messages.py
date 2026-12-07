"""The sentences a user or API client sees do not change when providers move behind interfaces.

Every expected string here is today's wording, written out in full. Some are stored on scan
records and some are matched by clients, so they are pinned character for character.
"""

from __future__ import annotations

from conftest import (
    classifier_raises,
    classifier_returns,
    classifier_unconfigured,
    make_pdf_bytes,
)

from app.classifier import Classification


def _classification(confidence: float) -> Classification:
    return Classification(
        document_date="2026-05-10",
        vendor="Lakeside Water",
        title="Water Bill",
        suggested_filename="2026-05-10_Lakeside-Water_Water-Bill",
        folder="Utilities",
        confidence=confidence,
        tags=["water"],
        summary="Water bill.",
        reasoning="Utility bill.",
    )


def _drop(fake_drive, cfg, name: str = "scan_020.pdf") -> None:
    fake_drive.drop_into_inbox(cfg, name, make_pdf_bytes(["Lakeside Water", "Amount due 61.40"]))


def _ingest(client, fake_drive, cfg, confidence: float) -> dict:
    _drop(fake_drive, cfg)
    with classifier_returns(_classification(confidence)):
        resp = client.post("/api/drive/sync")
    assert resp.status_code == 200
    return resp.json()["items"][0]


# ─── Classifier wording ───────────────────────────────────────────────────────


def test_unconfigured_classifier_reason_is_stored(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    _drop(fake_drive, cfg)
    with classifier_unconfigured():
        scan = client.post("/api/drive/sync").json()["items"][0]

    assert scan["status"] == "needs_review"
    assert scan["confidence"] == 0.0
    assert scan["current_filename"] == "scan_020.pdf"
    assert scan["ai_reasoning"] == (
        "Gemini API key not configured yet — add it in Settings → Gemini & Filing "
        "to enable automatic AI naming & filing."
    )


def test_reanalyze_without_configuration_is_refused(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest(client, fake_drive, cfg, 0.95)
    with classifier_unconfigured():
        resp = client.post(f"/api/scans/{scan['id']}/reanalyze")

    assert resp.status_code == 400
    assert resp.json()["detail"] == (
        "Gemini API key is not configured. Add it in Settings → Gemini & Filing first."
    )


def test_failed_classification_on_ingest_is_recorded(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    _drop(fake_drive, cfg)
    with classifier_raises(RuntimeError("model unavailable")):
        scan = client.post("/api/drive/sync").json()["items"][0]

    assert scan["status"] == "needs_review"
    assert scan["confidence"] == 0.0
    assert scan["error_message"] == "model unavailable"
    assert scan["ai_reasoning"] == "AI analysis error: model unavailable"
    assert scan["current_filename"] == "scan_020.pdf"


def test_failed_classification_on_reanalyze_is_reported(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest(client, fake_drive, cfg, 0.95)
    with classifier_raises(RuntimeError("model unavailable")):
        resp = client.post(f"/api/scans/{scan['id']}/reanalyze")

    assert resp.status_code == 502
    assert resp.json()["detail"] == "Gemini analysis failed: model unavailable"


# ─── Storage wording ──────────────────────────────────────────────────────────


def test_displayed_path_of_a_filed_scan(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest(client, fake_drive, cfg, 0.95)

    assert scan["drive_path"] == (
        "Google Drive / Scans Archive / Utilities / 2026-05-10_Lakeside-Water_Water-Bill.pdf"
    )
    assert scan["drive_web_url"] == f"https://drive.google.com/file/d/{scan['drive_file_id']}/view"


def test_displayed_path_of_a_review_scan(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest(client, fake_drive, cfg, 0.5)

    assert scan["drive_path"] == (
        "Google Drive / Scans Archive / _NeedsReview / 2026-05-10_Lakeside-Water_Water-Bill.pdf"
    )


def test_sync_and_folder_listing_while_disconnected(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    fake_drive.connected = False

    for resp in (client.post("/api/drive/sync"), client.get("/api/drive/folders")):
        assert resp.status_code == 400
        assert resp.json()["detail"] == "Google Drive is not connected yet."


def test_upload_while_disconnected(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    fake_drive.connected = False

    resp = client.post(
        "/api/scans/upload",
        files={"file": ("a.pdf", make_pdf_bytes(["x"]), "application/pdf")},
    )

    assert resp.status_code == 400
    assert resp.json()["detail"] == (
        "Connect Google Drive first (Settings → Google Drive) before uploading scans."
    )


def test_rename_while_disconnected(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest(client, fake_drive, cfg, 0.95)
    fake_drive.connected = False

    resp = client.patch(f"/api/scans/{scan['id']}", json={"current_filename": "Renamed.pdf"})

    assert resp.status_code == 400
    assert resp.json()["detail"] == (
        "Google Drive is not connected, so this scan cannot be renamed, moved, or filed. "
        "Reconnect it in Settings → Google Drive and try again."
    )


def test_failed_trash_message(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest(client, fake_drive, cfg, 0.95)
    fake_drive.fail_trash = True

    resp = client.delete(f"/api/scans/{scan['id']}")

    assert resp.status_code == 502
    assert resp.json()["detail"].startswith(
        "Could not move the file to Google Drive Trash, so the scan was kept: "
    )


def test_folder_listing_shape(isolated_drive_app):
    client, _fake_drive, _cfg = isolated_drive_app
    client.post("/api/drive/sync")  # the first sync creates the inbox folder

    body = client.get("/api/drive/folders").json()

    assert body["parent_id"] == "root"
    assert {"id", "name"} == set(body["folders"][0])
    assert "ScanSnap" in [f["name"] for f in body["folders"]]

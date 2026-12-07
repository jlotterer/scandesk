"""US2 and US3: the index is never changed in a way the stored file does not match."""

from __future__ import annotations

import pytest
from conftest import classifier_returns, make_pdf_bytes

from app.classifier import Classification


def _classification(confidence: float) -> Classification:
    return Classification(
        document_date="2026-05-10",
        vendor="Lakeside Water",
        title="Water Bill",
        suggested_filename="2026-05-10_Lakeside-Water_Water-Bill",
        folder="Utilities",
        confidence=confidence,
        amount=61.4,
        tags=["water"],
        summary="Water bill.",
        reasoning="Utility bill.",
    )


def _ingest(client, fake_drive, cfg, confidence: float) -> dict:
    fake_drive.drop_into_inbox(cfg, "scan_010.pdf", make_pdf_bytes(["Lakeside Water", "Amount due 61.40"]))
    with classifier_returns(_classification(confidence)):
        resp = client.post("/api/drive/sync")
    assert resp.status_code == 200
    return resp.json()["items"][0]


def _record(client, scan_id: int) -> dict:
    rec = client.get(f"/api/scans/{scan_id}").json()
    rec.pop("file_available", None)  # reflects connection state, not the stored record
    return rec


# ─── US2: edits that cannot reach storage are refused ─────────────────────────


@pytest.mark.parametrize(
    "payload",
    [
        {"current_filename": "2026-05-10_Lakeside_Renamed.pdf"},
        {"folder": "Banking"},
        {"status": "needs_review"},
        {"folder": "Banking", "notes": "should not be saved either"},
    ],
    ids=["rename", "refile", "status", "mixed"],
)
def test_patch_needing_storage_is_refused_while_disconnected(isolated_drive_app, payload):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest(client, fake_drive, cfg, 0.95)
    file_id = scan["drive_file_id"]
    before = _record(client, scan["id"])
    name_before = fake_drive.files[file_id]["name"]
    parent_before = fake_drive.files[file_id]["parent"]

    fake_drive.connected = False
    resp = client.patch(f"/api/scans/{scan['id']}", json=payload)

    assert resp.status_code == 400
    assert "not connected" in resp.json()["detail"].lower()
    assert _record(client, scan["id"]) == before
    assert fake_drive.files[file_id]["name"] == name_before
    assert fake_drive.files[file_id]["parent"] == parent_before


def test_approve_is_refused_while_disconnected(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest(client, fake_drive, cfg, 0.5)
    assert scan["status"] == "needs_review"
    before = _record(client, scan["id"])

    fake_drive.connected = False
    resp = client.post(f"/api/scans/{scan['id']}/approve", json={"notes": "looks right"})

    assert resp.status_code == 400
    assert "not connected" in resp.json()["detail"].lower()
    assert _record(client, scan["id"]) == before


def test_metadata_only_patch_saves_while_disconnected(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest(client, fake_drive, cfg, 0.95)

    fake_drive.connected = False
    resp = client.patch(
        f"/api/scans/{scan['id']}",
        json={
            "notes": "Paid by card",
            "tags": ["water", "paid"],
            "vendor": "Lakeside Water Co",
            "title": "Water Bill May",
            "document_date": "2026-05-11",
            "amount": 61.45,
            "tax_year": 2026,
            "summary": "May water bill.",
        },
    )

    assert resp.status_code == 200
    saved = _record(client, scan["id"])
    assert saved["notes"] == "Paid by card"
    assert saved["tags"] == ["water", "paid"]
    assert saved["vendor"] == "Lakeside Water Co"
    assert saved["amount"] == 61.45
    # The file-related fields did not move.
    assert saved["folder"] == scan["folder"]
    assert saved["current_filename"] == scan["current_filename"]
    assert saved["status"] == "filed"


def test_patch_resending_unchanged_file_fields_saves_while_disconnected(isolated_drive_app):
    """The inspector always sends folder and filename; unchanged values must not count as a move."""
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest(client, fake_drive, cfg, 0.95)

    fake_drive.connected = False
    resp = client.patch(
        f"/api/scans/{scan['id']}",
        json={
            "folder": scan["folder"],
            "current_filename": scan["current_filename"],
            "notes": "note only",
        },
    )

    assert resp.status_code == 200
    assert _record(client, scan["id"])["notes"] == "note only"


# ─── US3: a failed delete does not lose track of the file ─────────────────────


def test_delete_keeps_record_when_trash_fails(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest(client, fake_drive, cfg, 0.95)
    file_id = scan["drive_file_id"]

    fake_drive.fail_trash = True
    resp = client.delete(f"/api/scans/{scan['id']}")

    assert resp.status_code == 502
    assert client.get(f"/api/scans/{scan['id']}").status_code == 200
    assert fake_drive.files[file_id]["trashed"] is False

    # Once storage recovers, the same delete succeeds.
    fake_drive.fail_trash = False
    assert client.delete(f"/api/scans/{scan['id']}").status_code == 200
    assert fake_drive.files[file_id]["trashed"] is True
    assert client.get(f"/api/scans/{scan['id']}").status_code == 404


def test_delete_succeeds_when_file_is_already_gone(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest(client, fake_drive, cfg, 0.95)
    del fake_drive.files[scan["drive_file_id"]]

    resp = client.delete(f"/api/scans/{scan['id']}")

    assert resp.status_code == 200
    assert client.get(f"/api/scans/{scan['id']}").status_code == 404


def test_delete_is_refused_while_disconnected(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest(client, fake_drive, cfg, 0.95)
    file_id = scan["drive_file_id"]

    fake_drive.connected = False
    resp = client.delete(f"/api/scans/{scan['id']}")

    assert resp.status_code == 400
    assert "not connected" in resp.json()["detail"].lower()
    assert client.get(f"/api/scans/{scan['id']}").status_code == 200
    assert fake_drive.files[file_id]["trashed"] is False


def test_delete_record_only_does_not_call_storage(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest(client, fake_drive, cfg, 0.95)
    file_id = scan["drive_file_id"]

    fake_drive.connected = False  # any storage call would raise
    resp = client.delete(f"/api/scans/{scan['id']}", params={"trash_in_drive": "false"})

    assert resp.status_code == 200
    assert client.get(f"/api/scans/{scan['id']}").status_code == 404
    assert fake_drive.files[file_id]["trashed"] is False


# ─── A file that has gone from storage is reported as not found (feature 003) ──


def _remove_from_storage(fake_drive, file_id: str) -> None:
    from app.main import state

    del fake_drive.files[file_id]
    state.processor._cache_path(file_id).unlink(missing_ok=True)


def test_preview_of_a_missing_file_is_not_found(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest(client, fake_drive, cfg, 0.95)
    _remove_from_storage(fake_drive, scan["drive_file_id"])

    resp = client.get(f"/api/scans/{scan['id']}/file")

    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"].lower()


def test_rename_of_a_missing_file_is_not_found_and_changes_nothing(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest(client, fake_drive, cfg, 0.95)
    before = _record(client, scan["id"])
    _remove_from_storage(fake_drive, scan["drive_file_id"])

    resp = client.patch(f"/api/scans/{scan['id']}", json={"current_filename": "Renamed.pdf"})

    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"].lower()
    assert _record(client, scan["id"]) == before


def test_approve_of_a_missing_file_is_not_found_and_changes_nothing(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest(client, fake_drive, cfg, 0.5)
    before = _record(client, scan["id"])
    _remove_from_storage(fake_drive, scan["drive_file_id"])

    resp = client.post(f"/api/scans/{scan['id']}/approve")

    assert resp.status_code == 404
    assert _record(client, scan["id"]) == before


def test_reanalyze_of_a_missing_file_is_not_found(isolated_drive_app):
    client, fake_drive, cfg = isolated_drive_app
    scan = _ingest(client, fake_drive, cfg, 0.95)
    _remove_from_storage(fake_drive, scan["drive_file_id"])

    with classifier_returns(_classification(0.95)):
        resp = client.post(f"/api/scans/{scan['id']}/reanalyze")

    assert resp.status_code == 404

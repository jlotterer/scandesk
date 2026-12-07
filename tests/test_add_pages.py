"""Adding the pages of an uploaded PDF to a scan: POST /api/scans/{target}/pages."""

from __future__ import annotations

import hashlib

import pytest

from combining import (
    KEPT_FIELDS,
    MSG_FILE_GONE,
    MSG_IN_PROGRESS,
    MSG_NOT_CONNECTED,
    MSG_NOT_PDF,
    MSG_STORAGE,
    MSG_UNREADABLE,
    PNG_BYTES,
    TARGET,
    UPLOAD,
    assert_refused,
    encrypted_pdf,
    ingest_image,
    ingest_pdf,
    nothing_in_progress,
    page_texts,
    snapshot,
)
from conftest import make_pdf_pages

from app.main import state


def _invoice(client):
    return ingest_pdf(client, "invoice.pdf", [["Invoice page one"], ["Invoice page two"]])


def _add(client, scan_id, data=None, name="receipt.pdf", **form):
    if data is None:
        data = make_pdf_pages([["Receipt quokka"], ["Receipt second"]])
    return client.post(
        f"/api/scans/{scan_id}/pages",
        files={"file": (name, data, "application/pdf")},
        data=form,
    )


def test_add_pages_puts_the_uploaded_pages_after_the_scan_pages(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice = _invoice(client)
    files_before = set(fake_drive.files)
    requests_before = len(state.classifier.requests)

    resp = _add(client, invoice["id"])

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body) == {"target", "previous_version_kept"}
    assert body["previous_version_kept"] is True
    target = body["target"]
    assert target["file_available"] is True

    stored = fake_drive.files[invoice["drive_file_id"]]["data"]
    assert page_texts(stored) == ["Invoice page one", "Invoice page two", "Receipt quokka", "Receipt second"]
    for field in KEPT_FIELDS + ["notes"]:
        assert target[field] == invoice[field], field
    assert target["page_count"] == 4
    assert target["file_size"] == len(stored)
    assert target["file_hash"] == hashlib.sha256(stored).hexdigest()

    # The upload never became a scan or a stored file, and nothing was trashed.
    assert client.get("/api/scans").json()["total"] == 1
    assert set(fake_drive.files) == files_before
    assert not any(f["trashed"] for f in fake_drive.files.values())
    assert len(state.classifier.requests) == requests_before
    assert nothing_in_progress()


def test_text_in_the_uploaded_file_is_searchable(isolated_drive_app):
    client, _fake_drive, _cfg = isolated_drive_app
    invoice = _invoice(client)
    assert client.get("/api/scans", params={"q": "quokka"}).json()["total"] == 0

    assert _add(client, invoice["id"]).status_code == 200

    found = client.get("/api/scans", params={"q": "quokka"}).json()
    assert [i["id"] for i in found["items"]] == [invoice["id"]]


def test_the_preview_shows_the_added_pages(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice = _invoice(client)
    assert client.get(f"/api/scans/{invoice['id']}/file").status_code == 200

    assert _add(client, invoice["id"]).status_code == 200

    served = client.get(f"/api/scans/{invoice['id']}/file")
    assert served.content == fake_drive.files[invoice["drive_file_id"]]["data"]
    assert len(page_texts(served.content)) == 4


def test_pages_can_be_added_more_than_once(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice = _invoice(client)
    original = fake_drive.files[invoice["drive_file_id"]]["data"]

    assert _add(client, invoice["id"], make_pdf_pages([["First extra"]])).status_code == 200
    after_first = fake_drive.files[invoice["drive_file_id"]]["data"]
    second = _add(client, invoice["id"], make_pdf_pages([["Second extra"]]))

    assert second.status_code == 200
    assert second.json()["target"]["page_count"] == 4
    stored = fake_drive.files[invoice["drive_file_id"]]
    assert page_texts(stored["data"]) == ["Invoice page one", "Invoice page two", "First extra", "Second extra"]
    assert stored["versions"] == [original, after_first]


def test_position_start_puts_the_uploaded_pages_first(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice = _invoice(client)

    resp = _add(client, invoice["id"], position="start")

    assert resp.status_code == 200, resp.text
    stored = fake_drive.files[invoice["drive_file_id"]]["data"]
    assert page_texts(stored) == ["Receipt quokka", "Receipt second", "Invoice page one", "Invoice page two"]
    text = resp.json()["target"]["extracted_text"]
    assert text.index("Receipt second") < text.index("Invoice page one")


def test_position_end_is_the_same_as_leaving_it_out(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice = _invoice(client)

    assert _add(client, invoice["id"], position="end").status_code == 200

    stored = fake_drive.files[invoice["drive_file_id"]]["data"]
    assert page_texts(stored)[:2] == ["Invoice page one", "Invoice page two"]


def test_a_provider_without_versions_still_adds_pages_and_says_so(isolated_drive_app_without_versions):
    client, fake_drive, _cfg = isolated_drive_app_without_versions
    invoice = _invoice(client)

    resp = _add(client, invoice["id"])

    assert resp.status_code == 200, resp.text
    assert resp.json()["previous_version_kept"] is False
    assert fake_drive.files[invoice["drive_file_id"]]["versions"] == []


# ─── Refusals: nothing changes ────────────────────────────────────────────────


def test_an_empty_upload_is_refused(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice = _invoice(client)
    before = snapshot(fake_drive)

    resp = _add(client, invoice["id"], b"")

    assert_refused(fake_drive, resp, before, 400, "Uploaded file is empty.")


def test_an_upload_that_is_not_named_pdf_is_refused(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice = _invoice(client)
    before = snapshot(fake_drive)

    resp = _add(client, invoice["id"], PNG_BYTES, name="photo.png")

    assert_refused(fake_drive, resp, before, 400, MSG_NOT_PDF.format(which=UPLOAD))


def test_an_image_target_is_refused(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    photo = ingest_image(client)
    before = snapshot(fake_drive)

    resp = _add(client, photo["id"])

    assert_refused(fake_drive, resp, before, 400, MSG_NOT_PDF.format(which=TARGET))


@pytest.mark.parametrize("damage", ["garbage", "encrypted"])
def test_an_unreadable_upload_is_refused(isolated_drive_app, damage):
    client, fake_drive, _cfg = isolated_drive_app
    invoice = _invoice(client)
    before = snapshot(fake_drive)
    data = b"this is not a pdf" if damage == "garbage" else encrypted_pdf([["Locked"]])

    resp = _add(client, invoice["id"], data)

    assert_refused(fake_drive, resp, before, 400, MSG_UNREADABLE.format(which=UPLOAD))


def test_an_unreadable_target_is_refused(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice = _invoice(client)
    fake_drive.files[invoice["drive_file_id"]]["data"] = b"this is not a pdf"
    before = snapshot(fake_drive)

    resp = _add(client, invoice["id"])

    assert_refused(fake_drive, resp, before, 400, MSG_UNREADABLE.format(which=TARGET))


def test_add_pages_is_refused_when_storage_is_not_connected(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice = _invoice(client)
    before = snapshot(fake_drive)
    fake_drive.connected = False

    resp = _add(client, invoice["id"])

    assert_refused(fake_drive, resp, before, 400, MSG_NOT_CONNECTED)


def test_an_unknown_target_is_not_found(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    _invoice(client)
    before = snapshot(fake_drive)

    resp = _add(client, 99999)

    assert_refused(fake_drive, resp, before, 404, "Scan not found")


def test_a_target_whose_file_is_gone_is_not_found(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice = _invoice(client)
    del fake_drive.files[invoice["drive_file_id"]]
    before = snapshot(fake_drive)

    resp = _add(client, invoice["id"])

    assert_refused(fake_drive, resp, before, 404, MSG_FILE_GONE)


def test_a_failed_replace_changes_nothing(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice = _invoice(client)
    before = snapshot(fake_drive)
    fake_drive.fail_replace = True

    resp = _add(client, invoice["id"])

    assert_refused(
        fake_drive,
        resp,
        before,
        502,
        MSG_STORAGE.format(error="Simulated Google Drive failure while replacing the file's content"),
    )


def test_an_unknown_position_is_rejected(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice = _invoice(client)
    before = snapshot(fake_drive)

    resp = _add(client, invoice["id"], position="middle")

    assert resp.status_code == 422
    assert snapshot(fake_drive) == before


def test_a_scan_already_being_combined_is_refused(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice = _invoice(client)
    before = snapshot(fake_drive)
    key = f"combine:{invoice['id']}"
    state.processor._in_progress_ids.add(key)
    try:
        resp = _add(client, invoice["id"])
    finally:
        state.processor._in_progress_ids.discard(key)

    assert_refused(fake_drive, resp, before, 409, MSG_IN_PROGRESS)
    assert _add(client, invoice["id"]).status_code == 200

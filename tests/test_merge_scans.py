"""Merging one scan into another: POST /api/scans/{source}/merge."""

from __future__ import annotations

import hashlib

import pytest

from combining import (
    KEPT_FIELDS,
    MSG_FILE_GONE,
    MSG_IN_PROGRESS,
    MSG_NOT_CONNECTED,
    MSG_NOT_PDF,
    MSG_SAME,
    MSG_STORAGE,
    MSG_UNREADABLE,
    SOURCE,
    TARGET,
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


def _invoice_and_receipt(client):
    invoice = ingest_pdf(client, "invoice.pdf", [["Invoice page one"], ["Invoice page two"]])
    receipt = ingest_pdf(client, "receipt.pdf", [["Receipt zanzibar"]], title="Receipt")
    return invoice, receipt


def _merge(client, source, target, **body):
    return client.post(f"/api/scans/{source['id']}/merge", json={"target_id": target["id"], **body})


# ─── US1: a merge works ───────────────────────────────────────────────────────


def test_merge_adds_the_source_pages_after_the_target_pages(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice, receipt = _invoice_and_receipt(client)
    requests_before = len(state.classifier.requests)

    resp = _merge(client, receipt, invoice)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body) == {"target", "previous_version_kept", "source_removed", "warning"}
    assert body["source_removed"] is True
    assert body["warning"] == ""
    target = body["target"]
    assert target["file_available"] is True

    stored = fake_drive.files[invoice["drive_file_id"]]["data"]
    assert page_texts(stored) == ["Invoice page one", "Invoice page two", "Receipt zanzibar"]

    # The target is the same document in the same place.
    for field in KEPT_FIELDS:
        assert target[field] == invoice[field], field
    assert fake_drive.files[invoice["drive_file_id"]]["name"] == invoice["current_filename"]

    # What the record says about the content matches the combined document.
    assert target["page_count"] == 3
    assert target["file_size"] == len(stored)
    assert target["file_hash"] == hashlib.sha256(stored).hexdigest()
    text = target["extracted_text"]
    assert text.index("Invoice page two") < text.index("Receipt zanzibar")

    # The AI service was not asked anything.
    assert len(state.classifier.requests) == requests_before


def test_merged_text_is_searchable_on_the_target(isolated_drive_app):
    client, _fake_drive, _cfg = isolated_drive_app
    invoice, receipt = _invoice_and_receipt(client)
    found = client.get("/api/scans", params={"q": "zanzibar"}).json()
    assert [i["id"] for i in found["items"]] == [receipt["id"]]

    assert _merge(client, receipt, invoice).status_code == 200

    found = client.get("/api/scans", params={"q": "zanzibar"}).json()
    assert [i["id"] for i in found["items"]] == [invoice["id"]]


def test_the_source_stops_being_a_scan_and_its_file_goes_to_trash(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice, receipt = _invoice_and_receipt(client)
    source_bytes = fake_drive.files[receipt["drive_file_id"]]["data"]

    assert _merge(client, receipt, invoice).status_code == 200

    assert client.get(f"/api/scans/{receipt['id']}").status_code == 404
    assert client.get("/api/scans").json()["total"] == 1
    source_file = fake_drive.files[receipt["drive_file_id"]]
    assert source_file["trashed"] is True
    assert source_file["data"] == source_bytes  # recoverable, untouched
    assert fake_drive.files[invoice["drive_file_id"]]["trashed"] is False


def test_the_preview_shows_the_combined_document(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice, receipt = _invoice_and_receipt(client)
    assert client.get(f"/api/scans/{invoice['id']}/file").status_code == 200  # warm the cache

    assert _merge(client, receipt, invoice).status_code == 200

    served = client.get(f"/api/scans/{invoice['id']}/file")
    assert served.status_code == 200
    assert served.content == fake_drive.files[invoice["drive_file_id"]]["data"]
    assert len(page_texts(served.content)) == 3


def test_the_target_is_read_fresh_from_storage_not_from_the_cache(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice, receipt = _invoice_and_receipt(client)
    # Someone changed the file in storage after ScanDesk cached it.
    fake_drive.files[invoice["drive_file_id"]]["data"] = make_pdf_pages([["Edited elsewhere"]])

    assert _merge(client, receipt, invoice).status_code == 200

    stored = fake_drive.files[invoice["drive_file_id"]]["data"]
    assert page_texts(stored) == ["Edited elsewhere", "Receipt zanzibar"]


@pytest.mark.parametrize(
    "target_confidence, source_confidence",
    [(0.95, 0.95), (0.95, 0.40), (0.40, 0.95), (0.40, 0.40)],
)
def test_filed_and_review_scans_work_on_either_side(isolated_drive_app, target_confidence, source_confidence):
    client, fake_drive, _cfg = isolated_drive_app
    target = ingest_pdf(client, "invoice.pdf", [["Invoice"]], confidence=target_confidence)
    source = ingest_pdf(client, "receipt.pdf", [["Receipt"]], confidence=source_confidence, title="Receipt")
    assert target["status"] == ("filed" if target_confidence > 0.8 else "needs_review")
    parent_before = fake_drive.files[target["drive_file_id"]]["parent"]

    resp = _merge(client, source, target)

    assert resp.status_code == 200, resp.text
    merged = resp.json()["target"]
    assert merged["status"] == target["status"]
    assert merged["folder"] == target["folder"]
    assert merged["page_count"] == 2
    assert fake_drive.files[target["drive_file_id"]]["parent"] == parent_before


@pytest.mark.parametrize(
    "target_notes, source_notes, expected",
    [
        ("Paid in May", "Card ending 1234", "Paid in May\n\nCard ending 1234"),
        ("", "Card ending 1234", "Card ending 1234"),
        ("Paid in May", "", "Paid in May"),
        ("", "", ""),
    ],
)
def test_the_source_notes_are_added_after_the_target_notes(isolated_drive_app, target_notes, source_notes, expected):
    client, _fake_drive, _cfg = isolated_drive_app
    invoice, receipt = _invoice_and_receipt(client)
    if target_notes:
        assert client.patch(f"/api/scans/{invoice['id']}", json={"notes": target_notes}).status_code == 200
    if source_notes:
        assert client.patch(f"/api/scans/{receipt['id']}", json={"notes": source_notes}).status_code == 200

    resp = _merge(client, receipt, invoice)

    assert resp.status_code == 200, resp.text
    assert (resp.json()["target"]["notes"] or "") == expected


# ─── US3: where the pages go ──────────────────────────────────────────────────


def test_position_start_puts_the_source_pages_first(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice = ingest_pdf(client, "invoice.pdf", [["Invoice page one"], ["Invoice page two"]])
    cover = ingest_pdf(client, "cover.pdf", [["Cover alpha"], ["Cover beta"]], title="Cover")

    resp = _merge(client, cover, invoice, position="start")

    assert resp.status_code == 200, resp.text
    stored = fake_drive.files[invoice["drive_file_id"]]["data"]
    assert page_texts(stored) == ["Cover alpha", "Cover beta", "Invoice page one", "Invoice page two"]
    text = resp.json()["target"]["extracted_text"]
    assert text.index("Cover beta") < text.index("Invoice page one")


def test_position_end_is_the_same_as_leaving_it_out(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice, receipt = _invoice_and_receipt(client)

    assert _merge(client, receipt, invoice, position="end").status_code == 200

    stored = fake_drive.files[invoice["drive_file_id"]]["data"]
    assert page_texts(stored) == ["Invoice page one", "Invoice page two", "Receipt zanzibar"]


# ─── US4: a refused or failed attempt changes nothing ─────────────────────────


def test_a_scan_cannot_be_merged_into_itself(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice, _receipt = _invoice_and_receipt(client)
    before = snapshot(fake_drive)

    resp = _merge(client, invoice, invoice)

    assert_refused(fake_drive, resp, before, 400, MSG_SAME)


def test_an_image_source_is_refused(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice, _receipt = _invoice_and_receipt(client)
    photo = ingest_image(client)
    before = snapshot(fake_drive)

    resp = _merge(client, photo, invoice)

    assert_refused(fake_drive, resp, before, 400, MSG_NOT_PDF.format(which=SOURCE))


def test_an_image_target_is_refused(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    _invoice, receipt = _invoice_and_receipt(client)
    photo = ingest_image(client)
    before = snapshot(fake_drive)

    resp = _merge(client, receipt, photo)

    assert_refused(fake_drive, resp, before, 400, MSG_NOT_PDF.format(which=TARGET))


@pytest.mark.parametrize("which", ["source", "target"])
@pytest.mark.parametrize("damage", ["garbage", "encrypted"])
def test_an_unreadable_or_password_protected_document_is_refused(isolated_drive_app, which, damage):
    client, fake_drive, _cfg = isolated_drive_app
    invoice, receipt = _invoice_and_receipt(client)
    broken = receipt if which == "source" else invoice
    data = b"this is not a pdf" if damage == "garbage" else encrypted_pdf([["Locked"]])
    fake_drive.files[broken["drive_file_id"]]["data"] = data
    before = snapshot(fake_drive)

    resp = _merge(client, receipt, invoice)

    label = SOURCE if which == "source" else TARGET
    assert_refused(fake_drive, resp, before, 400, MSG_UNREADABLE.format(which=label))


def test_merge_is_refused_when_storage_is_not_connected(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice, receipt = _invoice_and_receipt(client)
    before = snapshot(fake_drive)
    fake_drive.connected = False

    resp = _merge(client, receipt, invoice)

    assert_refused(fake_drive, resp, before, 400, MSG_NOT_CONNECTED)


def test_an_unknown_source_is_not_found(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice, _receipt = _invoice_and_receipt(client)
    before = snapshot(fake_drive)

    resp = client.post("/api/scans/99999/merge", json={"target_id": invoice["id"]})

    assert_refused(fake_drive, resp, before, 404, "Scan not found")


def test_an_unknown_target_is_not_found(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    _invoice, receipt = _invoice_and_receipt(client)
    before = snapshot(fake_drive)

    resp = client.post(f"/api/scans/{receipt['id']}/merge", json={"target_id": 99999})

    assert_refused(fake_drive, resp, before, 404, "Scan not found")


@pytest.mark.parametrize("which", ["source", "target"])
def test_a_file_that_is_gone_from_storage_is_not_found(isolated_drive_app, which):
    client, fake_drive, _cfg = isolated_drive_app
    invoice, receipt = _invoice_and_receipt(client)
    gone = receipt if which == "source" else invoice
    del fake_drive.files[gone["drive_file_id"]]
    before = snapshot(fake_drive)

    resp = _merge(client, receipt, invoice)

    assert_refused(fake_drive, resp, before, 404, MSG_FILE_GONE)


def test_a_failed_replace_changes_nothing(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice, receipt = _invoice_and_receipt(client)
    before = snapshot(fake_drive)
    fake_drive.fail_replace = True

    resp = _merge(client, receipt, invoice)

    assert_refused(
        fake_drive,
        resp,
        before,
        502,
        MSG_STORAGE.format(error="Simulated Google Drive failure while replacing the file's content"),
    )
    # The preview still shows the target as it was.
    served = client.get(f"/api/scans/{invoice['id']}/file")
    assert len(page_texts(served.content)) == 2


def test_an_unknown_position_is_rejected(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice, receipt = _invoice_and_receipt(client)
    before = snapshot(fake_drive)

    resp = _merge(client, receipt, invoice, position="middle")

    assert resp.status_code == 422
    assert snapshot(fake_drive) == before


def test_when_the_source_cannot_be_trashed_the_pages_stay_and_the_user_is_told(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice, receipt = _invoice_and_receipt(client)
    fake_drive.fail_trash = True

    resp = _merge(client, receipt, invoice)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source_removed"] is False
    assert body["warning"] == (
        f'The pages were added, but "{receipt["current_filename"]}" could not be moved to '
        "Google Drive Trash: Simulated Google Drive failure while trashing the file. "
        "Delete it yourself, and do not merge it again."
    )
    # The target describes the combined document.
    stored = fake_drive.files[invoice["drive_file_id"]]["data"]
    assert len(page_texts(stored)) == 3
    assert body["target"]["page_count"] == 3
    assert body["target"]["file_hash"] == hashlib.sha256(stored).hexdigest()
    # The source is still a scan, exactly as it was.
    still_there = client.get(f"/api/scans/{receipt['id']}")
    assert still_there.status_code == 200
    assert still_there.json()["page_count"] == receipt["page_count"]
    assert fake_drive.files[receipt["drive_file_id"]]["trashed"] is False
    assert client.get(f"/api/scans/{receipt['id']}/file").status_code == 200
    assert nothing_in_progress()


def test_repeating_a_merge_does_not_add_the_pages_twice(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice, receipt = _invoice_and_receipt(client)
    assert _merge(client, receipt, invoice).status_code == 200
    before = snapshot(fake_drive)

    again = _merge(client, receipt, invoice)

    assert_refused(fake_drive, again, before, 404, "Scan not found")
    assert client.get(f"/api/scans/{invoice['id']}").json()["page_count"] == 3


@pytest.mark.parametrize("busy", ["source", "target"])
def test_a_scan_already_being_combined_is_refused(isolated_drive_app, busy):
    client, fake_drive, _cfg = isolated_drive_app
    invoice, receipt = _invoice_and_receipt(client)
    before = snapshot(fake_drive)
    key = f"combine:{(receipt if busy == 'source' else invoice)['id']}"
    state.processor._in_progress_ids.add(key)
    try:
        resp = _merge(client, receipt, invoice)
    finally:
        state.processor._in_progress_ids.discard(key)

    assert_refused(fake_drive, resp, before, 409, MSG_IN_PROGRESS)

    # The guard was released: the merge now goes through, and is released again afterwards.
    assert _merge(client, receipt, invoice).status_code == 200
    assert nothing_in_progress()


# ─── US5: nothing is lost ─────────────────────────────────────────────────────


def test_the_earlier_version_of_the_target_is_kept(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    invoice, receipt = _invoice_and_receipt(client)
    target_before = fake_drive.files[invoice["drive_file_id"]]["data"]

    resp = _merge(client, receipt, invoice)

    assert resp.status_code == 200
    assert resp.json()["previous_version_kept"] is True
    assert fake_drive.files[invoice["drive_file_id"]]["versions"] == [target_before]


def test_a_provider_without_versions_still_merges_and_says_so(isolated_drive_app_without_versions):
    client, fake_drive, _cfg = isolated_drive_app_without_versions
    invoice, receipt = _invoice_and_receipt(client)

    resp = _merge(client, receipt, invoice)

    assert resp.status_code == 200, resp.text
    assert resp.json()["previous_version_kept"] is False
    assert resp.json()["source_removed"] is True
    assert fake_drive.files[invoice["drive_file_id"]]["versions"] == []
    assert len(page_texts(fake_drive.files[invoice["drive_file_id"]]["data"])) == 3

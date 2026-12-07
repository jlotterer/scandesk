"""Google Drive provider behavior the in-memory fake cannot show (FR-016).

Runs offline against a stub Drive client injected into `GoogleDriveStorage`. It checks the
requests the provider sends, and how it maps Google's failures to the neutral errors.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import httplib2
import pytest
from googleapiclient.errors import HttpError

from app.gdrive_service import FOLDER_MIME, GoogleDriveStorage
from app.storage import StorageFileNotFoundError, StorageNotConnectedError, StoredFile


def _http_error(status: int) -> HttpError:
    return HttpError(httplib2.Response({"status": status}), b"{}")


@pytest.fixture()
def client() -> MagicMock:
    return MagicMock()


@pytest.fixture()
def storage(client, tmp_path) -> GoogleDriveStorage:
    return GoogleDriveStorage(data_dir=tmp_path, client=client)


def _files(client: MagicMock) -> MagicMock:
    return client.files.return_value


def _set_listing(client: MagicMock, files: list) -> None:
    _files(client).list.return_value.execute.return_value = {"files": files}


def _set_meta(client: MagicMock, meta: dict) -> None:
    _files(client).get.return_value.execute.return_value = meta


# ─── Moving ───────────────────────────────────────────────────────────────────


def test_move_changes_parents_and_name_in_one_request_and_uploads_nothing(client, storage):
    _set_meta(client, {"id": "f1", "name": "scan.pdf", "parents": ["inbox"]})
    _set_listing(client, [])
    _files(client).update.return_value.execute.return_value = {
        "id": "f1",
        "name": "W2.pdf",
        "parents": ["taxes"],
        "webViewLink": "https://drive.example/f1",
        "size": "2048",
        "mimeType": "application/pdf",
        "modifiedTime": "2026-12-07T10:00:00.000Z",
    }

    moved = storage.move_file("f1", "W2.pdf", "taxes")

    _files(client).update.assert_called_once()
    kwargs = _files(client).update.call_args.kwargs
    assert kwargs["fileId"] == "f1"
    assert kwargs["body"] == {"name": "W2.pdf"}
    assert kwargs["addParents"] == "taxes"
    assert kwargs["removeParents"] == "inbox"
    assert "media_body" not in kwargs
    _files(client).create.assert_not_called()

    assert moved == StoredFile(
        id="f1",
        name="W2.pdf",
        parent_id="taxes",
        mime_type="application/pdf",
        size=2048,
        modified_at=moved.modified_at,
        web_url="https://drive.example/f1",
    )
    assert moved.modified_at.tzinfo is not None


def test_rename_within_the_same_folder_does_not_touch_parents(client, storage):
    _set_meta(client, {"id": "f1", "name": "old.pdf", "parents": ["taxes"]})
    _set_listing(client, [{"id": "f1", "name": "old.pdf"}])
    _files(client).update.return_value.execute.return_value = {"id": "f1", "name": "new.pdf", "parents": ["taxes"]}

    storage.move_file("f1", "new.pdf", "taxes")

    kwargs = _files(client).update.call_args.kwargs
    assert "addParents" not in kwargs
    assert "removeParents" not in kwargs


def test_collision_check_ignores_the_file_itself_and_trashed_files(client, storage):
    _set_meta(client, {"id": "f1", "name": "Bill.pdf", "parents": ["utilities"]})
    _set_listing(client, [{"id": "f1", "name": "Bill.pdf"}, {"id": "f2", "name": "bill_2.pdf"}])
    _files(client).update.return_value.execute.return_value = {"id": "f1", "name": "Bill.pdf"}

    storage.move_file("f1", "Bill.pdf", "utilities")

    assert _files(client).update.call_args.kwargs["body"] == {"name": "Bill.pdf"}
    query = _files(client).list.call_args.kwargs["q"]
    assert "'utilities' in parents" in query
    assert "trashed = false" in query


def test_move_collision_uses_the_shared_suffix_rule(client, storage):
    _set_meta(client, {"id": "f9", "name": "scan.pdf", "parents": ["inbox"]})
    _set_listing(client, [{"id": "f1", "name": "BILL.pdf"}, {"id": "f2", "name": "Bill_2.pdf"}])
    _files(client).update.return_value.execute.return_value = {"id": "f9"}

    moved = storage.move_file("f9", "Bill.pdf", "utilities")

    assert _files(client).update.call_args.kwargs["body"] == {"name": "Bill_3.pdf"}
    assert moved.name == "Bill_3.pdf"


def test_names_are_stored_as_given_without_sanitizing(client, storage):
    """The workflow sanitizes; the provider must not change the name it is handed."""
    _set_meta(client, {"id": "f1", "name": "a.pdf", "parents": ["x"]})
    _set_listing(client, [])
    _files(client).update.return_value.execute.return_value = {"id": "f1"}

    storage.move_file("f1", "Name with spaces.pdf", "x")

    assert _files(client).update.call_args.kwargs["body"] == {"name": "Name with spaces.pdf"}


# ─── Uploading ────────────────────────────────────────────────────────────────


def test_upload_creates_one_file_in_the_folder_and_fills_the_web_address(client, storage):
    _set_listing(client, [{"id": "f1", "name": "Bill.pdf"}])
    _files(client).create.return_value.execute.return_value = {"id": "new1", "parents": ["utilities"]}

    uploaded = storage.upload_file("Bill.pdf", b"%PDF", "application/pdf", "utilities")

    kwargs = _files(client).create.call_args.kwargs
    assert kwargs["body"] == {"name": "Bill_2.pdf", "parents": ["utilities"]}
    assert kwargs["media_body"] is not None
    assert uploaded.id == "new1"
    assert uploaded.name == "Bill_2.pdf"
    # Google returned no link, so the provider supplies one.
    assert uploaded.web_url == "https://drive.google.com/file/d/new1/view"


# ─── Folders and queries ──────────────────────────────────────────────────────


def test_an_empty_folder_id_means_the_top_of_drive(client, storage):
    _set_listing(client, [])

    storage.list_folders()
    assert "'root' in parents" in _files(client).list.call_args.kwargs["q"]

    storage.list_files("")
    assert "'root' in parents" in _files(client).list.call_args.kwargs["q"]


def test_quotes_and_backslashes_are_escaped_in_queries(client, storage):
    _set_listing(client, [{"id": "existing", "name": "x"}])

    storage.ensure_folder("Bob's \\ Files", "par'ent")

    query = _files(client).list.call_args.kwargs["q"]
    assert "name = 'Bob\\'s \\\\ Files'" in query
    assert "'par\\'ent' in parents" in query


def test_ensure_folder_returns_an_existing_folder_without_creating(client, storage):
    _set_listing(client, [{"id": "fld1", "name": "Taxes"}])

    assert storage.ensure_folder("Taxes", "archive") == "fld1"
    _files(client).create.assert_not_called()


def test_ensure_folder_creates_a_missing_folder_under_the_parent(client, storage):
    _set_listing(client, [])
    _files(client).create.return_value.execute.return_value = {"id": "fld2"}

    assert storage.ensure_folder("Taxes", "archive") == "fld2"
    assert _files(client).create.call_args.kwargs["body"] == {
        "name": "Taxes",
        "mimeType": FOLDER_MIME,
        "parents": ["archive"],
    }


def test_resolve_folder_path_prefers_a_known_folder(client, storage):
    _set_meta(client, {"id": "known", "trashed": False, "mimeType": FOLDER_MIME})

    assert storage.resolve_folder_path("Scans Archive", "known") == "known"
    _files(client).list.assert_not_called()


def test_resolve_folder_path_ignores_a_trashed_known_folder(client, storage):
    _set_meta(client, {"id": "known", "trashed": True, "mimeType": FOLDER_MIME})
    _set_listing(client, [{"id": "by-path", "name": "Scans Archive"}])

    assert storage.resolve_folder_path("Scans Archive", "known") == "by-path"


def test_file_listing_is_oldest_first_and_excludes_folders_and_trash(client, storage):
    _set_listing(
        client,
        [{"id": "f1", "name": "a.pdf", "mimeType": "application/pdf", "size": "10", "parents": ["inbox"]}],
    )

    listed = storage.list_files("inbox")

    kwargs = _files(client).list.call_args.kwargs
    assert kwargs["orderBy"] == "createdTime asc"
    assert f"mimeType != '{FOLDER_MIME}'" in kwargs["q"]
    assert "trashed = false" in kwargs["q"]
    assert listed == [
        StoredFile(
            id="f1",
            name="a.pdf",
            parent_id="inbox",
            mime_type="application/pdf",
            size=10,
            modified_at=None,
            web_url="https://drive.google.com/file/d/f1/view",
        )
    ]


# ─── Error mapping ────────────────────────────────────────────────────────────


def test_a_missing_file_is_reported_as_not_found(client, storage):
    _files(client).get_media.side_effect = _http_error(404)
    _files(client).get.return_value.execute.side_effect = _http_error(404)

    with pytest.raises(StorageFileNotFoundError):
        storage.download_file("gone")
    with pytest.raises(StorageFileNotFoundError):
        storage.move_file("gone", "x.pdf", "taxes")


def test_other_failures_are_not_reported_as_not_found(client, storage):
    _files(client).get_media.side_effect = _http_error(500)
    _files(client).get.return_value.execute.side_effect = _http_error(403)

    with pytest.raises(HttpError):
        storage.download_file("f1")
    with pytest.raises(HttpError):
        storage.move_file("f1", "x.pdf", "taxes")


def test_trash_is_recoverable_and_tolerates_a_file_that_is_gone(client, storage):
    storage.trash_file("f1")
    assert _files(client).update.call_args.kwargs == {"fileId": "f1", "body": {"trashed": True}}
    _files(client).delete.assert_not_called()

    _files(client).update.return_value.execute.side_effect = _http_error(404)
    storage.trash_file("gone")  # returns normally

    _files(client).update.return_value.execute.side_effect = _http_error(500)
    with pytest.raises(HttpError):
        storage.trash_file("f1")

    _files(client).update.reset_mock()
    storage.trash_file("")
    _files(client).update.assert_not_called()


def test_without_a_connection_every_operation_raises_the_neutral_error(tmp_path):
    storage = GoogleDriveStorage(data_dir=tmp_path)  # no token file, no client

    assert storage.is_connected() is False
    assert storage.account_label() == ""
    assert storage.connection_details()["connected"] is False
    for call in (
        lambda: storage.list_folders(),
        lambda: storage.ensure_folder("x"),
        lambda: storage.resolve_folder_path("a/b"),
        lambda: storage.list_files("x"),
        lambda: storage.download_file("x"),
        lambda: storage.move_file("x", "y.pdf", "z"),
        lambda: storage.upload_file("y.pdf", b"x", "application/pdf", "z"),
        lambda: storage.trash_file("x"),
    ):
        with pytest.raises(StorageNotConnectedError):
            call()


# ─── Replacing content (feature 004) ──────────────────────────────────────────


def _calls(client: MagicMock) -> list:
    """The Drive requests made, in order, as resource.method names."""
    names = []
    for call in client.mock_calls:
        name = call[0]
        if name in {"files().get", "revisions().update", "files().update", "files().create", "revisions().list"}:
            names.append(name)
    return names


def test_replace_pins_the_current_version_before_replacing_the_content(client, storage):
    _set_meta(client, {"id": "f1", "headRevisionId": "rev-7"})
    _files(client).update.return_value.execute.return_value = {
        "id": "f1",
        "name": "Invoice.pdf",
        "parents": ["taxes"],
        "size": "4096",
        "mimeType": "application/pdf",
    }

    replaced = storage.replace_file_content("f1", b"%PDF-combined", "application/pdf")

    assert _calls(client) == ["files().get", "revisions().update", "files().update"]
    pin = client.revisions.return_value.update.call_args.kwargs
    assert pin == {"fileId": "f1", "revisionId": "rev-7", "body": {"keepForever": True}}
    assert replaced.id == "f1"
    assert replaced.name == "Invoice.pdf"
    assert replaced.size == 4096


def test_replace_sends_content_and_changes_nothing_else(client, storage):
    _set_meta(client, {"id": "f1", "headRevisionId": "rev-7"})
    _files(client).update.return_value.execute.return_value = {"id": "f1"}

    storage.replace_file_content("f1", b"%PDF-combined", "application/pdf")

    kwargs = _files(client).update.call_args.kwargs
    assert kwargs["fileId"] == "f1"
    assert kwargs["media_body"] is not None
    assert kwargs["media_body"].mimetype() == "application/pdf"
    assert "body" not in kwargs
    assert "addParents" not in kwargs
    assert "removeParents" not in kwargs
    # keepRevisionForever would pin the new version, not the one being replaced.
    assert "keepRevisionForever" not in kwargs
    _files(client).create.assert_not_called()


def test_a_failed_pin_stops_the_replace(client, storage):
    _set_meta(client, {"id": "f1", "headRevisionId": "rev-7"})
    client.revisions.return_value.update.return_value.execute.side_effect = _http_error(403)

    with pytest.raises(RuntimeError) as raised:
        storage.replace_file_content("f1", b"%PDF-combined", "application/pdf")

    assert "kept forever" in str(raised.value)
    _files(client).update.assert_not_called()


def test_a_file_with_no_current_version_is_not_replaced(client, storage):
    _set_meta(client, {"id": "f1"})

    with pytest.raises(RuntimeError):
        storage.replace_file_content("f1", b"%PDF-combined", "application/pdf")

    client.revisions.return_value.update.assert_not_called()
    _files(client).update.assert_not_called()


@pytest.mark.parametrize("failing_step", ["get", "pin", "update"])
def test_replace_of_a_missing_file_is_reported_as_not_found(client, storage, failing_step):
    _set_meta(client, {"id": "f1", "headRevisionId": "rev-7"})
    if failing_step == "get":
        _files(client).get.return_value.execute.side_effect = _http_error(404)
    elif failing_step == "pin":
        client.revisions.return_value.update.return_value.execute.side_effect = _http_error(404)
    else:
        _files(client).update.return_value.execute.side_effect = _http_error(404)

    with pytest.raises(StorageFileNotFoundError):
        storage.replace_file_content("f1", b"%PDF-combined", "application/pdf")

    if failing_step != "update":
        _files(client).update.assert_not_called()


def test_replace_reports_other_failures_as_they_are(client, storage):
    _set_meta(client, {"id": "f1", "headRevisionId": "rev-7"})
    _files(client).update.return_value.execute.side_effect = _http_error(500)

    with pytest.raises(HttpError):
        storage.replace_file_content("f1", b"%PDF-combined", "application/pdf")


def test_the_google_provider_declares_that_it_keeps_versions():
    assert "keeps_versions" in GoogleDriveStorage.capabilities


def test_replace_without_a_connection_raises_the_neutral_error(tmp_path):
    with pytest.raises(StorageNotConnectedError):
        GoogleDriveStorage(data_dir=tmp_path).replace_file_content("x", b"y", "application/pdf")

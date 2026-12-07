"""What every storage provider must do.

These checks use only the operations of `StorageProvider`, so they need no knowledge of a
provider's insides. They run against every entry in `STORAGE_FACTORIES` in `tests/fakes.py`;
a new provider is correct when it passes them.

    python -m pytest -q tests/test_storage_contract.py
"""

from __future__ import annotations

import inspect

import pytest
from fakes import STORAGE_FACTORIES, FakeStorage

from app.gdrive_service import GoogleDriveStorage
from app.storage import (
    StorageFileNotFoundError,
    StorageNotConnectedError,
    StorageProvider,
    StoredFile,
    StoredFolder,
)

PDF = "application/pdf"


@pytest.fixture(params=STORAGE_FACTORIES, ids=[name for name, _ in STORAGE_FACTORIES])
def provider(request, tmp_path):
    """A connected provider and a function that disconnects it."""
    _name, factory = request.param
    return factory(tmp_path)


@pytest.fixture()
def storage(provider) -> StorageProvider:
    return provider[0]


def _names(storage: StorageProvider, folder_id: str) -> list:
    return [f.name for f in storage.list_files(folder_id)]


# ─── Attributes and status ────────────────────────────────────────────────────


def test_provider_describes_itself(storage):
    assert isinstance(storage.name, str) and storage.name
    assert isinstance(storage.display_name, str) and storage.display_name
    assert isinstance(storage.capabilities, frozenset)


def test_status_operations_when_connected(storage):
    assert storage.is_connected() is True
    assert isinstance(storage.account_label(), str)
    assert isinstance(storage.connection_details(), dict)


# ─── Folders ──────────────────────────────────────────────────────────────────


def test_a_folder_is_created_once(storage):
    first = storage.ensure_folder("Archive")
    second = storage.ensure_folder("Archive")

    assert first == second
    assert [f.name for f in storage.list_folders()].count("Archive") == 1


def test_same_name_under_different_parents_is_two_folders(storage):
    a = storage.ensure_folder("A")
    b = storage.ensure_folder("B")

    assert storage.ensure_folder("Taxes", a) != storage.ensure_folder("Taxes", b)


def test_folder_listing_is_sorted_and_limited_to_direct_children(storage):
    parent = storage.ensure_folder("Archive")
    for name in ("Taxes", "Banking", "Medical"):
        storage.ensure_folder(name, parent)
    storage.ensure_folder("Deep", storage.ensure_folder("Banking", parent))

    listed = storage.list_folders(parent)

    assert all(isinstance(f, StoredFolder) for f in listed)
    assert [f.name for f in listed] == ["Banking", "Medical", "Taxes"]
    assert "Archive" in [f.name for f in storage.list_folders("")]


def test_a_path_is_walked_and_created(storage):
    leaf = storage.resolve_folder_path("Scans/2026/Inbox")

    assert storage.resolve_folder_path("Scans/2026/Inbox") == leaf
    scans = storage.ensure_folder("Scans")
    year = storage.ensure_folder("2026", scans)
    assert storage.ensure_folder("Inbox", year) == leaf
    assert [f.name for f in storage.list_folders(scans)] == ["2026"]


def test_a_known_folder_id_wins_over_the_path(storage):
    known = storage.ensure_folder("Renamed By The User")

    assert storage.resolve_folder_path("Scans Archive", known) == known
    assert "Scans Archive" not in [f.name for f in storage.list_folders()]


def test_a_stale_folder_id_falls_back_to_the_path(storage):
    resolved = storage.resolve_folder_path("Scans Archive", "no-such-folder-id")

    assert resolved == storage.ensure_folder("Scans Archive")


# ─── Files ────────────────────────────────────────────────────────────────────


def test_an_uploaded_file_can_be_listed_and_read_back(storage):
    folder = storage.ensure_folder("Taxes")

    uploaded = storage.upload_file("W2.pdf", b"%PDF-one", PDF, folder)

    assert isinstance(uploaded, StoredFile)
    assert uploaded.name == "W2.pdf"
    assert uploaded.web_url
    listed = storage.list_files(folder)
    assert [(f.id, f.name) for f in listed] == [(uploaded.id, "W2.pdf")]
    assert storage.download_file(uploaded.id) == b"%PDF-one"


def test_file_listing_is_oldest_first_and_leaves_out_folders(storage):
    folder = storage.ensure_folder("Inbox")
    for name in ("c.pdf", "a.pdf", "b.pdf"):
        storage.upload_file(name, b"x", PDF, folder)
    storage.ensure_folder("Subfolder", folder)

    assert _names(storage, folder) == ["c.pdf", "a.pdf", "b.pdf"]


def test_a_move_keeps_the_id_and_changes_folder_and_name(storage):
    inbox = storage.ensure_folder("Inbox")
    taxes = storage.ensure_folder("Taxes")
    uploaded = storage.upload_file("scan_001.pdf", b"%PDF-body", PDF, inbox)

    moved = storage.move_file(uploaded.id, "2026-01-31_W2.pdf", taxes)

    assert moved.id == uploaded.id
    assert moved.name == "2026-01-31_W2.pdf"
    assert moved.web_url
    assert _names(storage, inbox) == []
    assert [(f.id, f.name) for f in storage.list_files(taxes)] == [(uploaded.id, "2026-01-31_W2.pdf")]
    assert storage.download_file(uploaded.id) == b"%PDF-body"


def test_a_rename_in_the_same_folder_does_not_collide_with_itself(storage):
    folder = storage.ensure_folder("Taxes")
    uploaded = storage.upload_file("W2.pdf", b"x", PDF, folder)

    assert storage.move_file(uploaded.id, "W2.pdf", folder).name == "W2.pdf"
    assert storage.move_file(uploaded.id, "w2.PDF", folder).name == "w2.PDF"
    assert len(storage.list_files(folder)) == 1


def test_an_upload_name_collision_gets_the_next_suffix_without_case(storage):
    folder = storage.ensure_folder("Utilities")

    names = [storage.upload_file(n, b"x", PDF, folder).name for n in ("Bill.pdf", "bill.PDF", "BILL.pdf")]

    assert names == ["Bill.pdf", "bill_2.PDF", "BILL_3.pdf"]
    assert len(storage.list_files(folder)) == 3


def test_a_move_name_collision_gets_the_next_suffix(storage):
    inbox = storage.ensure_folder("Inbox")
    folder = storage.ensure_folder("Utilities")
    existing = storage.upload_file("Bill.pdf", b"old", PDF, folder)
    incoming = storage.upload_file("scan.pdf", b"new", PDF, inbox)

    moved = storage.move_file(incoming.id, "Bill.pdf", folder)

    assert moved.name == "Bill_2.pdf"
    assert storage.download_file(existing.id) == b"old"
    assert storage.download_file(incoming.id) == b"new"


def test_a_missing_file_is_reported_the_defined_way(storage):
    folder = storage.ensure_folder("Taxes")

    with pytest.raises(StorageFileNotFoundError):
        storage.download_file("no-such-file-id")
    with pytest.raises(StorageFileNotFoundError):
        storage.move_file("no-such-file-id", "x.pdf", folder)


def test_trash_removes_the_file_from_the_listing_and_can_be_repeated(storage):
    folder = storage.ensure_folder("Taxes")
    keep = storage.upload_file("keep.pdf", b"x", PDF, folder)
    gone = storage.upload_file("gone.pdf", b"x", PDF, folder)

    assert storage.trash_file(gone.id) is None
    assert [f.id for f in storage.list_files(folder)] == [keep.id]

    storage.trash_file(gone.id)  # already trashed
    storage.trash_file("no-such-file-id")  # never existed
    storage.trash_file("")  # no ID at all
    assert [f.id for f in storage.list_files(folder)] == [keep.id]


def test_a_trashed_name_is_free_again(storage):
    folder = storage.ensure_folder("Taxes")
    first = storage.upload_file("W2.pdf", b"x", PDF, folder)
    storage.trash_file(first.id)

    assert storage.upload_file("W2.pdf", b"y", PDF, folder).name == "W2.pdf"


# ─── Replacing a file's content ───────────────────────────────────────────────


def test_replaced_content_is_what_is_read_back(storage):
    folder = storage.ensure_folder("Taxes")
    uploaded = storage.upload_file("Invoice.pdf", b"%PDF-one-page", PDF, folder)

    storage.replace_file_content(uploaded.id, b"%PDF-two-pages-and-more", PDF)

    assert storage.download_file(uploaded.id) == b"%PDF-two-pages-and-more"


def test_replace_keeps_the_id_name_and_folder(storage):
    folder = storage.ensure_folder("Taxes")
    other_folder = storage.ensure_folder("Banking")
    uploaded = storage.upload_file("Invoice.pdf", b"old", PDF, folder)

    replaced = storage.replace_file_content(uploaded.id, b"new and longer", PDF)

    assert isinstance(replaced, StoredFile)
    assert replaced.id == uploaded.id
    assert replaced.name == "Invoice.pdf"
    assert replaced.size == len(b"new and longer")
    assert replaced.web_url == uploaded.web_url
    assert [(f.id, f.name) for f in storage.list_files(folder)] == [(uploaded.id, "Invoice.pdf")]
    assert storage.list_files(other_folder) == []


def test_replace_leaves_other_files_untouched(storage):
    folder = storage.ensure_folder("Taxes")
    target = storage.upload_file("Invoice.pdf", b"old", PDF, folder)
    neighbour = storage.upload_file("Receipt.pdf", b"receipt", PDF, folder)

    storage.replace_file_content(target.id, b"new", PDF)

    assert storage.download_file(neighbour.id) == b"receipt"
    assert [f.name for f in storage.list_files(folder)] == ["Invoice.pdf", "Receipt.pdf"]


def test_replace_can_be_repeated(storage):
    folder = storage.ensure_folder("Taxes")
    uploaded = storage.upload_file("Invoice.pdf", b"one", PDF, folder)

    storage.replace_file_content(uploaded.id, b"two", PDF)
    storage.replace_file_content(uploaded.id, b"three", PDF)

    assert storage.download_file(uploaded.id) == b"three"
    assert len(storage.list_files(folder)) == 1


def test_replace_of_a_missing_file_is_not_found_and_creates_nothing(storage):
    folder = storage.ensure_folder("Taxes")

    with pytest.raises(StorageFileNotFoundError):
        storage.replace_file_content("no-such-file-id", b"new", PDF)

    assert storage.list_files(folder) == []
    assert storage.list_files("") == []


def test_keeping_versions_is_declared_by_name(storage):
    """The operation is required either way; the capability only says whether the old content is kept."""
    assert storage.capabilities <= {"keeps_versions"}
    folder = storage.ensure_folder("Taxes")
    uploaded = storage.upload_file("Invoice.pdf", b"old", PDF, folder)

    assert storage.replace_file_content(uploaded.id, b"new", PDF).id == uploaded.id


def test_the_checks_run_with_and_without_kept_versions():
    built = [factory(None)[0] for _name, factory in STORAGE_FACTORIES]

    assert any("keeps_versions" in s.capabilities for s in built)
    assert any("keeps_versions" not in s.capabilities for s in built)


# ─── Not connected ────────────────────────────────────────────────────────────


def test_every_operation_raises_the_defined_error_when_not_connected(provider):
    storage, disconnect = provider
    folder = storage.ensure_folder("Taxes")
    uploaded = storage.upload_file("W2.pdf", b"x", PDF, folder)

    disconnect()

    calls = [
        lambda: storage.list_folders(),
        lambda: storage.ensure_folder("New"),
        lambda: storage.resolve_folder_path("A/B"),
        lambda: storage.list_files(folder),
        lambda: storage.download_file(uploaded.id),
        lambda: storage.move_file(uploaded.id, "x.pdf", folder),
        lambda: storage.upload_file("y.pdf", b"y", PDF, folder),
        lambda: storage.replace_file_content(uploaded.id, b"z", PDF),
        lambda: storage.trash_file(uploaded.id),
    ]
    for call in calls:
        with pytest.raises(StorageNotConnectedError):
            call()


def test_status_operations_do_not_raise_when_not_connected(provider):
    storage, disconnect = provider
    disconnect()

    assert storage.is_connected() is False
    assert storage.account_label() == ""
    assert isinstance(storage.connection_details(), dict)


# ─── Conformance: every provider offers exactly the interface's operations ────

OPERATIONS = [
    name
    for name, member in vars(StorageProvider).items()
    if inspect.isfunction(member) and not name.startswith("_")
]


def _signature(func) -> list:
    return [(p.name, p.kind, p.default) for p in inspect.signature(func).parameters.values()]


def test_the_interface_has_the_documented_operations():
    assert sorted(OPERATIONS) == sorted(
        [
            "is_connected",
            "account_label",
            "connection_details",
            "list_folders",
            "ensure_folder",
            "resolve_folder_path",
            "list_files",
            "download_file",
            "move_file",
            "upload_file",
            "replace_file_content",
            "trash_file",
        ]
    )


@pytest.mark.parametrize("implementation", [FakeStorage, GoogleDriveStorage])
@pytest.mark.parametrize("operation", OPERATIONS)
def test_provider_offers_the_operation_with_the_same_signature(implementation, operation):
    assert hasattr(implementation, operation), f"{implementation.__name__} lacks {operation}"
    assert _signature(getattr(implementation, operation)) == _signature(getattr(StorageProvider, operation))


@pytest.mark.parametrize("implementation", [FakeStorage, GoogleDriveStorage])
def test_provider_has_the_interface_attributes(implementation):
    assert isinstance(implementation.name, str) and implementation.name
    assert isinstance(implementation.display_name, str) and implementation.display_name
    assert isinstance(implementation.capabilities, frozenset)

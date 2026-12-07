"""Index fields that an operation may rewrite."""

from __future__ import annotations

from app.database import ScanDatabase


def test_file_hash_size_and_page_count_can_be_rewritten(tmp_path):
    db = ScanDatabase(db_path=tmp_path / "t.db")
    scan = db.insert_scan(
        {
            "original_filename": "a.pdf",
            "current_filename": "a.pdf",
            "file_hash": "old-hash",
            "file_size": 10,
            "page_count": 1,
        }
    )

    updated = db.update_scan(scan["id"], {"file_hash": "new-hash", "file_size": 25, "page_count": 3})

    assert (updated["file_hash"], updated["file_size"], updated["page_count"]) == ("new-hash", 25, 3)
    assert db.get_scan(scan["id"])["file_hash"] == "new-hash"

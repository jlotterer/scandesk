"""The shared collision-naming rule every storage provider uses."""

from __future__ import annotations

from app.file_ops import unique_name


def test_free_name_is_kept():
    assert unique_name("Bill.pdf", []) == "Bill.pdf"
    assert unique_name("Bill.pdf", ["Other.pdf"]) == "Bill.pdf"


def test_taken_name_gets_the_next_free_suffix():
    assert unique_name("Bill.pdf", ["Bill.pdf"]) == "Bill_2.pdf"
    assert unique_name("Bill.pdf", ["Bill.pdf", "Bill_2.pdf"]) == "Bill_3.pdf"
    assert unique_name("Bill.pdf", ["Bill.pdf", "Bill_3.pdf"]) == "Bill_2.pdf"


def test_names_are_compared_without_case():
    assert unique_name("Bill.pdf", ["BILL.PDF"]) == "Bill_2.pdf"
    assert unique_name("Bill.pdf", ["bill.pdf", "BILL_2.pdf"]) == "Bill_3.pdf"


def test_name_without_extension():
    assert unique_name("Notes", ["notes"]) == "Notes_2"

"""The shared collision-naming rule every storage provider uses."""

from __future__ import annotations

import io

import pytest
from conftest import make_pdf_bytes, make_pdf_pages
from pypdf import PdfReader, PdfWriter

from app.file_ops import (
    PdfUnreadableError,
    combine_pdf_pages,
    page_order,
    read_pdf,
    unique_name,
)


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


# ─── Combining PDFs ───────────────────────────────────────────────────────────


def _page_texts(data: bytes) -> list:
    return [(page.extract_text() or "").strip() for page in PdfReader(io.BytesIO(data)).pages]


def _encrypted_pdf() -> bytes:
    writer = PdfWriter()
    writer.append(PdfReader(io.BytesIO(make_pdf_bytes(["secret"]))))
    writer.encrypt("pw")
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_read_pdf_opens_a_pdf():
    reader = read_pdf(make_pdf_pages([["one"], ["two"]]), "The uploaded file")

    assert len(reader.pages) == 2


@pytest.mark.parametrize(
    "data",
    [b"", b"this is not a pdf", b"\x89PNG\r\n\x1a\n" + b"0" * 64, make_pdf_bytes(["x"])[:60]],
    ids=["empty", "text", "image", "truncated"],
)
def test_read_pdf_refuses_bytes_that_are_not_a_readable_pdf(data):
    with pytest.raises(PdfUnreadableError) as raised:
        read_pdf(data, "The uploaded file")

    assert raised.value.label == "The uploaded file"
    assert str(raised.value) == (
        "The uploaded file could not be read as a PDF. It may be damaged or password-protected."
    )


def test_read_pdf_refuses_a_password_protected_pdf():
    with pytest.raises(PdfUnreadableError) as raised:
        read_pdf(_encrypted_pdf(), "The scan you are merging")

    assert raised.value.label == "The scan you are merging"


def test_page_order_at_the_end_and_at_the_start():
    assert page_order(2, 1, "end") == [(0, 0), (0, 1), (1, 0)]
    assert page_order(2, 1, "start") == [(1, 0), (0, 0), (0, 1)]
    assert page_order(1, 3, "start") == [(1, 0), (1, 1), (1, 2), (0, 0)]
    assert page_order(2, 1) == page_order(2, 1, "end")
    with pytest.raises(ValueError):
        page_order(2, 1, "middle")


def test_combined_pages_are_in_the_given_order_and_keep_their_text():
    invoice = read_pdf(make_pdf_pages([["Invoice page one"], ["Invoice page two"]]), "a")
    receipt = read_pdf(make_pdf_pages([["Receipt total 42.00"]]), "b")

    at_end = combine_pdf_pages([invoice, receipt], page_order(2, 1, "end"))
    at_start = combine_pdf_pages([invoice, receipt], page_order(2, 1, "start"))

    assert _page_texts(at_end) == ["Invoice page one", "Invoice page two", "Receipt total 42.00"]
    assert _page_texts(at_start) == ["Receipt total 42.00", "Invoice page one", "Invoice page two"]
    assert at_end.startswith(b"%PDF")


def test_combined_document_can_be_combined_again():
    first = combine_pdf_pages(
        [read_pdf(make_pdf_bytes(["A"]), "a"), read_pdf(make_pdf_bytes(["B"]), "b")], page_order(1, 1)
    )
    second = combine_pdf_pages(
        [read_pdf(first, "a"), read_pdf(make_pdf_bytes(["C"]), "c")], page_order(2, 1)
    )

    assert _page_texts(second) == ["A", "B", "C"]


def test_page_size_is_kept():
    letter_page = read_pdf(make_pdf_bytes(["x"]), "a")
    combined = combine_pdf_pages([letter_page, letter_page], page_order(1, 1))

    boxes = [tuple(float(v) for v in page.mediabox[2:]) for page in PdfReader(io.BytesIO(combined)).pages]
    assert boxes == [(612.0, 792.0), (612.0, 792.0)]


def test_an_explicit_order_may_repeat_or_omit_pages():
    """Free reordering and page removal later rely on this."""
    doc = read_pdf(make_pdf_pages([["one"], ["two"], ["three"]]), "a")

    assert _page_texts(combine_pdf_pages([doc], [(0, 2), (0, 0)])) == ["three", "one"]
    assert _page_texts(combine_pdf_pages([doc], [(0, 1), (0, 1)])) == ["two", "two"]


@pytest.mark.parametrize("order", [[(0, 5)], [(1, 0)], [(0, -1)], []])
def test_an_order_naming_a_page_that_does_not_exist_is_rejected(order):
    doc = read_pdf(make_pdf_bytes(["one"]), "a")

    with pytest.raises(ValueError):
        combine_pdf_pages([doc], order)

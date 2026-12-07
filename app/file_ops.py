"""Filename sanitization, hashing, and in-memory PDF helpers (text extraction and combining)."""

from __future__ import annotations

import hashlib
import io
import mimetypes
import re
from pathlib import Path
from typing import Iterable, List, Sequence, Tuple

from pypdf import PdfReader, PdfWriter

SUPPORTED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png"}
SUPPORTED_MIME_TYPES = {
    "application/pdf",
    "image/jpeg",
    "image/jpg",
    "image/png",
}

_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_MULTI_SPACE = re.compile(r"[\s]+")
_MULTI_SEP = re.compile(r"[_-]{2,}")


def is_supported_filename_or_mime(filename: str, mime_type: str = "") -> bool:
    if filename.startswith((".", "~")):
        return False
    ext = Path(filename).suffix.lower()
    if ext in SUPPORTED_EXTENSIONS:
        return True
    return (mime_type or "").lower() in SUPPORTED_MIME_TYPES


def guess_mime_type(filename: str, fallback: str = "") -> str:
    if fallback and fallback.lower() in SUPPORTED_MIME_TYPES:
        return "image/jpeg" if fallback.lower() == "image/jpg" else fallback.lower()
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        return "application/pdf"
    if ext in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if ext == ".png":
        return "image/png"
    guessed, _ = mimetypes.guess_type(filename)
    return guessed or "application/pdf"


def ext_for_mime(filename: str, mime_type: str = "") -> str:
    ext = Path(filename).suffix.lower()
    if ext in SUPPORTED_EXTENSIONS:
        return ext
    m = (mime_type or "").lower()
    if m in {"image/jpeg", "image/jpg"}:
        return ".jpg"
    if m == "image/png":
        return ".png"
    return ".pdf"


def sanitize_filename(name: str, expected_ext: str = ".pdf") -> str:
    """Return a clean filename preserving the file extension."""
    ext = expected_ext.lower()
    if not ext.startswith("."):
        ext = f".{ext}"

    raw = name.strip()
    if raw.lower().endswith(ext):
        stem = raw[: -len(ext)]
    else:
        p = Path(raw)
        if p.suffix.lower() in SUPPORTED_EXTENSIONS:
            stem = p.stem
        else:
            stem = raw

    stem = _INVALID_FILENAME_CHARS.sub("-", stem)
    stem = _MULTI_SPACE.sub("-", stem)
    stem = _MULTI_SEP.sub(lambda m: m.group(0)[0], stem)
    stem = stem.strip(" .-_")

    if not stem:
        stem = "Scanned_Document"

    if stem.upper() in _WINDOWS_RESERVED:
        stem = f"{stem}_scan"

    stem = stem[:140].rstrip(" .-_")
    return f"{stem}{ext}"


def build_filename_from_metadata(
    document_date: str,
    vendor: str,
    title: str,
    ext: str = ".pdf",
) -> str:
    """Construct a tidy YYYY-MM-DD_Vendor_Title.pdf filename from metadata fields."""
    parts = []
    if document_date and re.match(r"^\d{4}-\d{2}-\d{2}$", document_date.strip()):
        parts.append(document_date.strip())
    if vendor and vendor.strip():
        parts.append(re.sub(r"\s+", "-", vendor.strip()))
    if title and title.strip():
        parts.append(re.sub(r"\s+", "-", title.strip()))
    raw = "_".join(parts) if parts else "Scanned_Document"
    return sanitize_filename(raw, expected_ext=ext)


def unique_name(desired: str, existing_names: Iterable[str]) -> str:
    """Return `desired`, or the next free `_2`, `_3` variant when that name is taken.

    Names are compared without case. Every storage provider uses this, so the collision rule
    is the same wherever a file is stored.
    """
    taken = {name.lower() for name in existing_names}
    if desired.lower() not in taken:
        return desired
    stem, ext = Path(desired).stem, Path(desired).suffix
    counter = 2
    while f"{stem}_{counter}{ext}".lower() in taken:
        counter += 1
    return f"{stem}_{counter}{ext}"


def compute_sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def extract_pdf_info_bytes(data: bytes, mime_type: str = "application/pdf") -> Tuple[str, int]:
    """Extract embedded OCR text and page count from PDF bytes in memory."""
    if mime_type != "application/pdf":
        return "", 1
    try:
        reader = PdfReader(io.BytesIO(data))
        page_count = len(reader.pages)
        chunks = []
        for idx, page in enumerate(reader.pages):
            if idx >= 40:
                break
            text = page.extract_text() or ""
            if text.strip():
                chunks.append(text.strip())
        return "\n\n".join(chunks).strip(), max(1, page_count)
    except Exception:
        return "", 1


# ─── Combining PDFs (in memory; nothing is written to disk) ──────────────────

PageOrder = List[Tuple[int, int]]
"""Pages of a combined document, as (document, page) pairs counted from zero."""


class PdfUnreadableError(ValueError):
    """Bytes that are not a PDF, are damaged, or are password-protected.

    `label` is the user's name for the document, for example "The uploaded file".
    """

    def __init__(self, label: str) -> None:
        self.label = label
        super().__init__(
            f"{label} could not be read as a PDF. It may be damaged or password-protected."
        )


def read_pdf(data: bytes, label: str) -> PdfReader:
    """Open PDF bytes, or raise `PdfUnreadableError` naming the document.

    A PDF marked as encrypted is refused, even when its password is empty.
    """
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise PdfUnreadableError(label)
        if len(reader.pages) < 1:
            raise PdfUnreadableError(label)
        for page in reader.pages:  # a damaged page tree fails here, not while writing
            page.get_object()
    except PdfUnreadableError:
        raise
    except Exception as exc:
        raise PdfUnreadableError(label) from exc
    return reader


def page_order(target_pages: int, added_pages: int, position: str = "end") -> PageOrder:
    """The order that puts an added document's pages at the end or the start of a target.

    Document 0 is the target and document 1 is the added document. Each document's own pages
    keep their order.
    """
    target = [(0, page) for page in range(target_pages)]
    added = [(1, page) for page in range(added_pages)]
    if position == "end":
        return target + added
    if position == "start":
        return added + target
    raise ValueError(f"Unknown position '{position}'. Use 'end' or 'start'.")


def combine_pdf_pages(documents: Sequence[PdfReader], order: PageOrder) -> bytes:
    """Write the pages named by `order` into one PDF and return its bytes.

    Each page keeps its content, size, rotation, and text layer. `order` may use a page more
    than once or leave pages out, but every pair must name an existing page. The first
    document's own metadata (title, author) is kept; bookmarks and form fields are not.
    """
    if not order:
        raise ValueError("The combined document would have no pages.")
    writer = PdfWriter()
    for document, page in order:
        if not 0 <= document < len(documents):
            raise ValueError(f"Page order names document {document}, which does not exist.")
        pages = documents[document].pages
        if not 0 <= page < len(pages):
            raise ValueError(f"Page order names page {page} of document {document}, which does not exist.")
        writer.add_page(pages[page])

    try:
        metadata = documents[0].metadata
        if metadata:
            writer.add_metadata({key: str(value) for key, value in metadata.items()})
    except Exception:
        pass  # metadata is a nicety; a document without readable metadata still combines

    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()

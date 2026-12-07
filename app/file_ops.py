"""Filename sanitization, hashing, and in-memory PDF text extraction."""

from __future__ import annotations

import hashlib
import io
import mimetypes
import re
from pathlib import Path
from typing import Iterable, Tuple

from pypdf import PdfReader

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

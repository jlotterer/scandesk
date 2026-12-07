"""The classifier interface: what the filing workflow needs from an AI service.

A classifier reads one document and proposes where it goes and what to call it. The workflow
knows only this module. Each AI service is one class elsewhere that offers these operations.

Internal interface. It may change when a second classifier is written.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional, Protocol, Sequence, Tuple

from pydantic import BaseModel, Field

from .config import FolderRule


class Classification(BaseModel):
    """What a classifier says about one document. Names no AI vendor."""

    document_date: Optional[str] = Field(
        default=None,
        description="Primary date on the document in YYYY-MM-DD format, or null if not found",
    )
    vendor: str = Field(
        default="",
        description="Issuer, company, provider, agency, or merchant name (concise, clean)",
    )
    title: str = Field(
        default="Scanned Document",
        description="Short descriptive document title, e.g. 'Electric Bill', 'Form W-2', 'Dental EOB'",
    )
    suggested_filename: str = Field(
        default="",
        description="Clean filename WITHOUT file extension, using YYYY-MM-DD_Vendor_Title style",
    )
    folder: str = Field(
        default="",
        description="Exact name of the single best matching folder from the allowed folders list",
    )
    confidence: float = Field(
        default=0.5,
        ge=0.0,
        le=1.0,
        description="Confidence score from 0.0 to 1.0 in both folder choice and metadata accuracy",
    )
    amount: Optional[float] = Field(
        default=None,
        description="Total dollar amount due, paid, or reported as a plain number (e.g. 142.50), or null",
    )
    tax_year: Optional[int] = Field(
        default=None,
        description="Relevant 4-digit tax year (e.g. 2025 or 2026) if this is a tax or tax-deductible document, or null",
    )
    tags: List[str] = Field(
        default_factory=list,
        description="1 to 5 concise lowercase keyword tags",
    )
    summary: str = Field(
        default="",
        description="1 to 2 sentence plain-English summary of what this document is and key details",
    )
    reasoning: str = Field(
        default="",
        description="One brief sentence explaining the chosen folder and confidence score",
    )
    transcribed_text: str = Field(
        default="",
        description="Full readable text transcription ONLY if requested because OCR text was missing",
    )


@dataclass(frozen=True)
class ClassificationRequest:
    """Everything a classifier is given about one document."""

    data: bytes
    mime_type: str
    extracted_text: str
    folders: Sequence[FolderRule]
    filename_pattern: str
    want_transcription: bool


class Classifier(Protocol):
    """One AI service that can classify a document.

    The provider owns how the request is worded and sent, how the reply is parsed, its own
    limits, and reading its own settings. It does not validate or clean the result; the
    workflow does that with `normalize_classification`.
    """

    name: str
    """The value of the `ai_provider` setting."""

    display_name: str
    """Used in the "analysis failed" message."""

    not_configured_note: str
    """Stored as the reason on a scan that was not analyzed."""

    not_configured_detail: str
    """The response when re-analyze is asked for and the classifier is not configured."""

    def is_configured(self) -> bool:
        """True when the provider has what it needs to run. Never raises."""
        ...

    def classify(self, request: ClassificationRequest) -> Classification:
        """Read the document and return a result. Raises on any failure."""
        ...


# ─── Normalization (applied by the workflow to every classifier's result) ─────


def _normalize_date(value: Optional[str]) -> str:
    if not value:
        return ""
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", value.strip())
    return m.group(1) if m else ""


def _match_configured_folder(suggested: str, folders: Sequence[FolderRule]) -> Tuple[str, bool]:
    """Match the classifier's folder string against the configured folder list."""
    by_lower = {f.name.lower(): f.name for f in folders}
    key = (suggested or "").strip().lower()
    if key in by_lower:
        return by_lower[key], True
    for lower_name, canonical in by_lower.items():
        if key and (key in lower_name or lower_name in key):
            return canonical, True
    if "personal" in by_lower:
        return by_lower["personal"], False
    return (folders[-1].name if folders else "Personal"), False


def normalize_classification(
    result: Classification,
    folders: Sequence[FolderRule],
    confidence_threshold: float,
) -> Classification:
    """Return a validated copy of `result`.

    The folder becomes exactly one configured folder, with confidence capped below the
    auto-file threshold when no folder matched. The date, tags, and tax year are cleaned.
    """
    result = result.model_copy()

    matched_folder, matched = _match_configured_folder(result.folder, folders)
    result.folder = matched_folder
    if not matched:
        result.confidence = min(result.confidence, max(0.0, confidence_threshold - 0.15))

    result.document_date = _normalize_date(result.document_date)
    result.tags = [
        re.sub(r"\s+", "-", t.strip().lower())
        for t in (result.tags or [])
        if t and t.strip()
    ][:8]
    if result.tax_year is not None and not (1990 <= result.tax_year <= 2100):
        result.tax_year = None

    return result

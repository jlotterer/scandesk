"""Gemini multimodal document classification and metadata extraction."""

from __future__ import annotations

import logging
import re
from typing import List, Optional

from pydantic import BaseModel, Field

from .config import AppConfig

logger = logging.getLogger("scandesk.gemini")

MAX_INLINE_BYTES = 18 * 1024 * 1024  # 18 MB safe margin under Gemini's 20 MB inline limit


class GeminiClassification(BaseModel):
    """Structured metadata returned by Gemini for a scanned document."""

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


def _build_prompt(cfg: AppConfig, extracted_text: str, need_transcription: bool) -> str:
    folder_lines = []
    for f in cfg.folders:
        hint = f" — {f.description}" if f.description else ""
        folder_lines.append(f"- {f.name}{hint}")
    folders_block = "\n".join(folder_lines)

    transcription_instruction = (
        "The scan has little or no embedded OCR text. Populate `transcribed_text` with a clean, "
        "accurate transcription of the readable text in the document so it can be full-text searched."
        if need_transcription
        else "Embedded OCR text is already available; leave `transcribed_text` as an empty string."
    )

    text_context = ""
    if extracted_text.strip():
        excerpt = extracted_text.strip()[:12000]
        text_context = f"\n\nExtracted PDF text (for reference):\n---\n{excerpt}\n---"

    return (
        "You are an expert personal document archivist organizing scans from a ScanSnap iX1500 into Google Drive.\n"
        "Analyze the attached document and extract structured metadata.\n\n"
        "RULES:\n"
        "1. `folder` MUST be an EXACT match to one of these configured folders:\n"
        f"{folders_block}\n"
        "2. `suggested_filename` MUST follow the naming pattern "
        f"`{cfg.filename_template}` (without file extension), using hyphens within words and underscores "
        "between sections, e.g. `2026-11-18_PG-and-E_Electric-Bill`.\n"
        "3. `document_date` should be the statement/invoice/form date in `YYYY-MM-DD` format (not today's scan date). "
        "If only month and year are shown, use the 1st of that month; if no date exists, return null.\n"
        "4. `amount` should be the primary total amount due, paid, or refunded (numeric float, no currency symbol), or null.\n"
        "5. `tax_year` should be set for tax forms (W-2, 1099, returns, property tax, charitable donations, HSA/medical tax docs) "
        "or null if not tax-related.\n"
        "6. `confidence` should reflect honest certainty (0.90+ for crystal-clear matches, 0.50-0.75 if ambiguous, blurry, "
        "handwritten, or could belong in multiple folders).\n"
        f"7. {transcription_instruction}"
        f"{text_context}"
    )


def _normalize_date(value: Optional[str]) -> str:
    if not value:
        return ""
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", value.strip())
    return m.group(1) if m else ""


def _match_configured_folder(suggested: str, cfg: AppConfig) -> tuple[str, bool]:
    """Match Gemini's folder string against the configured fixed folder list."""
    by_lower = {f.name.lower(): f.name for f in cfg.folders}
    key = (suggested or "").strip().lower()
    if key in by_lower:
        return by_lower[key], True
    for lower_name, canonical in by_lower.items():
        if key and (key in lower_name or lower_name in key):
            return canonical, True
    if "personal" in by_lower:
        return by_lower["personal"], False
    return cfg.folders[-1].name if cfg.folders else "Personal", False


def analyze_document_with_gemini(
    file_bytes: bytes,
    mime_type: str,
    extracted_text: str,
    cfg: AppConfig,
) -> GeminiClassification:
    """Send scanned PDF or image bytes to Gemini and return structured classification metadata."""
    api_key = cfg.effective_api_key()
    if not api_key:
        raise RuntimeError("Gemini API key is not configured.")

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    need_transcription = len(extracted_text.strip()) < 80
    prompt = _build_prompt(cfg, extracted_text, need_transcription)

    contents = []
    if len(file_bytes) <= MAX_INLINE_BYTES:
        contents.append(types.Part.from_bytes(data=file_bytes, mime_type=mime_type))
    elif not extracted_text.strip():
        raise RuntimeError(
            f"File is too large ({len(file_bytes) / (1024 * 1024):.1f} MB) for inline analysis and has no embedded OCR text."
        )
    contents.append(prompt)

    response = client.models.generate_content(
        model=cfg.gemini_model,
        contents=contents,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=GeminiClassification,
            temperature=0.1,
        ),
    )

    raw_text = (response.text or "").strip()
    if not raw_text:
        raise RuntimeError("Gemini returned an empty response.")

    result = GeminiClassification.model_validate_json(raw_text)

    matched_folder, exact_match = _match_configured_folder(result.folder, cfg)
    result.folder = matched_folder
    if not exact_match:
        result.confidence = min(result.confidence, max(0.0, cfg.confidence_threshold - 0.15))

    result.document_date = _normalize_date(result.document_date)
    result.tags = [
        re.sub(r"\s+", "-", t.strip().lower())
        for t in (result.tags or [])
        if t and t.strip()
    ][:8]
    if result.tax_year is not None and not (1990 <= result.tax_year <= 2100):
        result.tax_year = None

    return result

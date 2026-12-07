"""The Gemini classifier: how a document is sent to Gemini and how its reply is read.

Everything specific to Gemini is here. Validation and cleanup of the result is not; the
workflow applies `normalize_classification` to every classifier's result.
"""

from __future__ import annotations

import logging
from typing import Callable

from .classifier import Classification, ClassificationRequest
from .config import AppConfig

logger = logging.getLogger("scandesk.gemini")

MAX_INLINE_BYTES = 18 * 1024 * 1024  # 18 MB safe margin under Gemini's 20 MB inline limit


def _build_prompt(request: ClassificationRequest) -> str:
    folder_lines = []
    for f in request.folders:
        hint = f" — {f.description}" if f.description else ""
        folder_lines.append(f"- {f.name}{hint}")
    folders_block = "\n".join(folder_lines)

    transcription_instruction = (
        "The scan has little or no embedded OCR text. Populate `transcribed_text` with a clean, "
        "accurate transcription of the readable text in the document so it can be full-text searched."
        if request.want_transcription
        else "Embedded OCR text is already available; leave `transcribed_text` as an empty string."
    )

    text_context = ""
    if request.extracted_text.strip():
        excerpt = request.extracted_text.strip()[:12000]
        text_context = f"\n\nExtracted PDF text (for reference):\n---\n{excerpt}\n---"

    return (
        "You are an expert personal document archivist organizing scans from a ScanSnap iX1500 into Google Drive.\n"
        "Analyze the attached document and extract structured metadata.\n\n"
        "RULES:\n"
        "1. `folder` MUST be an EXACT match to one of these configured folders:\n"
        f"{folders_block}\n"
        "2. `suggested_filename` MUST follow the naming pattern "
        f"`{request.filename_pattern}` (without file extension), using hyphens within words and underscores "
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


class GeminiClassifier:
    """Classifies documents with Google's Gemini models. Implements `Classifier`."""

    name = "gemini"
    display_name = "Gemini"
    not_configured_note = (
        "Gemini API key not configured yet — add it in Settings → Gemini & Filing to enable automatic AI naming & filing."
    )
    not_configured_detail = "Gemini API key is not configured. Add it in Settings → Gemini & Filing first."

    def __init__(self, config_getter: Callable[[], AppConfig]) -> None:
        self._get_config = config_getter

    def is_configured(self) -> bool:
        try:
            return bool(self._get_config().effective_api_key())
        except Exception:
            return False

    def classify(self, request: ClassificationRequest) -> Classification:
        """Send the document to Gemini and return its reply, unvalidated."""
        cfg = self._get_config()
        api_key = cfg.effective_api_key()
        if not api_key:
            raise RuntimeError("Gemini API key is not configured.")

        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        prompt = _build_prompt(request)

        contents = []
        if len(request.data) <= MAX_INLINE_BYTES:
            contents.append(types.Part.from_bytes(data=request.data, mime_type=request.mime_type))
        elif not request.extracted_text.strip():
            raise RuntimeError(
                f"File is too large ({len(request.data) / (1024 * 1024):.1f} MB) for inline analysis and has no embedded OCR text."
            )
        contents.append(prompt)

        response = client.models.generate_content(
            model=cfg.gemini_model,
            contents=contents,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=Classification,
                temperature=0.1,
            ),
        )

        raw_text = (response.text or "").strip()
        if not raw_text:
            raise RuntimeError("Gemini returned an empty response.")

        return Classification.model_validate_json(raw_text)


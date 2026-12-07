"""Normalization rules applied to every classifier's result, and classifier conformance."""

from __future__ import annotations

import inspect

import pytest
from fakes import StubClassifier

from app.classifier import Classification, Classifier, normalize_classification
from app.config import FolderRule
from app.gemini_service import GeminiClassifier

FOLDERS = [
    FolderRule(name="Taxes"),
    FolderRule(name="Medical"),
    FolderRule(name="Personal"),
    FolderRule(name="Banking"),
]
THRESHOLD = 0.80


def _normalize(**fields) -> Classification:
    return normalize_classification(Classification(**fields), FOLDERS, THRESHOLD)


# ─── Folder ───────────────────────────────────────────────────────────────────


def test_folder_exact_match_ignores_case_and_keeps_confidence():
    result = _normalize(folder="  medical ", confidence=0.95)
    assert result.folder == "Medical"
    assert result.confidence == 0.95


@pytest.mark.parametrize("answer", ["Medical Bills", "Med"])
def test_folder_containment_match_keeps_confidence(answer):
    result = _normalize(folder=answer, confidence=0.9)
    assert result.folder == "Medical"
    assert result.confidence == 0.9


def test_unknown_folder_falls_back_to_personal_and_caps_confidence():
    result = _normalize(folder="Recipes", confidence=0.99)
    assert result.folder == "Personal"
    assert result.confidence == pytest.approx(THRESHOLD - 0.15)


def test_empty_folder_falls_back_and_caps_confidence():
    result = _normalize(folder="", confidence=0.99)
    assert result.folder == "Personal"
    assert result.confidence == pytest.approx(THRESHOLD - 0.15)


def test_unknown_folder_without_personal_uses_the_last_folder():
    folders = [FolderRule(name="Taxes"), FolderRule(name="Banking")]
    result = normalize_classification(Classification(folder="Recipes", confidence=0.9), folders, THRESHOLD)
    assert result.folder == "Banking"
    assert result.confidence == pytest.approx(THRESHOLD - 0.15)


def test_confidence_cap_never_raises_confidence_and_is_not_negative():
    assert _normalize(folder="Recipes", confidence=0.2).confidence == 0.2
    low_threshold = normalize_classification(Classification(folder="Recipes", confidence=0.9), FOLDERS, 0.1)
    assert low_threshold.confidence == 0.0


# ─── Date, tags, tax year ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "given, expected",
    [
        ("2026-03-01", "2026-03-01"),
        ("2026-03-01T10:00:00Z", "2026-03-01"),
        ("  2026-03-01 ", "2026-03-01"),
        ("March 1, 2026", ""),
        ("", ""),
        (None, ""),
    ],
)
def test_date_keeps_only_a_leading_iso_date(given, expected):
    assert _normalize(folder="Taxes", document_date=given).document_date == expected


def test_tags_are_cleaned_and_limited_to_eight():
    tags = [" Water Bill ", "PAID", "", "   ", "a", "b", "c", "d", "e", "f", "g"]
    result = _normalize(folder="Taxes", tags=tags)
    assert result.tags == ["water-bill", "paid", "a", "b", "c", "d", "e", "f"]


@pytest.mark.parametrize("year, expected", [(2025, 2025), (1990, 1990), (2100, 2100), (1989, None), (2101, None), (None, None)])
def test_tax_year_outside_range_is_cleared(year, expected):
    assert _normalize(folder="Taxes", tax_year=year).tax_year == expected


def test_other_fields_are_unchanged_and_the_input_is_not_modified():
    given = Classification(
        folder="taxes",
        vendor=" Northstar ",
        title="Form W-2",
        suggested_filename="2026-01-31_Northstar_W2",
        amount=12.5,
        summary="s",
        reasoning="r",
        transcribed_text="t",
        tags=["A B"],
    )
    result = normalize_classification(given, FOLDERS, THRESHOLD)

    assert (result.vendor, result.title, result.suggested_filename) == (" Northstar ", "Form W-2", "2026-01-31_Northstar_W2")
    assert (result.amount, result.summary, result.reasoning, result.transcribed_text) == (12.5, "s", "r", "t")
    assert given.folder == "taxes"
    assert given.tags == ["A B"]


# ─── Conformance: every classifier offers the interface's operations ──────────


def _signature(func) -> list:
    return [(p.name, p.kind, p.default) for p in inspect.signature(func).parameters.values()]


@pytest.mark.parametrize("implementation", [StubClassifier, GeminiClassifier])
def test_classifier_offers_the_interface(implementation):
    for attribute in ("name", "display_name", "not_configured_note", "not_configured_detail"):
        assert isinstance(getattr(implementation, attribute), str) and getattr(implementation, attribute)
    for operation in ("is_configured", "classify"):
        assert _signature(getattr(implementation, operation)) == _signature(getattr(Classifier, operation))


def test_gemini_classifier_keeps_todays_wording():
    assert GeminiClassifier.not_configured_note == StubClassifier.not_configured_note
    assert GeminiClassifier.not_configured_detail == StubClassifier.not_configured_detail
    assert GeminiClassifier.display_name == "Gemini"
    assert GeminiClassifier.name == "gemini"


def test_gemini_classifier_reports_configuration_from_its_own_settings(monkeypatch):
    from app.config import AppConfig

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    assert GeminiClassifier(lambda: AppConfig(gemini_api_key="")).is_configured() is False
    assert GeminiClassifier(lambda: AppConfig(gemini_api_key="abc")).is_configured() is True

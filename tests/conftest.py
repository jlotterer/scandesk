"""Shared test helpers: an isolated app fixture built from the doubles in `fakes.py`."""

from __future__ import annotations

import io
import os
from contextlib import contextmanager
from pathlib import Path
from typing import List

import pytest
from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

os.environ["SCANDESK_DISABLE_WATCHER"] = "1"

from app.config import AppConfig, FolderRule  # noqa: E402
from app.database import ScanDatabase  # noqa: E402
from app.main import app, state  # noqa: E402
from app.processor import ScanProcessor  # noqa: E402

from fakes import FakeStorage, StubClassifier  # noqa: E402


def make_pdf_bytes(lines: List[str]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    y = 750
    for line in lines:
        c.drawString(72, y, line)
        y -= 20
    c.save()
    return buf.getvalue()


def make_pdf_pages(pages: List[List[str]]) -> bytes:
    """A PDF with one page per entry; each entry is that page's lines of text."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    for lines in pages:
        y = 750
        for line in lines:
            c.drawString(72, y, line)
            y -= 20
        c.showPage()
    c.save()
    return buf.getvalue()


def _stub() -> StubClassifier:
    return state.classifier


@contextmanager
def classifier_returns(result):
    """Make the classifier return `result` for every document inside the block."""
    stub = _stub()
    saved = (stub.result, stub.error)
    stub.result, stub.error = result, None
    try:
        yield stub
    finally:
        stub.result, stub.error = saved


@contextmanager
def classifier_raises(error: Exception):
    """Make the classifier fail with `error` inside the block."""
    stub = _stub()
    saved = (stub.result, stub.error)
    stub.result, stub.error = None, error
    try:
        yield stub
    finally:
        stub.result, stub.error = saved


@contextmanager
def classifier_unconfigured():
    """Make the classifier report that it is not configured inside the block."""
    stub = _stub()
    stub.configured = False
    try:
        yield stub
    finally:
        stub.configured = True


@pytest.fixture()
def isolated_drive_app(tmp_path: Path, monkeypatch):
    yield from _isolated_app(tmp_path, monkeypatch, keeps_versions=True)


@pytest.fixture()
def isolated_drive_app_without_versions(tmp_path: Path, monkeypatch):
    """The same app on a storage provider that cannot keep a file's earlier content."""
    yield from _isolated_app(tmp_path, monkeypatch, keeps_versions=False)


def _isolated_app(tmp_path: Path, monkeypatch, keeps_versions: bool):
    import app.config as cfg_mod

    data_dir = tmp_path / "data"
    monkeypatch.setattr(cfg_mod, "DATA_DIR", data_dir)
    monkeypatch.setattr(cfg_mod, "CONFIG_PATH", data_dir / "config.json")

    cfg = AppConfig(
        drive_inbox_folder="ScanSnap",
        drive_archive_folder="Scans Archive",
        gemini_api_key="AIzaSyTestFakeKey123456789",
        confidence_threshold=0.80,
        auto_file_enabled=True,
        folders=[
            FolderRule(name="Taxes", description="Tax forms and IRS notices"),
            FolderRule(name="Medical", description="Medical bills and EOBs"),
            FolderRule(name="Utilities", description="Electric and gas bills"),
            FolderRule(name="Banking", description="Bank statements"),
        ],
    )
    fake_drive = FakeStorage(data_dir, keeps_versions=keeps_versions)

    state._cfg = cfg
    state.db = ScanDatabase(db_path=tmp_path / "test.db")
    state.storage = fake_drive
    state.classifier = StubClassifier()
    state.processor = ScanProcessor(state.db, fake_drive, state.classifier, state.get_config)

    with TestClient(app) as client:
        yield client, fake_drive, cfg

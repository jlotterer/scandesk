"""An installation records which providers it uses (US4)."""

from __future__ import annotations

import json

import pytest

import app.config as cfg_mod
from app.config import AppConfig, load_config
from app.providers import (
    AI_PROVIDERS,
    STORAGE_PROVIDERS,
    UnknownProviderError,
    build_classifier,
    build_connection_router,
    build_storage,
)

OLD_CONFIG = {
    "drive_inbox_folder": "ScanSnap",
    "drive_inbox_folder_id": "abc123",
    "drive_archive_folder": "Household/Scans Archive",
    "drive_archive_folder_id": "",
    "review_subfolder": "_NeedsReview",
    "poll_interval_seconds": 30,
    "gemini_api_key": "AIzaSyOldKey",
    "gemini_model": "gemini-2.5-flash",
    "confidence_threshold": 0.85,
    "auto_file_enabled": False,
    "filename_template": "{date}_{vendor}_{title}",
    "folders": [
        {"name": "Taxes", "description": "Tax forms — W-2, 1099"},
        {"name": "Zürich", "description": ""},
    ],
    "a_key_scandesk_does_not_know": {"kept": True},
}


@pytest.fixture()
def data_dir(tmp_path, monkeypatch):
    path = tmp_path / "data"
    path.mkdir()
    monkeypatch.setattr(cfg_mod, "DATA_DIR", path)
    monkeypatch.setattr(cfg_mod, "CONFIG_PATH", path / "config.json")
    return path


# ─── Upgrade of an existing config.json ───────────────────────────────────────


def test_config_from_before_this_feature_gains_both_settings_and_nothing_else_changes(data_dir):
    config_path = data_dir / "config.json"
    config_path.write_text(json.dumps(OLD_CONFIG), encoding="utf-8")

    cfg = load_config()

    assert cfg.storage_provider == "google_drive"
    assert cfg.ai_provider == "gemini"
    assert cfg.poll_interval_seconds == 30
    on_disk = json.loads(config_path.read_text(encoding="utf-8"))
    assert on_disk == {**OLD_CONFIG, "storage_provider": "google_drive", "ai_provider": "gemini"}


def test_config_that_already_has_the_settings_is_not_rewritten(data_dir):
    config_path = data_dir / "config.json"
    original = json.dumps({**OLD_CONFIG, "storage_provider": "google_drive", "ai_provider": "gemini"})
    config_path.write_text(original, encoding="utf-8")

    load_config()

    assert config_path.read_text(encoding="utf-8") == original


def test_only_the_missing_setting_is_added(data_dir):
    config_path = data_dir / "config.json"
    config_path.write_text(json.dumps({**OLD_CONFIG, "ai_provider": "gemini"}), encoding="utf-8")

    load_config()

    on_disk = json.loads(config_path.read_text(encoding="utf-8"))
    assert on_disk == {**OLD_CONFIG, "ai_provider": "gemini", "storage_provider": "google_drive"}


@pytest.mark.parametrize("content", ["{not json", json.dumps({"poll_interval_seconds": "never"}), "[]"])
def test_unreadable_or_invalid_config_still_falls_back_to_defaults_and_is_left_alone(data_dir, content):
    config_path = data_dir / "config.json"
    config_path.write_text(content, encoding="utf-8")

    cfg = load_config()

    assert cfg == AppConfig()
    assert config_path.read_text(encoding="utf-8") == content


def test_first_run_writes_both_settings(data_dir):
    load_config()

    on_disk = json.loads((data_dir / "config.json").read_text(encoding="utf-8"))
    assert on_disk["storage_provider"] == "google_drive"
    assert on_disk["ai_provider"] == "gemini"


# ─── Unknown provider ─────────────────────────────────────────────────────────


def test_valid_config_naming_an_unknown_provider_is_loaded_as_written(data_dir):
    """It must not fall back to the default provider; startup stops when the provider is built."""
    (data_dir / "config.json").write_text(
        json.dumps({**OLD_CONFIG, "storage_provider": "dropbox"}), encoding="utf-8"
    )

    assert load_config().storage_provider == "dropbox"


def test_unknown_storage_provider_stops_with_a_message_naming_it_and_the_available_ones():
    with pytest.raises(UnknownProviderError) as raised:
        build_storage("dropbox")

    message = str(raised.value)
    assert "storage_provider" in message
    assert "dropbox" in message
    for available in STORAGE_PROVIDERS:
        assert available in message
    assert raised.value.value == "dropbox"

    with pytest.raises(UnknownProviderError):
        build_connection_router("dropbox", None, None, None, None)


def test_unknown_ai_provider_stops_with_a_message_naming_it_and_the_available_ones():
    with pytest.raises(UnknownProviderError) as raised:
        build_classifier("gpt", AppConfig)

    message = str(raised.value)
    assert "ai_provider" in message
    assert "gpt" in message
    for available in AI_PROVIDERS:
        assert available in message


def test_known_providers_are_built_with_matching_names():
    storage = build_storage("google_drive")
    classifier = build_classifier("gemini", AppConfig)

    assert storage.name == "google_drive"
    assert classifier.name == "gemini"
    assert STORAGE_PROVIDERS == ("google_drive",)
    assert AI_PROVIDERS == ("gemini",)


# ─── HTTP ─────────────────────────────────────────────────────────────────────


def test_health_reports_both_providers_and_keeps_the_storage_key(isolated_drive_app):
    client, _fake_drive, _cfg = isolated_drive_app

    body = client.get("/api/health").json()

    assert body["ok"] is True
    assert body["storage"] == "google_drive"
    assert body["storage_provider"] == "google_drive"
    assert body["ai_provider"] == "gemini"
    assert body["drive_connected"] is True
    assert body["drive_user"] == "owner@example.com"
    assert body["has_api_key"] is True


def test_settings_report_both_providers(isolated_drive_app):
    client, _fake_drive, _cfg = isolated_drive_app

    body = client.get("/api/settings").json()

    assert body["storage_provider"] == "google_drive"
    assert body["ai_provider"] == "gemini"
    assert body["drive"]["connected"] is True


def test_settings_update_cannot_change_the_providers(isolated_drive_app):
    client, _fake_drive, cfg = isolated_drive_app
    payload = {
        "drive_inbox_folder": "ScanSnap",
        "drive_archive_folder": "Scans Archive",
        "folders": [{"name": "Taxes", "description": ""}],
        "storage_provider": "dropbox",
        "ai_provider": "gpt",
    }

    resp = client.put("/api/settings", json=payload)

    assert resp.status_code == 200
    assert resp.json()["storage_provider"] == "google_drive"
    assert resp.json()["ai_provider"] == "gemini"
    on_disk = json.loads(cfg_mod.CONFIG_PATH.read_text(encoding="utf-8"))
    assert on_disk["storage_provider"] == "google_drive"
    assert on_disk["ai_provider"] == "gemini"

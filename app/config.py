"""Application configuration management for ScanDesk (Google Drive Edition)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import List

from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("SCANDESK_DATA_DIR", str(BASE_DIR / "data"))).resolve()
CONFIG_PATH = DATA_DIR / "config.json"


def _default_gemini_model() -> str:
    return os.environ.get("SCANDESK_GEMINI_MODEL", "gemini-2.5-flash")


def _default_poll_seconds() -> int:
    try:
        return max(5, int(os.environ.get("SCANDESK_POLL_SECONDS", "15")))
    except ValueError:
        return 15


class FolderRule(BaseModel):
    """A configured Google Drive destination subfolder and its classification hint for Gemini."""

    name: str = Field(..., min_length=1, max_length=80)
    description: str = Field(default="", max_length=400)


DEFAULT_FOLDERS: List[FolderRule] = [
    FolderRule(
        name="Taxes",
        description="Tax returns, W-2, 1099, IRS or state tax notices, property tax bills, charitable donation receipts",
    ),
    FolderRule(
        name="Medical",
        description="Doctor visits, EOBs, dental, vision, prescriptions, hospital or clinic bills, lab results",
    ),
    FolderRule(
        name="Receipts",
        description="Store receipts, purchase invoices, warranties, home improvement, online order confirmations",
    ),
    FolderRule(
        name="Utilities",
        description="Electric, gas, water, sewer, trash, internet, cable, and mobile phone bills",
    ),
    FolderRule(
        name="Banking",
        description="Bank statements, credit card statements, loan notices, mortgage, investment or retirement statements",
    ),
    FolderRule(
        name="Insurance",
        description="Auto, home, health, life, or umbrella insurance policies, renewal notices, claims, ID cards",
    ),
    FolderRule(
        name="Legal",
        description="Contracts, deeds, vehicle titles, official government letters, IDs, estate or HOA documents",
    ),
    FolderRule(
        name="Personal",
        description="General correspondence, school records, travel confirmations, memberships, and miscellaneous documents",
    ),
]


class AppConfig(BaseModel):
    """Persistent application configuration."""

    drive_inbox_folder: str = Field(default="ScanSnap")
    drive_inbox_folder_id: str = Field(default="")
    drive_archive_folder: str = Field(default="Scans Archive")
    drive_archive_folder_id: str = Field(default="")
    review_subfolder: str = Field(default="_NeedsReview")
    poll_interval_seconds: int = Field(default_factory=_default_poll_seconds, ge=5, le=600)
    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default_factory=_default_gemini_model)
    confidence_threshold: float = Field(default=0.80, ge=0.0, le=1.0)
    auto_file_enabled: bool = Field(default=True)
    filename_template: str = Field(default="{date}_{vendor}_{title}")
    folders: List[FolderRule] = Field(default_factory=lambda: [f.model_copy() for f in DEFAULT_FOLDERS])
    storage_provider: str = Field(default="google_drive")
    ai_provider: str = Field(default="gemini")

    def effective_api_key(self) -> str:
        """Return API key from config or GEMINI_API_KEY / GOOGLE_API_KEY environment variable."""
        if self.gemini_api_key.strip():
            return self.gemini_api_key.strip()
        return (
            os.environ.get("GEMINI_API_KEY", "").strip()
            or os.environ.get("GOOGLE_API_KEY", "").strip()
        )

    def folder_names(self) -> List[str]:
        return [f.name for f in self.folders]


PROVIDER_SETTINGS = ("storage_provider", "ai_provider")

_INVALID_FOLDER_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_folder_name(name: str) -> str:
    """Ensure a folder name is clean and safe as a single folder segment."""
    cleaned = _INVALID_FOLDER_CHARS.sub("-", name.strip())
    cleaned = cleaned.strip(" .")
    if not cleaned or cleaned in {".", ".."}:
        return "Personal"
    return cleaned[:80]


def ensure_data_dir() -> None:
    """Create persistent local data directory (SQLite index, config, OAuth tokens)."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def load_config() -> AppConfig:
    """Load configuration from disk, or initialize defaults on first run."""
    ensure_data_dir()
    if CONFIG_PATH.exists():
        try:
            raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            cfg = AppConfig.model_validate(raw)
        except Exception:
            return AppConfig()
        _record_providers(raw, cfg)
    else:
        cfg = AppConfig()
        save_config(cfg)
    return cfg


def _record_providers(raw: dict, cfg: AppConfig) -> None:
    """Add the provider settings to a config.json written before they existed.

    Only the missing keys are added. Every other key and value in the file stays as it was,
    so this does not go through `save_config`, which also cleans the folder list.
    """
    missing = {key: getattr(cfg, key) for key in PROVIDER_SETTINGS if key not in raw}
    if not missing:
        return
    raw.update(missing)
    try:
        CONFIG_PATH.write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def save_config(cfg: AppConfig) -> AppConfig:
    """Persist configuration to disk."""
    seen = set()
    cleaned_folders: List[FolderRule] = []
    for folder in cfg.folders:
        safe_name = sanitize_folder_name(folder.name)
        key = safe_name.lower()
        if key in seen or key == cfg.review_subfolder.lower():
            continue
        seen.add(key)
        cleaned_folders.append(FolderRule(name=safe_name, description=folder.description.strip()))
    if not cleaned_folders:
        cleaned_folders = [f.model_copy() for f in DEFAULT_FOLDERS]
    cfg.folders = cleaned_folders

    ensure_data_dir()
    CONFIG_PATH.write_text(cfg.model_dump_json(indent=2), encoding="utf-8")
    return cfg


def mask_api_key(key: str) -> str:
    """Return a safely masked display version of an API key."""
    key = key.strip()
    if not key:
        return ""
    if len(key) <= 8:
        return "••••"
    return f"{key[:4]}••••••{key[-4:]}"

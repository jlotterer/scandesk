"""Provider selection: the one place that turns the provider settings into objects.

This is the only module that imports a provider's own module. To add a provider, write its
class in a new module, add its name to the tuple below, and add one branch to each function
that applies to it. See CONTRIBUTING.md.
"""

from __future__ import annotations

from typing import Any, Callable, Optional, Sequence

from fastapi import APIRouter

from .classifier import Classifier
from .config import AppConfig
from .storage import StorageProvider

STORAGE_PROVIDERS = ("google_drive",)
AI_PROVIDERS = ("gemini",)


class UnknownProviderError(RuntimeError):
    """Settings name a provider this version of ScanDesk does not have."""

    def __init__(self, setting: str, value: str, available: Sequence[str]) -> None:
        self.setting = setting
        self.value = value
        self.available = tuple(available)
        super().__init__(
            f"Setting '{setting}' is '{value}', which this version of ScanDesk does not have. "
            f"Available: {', '.join(self.available)}. "
            f"Correct '{setting}' in config.json and start again."
        )


def build_storage(name: str) -> StorageProvider:
    """Build the storage provider named by the `storage_provider` setting."""
    if name == "google_drive":
        from .gdrive_service import GoogleDriveStorage

        return GoogleDriveStorage()
    raise UnknownProviderError("storage_provider", name, STORAGE_PROVIDERS)


def build_classifier(name: str, config_getter: Callable[[], AppConfig]) -> Classifier:
    """Build the classifier named by the `ai_provider` setting."""
    if name == "gemini":
        from .gemini_service import GeminiClassifier

        return GeminiClassifier(config_getter)
    raise UnknownProviderError("ai_provider", name, AI_PROVIDERS)


def build_connection_router(
    name: str,
    get_storage: Callable[[], Any],
    get_config: Callable[[], AppConfig],
    get_watcher: Callable[[], Any],
    on_connected: Callable[[], None],
) -> Optional[APIRouter]:
    """Build the storage provider's own account-connection routes, if it has any.

    Connecting an account is different for every service, so these routes belong to the
    provider and are not part of the storage interface.
    """
    if name == "google_drive":
        from .gdrive_service import build_connection_router as build_google_router

        return build_google_router(get_storage, get_config, get_watcher, on_connected)
    raise UnknownProviderError("storage_provider", name, STORAGE_PROVIDERS)

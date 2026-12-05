"""Background Google Drive Inbox sync loop for ScanSnap Cloud arrivals."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from typing import Optional

from .config import AppConfig
from .processor import ScanProcessor

logger = logging.getLogger("scandesk.watcher")


class DriveSyncWatcher:
    """Periodically polls the configured Google Drive Inbox folder for new ScanSnap Cloud uploads."""

    def __init__(self, processor: ScanProcessor, config_getter) -> None:
        self.processor = processor
        self._get_config = config_getter
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.active = False
        self.last_sync_at: str = ""
        self.last_error: str = ""

    def start(self) -> None:
        self._stop_event.clear()
        if not self._thread or not self._thread.is_alive():
            self._thread = threading.Thread(
                target=self._loop, name="scandesk-drive-sync", daemon=True
            )
            self._thread.start()
        self.active = True
        logger.info("Started Google Drive Inbox sync loop")

    def trigger_now(self) -> None:
        self._wake_event.set()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        self.active = False

    def _loop(self) -> None:
        # Short initial delay on boot so FastAPI starts serving immediately
        self._wake_event.wait(2.0)
        while not self._stop_event.is_set():
            self._wake_event.clear()
            cfg: AppConfig = self._get_config()
            if self.processor.drive.is_connected():
                try:
                    self.processor.sync_drive_inbox(skip_very_recent=True)
                    self.last_sync_at = datetime.now(timezone.utc).isoformat()
                    self.last_error = ""
                except Exception as exc:
                    self.last_error = str(exc)
                    logger.warning("Google Drive sync error: %s", exc)

            interval = max(5, int(cfg.poll_interval_seconds or 15))
            self._wake_event.wait(interval)

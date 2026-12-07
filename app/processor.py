"""Core document ingestion, AI auto-filing, review, rename/move, and preview caching.

The workflow reaches storage and the AI service only through the `StorageProvider` and
`Classifier` interfaces. It names neither provider.
"""

from __future__ import annotations

import logging
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .classifier import ClassificationRequest, Classifier, normalize_classification
from .config import AppConfig, sanitize_folder_name
from .database import ScanDatabase
from .file_ops import (
    PdfUnreadableError,
    build_filename_from_metadata,
    combine_pdf_pages,
    compute_sha256_bytes,
    ext_for_mime,
    extract_pdf_info_bytes,
    guess_mime_type,
    is_supported_filename_or_mime,
    page_order,
    read_pdf,
    sanitize_filename,
)
from .storage import (
    StorageFileNotFoundError,
    StorageNotConnectedError,
    StorageProvider,
    StoredFile,
)

logger = logging.getLogger("scandesk.processor")

CACHE_DIR = Path(tempfile.gettempdir()) / "scandesk_preview_cache"
MAX_CACHE_BYTES = 120 * 1024 * 1024  # 120 MB ephemeral in-container preview cache

# What a fresh AI analysis writes to a scan record, beyond the fields a user can also edit.
ANALYSIS_FIELDS = (
    "suggested_folder",
    "suggested_filename",
    "confidence",
    "ai_reasoning",
    "extracted_text",
    "page_count",
    "error_message",
)


PDF_MIME = "application/pdf"

# The user's names for the documents involved in adding pages, used in messages.
LABEL_TARGET = "The scan you are adding to"
LABEL_SOURCE = "The scan you are merging"
LABEL_UPLOAD = "The uploaded file"


class ScanNotFoundError(LookupError):
    """A scan named in a request is not in the index."""


class CombineRefusedError(ValueError):
    """Adding pages is not allowed for these documents. Nothing was changed."""


class CombineInProgressError(RuntimeError):
    """Another merge or add involving the same scan is running."""


class CombineStorageError(RuntimeError):
    """Storage failed before the target's content was replaced. Nothing was changed."""


def _join_blocks(*blocks: str) -> str:
    """Join pieces of text with a blank line, leaving out empty ones."""
    return "\n\n".join(block.strip() for block in blocks if block and block.strip())


class ScanProcessor:
    """Coordinates syncing new scans from the storage inbox and managing files in storage."""

    def __init__(
        self,
        db: ScanDatabase,
        storage: StorageProvider,
        classifier: Classifier,
        config_getter,
    ) -> None:
        self.db = db
        self.storage = storage
        self.classifier = classifier
        self._get_config = config_getter
        self._in_progress_lock = threading.Lock()
        self._in_progress_ids: set[str] = set()
        CACHE_DIR.mkdir(parents=True, exist_ok=True)

    @property
    def cfg(self) -> AppConfig:
        return self._get_config()

    # ─── Ephemeral Preview Cache (files live permanently ONLY in storage) ─────

    def _cache_path(self, drive_file_id: str) -> Path:
        safe = "".join(c for c in drive_file_id if c.isalnum() or c in "-_")
        return CACHE_DIR / f"{safe}.bin"

    def _write_cache(self, drive_file_id: str, data: bytes) -> None:
        if not drive_file_id:
            return
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            self._cache_path(drive_file_id).write_bytes(data)
            self._trim_cache()
        except OSError:
            pass

    def _trim_cache(self) -> None:
        try:
            files = sorted(
                (p for p in CACHE_DIR.iterdir() if p.is_file()),
                key=lambda p: p.stat().st_mtime,
            )
            total = sum(p.stat().st_size for p in files)
            while total > MAX_CACHE_BYTES and files:
                oldest = files.pop(0)
                total -= oldest.stat().st_size
                oldest.unlink(missing_ok=True)
        except OSError:
            pass

    def get_scan_bytes(self, scan: Dict[str, Any]) -> bytes:
        """Return file bytes from the ephemeral preview cache, or fetch them from storage."""
        file_id = scan.get("drive_file_id", "")
        if not file_id:
            raise FileNotFoundError(f"This scan has no {self.storage.display_name} file ID.")

        cached = self._cache_path(file_id)
        if cached.exists() and cached.stat().st_size > 0:
            try:
                cached.touch()
            except OSError:
                pass
            return cached.read_bytes()

        data = self.storage.download_file(file_id)
        self._write_cache(file_id, data)
        return data

    # ─── Classification Helper ────────────────────────────────────────────────

    def _classify_bytes(
        self,
        original_filename: str,
        data: bytes,
        mime_type: str,
        cfg: AppConfig,
    ) -> Dict[str, Any]:
        ext = ext_for_mime(original_filename, mime_type)
        extracted_text, page_count = extract_pdf_info_bytes(data, mime_type)

        ai_error = ""
        suggested_folder = cfg.folders[0].name if cfg.folders else "Personal"
        stem_fallback = Path(original_filename).stem
        suggested_filename = sanitize_filename(stem_fallback, expected_ext=ext)
        confidence = 0.0
        document_date = ""
        vendor = ""
        title = stem_fallback.replace("_", " ").replace("-", " ").strip() or "Scanned Document"
        amount: Optional[float] = None
        tax_year: Optional[int] = None
        tags: List[str] = []
        summary = ""
        ai_reasoning = ""

        configured = self.classifier.is_configured()
        if configured:
            try:
                request = ClassificationRequest(
                    data=data,
                    mime_type=mime_type,
                    extracted_text=extracted_text,
                    folders=list(cfg.folders),
                    filename_pattern=cfg.filename_template,
                    want_transcription=len(extracted_text.strip()) < 80,
                )
                ai = normalize_classification(
                    self.classifier.classify(request), cfg.folders, cfg.confidence_threshold
                )
                suggested_folder = ai.folder
                document_date = ai.document_date or ""
                vendor = ai.vendor.strip()
                title = ai.title.strip() or title
                amount = ai.amount
                tax_year = ai.tax_year
                tags = ai.tags
                summary = ai.summary.strip()
                ai_reasoning = ai.reasoning.strip()
                confidence = float(ai.confidence)

                if ai.suggested_filename.strip():
                    suggested_filename = sanitize_filename(ai.suggested_filename, expected_ext=ext)
                else:
                    suggested_filename = build_filename_from_metadata(document_date, vendor, title, ext=ext)

                if ai.transcribed_text.strip() and len(extracted_text.strip()) < 80:
                    extracted_text = ai.transcribed_text.strip()
            except Exception as exc:
                logger.exception(
                    "%s classification failed for %s", self.classifier.display_name, original_filename
                )
                ai_error = str(exc)
                ai_reasoning = f"AI analysis error: {exc}"
                confidence = 0.0
        else:
            ai_reasoning = self.classifier.not_configured_note

        should_auto_file = (
            cfg.auto_file_enabled
            and not ai_error
            and configured
            and confidence >= cfg.confidence_threshold
        )

        return {
            "ext": ext,
            "extracted_text": extracted_text,
            "page_count": page_count,
            "suggested_folder": suggested_folder,
            "suggested_filename": suggested_filename,
            "confidence": round(confidence, 3),
            "document_date": document_date,
            "vendor": vendor,
            "title": title,
            "amount": amount,
            "tax_year": tax_year,
            "tags": tags,
            "summary": summary,
            "ai_reasoning": ai_reasoning,
            "error_message": ai_error,
            "classified": configured and not ai_error,
            "status": "filed" if should_auto_file else "needs_review",
        }

    def _drive_display_path(self, cfg: AppConfig, status: str, folder: str, filename: str) -> str:
        root = (cfg.drive_archive_folder or "Scans Archive").strip("/")
        sub = folder if status == "filed" else cfg.review_subfolder
        return f"{self.storage.display_name} / {root} / {sub} / {filename}"

    # ─── Archive Structure ────────────────────────────────────────────────────

    def ensure_archive_structure(self, cfg: Optional[AppConfig] = None) -> Dict[str, Any]:
        """Ensure the archive root, the review folder, and every configured folder exist."""
        cfg = cfg or self.cfg
        archive_id = self.storage.resolve_folder_path(
            cfg.drive_archive_folder or "Scans", cfg.drive_archive_folder_id
        )
        review_id = self.storage.ensure_folder(cfg.review_subfolder, archive_id)
        folder_ids: Dict[str, str] = {}
        for rule in cfg.folders:
            folder_ids[rule.name] = self.storage.ensure_folder(rule.name, archive_id)
        return {
            "archive_id": archive_id,
            "review_id": review_id,
            "folder_ids": folder_ids,
        }

    def _place(self, cfg: AppConfig, info: Dict[str, Any], original_filename: str) -> Tuple[str, str]:
        """Return the folder ID and the sanitized name a newly classified scan is stored under."""
        structure = self.ensure_archive_structure(cfg)
        folder = info["suggested_folder"]
        if info["status"] == "filed":
            target_folder_id = structure["folder_ids"].get(folder) or self.storage.ensure_folder(
                folder, structure["archive_id"]
            )
            target_name = info["suggested_filename"]
        else:
            target_folder_id = structure["review_id"]
            target_name = info["suggested_filename"] if info["classified"] else original_filename
        return target_folder_id, sanitize_filename(target_name, expected_ext=info["ext"])

    # ─── Sync the Storage Inbox (the scanner's cloud service drops files here) ─

    def list_inbox_files(self, cfg: Optional[AppConfig] = None) -> List[StoredFile]:
        """Supported documents currently waiting in the configured inbox folder, oldest first."""
        cfg = cfg or self.cfg
        inbox_id = self.storage.resolve_folder_path(
            cfg.drive_inbox_folder or "Scans", cfg.drive_inbox_folder_id
        )
        return [
            f
            for f in self.storage.list_files(inbox_id)
            if is_supported_filename_or_mime(f.name, f.mime_type)
        ]

    def sync_drive_inbox(self, skip_very_recent: bool = False) -> List[Dict[str, Any]]:
        """Check the storage inbox for new scans and process them."""
        if not self.storage.is_connected():
            return []

        files = self.list_inbox_files(self.cfg)
        results: List[Dict[str, Any]] = []
        now = datetime.now(timezone.utc)

        for stored in files:
            if self.db.find_by_drive_file_id(stored.id):
                continue

            if skip_very_recent and stored.modified_at is not None:
                try:
                    if (now - stored.modified_at).total_seconds() < 4.0:
                        continue
                except Exception:
                    pass

            rec = self.ingest_drive_file(stored)
            if rec:
                results.append(rec)
        return results

    def ingest_drive_file(self, stored: StoredFile) -> Optional[Dict[str, Any]]:
        """Download an inbox file, classify it, and move/rename it in place in storage."""
        file_id = stored.id
        with self._in_progress_lock:
            if file_id in self._in_progress_ids:
                return None
            self._in_progress_ids.add(file_id)

        try:
            if self.db.find_by_drive_file_id(file_id):
                return None

            cfg = self.cfg
            original_filename = stored.name or "scan.pdf"
            mime_type = guess_mime_type(original_filename, stored.mime_type)
            data = self.storage.download_file(file_id)
            if not data:
                return None

            self._write_cache(file_id, data)
            file_hash = compute_sha256_bytes(data)

            info = self._classify_bytes(original_filename, data, mime_type, cfg)
            status = info["status"]
            folder = info["suggested_folder"]
            target_folder_id, target_name = self._place(cfg, info, original_filename)

            moved = self.storage.move_file(file_id, target_name, target_folder_id)
            final_name = moved.name or target_name
            web_url = moved.web_url

            record = self.db.insert_scan(
                {
                    "drive_file_id": file_id,
                    "drive_folder_id": target_folder_id,
                    "drive_web_url": web_url,
                    "original_filename": original_filename,
                    "current_filename": final_name,
                    "drive_path": self._drive_display_path(cfg, status, folder, final_name),
                    "file_hash": file_hash,
                    "file_size": len(data),
                    "page_count": info["page_count"],
                    "mime_type": mime_type,
                    "status": status,
                    "folder": folder,
                    "suggested_folder": folder,
                    "suggested_filename": info["suggested_filename"],
                    "confidence": info["confidence"],
                    "document_date": info["document_date"],
                    "vendor": info["vendor"],
                    "title": info["title"],
                    "amount": info["amount"],
                    "currency": "USD",
                    "tax_year": info["tax_year"],
                    "tags": info["tags"],
                    "summary": info["summary"],
                    "notes": "",
                    "extracted_text": info["extracted_text"],
                    "ai_reasoning": info["ai_reasoning"],
                    "error_message": info["error_message"],
                }
            )
            logger.info(
                "Indexed inbox scan #%s (%s) -> status=%s folder=%s conf=%.2f",
                record["id"],
                final_name,
                status,
                folder,
                info["confidence"],
            )
            return record
        finally:
            with self._in_progress_lock:
                self._in_progress_ids.discard(file_id)

    # ─── Direct Web UI Upload -> Storage ──────────────────────────────────────

    def ingest_upload(self, original_filename: str, data: bytes, mime_type: str = "") -> Dict[str, Any]:
        """Classify uploaded bytes and upload them directly into the target storage folder."""
        if not self.storage.is_connected():
            provider = self.storage.display_name
            raise RuntimeError(f"Connect {provider} first (Settings → {provider}) before uploading scans.")

        cfg = self.cfg
        resolved_mime = guess_mime_type(original_filename, mime_type)
        file_hash = compute_sha256_bytes(data)

        info = self._classify_bytes(original_filename, data, resolved_mime, cfg)
        status = info["status"]
        folder = info["suggested_folder"]
        target_folder_id, target_name = self._place(cfg, info, original_filename)

        uploaded = self.storage.upload_file(target_name, data, resolved_mime, target_folder_id)
        file_id = uploaded.id
        final_name = uploaded.name or target_name
        web_url = uploaded.web_url
        self._write_cache(file_id, data)

        return self.db.insert_scan(
            {
                "drive_file_id": file_id,
                "drive_folder_id": target_folder_id,
                "drive_web_url": web_url,
                "original_filename": original_filename,
                "current_filename": final_name,
                "drive_path": self._drive_display_path(cfg, status, folder, final_name),
                "file_hash": file_hash,
                "file_size": len(data),
                "page_count": info["page_count"],
                "mime_type": resolved_mime,
                "status": status,
                "folder": folder,
                "suggested_folder": folder,
                "suggested_filename": info["suggested_filename"],
                "confidence": info["confidence"],
                "document_date": info["document_date"],
                "vendor": info["vendor"],
                "title": info["title"],
                "amount": info["amount"],
                "currency": "USD",
                "tax_year": info["tax_year"],
                "tags": info["tags"],
                "summary": info["summary"],
                "notes": "",
                "extracted_text": info["extracted_text"],
                "ai_reasoning": info["ai_reasoning"],
                "error_message": info["error_message"],
            }
        )

    # ─── Approve, Rename, Refile & Re-analyze in Storage ──────────────────────

    def update_scan_and_file(
        self,
        scan_id: int,
        updates: Dict[str, Any],
        force_approve: bool = False,
        analysis: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Update metadata and immediately rename/move the file in storage if changed.

        `analysis` holds the fields a fresh AI analysis produced (suggestion, confidence,
        reasoning, text). They are saved in the same write as the rest, so a failed move
        leaves the whole record as it was.
        """
        existing = self.db.get_scan(scan_id)
        if not existing:
            return None

        cfg = self.cfg
        new_status = "filed" if force_approve else updates.get("status", existing["status"])
        if new_status not in {"filed", "needs_review"}:
            new_status = existing["status"]

        raw_folder = updates.get("folder", existing["folder"])
        new_folder = sanitize_folder_name(raw_folder) if raw_folder else (
            cfg.folders[0].name if cfg.folders else "Personal"
        )
        by_lower = {f.name.lower(): f.name for f in cfg.folders}
        if new_folder.lower() in by_lower:
            new_folder = by_lower[new_folder.lower()]

        ext = ext_for_mime(existing["current_filename"], existing.get("mime_type", ""))
        raw_filename = updates.get("current_filename", existing["current_filename"])
        desired_filename = sanitize_filename(raw_filename or existing["current_filename"], expected_ext=ext)

        drive_file_id = existing.get("drive_file_id", "")
        drive_folder_id = existing.get("drive_folder_id", "")
        drive_web_url = existing.get("drive_web_url", "")
        final_filename = desired_filename

        needs_drive_update = (
            desired_filename != existing["current_filename"]
            or new_folder != existing["folder"]
            or new_status != existing["status"]
        )

        if drive_file_id and needs_drive_update:
            # Refuse before writing anything: the index must never say something the stored
            # file does not match. Metadata-only edits do not reach this branch.
            if not self.storage.is_connected():
                provider = self.storage.display_name
                raise StorageNotConnectedError(
                    f"{provider} is not connected, so this scan cannot be renamed, moved, or filed. "
                    f"Reconnect it in Settings → {provider} and try again."
                )
            structure = self.ensure_archive_structure(cfg)
            if new_status == "filed":
                target_folder_id = structure["folder_ids"].get(new_folder) or self.storage.ensure_folder(
                    new_folder, structure["archive_id"]
                )
            else:
                target_folder_id = structure["review_id"]

            moved = self.storage.move_file(drive_file_id, desired_filename, target_folder_id)
            final_filename = moved.name or desired_filename
            drive_folder_id = target_folder_id
            if moved.web_url:
                drive_web_url = moved.web_url

        db_fields: Dict[str, Any] = {
            "status": new_status,
            "folder": new_folder,
            "current_filename": final_filename,
            "drive_folder_id": drive_folder_id,
            "drive_web_url": drive_web_url,
            "drive_path": self._drive_display_path(cfg, new_status, new_folder, final_filename),
        }

        for key in ("document_date", "vendor", "title", "amount", "tax_year", "tags", "summary", "notes"):
            if key in updates:
                db_fields[key] = updates[key]

        if analysis:
            db_fields.update(analysis)

        if force_approve:
            db_fields["error_message"] = ""

        return self.db.update_scan(scan_id, db_fields)

    def reanalyze_scan(self, scan_id: int) -> Optional[Dict[str, Any]]:
        """Re-run classification on a stored scan using the current folder rules."""
        existing = self.db.get_scan(scan_id)
        if not existing:
            return None

        cfg = self.cfg
        data = self.get_scan_bytes(existing)
        mime_type = existing.get("mime_type") or "application/pdf"
        info = self._classify_bytes(existing["original_filename"], data, mime_type, cfg)
        if info["error_message"]:
            raise RuntimeError(info["error_message"])

        updates: Dict[str, Any] = {
            "suggested_folder": info["suggested_folder"],
            "suggested_filename": info["suggested_filename"],
            "confidence": info["confidence"],
            "document_date": info["document_date"],
            "vendor": info["vendor"],
            "title": info["title"],
            "amount": info["amount"],
            "tax_year": info["tax_year"],
            "tags": info["tags"],
            "summary": info["summary"],
            "ai_reasoning": info["ai_reasoning"],
            "extracted_text": info["extracted_text"] or existing.get("extracted_text", ""),
            "page_count": info["page_count"],
            "error_message": "",
        }

        if existing["status"] == "needs_review":
            # A scan in review has not been placed yet, so it follows the new suggestion.
            updates["folder"] = info["suggested_folder"]
            updates["current_filename"] = info["suggested_filename"]
            should_approve = cfg.auto_file_enabled and info["confidence"] >= cfg.confidence_threshold
            # update_scan_and_file saves only the fields a user may edit. What the AI said
            # (suggestion, confidence, reasoning, text) is passed separately, or the record
            # would keep the previous analysis, including an earlier error message.
            analysis = {key: updates[key] for key in ANALYSIS_FIELDS}
            return self.update_scan_and_file(
                scan_id, updates, force_approve=should_approve, analysis=analysis
            )

        # A filed scan stays where the user (or an earlier auto-file) put it. Only the
        # suggestion and metadata are refreshed; `folder` must keep matching storage.
        return self.db.update_scan(scan_id, updates)

    # ─── Adding Pages to a Scan (merge another scan in, or add an uploaded PDF) ─

    @contextmanager
    def _combining(self, *scan_ids: int):
        """Hold the scans for one merge or add; a second one involving any of them is refused."""
        keys = {f"combine:{scan_id}" for scan_id in scan_ids}
        with self._in_progress_lock:
            if keys & self._in_progress_ids:
                raise CombineInProgressError(
                    "Pages are already being added to one of these scans. Wait for that to finish."
                )
            self._in_progress_ids.update(keys)
        try:
            yield
        finally:
            with self._in_progress_lock:
                self._in_progress_ids.difference_update(keys)

    def _scan_for_combining(self, scan_id: int, label: str) -> Dict[str, Any]:
        """Return a scan that can take part in adding pages, or refuse."""
        scan = self.db.get_scan(scan_id)
        if not scan:
            raise ScanNotFoundError("Scan not found")
        if (scan.get("mime_type") or PDF_MIME) != PDF_MIME:
            raise CombineRefusedError(f"Only PDFs can be combined. {label} is not a PDF.")
        if not scan.get("drive_file_id"):
            raise StorageFileNotFoundError(f"{label} has no file in {self.storage.display_name}.")
        return scan

    def _require_storage_for_combining(self) -> None:
        if not self.storage.is_connected():
            provider = self.storage.display_name
            raise StorageNotConnectedError(
                f"{provider} is not connected, so pages cannot be added. "
                f"Reconnect it in Settings → {provider} and try again."
            )

    def _fetch_for_combining(self, file_id: str) -> bytes:
        """Download a file fresh from storage; the preview cache may predate a change made there."""
        try:
            return self.storage.download_file(file_id)
        except (StorageNotConnectedError, StorageFileNotFoundError):
            raise
        except Exception as exc:
            raise CombineStorageError(self._nothing_changed(exc)) from exc

    def _nothing_changed(self, exc: Exception) -> str:
        return f"Could not add the pages in {self.storage.display_name}, so nothing was changed: {exc}"

    def _append_pages(
        self,
        target: Dict[str, Any],
        added_data: bytes,
        added_text: str,
        added_label: str,
        position: str,
        extra_fields: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Combine a document into the target's stored file and bring the record up to date.

        Everything up to the content replacement changes nothing. Once storage holds the
        combined document, the record is updated at once so the index matches storage.
        """
        file_id = target["drive_file_id"]
        target_data = self._fetch_for_combining(file_id)
        target_pdf = read_pdf(target_data, LABEL_TARGET)
        added_pdf = read_pdf(added_data, added_label)
        order = page_order(len(target_pdf.pages), len(added_pdf.pages), position)
        combined = combine_pdf_pages([target_pdf, added_pdf], order)

        try:
            self.storage.replace_file_content(file_id, combined, PDF_MIME)
        except (StorageNotConnectedError, StorageFileNotFoundError):
            raise
        except Exception as exc:
            raise CombineStorageError(self._nothing_changed(exc)) from exc

        target_text = target.get("extracted_text") or ""
        texts = (added_text, target_text) if position == "start" else (target_text, added_text)
        fields: Dict[str, Any] = {
            "page_count": len(order),
            "file_size": len(combined),
            "file_hash": compute_sha256_bytes(combined),
            "extracted_text": _join_blocks(*texts),
        }
        fields.update(extra_fields or {})
        try:
            updated = self.db.update_scan(target["id"], fields)
        except Exception:
            logger.exception(
                "Scan #%s: its stored file now has %s pages, but the index could not be updated. "
                "Do not add the pages again; check this scan.",
                target["id"],
                len(order),
            )
            raise
        self._write_cache(file_id, combined)
        logger.info("Added %s page(s) to scan #%s (%s)", len(added_pdf.pages), target["id"], position)
        return updated or target

    def merge_scans(self, source_id: int, target_id: int, position: str = "end") -> Dict[str, Any]:
        """Add the source scan's pages to the target scan, then remove the source.

        The source's file is sent to the provider's Trash and its record deleted only after
        the target holds the pages. If the Trash step fails, the pages stay added, the source
        stays a scan, and the result says so.
        """
        if source_id == target_id:
            raise CombineRefusedError("A scan cannot be merged into itself.")
        with self._combining(source_id, target_id):
            source = self._scan_for_combining(source_id, LABEL_SOURCE)
            target = self._scan_for_combining(target_id, LABEL_TARGET)
            self._require_storage_for_combining()

            source_data = self._fetch_for_combining(source["drive_file_id"])
            read_pdf(source_data, LABEL_SOURCE)  # refuse before the target is downloaded

            extra: Dict[str, Any] = {}
            if (source.get("notes") or "").strip():
                extra["notes"] = _join_blocks(target.get("notes") or "", source["notes"])

            updated = self._append_pages(
                target, source_data, source.get("extracted_text") or "", LABEL_SOURCE, position, extra
            )
            result: Dict[str, Any] = {
                "target": updated,
                "previous_version_kept": "keeps_versions" in self.storage.capabilities,
                "source_removed": True,
                "warning": "",
            }

            try:
                self.storage.trash_file(source["drive_file_id"])
            except Exception as exc:
                logger.warning("Merged scan #%s into #%s but could not trash the source: %s", source_id, target_id, exc)
                result["source_removed"] = False
                result["warning"] = (
                    f'The pages were added, but "{source["current_filename"]}" could not be moved to '
                    f"{self.storage.display_name} Trash: {exc}. Delete it yourself, and do not merge it again."
                )
                return result

            self._cache_path(source["drive_file_id"]).unlink(missing_ok=True)
            self.db.delete_scan(source_id)
            return result

    def add_pages(self, scan_id: int, data: bytes, position: str = "end") -> Dict[str, Any]:
        """Add the pages of an uploaded PDF to a scan. The upload never becomes a scan."""
        with self._combining(scan_id):
            target = self._scan_for_combining(scan_id, LABEL_TARGET)
            read_pdf(data, LABEL_UPLOAD)  # refuse before storage is contacted
            self._require_storage_for_combining()

            added_text, _pages = extract_pdf_info_bytes(data, PDF_MIME)
            updated = self._append_pages(target, data, added_text, LABEL_UPLOAD, position)
            return {
                "target": updated,
                "previous_version_kept": "keeps_versions" in self.storage.capabilities,
            }

    def delete_scan(self, scan_id: int, trash_in_drive: bool = True) -> bool:
        """Trash the stored file, then remove the record.

        The record is removed only once the file is trashed or known to be gone. If storage
        is disconnected or the trash call fails, the error propagates and the scan stays
        tracked. `trash_in_drive=False` removes the record without contacting storage.
        """
        existing = self.db.get_scan(scan_id)
        if not existing:
            return False
        file_id = existing.get("drive_file_id", "")
        if trash_in_drive and file_id:
            self.storage.trash_file(file_id)
        if file_id:
            self._cache_path(file_id).unlink(missing_ok=True)
        return self.db.delete_scan(scan_id)

"""Core document ingestion, Gemini auto-filing, review, rename/move, and preview caching on Google Drive."""

from __future__ import annotations

import logging
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import AppConfig, sanitize_folder_name
from .database import ScanDatabase
from .file_ops import (
    build_filename_from_metadata,
    compute_sha256_bytes,
    ext_for_mime,
    extract_pdf_info_bytes,
    guess_mime_type,
    sanitize_filename,
)
from .gdrive_service import GoogleDriveService
from .gemini_service import analyze_document_with_gemini
from .storage import StorageNotConnectedError

logger = logging.getLogger("scandesk.processor")

CACHE_DIR = Path(tempfile.gettempdir()) / "scandesk_preview_cache"
MAX_CACHE_BYTES = 120 * 1024 * 1024  # 120 MB ephemeral in-container preview cache


class ScanProcessor:
    """Coordinates syncing new scans from Google Drive Inbox and managing files in Google Drive."""

    def __init__(
        self,
        db: ScanDatabase,
        drive: GoogleDriveService,
        config_getter,
    ) -> None:
        self.db = db
        self.drive = drive
        self._get_config = config_getter
        self._in_progress_lock = threading.Lock()
        self._in_progress_ids: set[str] = set()
        CACHE_DIR.mkdir(parents=True, exist_ok=True)

    @property
    def cfg(self) -> AppConfig:
        return self._get_config()

    # ─── Ephemeral Preview Cache (files live permanently ONLY on Google Drive) ─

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
        """Return file bytes from ephemeral preview cache or stream straight from Google Drive."""
        file_id = scan.get("drive_file_id", "")
        if not file_id:
            raise FileNotFoundError("This scan has no Google Drive file ID.")

        cached = self._cache_path(file_id)
        if cached.exists() and cached.stat().st_size > 0:
            try:
                cached.touch()
            except OSError:
                pass
            return cached.read_bytes()

        data = self.drive.download_file_bytes(file_id)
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

        if cfg.effective_api_key():
            try:
                ai = analyze_document_with_gemini(data, mime_type, extracted_text, cfg)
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
                logger.exception("Gemini classification failed for %s", original_filename)
                ai_error = str(exc)
                ai_reasoning = f"AI analysis error: {exc}"
                confidence = 0.0
        else:
            ai_reasoning = (
                "Gemini API key not configured yet — add it in Settings → Gemini & Filing to enable automatic AI naming & filing."
            )

        should_auto_file = (
            cfg.auto_file_enabled
            and not ai_error
            and bool(cfg.effective_api_key())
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
            "status": "filed" if should_auto_file else "needs_review",
        }

    def _drive_display_path(self, cfg: AppConfig, status: str, folder: str, filename: str) -> str:
        root = (cfg.drive_archive_folder or "Scans Archive").strip("/")
        sub = folder if status == "filed" else cfg.review_subfolder
        return f"Google Drive / {root} / {sub} / {filename}"

    # ─── Sync Google Drive Inbox (ScanSnap Cloud drops PDFs here) ─────────────

    def sync_drive_inbox(self, skip_very_recent: bool = False) -> List[Dict[str, Any]]:
        """Check Google Drive Inbox for new scans from ScanSnap Cloud and process them."""
        if not self.drive.is_connected():
            return []

        cfg = self.cfg
        files = self.drive.list_inbox_files(cfg)
        results: List[Dict[str, Any]] = []
        now = datetime.now(timezone.utc)

        for file_meta in files:
            file_id = file_meta["id"]
            if self.db.find_by_drive_file_id(file_id):
                continue

            if skip_very_recent and file_meta.get("modifiedTime"):
                try:
                    mod = datetime.fromisoformat(file_meta["modifiedTime"].replace("Z", "+00:00"))
                    if (now - mod).total_seconds() < 4.0:
                        continue
                except Exception:
                    pass

            rec = self.ingest_drive_file(file_meta)
            if rec:
                results.append(rec)
        return results

    def ingest_drive_file(self, file_meta: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Download bytes from Google Drive Inbox, classify with Gemini, and move/rename in Google Drive."""
        file_id = file_meta["id"]
        with self._in_progress_lock:
            if file_id in self._in_progress_ids:
                return None
            self._in_progress_ids.add(file_id)

        try:
            if self.db.find_by_drive_file_id(file_id):
                return None

            cfg = self.cfg
            original_filename = file_meta.get("name", "scan.pdf")
            mime_type = guess_mime_type(original_filename, file_meta.get("mimeType", ""))
            data = self.drive.download_file_bytes(file_id)
            if not data:
                return None

            self._write_cache(file_id, data)
            file_hash = compute_sha256_bytes(data)

            info = self._classify_bytes(original_filename, data, mime_type, cfg)
            structure = self.drive.ensure_archive_structure(cfg)

            status = info["status"]
            folder = info["suggested_folder"]
            if status == "filed":
                target_folder_id = structure["folder_ids"].get(folder) or self.drive.ensure_folder(
                    folder, parent_id=structure["archive_id"]
                )
                target_name = info["suggested_filename"]
            else:
                target_folder_id = structure["review_id"]
                target_name = (
                    info["suggested_filename"]
                    if cfg.effective_api_key() and not info["error_message"]
                    else original_filename
                )

            moved = self.drive.move_and_rename_file(
                file_id=file_id,
                desired_name=target_name,
                target_folder_id=target_folder_id,
                ext=info["ext"],
            )
            final_name = moved.get("name", target_name)
            web_url = moved.get("webViewLink") or f"https://drive.google.com/file/d/{file_id}/view"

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
                "Filed Google Drive scan #%s (%s) -> status=%s folder=%s conf=%.2f",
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

    # ─── Direct Web UI Upload -> Google Drive ─────────────────────────────────

    def ingest_upload(self, original_filename: str, data: bytes, mime_type: str = "") -> Dict[str, Any]:
        """Classify uploaded bytes with Gemini and upload directly into the target Google Drive folder."""
        if not self.drive.is_connected():
            raise RuntimeError("Connect Google Drive first (Settings → Google Drive) before uploading scans.")

        cfg = self.cfg
        resolved_mime = guess_mime_type(original_filename, mime_type)
        file_hash = compute_sha256_bytes(data)

        info = self._classify_bytes(original_filename, data, resolved_mime, cfg)
        structure = self.drive.ensure_archive_structure(cfg)

        status = info["status"]
        folder = info["suggested_folder"]
        if status == "filed":
            target_folder_id = structure["folder_ids"].get(folder) or self.drive.ensure_folder(
                folder, parent_id=structure["archive_id"]
            )
            target_name = info["suggested_filename"]
        else:
            target_folder_id = structure["review_id"]
            target_name = (
                info["suggested_filename"]
                if cfg.effective_api_key() and not info["error_message"]
                else original_filename
            )

        uploaded = self.drive.upload_file_bytes(
            desired_name=target_name,
            data=data,
            mime_type=resolved_mime,
            target_folder_id=target_folder_id,
            ext=info["ext"],
        )
        file_id = uploaded["id"]
        final_name = uploaded.get("name", target_name)
        web_url = uploaded.get("webViewLink") or f"https://drive.google.com/file/d/{file_id}/view"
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

    # ─── Approve, Rename, Refile & Re-analyze in Google Drive ─────────────────

    def update_scan_and_file(
        self,
        scan_id: int,
        updates: Dict[str, Any],
        force_approve: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Update metadata and immediately rename/move the file inside Google Drive if changed."""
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
            if not self.drive.is_connected():
                raise StorageNotConnectedError(
                    "Google Drive is not connected, so this scan cannot be renamed, moved, or filed. "
                    "Reconnect it in Settings → Google Drive and try again."
                )
            structure = self.drive.ensure_archive_structure(cfg)
            if new_status == "filed":
                target_folder_id = structure["folder_ids"].get(new_folder) or self.drive.ensure_folder(
                    new_folder, parent_id=structure["archive_id"]
                )
            else:
                target_folder_id = structure["review_id"]

            moved = self.drive.move_and_rename_file(
                file_id=drive_file_id,
                desired_name=desired_filename,
                target_folder_id=target_folder_id,
                ext=ext,
            )
            final_filename = moved.get("name", desired_filename)
            drive_folder_id = target_folder_id
            if moved.get("webViewLink"):
                drive_web_url = moved["webViewLink"]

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

        if force_approve:
            db_fields["error_message"] = ""

        return self.db.update_scan(scan_id, db_fields)

    def reanalyze_scan(self, scan_id: int) -> Optional[Dict[str, Any]]:
        """Re-run Gemini on the Google Drive scan using current folder rules."""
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
            return self.update_scan_and_file(scan_id, updates, force_approve=should_approve)

        # A filed scan stays where the user (or an earlier auto-file) put it. Only the
        # suggestion and metadata are refreshed; `folder` must keep matching storage.
        return self.db.update_scan(scan_id, updates)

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
            self.drive.trash_file(file_id)
        if file_id:
            self._cache_path(file_id).unlink(missing_ok=True)
        return self.db.delete_scan(scan_id)

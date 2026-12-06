"""FastAPI server for ScanDesk — ScanSnap iX1500 + Google Drive + Gemini AI."""

from __future__ import annotations

import html
import inspect
import logging
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import (
    AppConfig,
    FolderRule,
    ensure_data_dir,
    load_config,
    mask_api_key,
    save_config,
)
from .database import ScanDatabase
from .file_ops import SUPPORTED_EXTENSIONS
from .gdrive_service import GoogleDriveService
from .processor import ScanProcessor
from .storage import StorageFileNotFoundError, StorageNotConnectedError
from .watcher import DriveSyncWatcher

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("scandesk.api")

STATIC_DIR = Path(__file__).resolve().parent / "static"


class AppState:
    def __init__(self) -> None:
        self._cfg_lock = threading.RLock()
        self._cfg: AppConfig = load_config()
        self.db = ScanDatabase()
        self.drive = GoogleDriveService()
        self.processor = ScanProcessor(self.db, self.drive, self.get_config)
        self.watcher = DriveSyncWatcher(self.processor, self.get_config)

    def get_config(self) -> AppConfig:
        with self._cfg_lock:
            return self._cfg

    def set_config(self, new_cfg: AppConfig) -> AppConfig:
        with self._cfg_lock:
            self._cfg = save_config(new_cfg)
            return self._cfg


state = AppState()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_data_dir()
    if os.environ.get("SCANDESK_DISABLE_WATCHER", "").lower() not in {"1", "true"}:
        state.watcher.start()
    try:
        yield
    finally:
        state.watcher.stop()


_fastapi_kwargs: Dict[str, Any] = {
    "title": "ScanDesk (Google Drive Edition)",
    "version": "2.0.0",
    "lifespan": lifespan,
}
if "telemetry" in inspect.signature(FastAPI.__init__).parameters:
    _fastapi_kwargs["telemetry"] = {"tracing": False, "metrics": False, "logs": False}

app = FastAPI(**_fastapi_kwargs)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# ─── Storage Error Mapping ────────────────────────────────────────────────────


@app.exception_handler(StorageNotConnectedError)
async def storage_not_connected_handler(_request: Request, exc: StorageNotConnectedError):
    """Storage is not connected: an unmet precondition the user can fix, so 400 not 502."""
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(StorageFileNotFoundError)
async def storage_file_not_found_handler(_request: Request, exc: StorageFileNotFoundError):
    """The scan's file is no longer in storage."""
    return JSONResponse(status_code=404, content={"detail": str(exc)})


# ─── Request Schemas ──────────────────────────────────────────────────────────


class ScanUpdatePayload(BaseModel):
    current_filename: Optional[str] = None
    folder: Optional[str] = None
    status: Optional[str] = None
    document_date: Optional[str] = None
    vendor: Optional[str] = None
    title: Optional[str] = None
    amount: Optional[float] = None
    tax_year: Optional[int] = None
    tags: Optional[List[str]] = None
    summary: Optional[str] = None
    notes: Optional[str] = None


class SettingsUpdatePayload(BaseModel):
    drive_inbox_folder: str = "ScanSnap"
    drive_inbox_folder_id: str = ""
    drive_archive_folder: str = "Scans Archive"
    drive_archive_folder_id: str = ""
    review_subfolder: str = "_NeedsReview"
    poll_interval_seconds: int = Field(default=15, ge=5, le=600)
    gemini_api_key: Optional[str] = None
    clear_api_key: bool = False
    gemini_model: str = "gemini-2.5-flash"
    confidence_threshold: float = Field(default=0.80, ge=0.0, le=1.0)
    auto_file_enabled: bool = True
    filename_template: str = "{date}_{vendor}_{title}"
    folders: List[FolderRule]


class DriveClientCredentialsPayload(BaseModel):
    client_id: str
    client_secret: str


class DriveOAuthFinishPayload(BaseModel):
    redirect_url_or_code: str


# ─── Frontend & Health Routes ─────────────────────────────────────────────────


@app.get("/", response_class=HTMLResponse)
def serve_index():
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=500, detail="Frontend index.html missing")
    return HTMLResponse(index_path.read_text(encoding="utf-8"))


@app.get("/favicon.ico")
def serve_favicon():
    icon_path = STATIC_DIR / "favicon.svg"
    if not icon_path.exists():
        raise HTTPException(status_code=404, detail="Favicon missing")
    return Response(content=icon_path.read_bytes(), media_type="image/svg+xml")


@app.get("/api/health")
def health():
    cfg = state.get_config()
    drive_status = state.drive.get_status()
    return {
        "ok": True,
        "storage": "google_drive",
        "drive_connected": drive_status["connected"],
        "drive_user": drive_status["user_email"],
        "drive_inbox_folder": cfg.drive_inbox_folder,
        "drive_archive_folder": cfg.drive_archive_folder,
        "watcher_active": state.watcher.active,
        "last_sync_at": state.watcher.last_sync_at,
        "has_api_key": bool(cfg.effective_api_key()),
        "model": cfg.gemini_model,
    }


# ─── Google Drive OAuth & Sync Routes ─────────────────────────────────────────


@app.get("/api/drive/status")
def drive_status():
    cfg = state.get_config()
    status = state.drive.get_status()
    status["drive_inbox_folder"] = cfg.drive_inbox_folder
    status["drive_archive_folder"] = cfg.drive_archive_folder
    status["last_sync_at"] = state.watcher.last_sync_at
    status["last_error"] = state.watcher.last_error
    return status


@app.post("/api/drive/credentials")
def save_drive_credentials(payload: DriveClientCredentialsPayload):
    try:
        return state.drive.save_client_credentials(payload.client_id, payload.client_secret)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/drive/credentials/upload")
async def upload_drive_credentials_json(file: UploadFile = File(...)):
    raw = (await file.read()).decode("utf-8", errors="replace")
    try:
        return state.drive.save_client_json(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/drive/auth/start")
def start_drive_auth():
    try:
        return state.drive.start_oauth_flow()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/drive/auth/finish")
def finish_drive_auth(payload: DriveOAuthFinishPayload):
    try:
        status = state.drive.finish_oauth_flow(payload.redirect_url_or_code)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Google sign-in failed: {exc}")

    # Create Drive archive folders right away and kick off first sync
    try:
        state.drive.ensure_archive_structure(state.get_config())
        state.watcher.trigger_now()
    except Exception as exc:
        logger.warning("Initial Drive folder setup warning: %s", exc)
    return status


@app.get("/api/drive/callback", response_class=HTMLResponse)
def drive_oauth_callback(request: Request):
    """Automatic callback if user signed in from the server's own localhost browser."""
    try:
        status = state.drive.finish_oauth_flow(str(request.url))
        try:
            state.drive.ensure_archive_structure(state.get_config())
            state.watcher.trigger_now()
        except Exception:
            pass
        email = html.escape(status.get("user_email") or "your Google account")
        return HTMLResponse(
            f"<html><body style='font-family:sans-serif;padding:40px;max-width:520px;margin:auto;'>"
            f"<h2>Google Drive Connected</h2>"
            f"<p>Signed in as <strong>{email}</strong>. You can close this tab and return to ScanDesk.</p>"
            f"<script>setTimeout(() => window.close(), 1800);</script></body></html>"
        )
    except Exception as exc:
        return HTMLResponse(
            f"<html><body style='font-family:sans-serif;padding:40px;'>"
            f"<h2>Connection Error</h2><p>{html.escape(str(exc))}</p></body></html>",
            status_code=400,
        )


@app.post("/api/drive/disconnect")
def disconnect_drive():
    return state.drive.disconnect()


@app.get("/api/drive/folders")
def list_drive_folders(parent_id: str = Query(default="root")):
    if not state.drive.is_connected():
        raise HTTPException(status_code=400, detail="Google Drive is not connected yet.")
    try:
        return {"parent_id": parent_id, "folders": state.drive.list_folders(parent_id=parent_id)}
    except (StorageNotConnectedError, StorageFileNotFoundError):
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to list Google Drive folders: {exc}")


@app.post("/api/drive/sync")
def sync_drive_now():
    if not state.drive.is_connected():
        raise HTTPException(status_code=400, detail="Google Drive is not connected yet.")
    try:
        processed = state.processor.sync_drive_inbox(skip_very_recent=False)
        return {"processed_count": len(processed), "items": processed}
    except (StorageNotConnectedError, StorageFileNotFoundError):
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Google Drive sync failed: {exc}")


# ─── Scan CRUD & Search Routes ────────────────────────────────────────────────


@app.get("/api/scans/stats")
def get_stats():
    cfg = state.get_config()
    stats = state.db.get_stats()
    drive_info = state.drive.get_status()
    stats["watcher_active"] = state.watcher.active
    stats["drive_connected"] = drive_info["connected"]
    stats["drive_user_email"] = drive_info["user_email"]
    stats["drive_inbox_folder"] = cfg.drive_inbox_folder
    stats["drive_archive_folder"] = cfg.drive_archive_folder
    stats["last_sync_at"] = state.watcher.last_sync_at
    stats["last_sync_error"] = state.watcher.last_error
    stats["has_api_key"] = bool(cfg.effective_api_key())
    stats["configured_folders"] = [f.model_dump() for f in cfg.folders]
    stats["confidence_threshold"] = cfg.confidence_threshold
    return stats


@app.get("/api/scans")
def list_scans(
    q: str = Query(default=""),
    status: str = Query(default="all"),
    folder: str = Query(default="all"),
    tax_year: Optional[int] = Query(default=None),
    sort: str = Query(default="scanned_desc"),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    items, total = state.db.list_scans(
        q=q,
        status=status,
        folder=folder,
        tax_year=tax_year,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    for item in items:
        item["has_extracted_text"] = bool((item.get("extracted_text") or "").strip())
        item.pop("extracted_text", None)
    return {"items": items, "total": total}


@app.get("/api/scans/{scan_id}")
def get_scan(scan_id: int):
    rec = state.db.get_scan(scan_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Scan not found")
    rec["file_available"] = bool(rec.get("drive_file_id")) and state.drive.is_connected()
    return rec


@app.get("/api/scans/{scan_id}/file")
def serve_scan_file(scan_id: int, download: bool = Query(default=False)):
    rec = state.db.get_scan(scan_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Scan not found")
    try:
        data = state.processor.get_scan_bytes(rec)
    except StorageNotConnectedError:
        raise
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not fetch scan from Google Drive: {exc}")

    disposition = "attachment" if download else "inline"
    safe_dl = rec["current_filename"].replace('"', "")
    return Response(
        content=data,
        media_type=rec.get("mime_type") or "application/pdf",
        headers={"Content-Disposition": f'{disposition}; filename="{safe_dl}"'},
    )


@app.patch("/api/scans/{scan_id}")
def update_scan(scan_id: int, payload: ScanUpdatePayload):
    updates = payload.model_dump(exclude_unset=True)
    try:
        updated = state.processor.update_scan_and_file(scan_id, updates, force_approve=False)
    except (StorageNotConnectedError, StorageFileNotFoundError):
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to update scan in Google Drive: {exc}")
    if not updated:
        raise HTTPException(status_code=404, detail="Scan not found")
    updated["file_available"] = bool(updated.get("drive_file_id")) and state.drive.is_connected()
    return updated


@app.post("/api/scans/{scan_id}/approve")
def approve_scan(scan_id: int, payload: Optional[ScanUpdatePayload] = None):
    updates = payload.model_dump(exclude_unset=True) if payload else {}
    try:
        updated = state.processor.update_scan_and_file(scan_id, updates, force_approve=True)
    except (StorageNotConnectedError, StorageFileNotFoundError):
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to file scan in Google Drive: {exc}")
    if not updated:
        raise HTTPException(status_code=404, detail="Scan not found")
    updated["file_available"] = bool(updated.get("drive_file_id")) and state.drive.is_connected()
    return updated


@app.post("/api/scans/{scan_id}/reanalyze")
def reanalyze_scan(scan_id: int):
    cfg = state.get_config()
    if not cfg.effective_api_key():
        raise HTTPException(
            status_code=400,
            detail="Gemini API key is not configured. Add it in Settings → Gemini & Filing first.",
        )
    try:
        updated = state.processor.reanalyze_scan(scan_id)
    except StorageNotConnectedError:
        raise
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Gemini analysis failed: {exc}")
    if not updated:
        raise HTTPException(status_code=404, detail="Scan not found")
    updated["file_available"] = bool(updated.get("drive_file_id")) and state.drive.is_connected()
    return updated


@app.delete("/api/scans/{scan_id}")
def delete_scan(scan_id: int, trash_in_drive: bool = Query(default=True)):
    try:
        ok = state.processor.delete_scan(scan_id, trash_in_drive=trash_in_drive)
    except (StorageNotConnectedError, StorageFileNotFoundError):
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Could not move the file to Google Drive Trash, so the scan was kept: {exc}",
        )
    if not ok:
        raise HTTPException(status_code=404, detail="Scan not found")
    return {"deleted": True, "id": scan_id}


@app.post("/api/scans/upload")
async def upload_scan(file: UploadFile = File(...)):
    orig_name = file.filename or "upload.pdf"
    ext = Path(orig_name).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext}'. Upload a PDF, JPG, or PNG.",
        )
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    try:
        record = state.processor.ingest_upload(orig_name, data, file.content_type or "")
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Upload to Google Drive failed: {exc}")

    record["file_available"] = True
    return record


# ─── Settings Routes ──────────────────────────────────────────────────────────


@app.get("/api/settings")
def get_settings():
    cfg = state.get_config()
    effective_key = cfg.effective_api_key()
    env_key_present = bool(
        os.environ.get("GEMINI_API_KEY", "").strip()
        or os.environ.get("GOOGLE_API_KEY", "").strip()
    )
    return {
        "drive_inbox_folder": cfg.drive_inbox_folder,
        "drive_inbox_folder_id": cfg.drive_inbox_folder_id,
        "drive_archive_folder": cfg.drive_archive_folder,
        "drive_archive_folder_id": cfg.drive_archive_folder_id,
        "review_subfolder": cfg.review_subfolder,
        "poll_interval_seconds": cfg.poll_interval_seconds,
        "gemini_api_key_masked": mask_api_key(effective_key),
        "has_api_key": bool(effective_key),
        "using_env_api_key": env_key_present and not cfg.gemini_api_key.strip(),
        "gemini_model": cfg.gemini_model,
        "confidence_threshold": cfg.confidence_threshold,
        "auto_file_enabled": cfg.auto_file_enabled,
        "filename_template": cfg.filename_template,
        "folders": [f.model_dump() for f in cfg.folders],
        "drive": state.drive.get_status(),
    }


@app.put("/api/settings")
def update_settings(payload: SettingsUpdatePayload):
    current = state.get_config()

    if payload.clear_api_key:
        new_key = ""
    elif payload.gemini_api_key and payload.gemini_api_key.strip():
        new_key = payload.gemini_api_key.strip()
    else:
        new_key = current.gemini_api_key

    new_cfg = AppConfig(
        drive_inbox_folder=payload.drive_inbox_folder.strip() or "ScanSnap",
        drive_inbox_folder_id=payload.drive_inbox_folder_id.strip(),
        drive_archive_folder=payload.drive_archive_folder.strip() or "Scans Archive",
        drive_archive_folder_id=payload.drive_archive_folder_id.strip(),
        review_subfolder=payload.review_subfolder.strip() or "_NeedsReview",
        poll_interval_seconds=payload.poll_interval_seconds,
        gemini_api_key=new_key,
        gemini_model=payload.gemini_model.strip() or "gemini-2.5-flash",
        confidence_threshold=payload.confidence_threshold,
        auto_file_enabled=payload.auto_file_enabled,
        filename_template=payload.filename_template.strip() or "{date}_{vendor}_{title}",
        folders=payload.folders,
    )
    saved = state.set_config(new_cfg)

    # Ensure configured Drive folders exist immediately if connected
    if state.drive.is_connected():
        try:
            state.drive.ensure_archive_structure(saved)
            state.watcher.trigger_now()
        except Exception as exc:
            logger.warning("Could not sync folders to Google Drive: %s", exc)

    return get_settings()

"""FastAPI server for ScanDesk: HTTP routes over the filing workflow.

Storage and the AI service are reached through the provider interfaces. Which providers are
in use is decided in `app/providers.py`.
"""

from __future__ import annotations

import inspect
import logging
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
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
from .file_ops import SUPPORTED_EXTENSIONS, PdfUnreadableError
from .processor import (
    CombineInProgressError,
    CombineRefusedError,
    CombineStorageError,
    ScanNotFoundError,
    ScanProcessor,
)
from .providers import build_classifier, build_connection_router, build_storage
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
        # An unknown provider name raises UnknownProviderError here and stops startup.
        self.storage = build_storage(self._cfg.storage_provider)
        self.classifier = build_classifier(self._cfg.ai_provider, self.get_config)
        self.processor = ScanProcessor(self.db, self.storage, self.classifier, self.get_config)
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


# ─── Adding-Pages Error Mapping ───────────────────────────────────────────────


@app.exception_handler(CombineRefusedError)
async def combine_refused_handler(_request: Request, exc: CombineRefusedError):
    """The documents cannot be combined (same scan, or not a PDF); the user can fix this."""
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(PdfUnreadableError)
async def pdf_unreadable_handler(_request: Request, exc: PdfUnreadableError):
    """A document could not be read as a PDF."""
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(CombineInProgressError)
async def combine_in_progress_handler(_request: Request, exc: CombineInProgressError):
    """Another merge or add involving the same scan is running."""
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(CombineStorageError)
async def combine_storage_handler(_request: Request, exc: CombineStorageError):
    """Storage failed before anything was changed."""
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.exception_handler(ScanNotFoundError)
async def scan_not_found_handler(_request: Request, exc: ScanNotFoundError):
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


Position = Literal["end", "start"]


class MergePayload(BaseModel):
    target_id: int
    position: Position = "end"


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
    return {
        "ok": True,
        "storage": cfg.storage_provider,
        "storage_provider": cfg.storage_provider,
        "ai_provider": cfg.ai_provider,
        "drive_connected": state.storage.is_connected(),
        "drive_user": state.storage.account_label(),
        "drive_inbox_folder": cfg.drive_inbox_folder,
        "drive_archive_folder": cfg.drive_archive_folder,
        "watcher_active": state.watcher.active,
        "last_sync_at": state.watcher.last_sync_at,
        "has_api_key": state.classifier.is_configured(),
        "model": cfg.gemini_model,
    }


# ─── Storage Connection, Folder Browsing & Sync Routes ────────────────────────


def _on_storage_connected() -> None:
    """Create the archive folders right away and start the first sync."""
    state.processor.ensure_archive_structure()
    state.watcher.trigger_now()


# Connecting an account is specific to each storage service, so the provider supplies its own
# routes. They read the current storage object on every request.
_connection_router = build_connection_router(
    state.get_config().storage_provider,
    get_storage=lambda: state.storage,
    get_config=state.get_config,
    get_watcher=lambda: state.watcher,
    on_connected=_on_storage_connected,
)
if _connection_router is not None:
    app.include_router(_connection_router)


@app.get("/api/drive/folders")
def list_drive_folders(parent_id: str = Query(default="root")):
    provider = state.storage.display_name
    if not state.storage.is_connected():
        raise HTTPException(status_code=400, detail=f"{provider} is not connected yet.")
    try:
        # `root` is what the frontend sends for the top of the user's storage.
        folders = state.storage.list_folders("" if parent_id == "root" else parent_id)
        return {"parent_id": parent_id, "folders": [{"id": f.id, "name": f.name} for f in folders]}
    except (StorageNotConnectedError, StorageFileNotFoundError):
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to list {provider} folders: {exc}")


@app.post("/api/drive/sync")
def sync_drive_now():
    provider = state.storage.display_name
    if not state.storage.is_connected():
        raise HTTPException(status_code=400, detail=f"{provider} is not connected yet.")
    try:
        processed = state.processor.sync_drive_inbox(skip_very_recent=False)
        return {"processed_count": len(processed), "items": processed}
    except (StorageNotConnectedError, StorageFileNotFoundError):
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"{provider} sync failed: {exc}")


# ─── Scan CRUD & Search Routes ────────────────────────────────────────────────


@app.get("/api/scans/stats")
def get_stats():
    cfg = state.get_config()
    stats = state.db.get_stats()
    stats["watcher_active"] = state.watcher.active
    stats["drive_connected"] = state.storage.is_connected()
    stats["drive_user_email"] = state.storage.account_label()
    stats["drive_inbox_folder"] = cfg.drive_inbox_folder
    stats["drive_archive_folder"] = cfg.drive_archive_folder
    stats["last_sync_at"] = state.watcher.last_sync_at
    stats["last_sync_error"] = state.watcher.last_error
    stats["has_api_key"] = state.classifier.is_configured()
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
    rec["file_available"] = bool(rec.get("drive_file_id")) and state.storage.is_connected()
    return rec


@app.get("/api/scans/{scan_id}/file")
def serve_scan_file(scan_id: int, download: bool = Query(default=False)):
    rec = state.db.get_scan(scan_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Scan not found")
    try:
        data = state.processor.get_scan_bytes(rec)
    except (StorageNotConnectedError, StorageFileNotFoundError):
        raise
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Could not fetch scan from {state.storage.display_name}: {exc}",
        )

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
        raise HTTPException(
            status_code=502, detail=f"Failed to update scan in {state.storage.display_name}: {exc}"
        )
    if not updated:
        raise HTTPException(status_code=404, detail="Scan not found")
    updated["file_available"] = bool(updated.get("drive_file_id")) and state.storage.is_connected()
    return updated


@app.post("/api/scans/{scan_id}/approve")
def approve_scan(scan_id: int, payload: Optional[ScanUpdatePayload] = None):
    updates = payload.model_dump(exclude_unset=True) if payload else {}
    try:
        updated = state.processor.update_scan_and_file(scan_id, updates, force_approve=True)
    except (StorageNotConnectedError, StorageFileNotFoundError):
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"Failed to file scan in {state.storage.display_name}: {exc}"
        )
    if not updated:
        raise HTTPException(status_code=404, detail="Scan not found")
    updated["file_available"] = bool(updated.get("drive_file_id")) and state.storage.is_connected()
    return updated


@app.post("/api/scans/{scan_id}/reanalyze")
def reanalyze_scan(scan_id: int):
    classifier = state.classifier
    if not classifier.is_configured():
        raise HTTPException(status_code=400, detail=classifier.not_configured_detail)
    try:
        updated = state.processor.reanalyze_scan(scan_id)
    except (StorageNotConnectedError, StorageFileNotFoundError):
        raise
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"{classifier.display_name} analysis failed: {exc}")
    if not updated:
        raise HTTPException(status_code=404, detail="Scan not found")
    updated["file_available"] = bool(updated.get("drive_file_id")) and state.storage.is_connected()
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
            detail=(
                f"Could not move the file to {state.storage.display_name} Trash, "
                f"so the scan was kept: {exc}"
            ),
        )
    if not ok:
        raise HTTPException(status_code=404, detail="Scan not found")
    return {"deleted": True, "id": scan_id}


def _with_availability(result: Dict[str, Any]) -> Dict[str, Any]:
    target = result["target"]
    target["file_available"] = bool(target.get("drive_file_id")) and state.storage.is_connected()
    return result


@app.post("/api/scans/{scan_id}/merge")
def merge_scan(scan_id: int, payload: MergePayload):
    """Add this scan's pages to another scan, then remove this scan."""
    return _with_availability(
        state.processor.merge_scans(scan_id, payload.target_id, payload.position)
    )


@app.post("/api/scans/{scan_id}/pages")
async def add_pages_to_scan(
    scan_id: int,
    file: UploadFile = File(...),
    position: Position = Form("end"),
):
    """Add the pages of an uploaded PDF to this scan. The upload does not become a scan."""
    if Path(file.filename or "").suffix.lower() != ".pdf":
        raise HTTPException(
            status_code=400,
            detail="Only PDFs can be combined. The uploaded file is not a PDF.",
        )
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    return _with_availability(state.processor.add_pages(scan_id, data, position))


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
    except (StorageNotConnectedError, StorageFileNotFoundError):
        raise
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"Upload to {state.storage.display_name} failed: {exc}"
        )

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
        "storage_provider": cfg.storage_provider,
        "ai_provider": cfg.ai_provider,
        "drive": state.storage.connection_details(),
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
        # The providers are not editable through the API; carry them forward.
        storage_provider=current.storage_provider,
        ai_provider=current.ai_provider,
    )
    saved = state.set_config(new_cfg)

    # Ensure the configured folders exist in storage immediately if connected
    if state.storage.is_connected():
        try:
            state.processor.ensure_archive_structure(saved)
            state.watcher.trigger_now()
        except Exception as exc:
            logger.warning("Could not sync folders to %s: %s", state.storage.display_name, exc)

    return get_settings()

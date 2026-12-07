"""The Google Drive storage provider: Drive API calls, OAuth sign-in, and its connection routes.

Everything specific to Google Drive is here. The filing workflow reaches it only through the
`StorageProvider` operations declared in `app/storage.py`.
"""

from __future__ import annotations

import html
import io
import json
import logging
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, FrozenSet, List, Optional
from urllib.parse import parse_qs, urlparse

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi import Request as HttpRequest
from fastapi.responses import HTMLResponse
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload, MediaIoBaseUpload
from pydantic import BaseModel

from . import config as cfg_mod
from .file_ops import unique_name
from .storage import (
    StorageFileNotFoundError,
    StorageNotConnectedError,
    StoredFile,
    StoredFolder,
)

logger = logging.getLogger("scandesk.gdrive")

SCOPES = ["https://www.googleapis.com/auth/drive"]
FOLDER_MIME = "application/vnd.google-apps.folder"
OAUTH_REDIRECT_URI = "http://127.0.0.1:8765/api/drive/callback"
FILE_FIELDS = "id, name, parents, webViewLink, size, mimeType, modifiedTime"


def _escape_q(val: str) -> str:
    return val.replace("\\", "\\\\").replace("'", "\\'")


def _parent(folder_id: str) -> str:
    """Drive's own name for the top of the user's storage is `root`."""
    return folder_id or "root"


def _is_not_found(exc: HttpError) -> bool:
    return getattr(exc.resp, "status", None) == 404


def _to_stored_file(meta: Dict[str, Any]) -> StoredFile:
    modified_at: Optional[datetime] = None
    if meta.get("modifiedTime"):
        try:
            modified_at = datetime.fromisoformat(meta["modifiedTime"].replace("Z", "+00:00"))
        except ValueError:
            modified_at = None
    size: Optional[int] = None
    if meta.get("size") is not None:
        try:
            size = int(meta["size"])
        except (TypeError, ValueError):
            size = None
    file_id = meta["id"]
    return StoredFile(
        id=file_id,
        name=meta.get("name", ""),
        parent_id=(meta.get("parents") or [""])[0],
        mime_type=meta.get("mimeType", ""),
        size=size,
        modified_at=modified_at,
        web_url=meta.get("webViewLink") or f"https://drive.google.com/file/d/{file_id}/view",
    )


class GoogleDriveStorage:
    """Thread-safe Google Drive storage provider. Implements `StorageProvider`."""

    name = "google_drive"
    display_name = "Google Drive"
    capabilities: FrozenSet[str] = frozenset({"keeps_versions"})

    def __init__(self, data_dir: Optional[Path] = None, client: Any = None) -> None:
        """`client` is a ready Drive API client; when given, no sign-in is needed (tests)."""
        self._data_dir = data_dir
        self._client = client
        self._lock = threading.RLock()
        self._pending_flows: Dict[str, Flow] = {}
        self._latest_flow: Optional[Flow] = None
        self._cached_email: str = ""
        self._service: Any = None
        self._creds: Optional[Credentials] = None

    @property
    def data_dir(self) -> Path:
        return self._data_dir or cfg_mod.DATA_DIR

    @property
    def client_path(self) -> Path:
        return self.data_dir / "gdrive_client.json"

    @property
    def token_path(self) -> Path:
        return self.data_dir / "gdrive_token.json"

    # ─── OAuth Credentials Management ─────────────────────────────────────────

    def has_client_credentials(self) -> bool:
        return self.client_path.exists()

    def _load_client_config(self) -> Dict[str, Any]:
        if not self.client_path.exists():
            raise RuntimeError(
                "Google OAuth credentials not configured yet. Upload credentials.json or enter Client ID & Secret first."
            )
        return json.loads(self.client_path.read_text(encoding="utf-8"))

    def save_client_json(self, raw_json: str) -> Dict[str, Any]:
        """Validate and persist a Google Cloud OAuth credentials.json file."""
        try:
            data = json.loads(raw_json)
        except Exception as exc:
            raise ValueError(f"Invalid JSON file: {exc}") from exc

        section = data.get("installed") or data.get("web")
        if not isinstance(section, dict) or not section.get("client_id") or not section.get("client_secret"):
            raise ValueError(
                "JSON must be a Google Cloud OAuth Client ID file containing 'client_id' and 'client_secret'."
            )

        normalized = {
            "installed": {
                "client_id": section["client_id"].strip(),
                "client_secret": section["client_secret"].strip(),
                "auth_uri": section.get("auth_uri", "https://accounts.google.com/o/oauth2/auth"),
                "token_uri": section.get("token_uri", "https://oauth2.googleapis.com/token"),
                "auth_provider_x509_cert_url": section.get(
                    "auth_provider_x509_cert_url", "https://www.googleapis.com/oauth2/v1/certs"
                ),
                "redirect_uris": ["http://localhost", OAUTH_REDIRECT_URI],
            }
        }
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.client_path.write_text(json.dumps(normalized, indent=2), encoding="utf-8")
        try:
            os.chmod(self.client_path, 0o600)
        except OSError:
            pass
        return self.get_status()

    def save_client_credentials(self, client_id: str, client_secret: str) -> Dict[str, Any]:
        """Save Client ID + Client Secret entered directly in the UI."""
        cid = client_id.strip()
        csec = client_secret.strip()
        if not cid or not csec:
            raise ValueError("Both Client ID and Client Secret are required.")
        payload = json.dumps({"installed": {"client_id": cid, "client_secret": csec}})
        return self.save_client_json(payload)

    def start_oauth_flow(self) -> Dict[str, str]:
        """Generate a Google OAuth sign-in URL (Desktop App flow, works on LAN IPs without HTTPS)."""
        with self._lock:
            client_cfg = self._load_client_config()
            flow = Flow.from_client_config(
                client_cfg,
                scopes=SCOPES,
                redirect_uri=OAUTH_REDIRECT_URI,
            )
            auth_url, state = flow.authorization_url(
                access_type="offline",
                include_granted_scopes="true",
                prompt="consent",
            )
            self._pending_flows[state] = flow
            self._latest_flow = flow
            return {"auth_url": auth_url, "state": state, "redirect_uri": OAUTH_REDIRECT_URI}

    def finish_oauth_flow(self, redirect_url_or_code: str) -> Dict[str, Any]:
        """Complete OAuth by exchanging the authorization code (from full redirect URL or bare code)."""
        raw = (redirect_url_or_code or "").strip()
        if not raw:
            raise ValueError("Paste the redirected URL (or authorization code) from Google.")

        code = raw
        state = ""
        if raw.startswith(("http://", "https://")) or "code=" in raw:
            parsed = urlparse(raw if "://" in raw else f"http://localhost?{raw}")
            qs = parse_qs(parsed.query)
            if "error" in qs:
                raise RuntimeError(f"Google OAuth error: {qs['error'][0]}")
            if "code" not in qs or not qs["code"][0]:
                raise ValueError("Could not find 'code=' in the pasted URL. Copy the entire browser address bar URL.")
            code = qs["code"][0]
            state = qs.get("state", [""])[0]

        with self._lock:
            flow = self._pending_flows.get(state) or self._latest_flow
            if flow is None:
                client_cfg = self._load_client_config()
                flow = Flow.from_client_config(
                    client_cfg,
                    scopes=SCOPES,
                    redirect_uri=OAUTH_REDIRECT_URI,
                )

            flow.fetch_token(code=code)
            creds = flow.credentials
            self._persist_token(creds)
            self._creds = creds
            self._service = build("drive", "v3", credentials=creds, cache_discovery=False)
            self._pending_flows.clear()
            self._latest_flow = None

            # Fetch connected account email
            try:
                about = self._service.about().get(fields="user(emailAddress,displayName)").execute()
                self._cached_email = about.get("user", {}).get("emailAddress", "")
            except Exception:
                self._cached_email = ""

            logger.info("Connected Google Drive account: %s", self._cached_email or "unknown")
            return self.get_status()

    def _persist_token(self, creds: Credentials) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.token_path.write_text(creds.to_json(), encoding="utf-8")
        try:
            os.chmod(self.token_path, 0o600)
        except OSError:
            pass

    def disconnect(self) -> Dict[str, Any]:
        with self._lock:
            self._creds = None
            self._service = None
            self._cached_email = ""
            self._pending_flows.clear()
            self._latest_flow = None
            if self.token_path.exists():
                self.token_path.unlink(missing_ok=True)
            return self.get_status()

    def _get_credentials(self) -> Optional[Credentials]:
        if self._creds is not None and self._creds.valid:
            return self._creds

        if self._creds is None and self.token_path.exists():
            try:
                self._creds = Credentials.from_authorized_user_file(str(self.token_path), SCOPES)
            except Exception as exc:
                logger.warning("Failed to load Google Drive token: %s", exc)
                return None

        if self._creds is None:
            return None

        if self._creds.expired and self._creds.refresh_token:
            try:
                self._creds.refresh(Request())
                self._persist_token(self._creds)
                self._service = build("drive", "v3", credentials=self._creds, cache_discovery=False)
            except Exception as exc:
                logger.error("Failed to refresh Google Drive token: %s", exc)
                return None

        return self._creds if self._creds.valid else None

    def is_connected(self) -> bool:
        if self._client is not None:
            return True
        try:
            with self._lock:
                return self._get_credentials() is not None
        except Exception:
            return False

    def account_label(self) -> str:
        try:
            return self.get_status()["user_email"]
        except Exception:
            return ""

    def connection_details(self) -> Dict[str, Any]:
        try:
            return self.get_status()
        except Exception:
            return {
                "has_client_credentials": False,
                "client_id_masked": "",
                "connected": False,
                "user_email": "",
                "redirect_uri": OAUTH_REDIRECT_URI,
            }

    def _get_service(self):
        if self._client is not None:
            return self._client
        creds = self._get_credentials()
        if creds is None:
            raise StorageNotConnectedError(
                "Google Drive is not connected. Open Settings → Google Drive to sign in."
            )
        if self._service is None:
            self._service = build("drive", "v3", credentials=creds, cache_discovery=False)
        return self._service

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            has_client = self.has_client_credentials()
            client_id_masked = ""
            if has_client:
                try:
                    raw = json.loads(self.client_path.read_text(encoding="utf-8"))
                    sec = raw.get("installed") or raw.get("web") or {}
                    cid = sec.get("client_id", "")
                    if len(cid) > 16:
                        client_id_masked = f"{cid[:10]}…{cid[-12:]}"
                    else:
                        client_id_masked = cid
                except Exception:
                    pass

            connected = self._client is not None or self._get_credentials() is not None
            if connected and not self._cached_email:
                try:
                    svc = self._get_service()
                    about = svc.about().get(fields="user(emailAddress)").execute()
                    self._cached_email = about.get("user", {}).get("emailAddress", "")
                except Exception:
                    pass

            return {
                "has_client_credentials": has_client,
                "client_id_masked": client_id_masked,
                "connected": connected,
                "user_email": self._cached_email if connected else "",
                "redirect_uri": OAUTH_REDIRECT_URI,
            }

    # ─── Storage operations (the StorageProvider contract) ────────────────────

    def list_folders(self, parent_id: str = "") -> List[StoredFolder]:
        """List non-trashed folders directly inside the parent, sorted by name."""
        with self._lock:
            svc = self._get_service()
            q = f"'{_escape_q(_parent(parent_id))}' in parents and mimeType = '{FOLDER_MIME}' and trashed = false"
            res = (
                svc.files()
                .list(
                    q=q,
                    spaces="drive",
                    fields="files(id, name)",
                    orderBy="name",
                    pageSize=100,
                )
                .execute()
            )
            return [StoredFolder(id=f["id"], name=f["name"]) for f in res.get("files", [])]

    def _folder_exists(self, folder_id: str) -> bool:
        if not folder_id:
            return False
        try:
            svc = self._get_service()
            meta = svc.files().get(fileId=folder_id, fields="id,trashed,mimeType").execute()
            return not meta.get("trashed", False) and meta.get("mimeType") == FOLDER_MIME
        except StorageNotConnectedError:
            raise
        except Exception:
            return False

    def ensure_folder(self, name: str, parent_id: str = "") -> str:
        """Find or create a single non-trashed folder directly inside the parent."""
        with self._lock:
            svc = self._get_service()
            parent = _parent(parent_id)
            q = (
                f"name = '{_escape_q(name)}' and "
                f"'{_escape_q(parent)}' in parents and "
                f"mimeType = '{FOLDER_MIME}' and trashed = false"
            )
            res = svc.files().list(q=q, spaces="drive", fields="files(id, name)", pageSize=5).execute()
            files = res.get("files", [])
            if files:
                return files[0]["id"]

            created = (
                svc.files()
                .create(
                    body={"name": name, "mimeType": FOLDER_MIME, "parents": [parent]},
                    fields="id",
                )
                .execute()
            )
            logger.info("Created Google Drive folder '%s' (id=%s)", name, created["id"])
            return created["id"]

    def resolve_folder_path(self, path: str, known_id: str = "") -> str:
        """Return `known_id` if it is an existing folder, else walk/create the path from the top."""
        with self._lock:
            self._get_service()
            if known_id and self._folder_exists(known_id):
                return known_id
            segments = [s.strip() for s in (path or "").replace("\\", "/").split("/") if s.strip()]
            parent = ""
            for seg in segments:
                parent = self.ensure_folder(seg, parent_id=parent)
            return parent

    def list_files(self, folder_id: str) -> List[StoredFile]:
        """List non-trashed files directly inside the folder, oldest first."""
        with self._lock:
            svc = self._get_service()
            q = (
                f"'{_escape_q(_parent(folder_id))}' in parents and "
                f"mimeType != '{FOLDER_MIME}' and trashed = false"
            )
            res = (
                svc.files()
                .list(
                    q=q,
                    spaces="drive",
                    fields=f"files({FILE_FIELDS}, createdTime)",
                    orderBy="createdTime asc",
                    pageSize=50,
                )
                .execute()
            )
            return [_to_stored_file(f) for f in res.get("files", [])]

    def download_file(self, file_id: str) -> bytes:
        """Download a file's bytes."""
        with self._lock:
            svc = self._get_service()
            try:
                request = svc.files().get_media(fileId=file_id)
                buf = io.BytesIO()
                downloader = MediaIoBaseDownload(buf, request)
                done = False
                while not done:
                    _, done = downloader.next_chunk()
                return buf.getvalue()
            except HttpError as exc:
                if _is_not_found(exc):
                    raise StorageFileNotFoundError(self._not_found_message()) from exc
                raise

    def _not_found_message(self) -> str:
        return (
            "This file was not found in Google Drive. "
            "It may have been deleted or moved to Trash there."
        )

    def _names_in_folder(self, folder_id: str, exclude_file_id: str = "") -> List[str]:
        svc = self._get_service()
        q = f"'{_escape_q(_parent(folder_id))}' in parents and trashed = false"
        res = svc.files().list(q=q, spaces="drive", fields="files(id, name)", pageSize=500).execute()
        return [f["name"] for f in res.get("files", []) if f["id"] != exclude_file_id]

    def move_file(self, file_id: str, name: str, folder_id: str) -> StoredFile:
        """Rename and move an existing file in one request. The file is never re-uploaded."""
        with self._lock:
            svc = self._get_service()
            target = _parent(folder_id)
            try:
                meta = svc.files().get(fileId=file_id, fields="id, name, parents, webViewLink").execute()
                old_parents = meta.get("parents") or []

                final_name = unique_name(name, self._names_in_folder(target, exclude_file_id=file_id))

                remove_parents = ",".join(p for p in old_parents if p != target)
                add_parents = target if target not in old_parents else None

                update_kwargs: Dict[str, Any] = {
                    "fileId": file_id,
                    "body": {"name": final_name},
                    "fields": FILE_FIELDS,
                }
                if add_parents:
                    update_kwargs["addParents"] = add_parents
                if remove_parents:
                    update_kwargs["removeParents"] = remove_parents

                updated = svc.files().update(**update_kwargs).execute()
            except HttpError as exc:
                if _is_not_found(exc):
                    raise StorageFileNotFoundError(self._not_found_message()) from exc
                raise
            updated.setdefault("id", file_id)
            updated.setdefault("name", final_name)
            return _to_stored_file(updated)

    def upload_file(self, name: str, data: bytes, mime_type: str, folder_id: str) -> StoredFile:
        """Upload bytes as a new file in the folder."""
        with self._lock:
            svc = self._get_service()
            target = _parent(folder_id)
            final_name = unique_name(name, self._names_in_folder(target))

            media = MediaIoBaseUpload(io.BytesIO(data), mimetype=mime_type, resumable=len(data) > 5 * 1024 * 1024)
            created = (
                svc.files()
                .create(
                    body={"name": final_name, "parents": [target]},
                    media_body=media,
                    fields=FILE_FIELDS,
                )
                .execute()
            )
            created.setdefault("name", final_name)
            return _to_stored_file(created)

    def replace_file_content(self, file_id: str, data: bytes, mime_type: str) -> StoredFile:
        """Replace a file's content in place, keeping the version it had as a kept revision.

        Drive drops old revisions of a binary file after 30 days unless a revision is marked
        keep-forever. The mark is set on the current revision first, then the content is
        replaced, so a failure at either step leaves the file as it was. (The
        `keepRevisionForever` option of the update call marks the new revision, not the one
        being replaced, so it is not used.)
        """
        with self._lock:
            svc = self._get_service()
            try:
                meta = svc.files().get(fileId=file_id, fields="id, headRevisionId").execute()
            except HttpError as exc:
                if _is_not_found(exc):
                    raise StorageFileNotFoundError(self._not_found_message()) from exc
                raise

            head_revision = meta.get("headRevisionId")
            if not head_revision:
                raise RuntimeError(
                    "Google Drive did not report a current version for this file, "
                    "so its earlier version could not be kept"
                )
            try:
                svc.revisions().update(
                    fileId=file_id, revisionId=head_revision, body={"keepForever": True}
                ).execute()
            except HttpError as exc:
                if _is_not_found(exc):
                    raise StorageFileNotFoundError(self._not_found_message()) from exc
                raise RuntimeError(
                    "Google Drive could not mark the current version to be kept forever "
                    f"(a file can keep at most 200 versions this way): {exc}"
                ) from exc

            media = MediaIoBaseUpload(io.BytesIO(data), mimetype=mime_type, resumable=len(data) > 5 * 1024 * 1024)
            try:
                updated = svc.files().update(fileId=file_id, media_body=media, fields=FILE_FIELDS).execute()
            except HttpError as exc:
                if _is_not_found(exc):
                    raise StorageFileNotFoundError(self._not_found_message()) from exc
                raise
            updated.setdefault("id", file_id)
            return _to_stored_file(updated)

    def trash_file(self, file_id: str) -> None:
        """Move a file to Google Drive Trash (recoverable).

        Returns normally when the file is trashed or no longer exists. Raises on any other
        failure so the caller keeps tracking a file that is still in the archive.
        """
        if not file_id:
            return
        with self._lock:
            svc = self._get_service()
            try:
                svc.files().update(fileId=file_id, body={"trashed": True}).execute()
            except HttpError as exc:
                if _is_not_found(exc):
                    logger.info("Google Drive file %s is already gone; nothing to trash", file_id)
                    return
                raise


# ─── Connection routes (specific to Google's sign-in; not part of the contract) ─


class DriveClientCredentialsPayload(BaseModel):
    client_id: str
    client_secret: str


class DriveOAuthFinishPayload(BaseModel):
    redirect_url_or_code: str


def build_connection_router(
    get_storage: Callable[[], Any],
    get_config: Callable[[], cfg_mod.AppConfig],
    get_watcher: Callable[[], Any],
    on_connected: Callable[[], None],
) -> APIRouter:
    """Build the routes that connect a Google account.

    `get_storage` is called on every request, so whichever storage object the application
    currently holds is the one used. `on_connected` runs after a successful sign-in.
    """
    router = APIRouter()

    @router.get("/api/drive/status")
    def drive_status():
        cfg = get_config()
        watcher = get_watcher()
        status = get_storage().get_status()
        status["drive_inbox_folder"] = cfg.drive_inbox_folder
        status["drive_archive_folder"] = cfg.drive_archive_folder
        status["last_sync_at"] = watcher.last_sync_at
        status["last_error"] = watcher.last_error
        return status

    @router.post("/api/drive/credentials")
    def save_drive_credentials(payload: DriveClientCredentialsPayload):
        try:
            return get_storage().save_client_credentials(payload.client_id, payload.client_secret)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/api/drive/credentials/upload")
    async def upload_drive_credentials_json(file: UploadFile = File(...)):
        raw = (await file.read()).decode("utf-8", errors="replace")
        try:
            return get_storage().save_client_json(raw)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/api/drive/auth/start")
    def start_drive_auth():
        try:
            return get_storage().start_oauth_flow()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/api/drive/auth/finish")
    def finish_drive_auth(payload: DriveOAuthFinishPayload):
        try:
            status = get_storage().finish_oauth_flow(payload.redirect_url_or_code)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Google sign-in failed: {exc}")

        # Create Drive archive folders right away and kick off first sync
        try:
            on_connected()
        except Exception as exc:
            logger.warning("Initial Drive folder setup warning: %s", exc)
        return status

    @router.get("/api/drive/callback", response_class=HTMLResponse)
    def drive_oauth_callback(request: HttpRequest):
        """Automatic callback if user signed in from the server's own localhost browser."""
        try:
            status = get_storage().finish_oauth_flow(str(request.url))
            try:
                on_connected()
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

    @router.post("/api/drive/disconnect")
    def disconnect_drive():
        return get_storage().disconnect()

    return router

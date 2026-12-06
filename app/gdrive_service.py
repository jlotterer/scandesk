"""Native Google Drive API + OAuth 2.0 Desktop App integration for ScanDesk."""

from __future__ import annotations

import io
import json
import logging
import os
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload, MediaIoBaseUpload

from . import config as cfg_mod
from .file_ops import SUPPORTED_EXTENSIONS, is_supported_filename_or_mime, sanitize_filename
from .storage import StorageNotConnectedError

logger = logging.getLogger("scandesk.gdrive")

SCOPES = ["https://www.googleapis.com/auth/drive"]
FOLDER_MIME = "application/vnd.google-apps.folder"
OAUTH_REDIRECT_URI = "http://127.0.0.1:8765/api/drive/callback"


def _escape_q(val: str) -> str:
    return val.replace("\\", "\\\\").replace("'", "\\'")


class GoogleDriveService:
    """Thread-safe Google Drive OAuth & file storage backend."""

    def __init__(self, data_dir: Optional[Path] = None) -> None:
        self._data_dir = data_dir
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
        with self._lock:
            return self._get_credentials() is not None

    def _get_service(self):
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

            connected = self._get_credentials() is not None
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

    # ─── Google Drive Folder & File Operations ────────────────────────────────

    def list_folders(self, parent_id: str = "root") -> List[Dict[str, str]]:
        """List non-trashed folders under parent_id so the user can pick Inbox/Archive in UI."""
        with self._lock:
            svc = self._get_service()
            q = f"'{_escape_q(parent_id)}' in parents and mimeType = '{FOLDER_MIME}' and trashed = false"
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
            return [{"id": f["id"], "name": f["name"]} for f in res.get("files", [])]

    def _folder_exists(self, folder_id: str) -> bool:
        if not folder_id:
            return False
        try:
            svc = self._get_service()
            meta = svc.files().get(fileId=folder_id, fields="id,trashed,mimeType").execute()
            return not meta.get("trashed", False) and meta.get("mimeType") == FOLDER_MIME
        except Exception:
            return False

    def ensure_folder(self, name: str, parent_id: str = "root") -> str:
        """Find or create a single non-trashed folder directly inside parent_id."""
        with self._lock:
            svc = self._get_service()
            q = (
                f"name = '{_escape_q(name)}' and "
                f"'{_escape_q(parent_id)}' in parents and "
                f"mimeType = '{FOLDER_MIME}' and trashed = false"
            )
            res = svc.files().list(q=q, spaces="drive", fields="files(id, name)", pageSize=5).execute()
            files = res.get("files", [])
            if files:
                return files[0]["id"]

            created = (
                svc.files()
                .create(
                    body={"name": name, "mimeType": FOLDER_MIME, "parents": [parent_id]},
                    fields="id",
                )
                .execute()
            )
            logger.info("Created Google Drive folder '%s' (id=%s)", name, created["id"])
            return created["id"]

    def ensure_folder_path(self, folder_path: str, explicit_id: str = "") -> str:
        """Resolve an explicit folder ID or create/walk a '/'-separated path from My Drive root."""
        with self._lock:
            if explicit_id and self._folder_exists(explicit_id):
                return explicit_id
            segments = [s.strip() for s in (folder_path or "").replace("\\", "/").split("/") if s.strip()]
            if not segments:
                segments = ["Scans"]
            parent = "root"
            for seg in segments:
                parent = self.ensure_folder(seg, parent_id=parent)
            return parent

    def ensure_archive_structure(self, cfg: cfg_mod.AppConfig) -> Dict[str, Any]:
        """Ensure Archive root, _NeedsReview, and all configured destination subfolders exist on Drive."""
        with self._lock:
            archive_id = self.ensure_folder_path(cfg.drive_archive_folder, cfg.drive_archive_folder_id)
            review_id = self.ensure_folder(cfg.review_subfolder, parent_id=archive_id)
            folder_ids: Dict[str, str] = {}
            for rule in cfg.folders:
                folder_ids[rule.name] = self.ensure_folder(rule.name, parent_id=archive_id)
            return {
                "archive_id": archive_id,
                "review_id": review_id,
                "folder_ids": folder_ids,
            }

    def list_inbox_files(self, cfg: cfg_mod.AppConfig) -> List[Dict[str, Any]]:
        """List supported PDF/image files currently waiting in the configured Drive Inbox folder."""
        with self._lock:
            inbox_id = self.ensure_folder_path(cfg.drive_inbox_folder, cfg.drive_inbox_folder_id)
            svc = self._get_service()
            q = (
                f"'{_escape_q(inbox_id)}' in parents and "
                f"mimeType != '{FOLDER_MIME}' and trashed = false"
            )
            res = (
                svc.files()
                .list(
                    q=q,
                    spaces="drive",
                    fields="files(id, name, mimeType, size, createdTime, modifiedTime, webViewLink, parents)",
                    orderBy="createdTime asc",
                    pageSize=50,
                )
                .execute()
            )
            items = []
            for f in res.get("files", []):
                if is_supported_filename_or_mime(f.get("name", ""), f.get("mimeType", "")):
                    items.append(f)
            return items

    def download_file_bytes(self, file_id: str) -> bytes:
        """Download file bytes directly from Google Drive."""
        with self._lock:
            svc = self._get_service()
            request = svc.files().get_media(fileId=file_id)
            buf = io.BytesIO()
            downloader = MediaIoBaseDownload(buf, request)
            done = False
            while not done:
                _, done = downloader.next_chunk()
            return buf.getvalue()

    def _resolve_unique_drive_name(
        self, target_folder_id: str, desired_name: str, exclude_file_id: str = ""
    ) -> str:
        svc = self._get_service()
        q = f"'{_escape_q(target_folder_id)}' in parents and trashed = false"
        res = svc.files().list(q=q, spaces="drive", fields="files(id, name)", pageSize=500).execute()
        existing = {
            f["name"].lower()
            for f in res.get("files", [])
            if f["id"] != exclude_file_id
        }
        if desired_name.lower() not in existing:
            return desired_name

        stem = Path(desired_name).stem
        ext = Path(desired_name).suffix
        counter = 2
        while True:
            alt = f"{stem}_{counter}{ext}"
            if alt.lower() not in existing:
                return alt
            counter += 1

    def move_and_rename_file(
        self,
        file_id: str,
        desired_name: str,
        target_folder_id: str,
        ext: str = ".pdf",
    ) -> Dict[str, Any]:
        """Atomically rename and move an existing file inside Google Drive (zero re-upload)."""
        with self._lock:
            svc = self._get_service()
            meta = svc.files().get(fileId=file_id, fields="id, name, parents, webViewLink").execute()
            old_parents = meta.get("parents") or []

            sanitized = sanitize_filename(desired_name, expected_ext=ext)
            unique_name = self._resolve_unique_drive_name(
                target_folder_id, sanitized, exclude_file_id=file_id
            )

            remove_parents = ",".join(p for p in old_parents if p != target_folder_id)
            add_parents = target_folder_id if target_folder_id not in old_parents else None

            update_kwargs: Dict[str, Any] = {
                "fileId": file_id,
                "body": {"name": unique_name},
                "fields": "id, name, parents, webViewLink, size, mimeType",
            }
            if add_parents:
                update_kwargs["addParents"] = add_parents
            if remove_parents:
                update_kwargs["removeParents"] = remove_parents

            updated = svc.files().update(**update_kwargs).execute()
            return updated

    def upload_file_bytes(
        self,
        desired_name: str,
        data: bytes,
        mime_type: str,
        target_folder_id: str,
        ext: str = ".pdf",
    ) -> Dict[str, Any]:
        """Upload raw file bytes directly into a Google Drive folder."""
        with self._lock:
            svc = self._get_service()
            sanitized = sanitize_filename(desired_name, expected_ext=ext)
            unique_name = self._resolve_unique_drive_name(target_folder_id, sanitized)

            media = MediaIoBaseUpload(io.BytesIO(data), mimetype=mime_type, resumable=len(data) > 5 * 1024 * 1024)
            created = (
                svc.files()
                .create(
                    body={"name": unique_name, "parents": [target_folder_id]},
                    media_body=media,
                    fields="id, name, parents, webViewLink, size, mimeType",
                )
                .execute()
            )
            return created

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
                if getattr(exc.resp, "status", None) == 404:
                    logger.info("Google Drive file %s is already gone; nothing to trash", file_id)
                    return
                raise

"""SQLite database with FTS5 full-text search for ScanDesk (Google Drive Edition)."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import DATA_DIR

DB_PATH = DATA_DIR / "scandesk.db"

_SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS scans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    drive_file_id TEXT NOT NULL DEFAULT '',
    drive_folder_id TEXT NOT NULL DEFAULT '',
    drive_web_url TEXT NOT NULL DEFAULT '',
    original_filename TEXT NOT NULL,
    current_filename TEXT NOT NULL,
    drive_path TEXT NOT NULL DEFAULT '',
    file_hash TEXT NOT NULL DEFAULT '',
    file_size INTEGER NOT NULL DEFAULT 0,
    page_count INTEGER NOT NULL DEFAULT 1,
    mime_type TEXT NOT NULL DEFAULT 'application/pdf',
    status TEXT NOT NULL DEFAULT 'needs_review',
    folder TEXT NOT NULL DEFAULT '',
    suggested_folder TEXT NOT NULL DEFAULT '',
    suggested_filename TEXT NOT NULL DEFAULT '',
    confidence REAL NOT NULL DEFAULT 0.0,
    document_date TEXT NOT NULL DEFAULT '',
    vendor TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    amount REAL,
    currency TEXT NOT NULL DEFAULT 'USD',
    tax_year INTEGER,
    tags TEXT NOT NULL DEFAULT '[]',
    summary TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    extracted_text TEXT NOT NULL DEFAULT '',
    ai_reasoning TEXT NOT NULL DEFAULT '',
    error_message TEXT NOT NULL DEFAULT '',
    scanned_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_scans_drive_file_id ON scans(drive_file_id);
CREATE INDEX IF NOT EXISTS idx_scans_status ON scans(status);
CREATE INDEX IF NOT EXISTS idx_scans_folder ON scans(folder);
CREATE INDEX IF NOT EXISTS idx_scans_scanned_at ON scans(scanned_at DESC);
CREATE INDEX IF NOT EXISTS idx_scans_document_date ON scans(document_date DESC);
CREATE INDEX IF NOT EXISTS idx_scans_tax_year ON scans(tax_year);

CREATE VIRTUAL TABLE IF NOT EXISTS scans_fts USING fts5(
    current_filename,
    original_filename,
    folder,
    vendor,
    title,
    tags,
    summary,
    notes,
    extracted_text,
    document_date,
    tax_year,
    content='scans',
    content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS scans_ai AFTER INSERT ON scans BEGIN
    INSERT INTO scans_fts(
        rowid, current_filename, original_filename, folder, vendor, title,
        tags, summary, notes, extracted_text, document_date, tax_year
    ) VALUES (
        new.id, new.current_filename, new.original_filename, new.folder, new.vendor, new.title,
        new.tags, new.summary, new.notes, new.extracted_text, new.document_date,
        COALESCE(CAST(new.tax_year AS TEXT), '')
    );
END;

CREATE TRIGGER IF NOT EXISTS scans_ad AFTER DELETE ON scans BEGIN
    INSERT INTO scans_fts(
        scans_fts, rowid, current_filename, original_filename, folder, vendor, title,
        tags, summary, notes, extracted_text, document_date, tax_year
    ) VALUES (
        'delete', old.id, old.current_filename, old.original_filename, old.folder, old.vendor, old.title,
        old.tags, old.summary, old.notes, old.extracted_text, old.document_date,
        COALESCE(CAST(old.tax_year AS TEXT), '')
    );
END;

CREATE TRIGGER IF NOT EXISTS scans_au AFTER UPDATE ON scans BEGIN
    INSERT INTO scans_fts(
        scans_fts, rowid, current_filename, original_filename, folder, vendor, title,
        tags, summary, notes, extracted_text, document_date, tax_year
    ) VALUES (
        'delete', old.id, old.current_filename, old.original_filename, old.folder, old.vendor, old.title,
        old.tags, old.summary, old.notes, old.extracted_text, old.document_date,
        COALESCE(CAST(old.tax_year AS TEXT), '')
    );
    INSERT INTO scans_fts(
        rowid, current_filename, original_filename, folder, vendor, title,
        tags, summary, notes, extracted_text, document_date, tax_year
    ) VALUES (
        new.id, new.current_filename, new.original_filename, new.folder, new.vendor, new.title,
        new.tags, new.summary, new.notes, new.extracted_text, new.document_date,
        COALESCE(CAST(new.tax_year AS TEXT), '')
    );
END;
"""


# Columns added after the first release. Each is added at startup when missing, so an existing
# database keeps working. Schema changes are additive only: append here, never alter or drop.
_ADDED_COLUMNS: List[Tuple[str, str]] = [
    ("drive_file_id", "TEXT NOT NULL DEFAULT ''"),
    ("drive_folder_id", "TEXT NOT NULL DEFAULT ''"),
    ("drive_web_url", "TEXT NOT NULL DEFAULT ''"),
    ("drive_path", "TEXT NOT NULL DEFAULT ''"),
]

# Extra statements run after the added columns exist (indexes or tables that depend on them).
# Every statement must be safe to repeat, for example CREATE ... IF NOT EXISTS.
_EXTRA_DDL: List[str] = []


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _build_fts_query(raw_query: str) -> str:
    tokens = re.findall(r"[0-9A-Za-zÀ-ÿ]+", raw_query.strip())
    if not tokens:
        return ""
    return " ".join(f'"{tok}"*' for tok in tokens[:12])


def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    data = dict(row)
    try:
        data["tags"] = json.loads(data.get("tags") or "[]")
        if not isinstance(data["tags"], list):
            data["tags"] = []
    except Exception:
        data["tags"] = []
    return data


class ScanDatabase:
    """Thread-safe SQLite wrapper with FTS5 full-text search."""

    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path
        self._lock = threading.RLock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(_SCHEMA_SQL)
            # Additive migration for databases created by an earlier version
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(scans)").fetchall()}
            for col_name, col_def in _ADDED_COLUMNS:
                if col_name not in cols:
                    conn.execute(f"ALTER TABLE scans ADD COLUMN {col_name} {col_def}")
            for statement in _EXTRA_DDL:
                conn.execute(statement)

    def find_by_drive_file_id(self, drive_file_id: str) -> Optional[Dict[str, Any]]:
        if not drive_file_id:
            return None
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM scans WHERE drive_file_id = ? LIMIT 1",
                (drive_file_id,),
            ).fetchone()
            return _row_to_dict(row) if row else None

    def get_scan(self, scan_id: int) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM scans WHERE id = ?", (scan_id,)).fetchone()
            return _row_to_dict(row) if row else None

    def insert_scan(self, record: Dict[str, Any]) -> Dict[str, Any]:
        now = utc_now_iso()
        tags_json = json.dumps(record.get("tags") or [])
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO scans (
                    drive_file_id, drive_folder_id, drive_web_url,
                    original_filename, current_filename, drive_path, file_hash,
                    file_size, page_count, mime_type, status, folder,
                    suggested_folder, suggested_filename, confidence,
                    document_date, vendor, title, amount, currency, tax_year,
                    tags, summary, notes, extracted_text, ai_reasoning,
                    error_message, scanned_at, updated_at
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                (
                    record.get("drive_file_id", ""),
                    record.get("drive_folder_id", ""),
                    record.get("drive_web_url", ""),
                    record.get("original_filename", ""),
                    record.get("current_filename", ""),
                    record.get("drive_path", ""),
                    record.get("file_hash", ""),
                    int(record.get("file_size") or 0),
                    int(record.get("page_count") or 1),
                    record.get("mime_type", "application/pdf"),
                    record.get("status", "needs_review"),
                    record.get("folder", ""),
                    record.get("suggested_folder", ""),
                    record.get("suggested_filename", ""),
                    float(record.get("confidence") or 0.0),
                    record.get("document_date", "") or "",
                    record.get("vendor", "") or "",
                    record.get("title", "") or "",
                    record.get("amount"),
                    record.get("currency", "USD") or "USD",
                    record.get("tax_year"),
                    tags_json,
                    record.get("summary", "") or "",
                    record.get("notes", "") or "",
                    record.get("extracted_text", "") or "",
                    record.get("ai_reasoning", "") or "",
                    record.get("error_message", "") or "",
                    record.get("scanned_at") or now,
                    now,
                ),
            )
            scan_id = cur.lastrowid
            row = conn.execute("SELECT * FROM scans WHERE id = ?", (scan_id,)).fetchone()
            return _row_to_dict(row)

    def update_scan(self, scan_id: int, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        allowed = {
            "drive_file_id",
            "drive_folder_id",
            "drive_web_url",
            "current_filename",
            "drive_path",
            "status",
            "folder",
            "suggested_folder",
            "suggested_filename",
            "confidence",
            "document_date",
            "vendor",
            "title",
            "amount",
            "currency",
            "tax_year",
            "tags",
            "summary",
            "notes",
            "extracted_text",
            "ai_reasoning",
            "error_message",
            "page_count",
            "file_size",
            "file_hash",
        }
        updates: List[str] = []
        params: List[Any] = []
        for k, v in fields.items():
            if k not in allowed:
                continue
            if k == "tags":
                v = json.dumps(v if isinstance(v, list) else [])
            updates.append(f"{k} = ?")
            params.append(v)

        if not updates:
            return self.get_scan(scan_id)

        updates.append("updated_at = ?")
        params.append(utc_now_iso())
        params.append(scan_id)

        with self._lock, self._connect() as conn:
            conn.execute(f"UPDATE scans SET {', '.join(updates)} WHERE id = ?", params)
            row = conn.execute("SELECT * FROM scans WHERE id = ?", (scan_id,)).fetchone()
            return _row_to_dict(row) if row else None

    def delete_scan(self, scan_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM scans WHERE id = ?", (scan_id,))
            return cur.rowcount > 0

    def list_scans(
        self,
        q: str = "",
        status: str = "",
        folder: str = "",
        tax_year: Optional[int] = None,
        sort: str = "scanned_desc",
        limit: int = 200,
        offset: int = 0,
    ) -> Tuple[List[Dict[str, Any]], int]:
        where_clauses: List[str] = []
        params: List[Any] = []

        if status and status != "all":
            where_clauses.append("s.status = ?")
            params.append(status)

        if folder and folder != "all":
            where_clauses.append("s.folder = ?")
            params.append(folder)

        if tax_year is not None:
            where_clauses.append("s.tax_year = ?")
            params.append(tax_year)

        sort_map = {
            "scanned_desc": "s.scanned_at DESC, s.id DESC",
            "scanned_asc": "s.scanned_at ASC, s.id ASC",
            "doc_date_desc": "CASE WHEN s.document_date = '' THEN 1 ELSE 0 END, s.document_date DESC, s.scanned_at DESC",
            "doc_date_asc": "CASE WHEN s.document_date = '' THEN 1 ELSE 0 END, s.document_date ASC, s.scanned_at DESC",
            "amount_desc": "CASE WHEN s.amount IS NULL THEN 1 ELSE 0 END, s.amount DESC, s.scanned_at DESC",
            "vendor_asc": "CASE WHEN s.vendor = '' THEN 1 ELSE 0 END, LOWER(s.vendor) ASC, s.scanned_at DESC",
            "confidence_asc": "s.confidence ASC, s.scanned_at DESC",
        }
        order_sql = sort_map.get(sort, sort_map["scanned_desc"])

        fts_query = _build_fts_query(q)
        raw_q = q.strip()

        with self._lock, self._connect() as conn:
            if fts_query:
                fts_where = list(where_clauses)
                fts_params = [fts_query] + list(params)
                where_sql = ("AND " + " AND ".join(fts_where)) if fts_where else ""

                count_row = conn.execute(
                    f"""
                    SELECT COUNT(*) AS cnt
                    FROM scans_fts
                    JOIN scans s ON s.id = scans_fts.rowid
                    WHERE scans_fts MATCH ?
                    {where_sql}
                    """,
                    fts_params,
                ).fetchone()
                total = int(count_row["cnt"]) if count_row else 0

                if total > 0:
                    rows = conn.execute(
                        f"""
                        SELECT
                            s.*,
                            snippet(scans_fts, 8, '<mark>', '</mark>', '…', 18) AS text_snippet,
                            bm25(scans_fts) AS rank
                        FROM scans_fts
                        JOIN scans s ON s.id = scans_fts.rowid
                        WHERE scans_fts MATCH ?
                        {where_sql}
                        ORDER BY rank ASC, {order_sql}
                        LIMIT ? OFFSET ?
                        """,
                        fts_params + [limit, offset],
                    ).fetchall()
                    return [_row_to_dict(r) for r in rows], total

            if raw_q:
                like = f"%{raw_q}%"
                where_clauses.append(
                    """(
                        s.current_filename LIKE ? OR s.original_filename LIKE ?
                        OR s.vendor LIKE ? OR s.title LIKE ? OR s.folder LIKE ?
                        OR s.tags LIKE ? OR s.summary LIKE ? OR s.notes LIKE ?
                        OR s.extracted_text LIKE ? OR CAST(s.amount AS TEXT) LIKE ?
                        OR CAST(s.tax_year AS TEXT) LIKE ? OR s.document_date LIKE ?
                    )"""
                )
                params.extend([like] * 12)

            where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

            count_row = conn.execute(
                f"SELECT COUNT(*) AS cnt FROM scans s {where_sql}",
                params,
            ).fetchone()
            total = int(count_row["cnt"]) if count_row else 0

            rows = conn.execute(
                f"""
                SELECT s.*, '' AS text_snippet
                FROM scans s
                {where_sql}
                ORDER BY {order_sql}
                LIMIT ? OFFSET ?
                """,
                params + [limit, offset],
            ).fetchall()
            return [_row_to_dict(r) for r in rows], total

    def get_stats(self) -> Dict[str, Any]:
        with self._lock, self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM scans").fetchone()[0]
            status_rows = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM scans GROUP BY status"
            ).fetchall()
            folder_rows = conn.execute(
                "SELECT folder, COUNT(*) AS cnt FROM scans WHERE folder != '' GROUP BY folder ORDER BY cnt DESC"
            ).fetchall()
            year_rows = conn.execute(
                "SELECT DISTINCT tax_year FROM scans WHERE tax_year IS NOT NULL ORDER BY tax_year DESC"
            ).fetchall()

            by_status = {r["status"]: r["cnt"] for r in status_rows}
            by_folder = {r["folder"]: r["cnt"] for r in folder_rows}
            tax_years = [int(r["tax_year"]) for r in year_rows]

            return {
                "total": int(total),
                "needs_review": int(by_status.get("needs_review", 0)),
                "filed": int(by_status.get("filed", 0)),
                "processing": int(by_status.get("processing", 0)),
                "error": int(by_status.get("error", 0)),
                "by_folder": by_folder,
                "tax_years": tax_years,
            }

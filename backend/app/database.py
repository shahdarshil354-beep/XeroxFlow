"""SQLite persistence layer for XeroxFlow (single-shop MVP, PostgreSQL-ready schema)."""
from __future__ import annotations

import json
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

from .auth import hash_password
from .config import (
    DB_PATH,
    DEFAULT_OWNER_PASSWORD,
    DEFAULT_OWNER_USERNAME,
    ensure_directories,
)
from .pricing import DEFAULT_PRICING

_DB_LOCK = threading.RLock()


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def today_local_date() -> str:
    return datetime.now().strftime("%Y-%m-%d")


DEFAULT_SETTINGS: Dict[str, Any] = {
    "shop_name": "Sharma Photocopy & Digital Prints",
    "shop_address": "Shop No. 12, Station Road, Near College Gate",
    "shop_phone": "+91 88490 19419",
    "shop_gstin": "",
    "whatsapp_mode": "simulation",          # "simulation" | "local_bridge" | "managed_hub" | "cloud_api"
    "bridge_connected": False,
    "bridge_last_seen_at": "",
    "hub_url": "http://127.0.0.1:8766",
    "hub_shop_code": "SHOP101",
    "hub_api_key": "",
    "hub_whatsapp_number": "918849019419",
    "hub_status": "not_configured",
    "hub_last_sync_at": "",
    "hub_last_error": "",
    "hub_poll_seconds": 3.0,
    "whatsapp_phone_number_id": "",
    "whatsapp_access_token": "",
    "whatsapp_verify_token": secrets.token_hex(12),
    "whatsapp_app_secret": "",
    "whatsapp_api_version": "v21.0",
    "default_printer": "Virtual Printer (XeroxFlow Simulator)",
    "default_bw_printer": "",
    "default_color_printer": "",
    "default_a3_printer": "",
    "queue_paused": False,
    "emergency_stop": False,
    "emergency_stop_reason": "",
    "strict_instruction_confirmation": True,
    "auto_default_paper_size": "A4",
    "retention_hours": 24,
    "simulate_print_seconds": 1.2,
    "simulate_printer_fail_next": False,
    "session_secret": secrets.token_hex(32),
    "require_default_password_change": True,
}


def get_connection() -> sqlite3.Connection:
    ensure_directories()
    conn = sqlite3.connect(str(DB_PATH), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=15000;")
    return conn


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    with _DB_LOCK:
        conn = get_connection()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def init_db() -> None:
    """Create tables and seed default owner account, settings, and pricing."""
    with db_session() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'owner',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS customers (
                phone TEXT PRIMARY KEY,
                display_name TEXT NOT NULL DEFAULT '',
                total_orders INTEGER NOT NULL DEFAULT 0,
                total_pages_printed INTEGER NOT NULL DEFAULT 0,
                total_spent REAL NOT NULL DEFAULT 0.0,
                last_seen_at TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_code TEXT UNIQUE NOT NULL,
                customer_phone TEXT NOT NULL,
                customer_name TEXT NOT NULL DEFAULT '',
                original_filename TEXT NOT NULL,
                stored_filename TEXT NOT NULL,
                file_ext TEXT NOT NULL,
                file_size_bytes INTEGER NOT NULL,
                file_sha256 TEXT NOT NULL,
                scan_status TEXT NOT NULL DEFAULT 'heuristic_only',
                scan_warnings_json TEXT NOT NULL DEFAULT '[]',
                page_count INTEGER NOT NULL DEFAULT 0,
                preview_count INTEGER NOT NULL DEFAULT 0,
                raw_instructions TEXT NOT NULL DEFAULT '',
                copies INTEGER,
                color_mode TEXT,
                duplex_mode TEXT,
                paper_size TEXT DEFAULT 'A4',
                page_range TEXT DEFAULT 'all',
                "collate" INTEGER NOT NULL DEFAULT 1,
                binding INTEGER NOT NULL DEFAULT 0,
                staple INTEGER NOT NULL DEFAULT 0,
                missing_fields_json TEXT NOT NULL DEFAULT '[]',
                settings_confirmed INTEGER NOT NULL DEFAULT 0,
                settings_hash TEXT NOT NULL DEFAULT '',
                confirmed_settings_hash TEXT NOT NULL DEFAULT '',
                variant_count INTEGER NOT NULL DEFAULT 1,
                selected_pages INTEGER NOT NULL DEFAULT 0,
                sheets_per_copy INTEGER NOT NULL DEFAULT 0,
                total_sheets INTEGER NOT NULL DEFAULT 0,
                total_impressions INTEGER NOT NULL DEFAULT 0,
                rate_per_sheet REAL NOT NULL DEFAULT 0.0,
                subtotal REAL NOT NULL DEFAULT 0.0,
                discount REAL NOT NULL DEFAULT 0.0,
                gst_amount REAL NOT NULL DEFAULT 0.0,
                estimated_cost REAL NOT NULL DEFAULT 0.0,
                payment_status TEXT NOT NULL DEFAULT 'unpaid',
                payment_method TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'Document Received',
                printer_name TEXT NOT NULL DEFAULT '',
                print_attempts INTEGER NOT NULL DEFAULT 0,
                start_command_received INTEGER NOT NULL DEFAULT 0,
                start_message_id TEXT,
                started_at TEXT,
                completed_at TEXT,
                error_message TEXT NOT NULL DEFAULT '',
                approved_by TEXT NOT NULL DEFAULT '',
                print_artifact_path TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (customer_phone) REFERENCES customers(phone)
            );

            CREATE INDEX IF NOT EXISTS idx_jobs_customer_status ON jobs(customer_phone, status);
            CREATE INDEX IF NOT EXISTS idx_jobs_created_at ON jobs(created_at);

            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                external_message_id TEXT UNIQUE,
                customer_phone TEXT NOT NULL,
                customer_name TEXT NOT NULL DEFAULT '',
                direction TEXT NOT NULL,        -- 'inbound' | 'outbound'
                message_type TEXT NOT NULL,     -- 'text' | 'document' | 'image' | 'system'
                body TEXT NOT NULL DEFAULT '',
                attachment_name TEXT NOT NULL DEFAULT '',
                related_job_id INTEGER,
                source TEXT NOT NULL DEFAULT 'simulation', -- 'simulation' | 'cloud_api'
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_messages_customer ON messages(customer_phone, id);

            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER,
                job_code TEXT,
                actor TEXT NOT NULL,
                event_type TEXT NOT NULL,
                details TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_audit_job ON audit_logs(job_id, id);

            CREATE TABLE IF NOT EXISTS job_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER NOT NULL,
                item_index INTEGER NOT NULL DEFAULT 1,
                item_code TEXT NOT NULL,
                label TEXT NOT NULL DEFAULT '',
                copies INTEGER NOT NULL DEFAULT 1,
                color_mode TEXT,
                duplex_mode TEXT,
                paper_size TEXT NOT NULL DEFAULT 'A4',
                page_range TEXT NOT NULL DEFAULT 'all',
                "collate" INTEGER NOT NULL DEFAULT 1,
                binding INTEGER NOT NULL DEFAULT 0,
                staple INTEGER NOT NULL DEFAULT 0,
                printer_name TEXT NOT NULL DEFAULT '',
                selected_pages INTEGER NOT NULL DEFAULT 0,
                sheets_per_copy INTEGER NOT NULL DEFAULT 0,
                total_sheets INTEGER NOT NULL DEFAULT 0,
                total_impressions INTEGER NOT NULL DEFAULT 0,
                rate_per_sheet REAL NOT NULL DEFAULT 0.0,
                subtotal REAL NOT NULL DEFAULT 0.0,
                status TEXT NOT NULL DEFAULT 'Pending',
                print_attempts INTEGER NOT NULL DEFAULT 0,
                started_at TEXT,
                completed_at TEXT,
                error_message TEXT NOT NULL DEFAULT '',
                print_artifact_path TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_job_items_job ON job_items(job_id, item_index);
            """
        )

        # Safe forward migration for existing DBs created before multi-variant support
        existing_cols = {
            r["name"] for r in conn.execute("PRAGMA table_info(jobs)").fetchall()
        }
        if "confirmed_settings_hash" not in existing_cols:
            conn.execute("ALTER TABLE jobs ADD COLUMN confirmed_settings_hash TEXT NOT NULL DEFAULT ''")
        if "variant_count" not in existing_cols:
            conn.execute("ALTER TABLE jobs ADD COLUMN variant_count INTEGER NOT NULL DEFAULT 1")

        # Backfill a mirrored job_items row for any legacy job lacking items
        legacy_rows = conn.execute(
            """
            SELECT j.* FROM jobs j
            LEFT JOIN job_items ji ON ji.job_id = j.id
            WHERE ji.id IS NULL
            """
        ).fetchall()
        backfill_now = utc_now_iso()
        for r in legacy_rows:
            item_status = "Pending"
            if r["status"] in ("Printing", "Completed", "Failed", "Cancelled"):
                item_status = r["status"]
            conn.execute(
                """
                INSERT INTO job_items (
                    job_id, item_index, item_code, label, copies, color_mode, duplex_mode,
                    paper_size, page_range, "collate", binding, staple, printer_name,
                    selected_pages, sheets_per_copy, total_sheets, total_impressions,
                    rate_per_sheet, subtotal, status, print_attempts, started_at,
                    completed_at, error_message, print_artifact_path, created_at, updated_at
                ) VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    r["id"],
                    f"{r['job_code']}-A",
                    "Main Set",
                    int(r["copies"] or 1),
                    r["color_mode"],
                    r["duplex_mode"],
                    r["paper_size"] or "A4",
                    r["page_range"] or "all",
                    int(r["collate"] if r["collate"] is not None else 1),
                    int(r["binding"] or 0),
                    int(r["staple"] or 0),
                    r["printer_name"] or "",
                    int(r["selected_pages"] or 0),
                    int(r["sheets_per_copy"] or 0),
                    int(r["total_sheets"] or 0),
                    int(r["total_impressions"] or 0),
                    float(r["rate_per_sheet"] or 0.0),
                    float(r["subtotal"] or 0.0),
                    item_status,
                    int(r["print_attempts"] or 0),
                    r["started_at"],
                    r["completed_at"],
                    r["error_message"] or "",
                    r["print_artifact_path"] or "",
                    r["created_at"] or backfill_now,
                    r["updated_at"] or backfill_now,
                ),
            )

        # Seed default owner user
        row = conn.execute("SELECT id FROM users WHERE username = ?", (DEFAULT_OWNER_USERNAME,)).fetchone()
        if not row:
            now = utc_now_iso()
            conn.execute(
                "INSERT INTO users (username, password_hash, role, created_at, updated_at) VALUES (?, ?, 'owner', ?, ?)",
                (DEFAULT_OWNER_USERNAME, hash_password(DEFAULT_OWNER_PASSWORD), now, now),
            )

        # Seed default settings
        now = utc_now_iso()
        for key, value in DEFAULT_SETTINGS.items():
            existing = conn.execute("SELECT key FROM settings WHERE key = ?", (key,)).fetchone()
            if not existing:
                conn.execute(
                    "INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                    (key, json.dumps(value), now),
                )

        # Seed default pricing
        existing_pricing = conn.execute("SELECT key FROM settings WHERE key = 'pricing'").fetchone()
        if not existing_pricing:
            conn.execute(
                "INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                ("pricing", json.dumps(DEFAULT_PRICING), now),
            )


def get_setting(key: str, default: Any = None) -> Any:
    with db_session() as conn:
        row = conn.execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
        if not row:
            return default
        try:
            return json.loads(row["value_json"])
        except Exception:
            return default


def set_setting(key: str, value: Any) -> None:
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
            """,
            (key, json.dumps(value), utc_now_iso()),
        )


def get_all_settings() -> Dict[str, Any]:
    with db_session() as conn:
        rows = conn.execute("SELECT key, value_json FROM settings").fetchall()
        out = dict(DEFAULT_SETTINGS)
        for row in rows:
            try:
                out[row["key"]] = json.loads(row["value_json"])
            except Exception:
                pass
        return out


def get_pricing() -> Dict[str, Any]:
    data = get_setting("pricing", DEFAULT_PRICING)
    merged = dict(DEFAULT_PRICING)
    if isinstance(data, dict):
        merged.update(data)
    return merged


def upsert_customer(phone: str, display_name: str = "") -> Dict[str, Any]:
    now = utc_now_iso()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM customers WHERE phone = ?", (phone,)).fetchone()
        if row:
            new_name = display_name.strip() or row["display_name"] or f"+{phone}"
            conn.execute(
                "UPDATE customers SET display_name = ?, last_seen_at = ? WHERE phone = ?",
                (new_name, now, phone),
            )
        else:
            new_name = display_name.strip() or f"+{phone}"
            conn.execute(
                "INSERT INTO customers (phone, display_name, last_seen_at, created_at) VALUES (?, ?, ?, ?)",
                (phone, new_name, now, now),
            )
        row = conn.execute("SELECT * FROM customers WHERE phone = ?", (phone,)).fetchone()
        return dict(row)


def log_audit(
    actor: str,
    event_type: str,
    details: str,
    job_id: Optional[int] = None,
    job_code: Optional[str] = None,
) -> None:
    with db_session() as conn:
        conn.execute(
            "INSERT INTO audit_logs (job_id, job_code, actor, event_type, details, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (job_id, job_code, actor, event_type, details, utc_now_iso()),
        )


def serialize_job_item(row: sqlite3.Row | dict, settings: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    d = dict(row)
    for bool_field in ("collate", "binding", "staple"):
        d[bool_field] = bool(d.get(bool_field, 0))
    explicit = str(d.get("printer_name") or "").strip()
    d["printer_override"] = explicit
    if not explicit and settings is not None:
        size = str(d.get("paper_size") or "A4").upper()
        color = str(d.get("color_mode") or "bw").lower()
        fallback = str(settings.get("default_printer") or "Virtual Printer (XeroxFlow Simulator)").strip()
        if size == "A3" and str(settings.get("default_a3_printer") or "").strip():
            d["printer_name"] = str(settings["default_a3_printer"]).strip()
        elif color in {"color", "colour"} and str(settings.get("default_color_printer") or "").strip():
            d["printer_name"] = str(settings["default_color_printer"]).strip()
        elif color not in {"color", "colour"} and str(settings.get("default_bw_printer") or "").strip():
            d["printer_name"] = str(settings["default_bw_printer"]).strip()
        else:
            d["printer_name"] = fallback
    return d


def fetch_job_items(conn: sqlite3.Connection, job_id: int) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM job_items WHERE job_id = ? ORDER BY item_index ASC, id ASC",
        (job_id,),
    ).fetchall()
    # Fetch settings on the same connection to avoid nested connection overhead
    s_rows = conn.execute("SELECT key, value_json FROM settings WHERE key IN ('default_printer','default_bw_printer','default_color_printer','default_a3_printer')").fetchall()
    s_map: Dict[str, Any] = {}
    for sr in s_rows:
        try:
            s_map[sr["key"]] = json.loads(sr["value_json"])
        except Exception:
            pass
    return [serialize_job_item(r, settings=s_map) for r in rows]


def serialize_job(row: sqlite3.Row | dict, items: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    d = dict(row)
    for json_field, target_field in (
        ("scan_warnings_json", "scan_warnings"),
        ("missing_fields_json", "missing_fields"),
    ):
        raw = d.pop(json_field, "[]")
        try:
            d[target_field] = json.loads(raw) if raw else []
        except Exception:
            d[target_field] = []
    for bool_field in ("collate", "binding", "staple", "settings_confirmed", "start_command_received"):
        d[bool_field] = bool(d.get(bool_field, 0))
    d["variant_count"] = int(d.get("variant_count") or 1)
    if items is not None:
        d["items"] = items
        d["variant_count"] = max(1, len(items)) if items else 1
    return d


def serialize_job_with_items(conn: sqlite3.Connection, row: sqlite3.Row | dict) -> Dict[str, Any]:
    items = fetch_job_items(conn, int(row["id"]))
    return serialize_job(row, items=items)


def serialize_jobs_with_items(conn: sqlite3.Connection, rows: List[sqlite3.Row]) -> List[Dict[str, Any]]:
    if not rows:
        return []
    ids = [int(r["id"]) for r in rows]
    placeholders = ",".join("?" for _ in ids)
    item_rows = conn.execute(
        f"SELECT * FROM job_items WHERE job_id IN ({placeholders}) ORDER BY job_id ASC, item_index ASC, id ASC",
        ids,
    ).fetchall()
    grouped: Dict[int, List[Dict[str, Any]]] = {}
    s_rows = conn.execute("SELECT key, value_json FROM settings WHERE key IN ('default_printer','default_bw_printer','default_color_printer','default_a3_printer')").fetchall()
    s_map: Dict[str, Any] = {}
    for sr in s_rows:
        try:
            s_map[sr["key"]] = json.loads(sr["value_json"])
        except Exception:
            pass
    for ir in item_rows:
        grouped.setdefault(int(ir["job_id"]), []).append(serialize_job_item(ir, settings=s_map))
    return [serialize_job(r, items=grouped.get(int(r["id"]), [])) for r in rows]


def next_job_code(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT COALESCE(MAX(id), 0) AS max_id FROM jobs").fetchone()
    next_num = 1001 + int(row["max_id"])
    return f"XF-{next_num}"

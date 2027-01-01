"""SQLite storage for XeroxFlow Central Managed WhatsApp Relay Hub."""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("XF_HUB_DATA_DIR", str(BASE_DIR / "data")))
MEDIA_DIR = DATA_DIR / "relay_media"
DB_PATH = Path(os.getenv("XF_HUB_DB_PATH", str(DATA_DIR / "hub.db")))

_LOCK = threading.RLock()


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def hash_api_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def verify_api_key(provided: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_api_key(provided or ""), stored_hash or "")


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    with _LOCK:
        ensure_dirs()
        conn = sqlite3.connect(str(DB_PATH), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def init_hub_db() -> None:
    with db_session() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS shops (
                shop_code TEXT PRIMARY KEY,
                shop_name TEXT NOT NULL,
                owner_phone TEXT NOT NULL DEFAULT '',
                api_key_hash TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1,
                last_seen_at TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS customer_routes (
                customer_phone TEXT PRIMARY KEY,
                shop_code TEXT NOT NULL,
                customer_name TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                FOREIGN KEY (shop_code) REFERENCES shops(shop_code)
            );

            CREATE TABLE IF NOT EXISTS relay_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                shop_code TEXT NOT NULL,
                external_message_id TEXT UNIQUE,
                customer_phone TEXT NOT NULL,
                customer_name TEXT NOT NULL DEFAULT '',
                event_type TEXT NOT NULL,          -- 'text' | 'document' | 'image'
                text_body TEXT NOT NULL DEFAULT '',
                filename TEXT NOT NULL DEFAULT '',
                mime_type TEXT NOT NULL DEFAULT '',
                media_path TEXT NOT NULL DEFAULT '',
                delivered INTEGER NOT NULL DEFAULT 0,
                delivered_at TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (shop_code) REFERENCES shops(shop_code)
            );

            CREATE INDEX IF NOT EXISTS idx_relay_shop_pending ON relay_events(shop_code, delivered, id);

            CREATE TABLE IF NOT EXISTS outbound_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                shop_code TEXT NOT NULL,
                to_phone TEXT NOT NULL,
                body TEXT NOT NULL,
                mode TEXT NOT NULL,                -- 'cloud_api' | 'simulation'
                status TEXT NOT NULL,
                info TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            """
        )

        # Seed one default demo shop so first local test works out of the box
        existing = conn.execute("SELECT shop_code FROM shops WHERE shop_code = 'SHOP101'").fetchone()
        if not existing:
            demo_key = os.getenv("XF_DEMO_SHOP_KEY", "xf-demo-key-shop101")
            conn.execute(
                """
                INSERT INTO shops (shop_code, shop_name, owner_phone, api_key_hash, active, created_at)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                ("SHOP101", "Demo Photocopy Shop (SHOP101)", "+918849019419", hash_api_key(demo_key), utc_now_iso()),
            )


def generate_shop_code(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT COUNT(*) AS c FROM shops").fetchone()
    n = 101 + int(row["c"])
    while conn.execute("SELECT 1 FROM shops WHERE shop_code = ?", (f"SHOP{n}",)).fetchone():
        n += 1
    return f"SHOP{n}"


def generate_api_key() -> str:
    return f"xfk_{secrets.token_urlsafe(24)}"


def get_shop_by_code(code: str) -> Optional[dict]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM shops WHERE UPPER(shop_code) = ?", (code.strip().upper(),)).fetchone()
        return dict(row) if row else None

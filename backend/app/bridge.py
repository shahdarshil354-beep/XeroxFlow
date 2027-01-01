"""Local WhatsApp Linked-Devices QR Bridge support (loopback + shared secret)."""
from __future__ import annotations

import hmac
import secrets
from pathlib import Path
from typing import List

from .config import DATA_DIR, ensure_directories
from .database import db_session, utc_now_iso

BRIDGE_SECRET_PATH: Path = DATA_DIR / "bridge_secret.txt"


def ensure_bridge_table_and_secret() -> str:
    """Create bridge_outbox table and persist a local shared secret for wa_bridge/bridge.js."""
    ensure_directories()
    with db_session() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS bridge_outbox (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                to_phone TEXT NOT NULL,
                body TEXT NOT NULL,
                sent INTEGER NOT NULL DEFAULT 0,
                sent_at TEXT,
                created_at TEXT NOT NULL
            )
            """
        )

    if BRIDGE_SECRET_PATH.exists():
        existing = BRIDGE_SECRET_PATH.read_text(encoding="utf-8").strip()
        if len(existing) >= 24:
            return existing

    secret = secrets.token_urlsafe(32)
    BRIDGE_SECRET_PATH.write_text(secret, encoding="utf-8")
    return secret


def verify_bridge_secret(provided: str) -> bool:
    if not provided or not BRIDGE_SECRET_PATH.exists():
        return False
    expected = BRIDGE_SECRET_PATH.read_text(encoding="utf-8").strip()
    return bool(expected) and hmac.compare_digest(provided.strip(), expected)


def queue_bridge_outbound(to_phone: str, body: str) -> int:
    with db_session() as conn:
        cur = conn.execute(
            "INSERT INTO bridge_outbox (to_phone, body, sent, created_at) VALUES (?, ?, 0, ?)",
            (to_phone, body, utc_now_iso()),
        )
        return int(cur.lastrowid)


def fetch_pending_bridge_outbox(limit: int = 20) -> List[dict]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT id, to_phone, body, created_at FROM bridge_outbox WHERE sent = 0 ORDER BY id ASC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def ack_bridge_outbox(ids: List[int]) -> int:
    if not ids:
        return 0
    now = utc_now_iso()
    with db_session() as conn:
        count = 0
        for mid in ids:
            cur = conn.execute(
                "UPDATE bridge_outbox SET sent = 1, sent_at = ? WHERE id = ? AND sent = 0",
                (now, int(mid)),
            )
            count += cur.rowcount
        return count

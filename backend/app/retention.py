"""Temporary customer document cleanup according to configurable retention rules."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import PREVIEW_DIR, UPLOAD_DIR
from .database import db_session, get_setting, log_audit


def cleanup_expired_files() -> dict:
    """Delete uploaded files & previews for completed/cancelled/failed jobs older than retention_hours."""
    hours = int(get_setting("retention_hours", 24) or 24)
    if hours <= 0:
        return {"deleted_uploads": 0, "deleted_previews": 0, "retention_hours": hours}

    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    deleted_uploads = 0
    deleted_previews = 0

    with db_session() as conn:
        rows = conn.execute(
            "SELECT id, job_code, stored_filename, preview_count, status, updated_at FROM jobs WHERE status IN ('Completed', 'Cancelled', 'Failed')"
        ).fetchall()
        for row in rows:
            try:
                updated = datetime.fromisoformat(row["updated_at"].replace("Z", "+00:00"))
            except Exception:
                continue
            if updated > cutoff:
                continue

            up_path = UPLOAD_DIR / row["stored_filename"]
            if up_path.exists():
                try:
                    up_path.unlink()
                    deleted_uploads += 1
                except Exception:
                    pass

            for idx in range(1, max(int(row["preview_count"] or 0), 5) + 1):
                pv_path = PREVIEW_DIR / f"{row['job_code']}_p{idx}.png"
                if pv_path.exists():
                    try:
                        pv_path.unlink()
                        deleted_previews += 1
                    except Exception:
                        pass

    if deleted_uploads or deleted_previews:
        log_audit(
            "system",
            "retention_cleanup",
            f"Cleaned {deleted_uploads} expired uploads and {deleted_previews} previews (>{hours}h).",
        )

    return {
        "deleted_uploads": deleted_uploads,
        "deleted_previews": deleted_previews,
        "retention_hours": hours,
    }

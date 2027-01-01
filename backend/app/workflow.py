"""Core XeroxFlow print workflow orchestrator & owner-controlled safety state machine.

Enforces ALL printing safety rules AND supports multi-variant jobs (`job_items`)
such as "1 copy B&W and 1 copy colour" or "page 1 colour, rest B&W":
1. Receiving a PDF/file never triggers printing.
2. Receiving print instructions never triggers printing.
3. Printing starts ONLY when the shop owner reviews and clicks Start Print.
   Customer START only confirms the quote and marks the order ready for owner review.
4. Customer confirmation binds to the exact job & confirmed settings hash across ALL variants.
5. Multiple pending jobs -> bot lists numbered jobs and asks which one to confirm.
6. Missing or ambiguous copies/color/duplex -> bot asks for clarification first.
7. CANCEL permanently stops a pending job so future START cannot revive it.
8. Duplicate START messages / message IDs never create duplicate print jobs.
9. Master Emergency Stop immediately blocks all printing (including owner Start Print).
10. Incomplete, invalid, corrupted, or password-protected documents are never printed.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Coroutine, Dict, List, Optional, Tuple

from .config import UPLOAD_DIR
from .database import (
    db_session,
    fetch_job_items,
    get_all_settings,
    get_pricing,
    get_setting,
    log_audit,
    next_job_code,
    serialize_job,
    serialize_job_with_items,
    set_setting,
    upsert_customer,
    utc_now_iso,
)
from .parser import ParsedCommand, parse_message
from .pdf_processor import analyze_and_preview_document
from .pricing import calculate_items_estimate, expand_page_range
from .printer import print_job_document, resolve_printer_for_item
from .security import (
    normalize_phone,
    run_optional_antivirus_scan,
    sanitize_filename,
    store_customer_file,
    validate_and_scan_upload,
)
from .whatsapp import send_whatsapp_text

PENDING_STATUSES = ("New Request", "Document Received", "Waiting for START", "Ready to Print")

_PRINT_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="xf-printer")
_START_LOCK = threading.Lock()
_BROADCAST_CALLBACK: Optional[Callable[[dict], Coroutine[Any, Any, None]]] = None


def register_broadcaster(cb: Callable[[dict], Coroutine[Any, Any, None]]) -> None:
    global _BROADCAST_CALLBACK
    _BROADCAST_CALLBACK = cb


async def emit_event(event: str, payload: Optional[dict] = None) -> None:
    if _BROADCAST_CALLBACK is not None:
        try:
            await _BROADCAST_CALLBACK({"event": event, "payload": payload or {}, "ts": utc_now_iso()})
        except Exception:
            pass


def _item_suffix(idx: int) -> str:
    """Convert 1-based index into A, B, ..., Z, 27..."""
    if 1 <= idx <= 26:
        return chr(64 + idx)
    return str(idx)


def _auto_item_label(item: dict, idx: int) -> str:
    existing = str(item.get("label") or "").strip()
    if existing:
        return existing
    c_mode = item.get("color_mode")
    c_lbl = "Colour" if c_mode == "color" else ("B&W" if c_mode == "bw" else f"Set {idx}")
    pr = str(item.get("page_range") or "all").strip()
    if pr and pr.lower() != "all":
        return f"{c_lbl} (p.{pr})"
    return f"{c_lbl} Set"


def _compute_settings_hash(job: dict, items: Optional[List[dict]] = None) -> str:
    item_list = items if items is not None else (job.get("items") or [])
    normalized_items = [
        {
            "copies": int(it.get("copies") or 0),
            "color_mode": it.get("color_mode"),
            "duplex_mode": it.get("duplex_mode"),
            "paper_size": it.get("paper_size"),
            "page_range": it.get("page_range") or "all",
            "collate": bool(it.get("collate", True)),
            "binding": bool(it.get("binding", False)),
            "staple": bool(it.get("staple", False)),
        }
        for it in item_list
    ]
    data = {
        "job_code": job.get("job_code"),
        "file_sha256": job.get("file_sha256"),
        "page_count": job.get("page_count"),
        "items": normalized_items,
    }
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _format_item_line(item: dict, total_pages: int) -> str:
    color_label = "Colour" if item.get("color_mode") == "color" else "Black & White"
    duplex_label = "Double-sided" if item.get("duplex_mode") == "double" else "Single-sided"
    copies = int(item.get("copies") or 1)
    size = item.get("paper_size") or "A4"
    pr = item.get("page_range") or "all"
    page_note = f"pages {pr}" if pr != "all" else f"all {total_pages} pages"
    extras = []
    if item.get("binding"):
        extras.append("Spiral binding")
    if item.get("staple"):
        extras.append("Stapled")
    extras_text = f", {', '.join(extras)}" if extras else ""
    sub = float(item.get("subtotal") or 0)
    return (
        f"{copies} {'copy' if copies == 1 else 'copies'}, {size}, {color_label}, "
        f"{duplex_label}, {page_note}{extras_text} (₹{sub:.2f}, {item.get('total_sheets', 0)} sheets)"
    )


def _format_job_summary(job: dict) -> str:
    items = job.get("items") or []
    cost = float(job.get("estimated_cost") or 0)
    total_sheets = int(job.get("total_sheets") or 0)
    if len(items) > 1:
        lines = [f"{len(items)} print sets (Est. ₹{cost:.2f}, {total_sheets} sheets total):"]
        for i, it in enumerate(items, start=1):
            lines.append(f"  • Set {i}: {_format_item_line(it, int(job.get('page_count') or 0))}")
        return "\n".join(lines)

    single = items[0] if items else job
    color_label = "Colour" if single.get("color_mode") == "color" else "Black & White"
    duplex_label = "Double-sided" if single.get("duplex_mode") == "double" else "Single-sided"
    copies = int(single.get("copies") or 0)
    size = single.get("paper_size") or "A4"
    pr = single.get("page_range") or "all"
    page_note = f"pages {pr}" if pr != "all" else f"all {job.get('page_count', 0)} pages"
    extras = []
    if single.get("binding"):
        extras.append("Spiral binding")
    if single.get("staple"):
        extras.append("Stapled")
    extras_text = f", {', '.join(extras)}" if extras else ""
    return (
        f"{copies} {'copy' if copies == 1 else 'copies'}, {size}, {color_label}, "
        f"{duplex_label}, {page_note}{extras_text} (Est. ₹{cost:.2f}, {total_sheets} sheets)"
    )


def _compute_missing_fields(job: dict, items: List[dict], strict_mode: bool) -> List[str]:
    missing_set: List[str] = []
    if not items:
        if job.get("copies") is None or int(job.get("copies") or 0) < 1:
            missing_set.append("copies")
        if strict_mode:
            if not job.get("color_mode"):
                missing_set.append("color/B&W")
            if not job.get("duplex_mode"):
                missing_set.append("single/double-sided")
        return missing_set

    for it in items:
        if it.get("copies") is None or int(it.get("copies") or 0) < 1:
            if "copies" not in missing_set:
                missing_set.append("copies")
        if strict_mode:
            if not it.get("color_mode") and "color/B&W" not in missing_set:
                missing_set.append("color/B&W")
            if not it.get("duplex_mode") and "single/double-sided" not in missing_set:
                missing_set.append("single/double-sided")
    return missing_set


def _ensure_single_mirrored_item(conn, job: dict) -> List[dict]:
    """Guarantee every job has at least one job_items row synchronized with legacy columns."""
    items = fetch_job_items(conn, int(job["id"]))
    if items:
        return items
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO job_items (
            job_id, item_index, item_code, label, copies, color_mode, duplex_mode,
            paper_size, page_range, "collate", binding, staple, printer_name,
            status, created_at, updated_at
        ) VALUES (?, 1, ?, 'Main Set', ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending', ?, ?)
        """,
        (
            job["id"],
            f"{job['job_code']}-A",
            int(job["copies"]) if job.get("copies") is not None else 0,
            job.get("color_mode"),
            job.get("duplex_mode"),
            job.get("paper_size") or "A4",
            job.get("page_range") or "all",
            1 if job.get("collate", True) else 0,
            1 if job.get("binding", False) else 0,
            1 if job.get("staple", False) else 0,
            job.get("printer_name") or "",
            now,
            now,
        ),
    )
    return fetch_job_items(conn, int(job["id"]))


def _sync_single_item_from_job(conn, job: dict) -> None:
    """When updating legacy flat fields on a 1-item job, keep its mirrored item row in sync."""
    items = _ensure_single_mirrored_item(conn, job)
    if len(items) != 1:
        return
    it = items[0]
    conn.execute(
        """
        UPDATE job_items SET
            copies = ?,
            color_mode = ?,
            duplex_mode = ?,
            paper_size = ?,
            page_range = ?,
            "collate" = ?,
            binding = ?,
            staple = ?,
            printer_name = ?,
            label = ?,
            updated_at = ?
        WHERE id = ?
        """,
        (
            int(job["copies"]) if job.get("copies") is not None else 0,
            job.get("color_mode"),
            job.get("duplex_mode"),
            job.get("paper_size") or "A4",
            job.get("page_range") or "all",
            1 if job.get("collate", True) else 0,
            1 if job.get("binding", False) else 0,
            1 if job.get("staple", False) else 0,
            job.get("printer_name") or it.get("printer_name") or "",
            _auto_item_label(job, 1),
            utc_now_iso(),
            it["id"],
        ),
    )


def _mark_quote_confirmed(job_id: int, settings_hash: str) -> None:
    """Record the exact settings_hash shown to the customer so START verifies against it (Rule 4)."""
    if not settings_hash:
        return
    with db_session() as conn:
        conn.execute(
            "UPDATE jobs SET confirmed_settings_hash = ?, updated_at = ? WHERE id = ?",
            (settings_hash, utc_now_iso(), job_id),
        )


def _recalculate_job(conn, job_id: int) -> dict:
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    job = serialize_job(row)
    items = _ensure_single_mirrored_item(conn, job)
    pricing = get_pricing()
    strict_mode = bool(get_setting("strict_instruction_confirmation", True))
    settings = get_all_settings()

    missing = _compute_missing_fields(job, items, strict_mode)
    page_count = int(job.get("page_count") or 0)
    now = utc_now_iso()

    if page_count > 0:
        est = calculate_items_estimate(total_pages=page_count, items=items, pricing=pricing)
        for idx, (it, item_est) in enumerate(zip(items, est["items"]), start=1):
            conn.execute(
                """
                UPDATE job_items SET
                    selected_pages = ?,
                    sheets_per_copy = ?,
                    total_sheets = ?,
                    total_impressions = ?,
                    rate_per_sheet = ?,
                    subtotal = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    item_est["selected_pages"],
                    item_est["sheets_per_copy"],
                    item_est["total_sheets"],
                    item_est["total_impressions"],
                    item_est["rate_per_sheet"],
                    item_est["subtotal"],
                    now,
                    it["id"],
                ),
            )
    else:
        est = {
            "selected_pages": 0, "sheets_per_copy": 0, "total_sheets": 0,
            "total_impressions": 0, "rate_per_sheet": 0.0, "subtotal": 0.0,
            "discount": 0.0, "gst_amount": 0.0, "total_amount": 0.0,
        }

    # Build fresh items list with dynamic printer routing
    items = fetch_job_items(conn, job_id)
    confirmed = len(missing) == 0 and page_count > 0
    new_status = job["status"]
    if new_status in ("New Request", "Document Received", "Waiting for START"):
        new_status = "Waiting for START" if confirmed else "Document Received"

    s_hash = _compute_settings_hash(job, items) if confirmed else ""
    # Invalidate previously confirmed customer hash if owner/parser changed any setting
    prev_confirmed = job.get("confirmed_settings_hash") or ""
    if prev_confirmed and prev_confirmed != s_hash:
        prev_confirmed = ""

    # Mirror summary columns back to parent jobs row for backward-compatible tables/queries
    first_item = items[0] if items else {}
    total_copies = sum(max(0, int(it.get("copies") or 0)) for it in items) or None
    summary_color = first_item.get("color_mode")
    if len({it.get("color_mode") for it in items if it.get("color_mode")}) > 1:
        summary_color = "mixed"
    summary_duplex = first_item.get("duplex_mode")
    if len({it.get("duplex_mode") for it in items if it.get("duplex_mode")}) > 1:
        summary_duplex = "mixed"
    summary_size = first_item.get("paper_size") or job.get("paper_size") or "A4"
    summary_range = first_item.get("page_range") or "all"
    if len(items) > 1:
        summary_range = "mixed"

    conn.execute(
        """
        UPDATE jobs SET
            copies = ?,
            color_mode = ?,
            duplex_mode = ?,
            paper_size = ?,
            page_range = ?,
            variant_count = ?,
            missing_fields_json = ?,
            settings_confirmed = ?,
            settings_hash = ?,
            confirmed_settings_hash = ?,
            selected_pages = ?,
            sheets_per_copy = ?,
            total_sheets = ?,
            total_impressions = ?,
            rate_per_sheet = ?,
            subtotal = ?,
            discount = ?,
            gst_amount = ?,
            estimated_cost = ?,
            status = ?,
            updated_at = ?
        WHERE id = ?
        """,
        (
            total_copies,
            summary_color,
            summary_duplex,
            summary_size,
            summary_range,
            max(1, len(items)),
            json.dumps(missing),
            1 if confirmed else 0,
            s_hash,
            prev_confirmed,
            est["selected_pages"],
            est["sheets_per_copy"],
            est["total_sheets"],
            est["total_impressions"],
            est["rate_per_sheet"],
            est["subtotal"],
            est["discount"],
            est["gst_amount"],
            est["total_amount"],
            new_status,
            now,
            job_id,
        ),
    )
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return serialize_job_with_items(conn, row)


def _record_message(
    phone: str,
    name: str,
    direction: str,
    message_type: str,
    body: str,
    source: str,
    attachment_name: str = "",
    related_job_id: Optional[int] = None,
    external_message_id: Optional[str] = None,
) -> Optional[int]:
    with db_session() as conn:
        if external_message_id:
            dup = conn.execute(
                "SELECT id FROM messages WHERE external_message_id = ?", (external_message_id,)
            ).fetchone()
            if dup:
                return None  # Duplicate webhook delivery — ignore idempotently
        cur = conn.execute(
            """
            INSERT INTO messages (
                external_message_id, customer_phone, customer_name, direction,
                message_type, body, attachment_name, related_job_id, source, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                external_message_id, phone, name, direction, message_type,
                body, attachment_name, related_job_id, source, utc_now_iso(),
            ),
        )
        return int(cur.lastrowid)


async def _reply_to_customer(phone: str, name: str, text: str, related_job_id: Optional[int] = None) -> dict:
    ok, src, info = await send_whatsapp_text(phone, text)
    msg_id = _record_message(
        phone=phone,
        name=name,
        direction="outbound",
        message_type="text",
        body=text,
        source=src,
        related_job_id=related_job_id,
    )
    await emit_event("message", {"customer_phone": phone, "direction": "outbound", "message_id": msg_id, "ok": ok})
    return {"ok": ok, "source": src, "info": info, "body": text}


def _get_pending_jobs(phone: str) -> List[dict]:
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT * FROM jobs
            WHERE customer_phone = ? AND status IN ('New Request', 'Document Received', 'Waiting for START', 'Ready to Print')
            ORDER BY id ASC
            """,
            (phone,),
        ).fetchall()
        return [serialize_job_with_items(conn, r) for r in rows]


def _format_rate_card() -> str:
    p = get_pricing()
    return (
        "XeroxFlow Quick Help:\n"
        "1. Send your PDF or image document.\n"
        "2. Send instructions — examples:\n"
        "   • '5 copies, B&W, double side, A4'\n"
        "   • '1 copy B&W and 1 copy colour, single side'\n"
        "   • 'Page 1 colour, rest B&W, 1 copy, single side'\n"
        "3. Reply START to confirm your order. Our shop operator will inspect it and start printing.\n"
        "Other commands: STATUS | CANCEL\n\n"
        f"Rates (A4): B&W Single ₹{p['bw_single_a4']:.0f} | B&W Double ₹{p['bw_double_a4']:.0f} | "
        f"Colour Single ₹{p['color_single_a4']:.0f} | Colour Double ₹{p['color_double_a4']:.0f}"
    )


def _format_missing_prompt(job: dict) -> str:
    missing = job.get("missing_fields") or []
    needed = ", ".join(missing)
    return (
        f"Received {job['original_filename']} ({job['page_count']} pages, ID: {job['job_code']}).\n"
        f"Before review, please tell me: {needed}.\n"
        "Examples:\n"
        "• 'Print 10 copies, black and white, double side, A4'\n"
        "• '1 copy B&W and 1 copy colour, single side'\n"
        "(Nothing is printed until our shop operator reviews and starts your job.)"
    )


def _compress_pages_to_range(pages: List[int]) -> str:
    if not pages:
        return "all"
    pages = sorted(set(pages))
    ranges: List[str] = []
    start = end = pages[0]
    for p in pages[1:]:
        if p == end + 1:
            end = p
        else:
            ranges.append(f"{start}-{end}" if start != end else str(start))
            start = end = p
    ranges.append(f"{start}-{end}" if start != end else str(start))
    return ", ".join(ranges)


def _validate_and_resolve_page_range(raw_range: str, max_p: int, used_pages: set[int]) -> Tuple[Optional[str], Optional[str]]:
    """Validate page range against document length and resolve 'REST' to remaining pages."""
    if not raw_range or raw_range.strip().lower() == "all":
        return "all", None
    if raw_range.strip().upper() == "REST":
        if max_p <= 0:
            return "all", None
        remaining = [p for p in range(1, max_p + 1) if p not in used_pages]
        if not remaining:
            return None, "No remaining pages left for 'rest of pages'."
        return _compress_pages_to_range(remaining), None

    valid_nums = []
    for part in raw_range.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a_s, b_s = part.split("-", 1)
            try:
                a, b = int(a_s.strip()), int(b_s.strip())
            except ValueError:
                return None, f"Invalid page range '{part}'. Use numbers like '1-5' or '1, 3, 5'."
            if a <= 0 or b <= 0 or a > b:
                return None, f"Invalid page range '{part}'. Start page must be >= 1 and <= end page."
            if a > max_p:
                return None, f"Your document only has {max_p} pages, so range {a}-{b} is out of bounds."
            valid_nums.append(f"{a}-{min(b, max_p)}")
        else:
            try:
                p = int(part)
            except ValueError:
                return None, f"Invalid page number '{part}'. Use numbers like '1-5' or '1, 3, 5'."
            if p <= 0:
                return None, f"Invalid page number '{part}'. Pages start at 1."
            if p > max_p:
                return None, f"Your document only has {max_p} pages, so page {p} does not exist."
            valid_nums.append(str(p))
    return (", ".join(valid_nums) if valid_nums else "all"), None


def _replace_job_items_in_conn(conn, job_id: int, job_code: str, items_data: List[dict]) -> None:
    """Replace editable job_items rows atomically; stores '' printer_name for auto-routed items."""
    now = utc_now_iso()
    conn.execute("DELETE FROM job_items WHERE job_id = ?", (job_id,))
    for idx, raw in enumerate(items_data, start=1):
        item_code = f"{job_code}-{_item_suffix(idx)}"
        label = _auto_item_label(raw, idx)
        # Keep '' in DB when auto-routing so changing routing rules updates pending jobs live!
        printer_override = str(raw.get("printer_override") if "printer_override" in raw else raw.get("printer_name") or "").strip()
        conn.execute(
            """
            INSERT INTO job_items (
                job_id, item_index, item_code, label, copies, color_mode, duplex_mode,
                paper_size, page_range, "collate", binding, staple, printer_name,
                status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending', ?, ?)
            """,
            (
                job_id,
                idx,
                item_code,
                label,
                int(raw.get("copies") or 0),
                raw.get("color_mode"),
                raw.get("duplex_mode"),
                raw.get("paper_size") or "A4",
                raw.get("page_range") or "all",
                1 if raw.get("collate", True) else 0,
                1 if raw.get("binding", False) else 0,
                1 if raw.get("staple", False) else 0,
                printer_override,
                now,
                now,
            ),
        )


def replace_job_items(job_id: int, items_data: List[dict], actor: str) -> Tuple[bool, str, Optional[dict]]:
    """Replace all print sets/variants on a pending/failed job from the shop dashboard.

    Protects already-Completed sets on Partially Completed jobs from being reset/reprinted!
    """
    with db_session() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return False, "Job not found.", None
        job = serialize_job(row)
        if job["status"] in ("Printing", "Completed", "Cancelled"):
            return False, f"Cannot modify print sets when job is {job['status']}.", job

        existing_items = fetch_job_items(conn, job_id)
        completed_items = [it for it in existing_items if it["status"] == "Completed"]
        if completed_items:
            # Preserve already-completed sets untouched so we never accidentally reprint them!
            if len(items_data) < len(completed_items):
                return False, "Cannot delete already-completed print sets on a Partially Completed job.", job
            editable_items = items_data[len(completed_items):]
            if not editable_items:
                return False, "Keep at least one editable set, or retry/complete the job.", job

            max_p = int(job.get("page_count") or 0)
            used_pages: set[int] = set()
            now = utc_now_iso()
            # Keep completed rows as-is, delete only non-completed rows, and re-insert editable ones
            conn.execute("DELETE FROM job_items WHERE job_id = ? AND status != 'Completed'", (job_id,))
            next_idx = max(int(it.get("item_index") or 1) for it in completed_items) + 1
            for raw in editable_items:
                pr_raw = str(raw.get("page_range") or "all").strip()
                if max_p > 0 and pr_raw.lower() != "all":
                    resolved_pr, err = _validate_and_resolve_page_range(pr_raw, max_p, used_pages)
                    if err:
                        return False, err, job
                    pr = resolved_pr or "all"
                else:
                    pr = pr_raw or "all"
                item_code = f"{job['job_code']}-{_item_suffix(next_idx)}"
                c_mode = "color" if str(raw.get("color_mode") or "bw").lower() in {"color", "colour"} else "bw"
                d_mode = "double" if str(raw.get("duplex_mode") or "single").lower() in {"double", "duplex", "both"} else "single"
                label = _auto_item_label({**raw, "color_mode": c_mode, "page_range": pr}, next_idx)
                printer_override = str(raw.get("printer_override") if "printer_override" in raw else raw.get("printer_name") or "").strip()
                conn.execute(
                    """
                    INSERT INTO job_items (
                        job_id, item_index, item_code, label, copies, color_mode, duplex_mode,
                        paper_size, page_range, "collate", binding, staple, printer_name,
                        status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending', ?, ?)
                    """,
                    (
                        job_id, next_idx, item_code, label,
                        max(1, int(raw.get("copies") or 1)), c_mode, d_mode,
                        str(raw.get("paper_size") or "A4"), pr,
                        1 if raw.get("collate", True) else 0,
                        1 if raw.get("binding", False) else 0,
                        1 if raw.get("staple", False) else 0,
                        printer_override, now, now,
                    ),
                )
                next_idx += 1
            updated = _recalculate_job(conn, job_id)
            log_audit_later = (actor, "variants_updated", f"Updated pending sets while preserving {len(completed_items)} completed set(s) on {updated['job_code']}.", job_id, updated["job_code"])
        else:
            max_p = int(job.get("page_count") or 0)
            normalized: List[dict] = []
            used_pages = set()
            for raw in items_data:
                pr_raw = str(raw.get("page_range") or "all").strip()
                if max_p > 0 and pr_raw.lower() != "all":
                    resolved_pr, err = _validate_and_resolve_page_range(pr_raw, max_p, used_pages)
                    if err:
                        return False, err, job
                    pr = resolved_pr or "all"
                    if pr != "all":
                        used_pages.update(expand_page_range(max_p, pr))
                else:
                    pr = pr_raw or "all"
                normalized.append({
                    "label": str(raw.get("label") or "").strip(),
                    "copies": max(1, int(raw.get("copies") or 1)),
                    "color_mode": "color" if str(raw.get("color_mode") or "bw").lower() in {"color", "colour"} else "bw",
                    "duplex_mode": "double" if str(raw.get("duplex_mode") or "single").lower() in {"double", "duplex", "both"} else "single",
                    "paper_size": str(raw.get("paper_size") or "A4"),
                    "page_range": pr,
                    "collate": bool(raw.get("collate", True)),
                    "binding": bool(raw.get("binding", False)),
                    "staple": bool(raw.get("staple", False)),
                    "printer_override": str(raw.get("printer_override") if "printer_override" in raw else raw.get("printer_name") or "").strip(),
                })

            _replace_job_items_in_conn(conn, job_id, job["job_code"], normalized)
            if job["status"] == "Failed":
                conn.execute("UPDATE jobs SET status = 'Waiting for START', error_message = '' WHERE id = ?", (job_id,))
            updated = _recalculate_job(conn, job_id)
            log_audit_later = (actor, "variants_updated", f"Configured {len(normalized)} print set(s) on {updated['job_code']}.", job_id, updated["job_code"])

    log_audit(log_audit_later[0], log_audit_later[1], log_audit_later[2], job_id=log_audit_later[3], job_code=log_audit_later[4])
    return True, f"Saved {len(updated.get('items') or [])} print set(s) for {updated['job_code']}.", updated


def _apply_parsed_to_job(job_id: int, parsed: ParsedCommand, raw_text: str) -> Tuple[dict, List[str]]:
    """Merge extracted NLP fields (single or multi-variant) into the job record."""
    notes: List[str] = []
    if parsed.copies_ambiguous:
        notes.append("Please specify an exact number of copies (e.g. '5 copies').")
    if parsed.color_ambiguous:
        notes.append("Please choose either 'black and white' or 'colour' — or specify both separately (e.g. '1 copy B&W and 1 copy colour').")
    if parsed.duplex_ambiguous:
        notes.append("Please choose either 'single-sided' or 'double-sided'.")
    if parsed.page_range_invalid:
        notes.append("That page range looked invalid. Use a format like 'pages 1 to 10'.")

    with db_session() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        existing = serialize_job_with_items(conn, row)
        max_p = int(existing.get("page_count") or 0)
        combined_raw = (existing.get("raw_instructions") or "").strip()
        if raw_text and raw_text not in combined_raw:
            combined_raw = f"{combined_raw}\n{raw_text}".strip() if combined_raw else raw_text

        # --- Multi-Variant Path ("1 copy B&W and 1 copy colour", "page 1 colour, rest B&W") ---
        if parsed.items:
            # First pass: resolve explicit page ranges so we know which pages "REST" excludes
            used_pages: set[int] = set()
            resolved_items: List[dict] = []
            has_page_error = False
            for it in parsed.items:
                pr = it.page_range or "all"
                if pr.upper() != "REST" and pr.lower() != "all" and max_p > 0:
                    ok_pr, err = _validate_and_resolve_page_range(pr, max_p, used_pages)
                    if err:
                        notes.append(err)
                        has_page_error = True
                        break
                    pr = ok_pr or "all"
                    used_pages.update(expand_page_range(max_p, pr))
                resolved_items.append({
                    "label": it.label,
                    "copies": it.copies,
                    "color_mode": it.color_mode,
                    "duplex_mode": it.duplex_mode,
                    "paper_size": it.paper_size or existing.get("paper_size") or "A4",
                    "page_range": pr,
                    "collate": True if it.collate is None else it.collate,
                    "binding": bool(it.binding) if it.binding is not None else False,
                    "staple": bool(it.staple) if it.staple is not None else False,
                    "printer_name": "",
                })
            # Second pass: resolve any REST ranges against used_pages
            if not has_page_error:
                for it in resolved_items:
                    if str(it["page_range"]).upper() == "REST":
                        ok_pr, err = _validate_and_resolve_page_range("REST", max_p, used_pages)
                        if err:
                            notes.append(err)
                            has_page_error = True
                            break
                        it["page_range"] = ok_pr or "all"
                        it["label"] = _auto_item_label({**it, "label": ""}, 0)
            if not has_page_error:
                _replace_job_items_in_conn(conn, job_id, existing["job_code"], resolved_items)
            conn.execute(
                "UPDATE jobs SET raw_instructions = ?, updated_at = ? WHERE id = ?",
                (combined_raw, utc_now_iso(), job_id),
            )
            job = _recalculate_job(conn, job_id)
            return job, notes

        # --- Single-Clause Path ---
        updates: Dict[str, Any] = {}
        if parsed.copies is not None and not parsed.copies_ambiguous:
            updates["copies"] = parsed.copies
        if parsed.color_mode and not parsed.color_ambiguous:
            updates["color_mode"] = parsed.color_mode
        if parsed.duplex_mode and not parsed.duplex_ambiguous:
            updates["duplex_mode"] = parsed.duplex_mode
        if parsed.paper_size:
            updates["paper_size"] = parsed.paper_size
        if parsed.page_range and not parsed.page_range_invalid:
            if parsed.page_range.upper() == "REST":
                notes.append("Please specify which page(s) are different first, e.g. 'page 1 colour, rest B&W'.")
            elif parsed.page_range != "all" and max_p > 0:
                resolved_pr, err = _validate_and_resolve_page_range(parsed.page_range, max_p, set())
                if err:
                    notes.append(err)
                elif resolved_pr:
                    updates["page_range"] = resolved_pr
            else:
                updates["page_range"] = parsed.page_range
        if parsed.collate is not None:
            updates["collate"] = 1 if parsed.collate else 0
        if parsed.binding is not None:
            updates["binding"] = 1 if parsed.binding else 0
        if parsed.staple is not None:
            updates["staple"] = 1 if parsed.staple else 0

        updates["raw_instructions"] = combined_raw
        updates["updated_at"] = utc_now_iso()

        # If a multi-variant job gets a follow-up shared modifier (like "double side" or "A4" or "1 copy"),
        # apply that modifier across all variants missing it rather than wiping the split!
        existing_items = fetch_job_items(conn, job_id)
        if len(existing_items) > 1 and not (parsed.color_mode and not parsed.duplex_mode and not parsed.paper_size):
            for it in existing_items:
                item_upd: Dict[str, Any] = {}
                if parsed.duplex_mode and not parsed.duplex_ambiguous:
                    item_upd["duplex_mode"] = parsed.duplex_mode
                if parsed.paper_size:
                    item_upd["paper_size"] = parsed.paper_size
                if parsed.copies is not None and not parsed.copies_ambiguous and not it.get("copies"):
                    item_upd["copies"] = parsed.copies
                if parsed.binding is not None:
                    item_upd["binding"] = 1 if parsed.binding else 0
                if parsed.staple is not None:
                    item_upd["staple"] = 1 if parsed.staple else 0
                if item_upd:
                    item_upd["updated_at"] = utc_now_iso()
                    sc = ", ".join(f'"{k}" = ?' for k in item_upd.keys())
                    conn.execute(f"UPDATE job_items SET {sc} WHERE id = ?", [*item_upd.values(), it["id"]])
            conn.execute(
                "UPDATE jobs SET raw_instructions = ?, updated_at = ? WHERE id = ?",
                (combined_raw, utc_now_iso(), job_id),
            )
            job = _recalculate_job(conn, job_id)
            return job, notes

        # Replace single item cleanly
        set_clause = ", ".join(f'"{k}" = ?' for k in updates.keys())
        conn.execute(f"UPDATE jobs SET {set_clause} WHERE id = ?", [*updates.values(), job_id])
        refreshed = serialize_job(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())
        if len(existing_items) > 1:
            # Explicit single-color override resets back to 1 item
            _replace_job_items_in_conn(conn, job_id, existing["job_code"], [refreshed])
        else:
            _sync_single_item_from_job(conn, refreshed)
        job = _recalculate_job(conn, job_id)
    return job, notes


async def process_incoming_document(
    phone: str,
    name: str,
    filename: str,
    file_bytes: bytes,
    caption: str = "",
    source: str = "simulation",
    external_message_id: Optional[str] = None,
) -> dict:
    """
    Safety Rules 1 & 10:
    Receive, validate, scan, analyze page count, and store a document.
    NEVER prints anything here.
    """
    norm_phone = normalize_phone(phone)
    customer = upsert_customer(norm_phone, name)
    display_name = customer["display_name"]
    clean_name = sanitize_filename(filename)

    msg_id = _record_message(
        phone=norm_phone,
        name=display_name,
        direction="inbound",
        message_type="image" if Path(clean_name).suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"} else "document",
        body=caption or f"Sent file: {clean_name}",
        source=source,
        attachment_name=clean_name,
        external_message_id=external_message_id,
    )
    if msg_id is None and external_message_id:
        return {"status": "duplicate_ignored", "reply": ""}

    # File validation & malware heuristic check
    is_safe, err, ext, scan_warnings = validate_and_scan_upload(clean_name, file_bytes)
    if not is_safe:
        log_audit(norm_phone, "file_rejected", f"{clean_name}: {err}")
        reply = await _reply_to_customer(
            norm_phone, display_name,
            f"Sorry, '{clean_name}' could not be accepted: {err}"
        )
        return {"status": "rejected", "error": err, "reply": reply["body"]}

    with db_session() as conn:
        job_code = next_job_code(conn)

    stored_path, stored_name, sha256_hex = store_customer_file(clean_name, file_bytes, job_code)

    av_ok, av_status = run_optional_antivirus_scan(stored_path)
    if not av_ok:
        try:
            stored_path.unlink(missing_ok=True)
        except Exception:
            pass
        log_audit(norm_phone, "malware_blocked", f"{clean_name}: {av_status}", job_code=job_code)
        reply = await _reply_to_customer(
            norm_phone, display_name,
            f"Security alert: '{clean_name}' was rejected because it failed our safety scan."
        )
        return {"status": "rejected", "error": av_status, "reply": reply["body"]}

    analysis = analyze_and_preview_document(stored_path, job_code)
    if not analysis.valid:
        try:
            stored_path.unlink(missing_ok=True)
        except Exception:
            pass
        log_audit(norm_phone, "document_invalid", f"{clean_name}: {analysis.error_message}", job_code=job_code)
        reply = await _reply_to_customer(
            norm_phone, display_name,
            f"Sorry, '{clean_name}' could not be processed: {analysis.error_message}"
        )
        return {"status": "rejected", "error": analysis.error_message, "reply": reply["body"]}

    all_warnings = scan_warnings + analysis.warnings
    default_printer = str(get_setting("default_printer", "Virtual Printer (XeroxFlow Simulator)"))
    now = utc_now_iso()

    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO jobs (
                job_code, customer_phone, customer_name, original_filename, stored_filename,
                file_ext, file_size_bytes, file_sha256, scan_status, scan_warnings_json,
                page_count, preview_count, paper_size, printer_name, status,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Document Received', ?, ?)
            """,
            (
                job_code, norm_phone, display_name, clean_name, stored_name,
                ext, len(file_bytes), sha256_hex, av_status, json.dumps(all_warnings),
                analysis.page_count, analysis.preview_count, analysis.detected_paper_size,
                default_printer, now, now,
            ),
        )
        job_id = int(cur.lastrowid)
        conn.execute("UPDATE messages SET related_job_id = ? WHERE id = ?", (job_id, msg_id))
        job = _recalculate_job(conn, job_id)

    log_audit(
        norm_phone,
        "document_received",
        f"Received {clean_name} ({analysis.page_count} pages, {analysis.detected_paper_size}, scan={av_status}).",
        job_id=job_id,
        job_code=job_code,
    )

    ambiguity_notes: List[str] = []
    if caption and caption.strip():
        parsed = parse_message(caption)
        if parsed.intent == "instructions":
            job, ambiguity_notes = _apply_parsed_to_job(job_id, parsed, caption)
        elif parsed.intent == "start":
            ambiguity_notes.append("Please review your document details first, then send START in a separate message.")

    if ambiguity_notes:
        reply_text = (
            f"Received {clean_name} ({analysis.page_count} pages, ID: {job_code}).\n"
            + "\n".join(f"• {n}" for n in ambiguity_notes)
            + "\nPlease clarify so our operator can review your order."
        )
    elif job["settings_confirmed"]:
        _mark_quote_confirmed(job_id, job["settings_hash"])
        reply_text = (
            f"Your document '{clean_name}' ({job_code}) is ready for shop review.\n"
            f"Settings: {_format_job_summary(job)}\n"
            "Reply START to confirm these details (or CANCEL to stop). Our shop operator will inspect and start printing."
        )
    else:
        reply_text = _format_missing_prompt(job)

    reply = await _reply_to_customer(norm_phone, display_name, reply_text, related_job_id=job_id)
    await emit_event("job_updated", {"job_id": job_id, "job_code": job_code})
    return {"status": "ok", "job": job, "reply": reply["body"]}


def _schedule_spool_job(job_id: int, loop: asyncio.AbstractEventLoop, only_item_id: Optional[int] = None) -> None:
    """Dispatch each pending/failed job_item to its routed printer in background thread pool."""
    settings = get_all_settings()
    sim_secs = float(settings.get("simulate_print_seconds", 1.2) or 1.2)
    sim_fail = bool(settings.get("simulate_printer_fail_next", False))
    if sim_fail:
        set_setting("simulate_printer_fail_next", False)

    def _run() -> None:
        with db_session() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not row:
                return
            job = serialize_job_with_items(conn, row)
            if job["status"] == "Cancelled":
                return
            if bool(get_setting("emergency_stop", False)):
                conn.execute(
                    "UPDATE jobs SET status = 'Failed', error_message = 'Blocked by Master Emergency Stop.', updated_at = ? WHERE id = ?",
                    (utc_now_iso(), job_id),
                )
                return

            file_path = UPLOAD_DIR / job["stored_filename"]
            items_to_print = [
                it for it in (job.get("items") or [])
                if (only_item_id is None and it["status"] not in ("Completed", "Cancelled"))
                or (only_item_id is not None and it["id"] == only_item_id)
            ]

        current_settings = get_all_settings()
        any_failed = False
        errors: List[str] = []
        last_artifact = job.get("print_artifact_path") or ""
        last_printer = job.get("printer_name") or ""

        for idx, it in enumerate(items_to_print):
            if bool(get_setting("emergency_stop", False)):
                any_failed = True
                errors.append(f"{it['item_code']}: halted by Master Emergency Stop.")
                with db_session() as conn:
                    conn.execute(
                        "UPDATE job_items SET status = 'Failed', error_message = 'Blocked by Master Emergency Stop.', updated_at = ? WHERE id = ?",
                        (utc_now_iso(), it["id"]),
                    )
                continue

            target_printer = resolve_printer_for_item(it, current_settings)
            now_item = utc_now_iso()
            with db_session() as conn:
                conn.execute(
                    "UPDATE job_items SET status = 'Printing', printer_name = ?, print_attempts = print_attempts + 1, started_at = ?, error_message = '', updated_at = ? WHERE id = ?",
                    (target_printer, now_item, now_item, it["id"]),
                )

            # One-shot simulated failure applies to the first item printed in this batch
            fail_this = sim_fail and idx == 0
            result = print_job_document(
                file_path=file_path,
                job=job,
                printer_name=target_printer,
                simulate_seconds=sim_secs,
                simulate_fail=fail_this,
                item=it,
            )

            done_now = utc_now_iso()
            with db_session() as conn:
                if result.success:
                    conn.execute(
                        """
                        UPDATE job_items SET
                            status = 'Completed',
                            printer_name = ?,
                            error_message = '',
                            print_artifact_path = ?,
                            completed_at = ?,
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (result.printer_name, result.artifact_path, done_now, done_now, it["id"]),
                    )
                    if result.artifact_path:
                        last_artifact = result.artifact_path
                    last_printer = result.printer_name
                else:
                    any_failed = True
                    errors.append(f"{it['item_code']}: {result.message}")
                    conn.execute(
                        """
                        UPDATE job_items SET
                            status = 'Failed',
                            printer_name = ?,
                            error_message = ?,
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (result.printer_name, result.message, done_now, it["id"]),
                    )
            if result.success:
                log_audit("printer", "print_item_completed", result.message, job_id=job_id, job_code=job["job_code"])
            else:
                log_audit("printer", "print_item_failed", result.message, job_id=job_id, job_code=job["job_code"])

        # Roll up parent job status from all job_items
        now = utc_now_iso()
        with db_session() as conn:
            all_items = fetch_job_items(conn, job_id)
            statuses = {it["status"] for it in all_items}
            completed_count = sum(1 for it in all_items if it["status"] == "Completed")
            failed_count = sum(1 for it in all_items if it["status"] == "Failed")

            if failed_count == 0 and completed_count == len(all_items):
                final_status = "Completed"
                final_err = ""
            elif failed_count > 0 and completed_count > 0:
                final_status = "Partially Completed"
                final_err = " | ".join(errors) or "One or more print sets failed."
            else:
                final_status = "Failed"
                final_err = " | ".join(errors) or "Print failed."

            prev_status = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()["status"]
            conn.execute(
                """
                UPDATE jobs SET
                    status = ?,
                    printer_name = ?,
                    error_message = ?,
                    print_artifact_path = ?,
                    completed_at = CASE WHEN ? = 'Completed' THEN ? ELSE completed_at END,
                    updated_at = ?
                WHERE id = ?
                """,
                (final_status, last_printer, final_err, last_artifact, final_status, now, now, job_id),
            )

            if final_status == "Completed" and prev_status != "Completed":
                conn.execute(
                    """
                    UPDATE customers SET
                        total_orders = total_orders + 1,
                        total_pages_printed = total_pages_printed + ?,
                        total_spent = total_spent + ?,
                        last_seen_at = ?
                    WHERE phone = ?
                    """,
                    (int(job.get("total_sheets") or 0), float(job.get("estimated_cost") or 0.0), now, job["customer_phone"]),
                )

        if final_status == "Completed":
            log_audit("printer", "print_completed", f"All {len(all_items)} print set(s) finished for {job['job_code']}.", job_id=job_id, job_code=job["job_code"])
            reply_msg = (
                f"Done! Your job {job['job_code']} ({job['original_filename']}) has finished printing.\n"
                f"Total: ₹{float(job.get('estimated_cost') or 0):.2f} ({job.get('total_sheets', 0)} sheets). "
                "Please collect your copies from the counter."
            )
        elif final_status == "Partially Completed":
            log_audit("printer", "print_partial", f"{completed_count}/{len(all_items)} sets printed. {final_err}", job_id=job_id, job_code=job["job_code"])
            reply_msg = (
                f"Update for job {job['job_code']}: {completed_count} of {len(all_items)} print sets completed, "
                f"but another set hit an issue ({final_err}). Our staff has been alerted to retry the failed set only."
            )
        else:
            log_audit("printer", "print_failed", final_err, job_id=job_id, job_code=job["job_code"])
            reply_msg = (
                f"Printing issue on job {job['job_code']}: {final_err} "
                "Our shop staff has been alerted and will assist you shortly."
            )

        asyncio.run_coroutine_threadsafe(
            _reply_to_customer(job["customer_phone"], job["customer_name"], reply_msg, related_job_id=job_id),
            loop,
        )
        asyncio.run_coroutine_threadsafe(
            emit_event("job_updated", {"job_id": job_id, "job_code": job["job_code"], "status": final_status}),
            loop,
        )

    _PRINT_EXECUTOR.submit(_run)


async def trigger_job_print(
    job_id: int,
    actor: str,
    via_customer_start: bool = False,
    start_message_id: Optional[str] = None,
    only_item_id: Optional[int] = None,
) -> Tuple[bool, str, Optional[dict]]:
    """
    Atomically validate all safety locks and start spooling a job (or a single failed item).
    Called ONLY after exact customer START (validated against confirmed_settings_hash) or admin override.
    """
    with _START_LOCK:
        if bool(get_setting("emergency_stop", False)):
            reason = get_setting("emergency_stop_reason", "") or "Emergency stop active"
            return False, f"Printing blocked by Master Emergency Stop ({reason}).", None

        queue_paused = bool(get_setting("queue_paused", False))

        with db_session() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not row:
                return False, "Job not found.", None
            job = serialize_job_with_items(conn, row)

            if job["status"] == "Cancelled":
                return False, f"Job {job['job_code']} was CANCELLED and cannot be printed.", job

            if only_item_id is None and job["status"] in ("Printing", "Completed"):
                return False, f"Job {job['job_code']} is already {job['status'].lower()}. Duplicate print prevented.", job

            if via_customer_start and job.get("start_command_received") and job["status"] == "Ready to Print":
                return False, f"START already received for {job['job_code']}. It is queued and will print once resumed.", job

            if int(job.get("page_count") or 0) <= 0:
                return False, f"Job {job['job_code']} has no valid pages.", job
            if not (UPLOAD_DIR / job["stored_filename"]).exists():
                return False, f"Document file for {job['job_code']} is missing on disk.", job

            if via_customer_start and not job.get("settings_confirmed"):
                missing = ", ".join(job.get("missing_fields") or ["settings"])
                return False, f"Job {job['job_code']} is missing required settings: {missing}.", job

            # Safety Rule 4: Strictly enforce confirmed_settings_hash on customer START!
            if via_customer_start:
                curr_hash = str(job.get("settings_hash") or "")
                conf_hash = str(job.get("confirmed_settings_hash") or "")
                if not conf_hash or curr_hash != conf_hash:
                    return (
                        False,
                        f"Settings for {job['job_code']} were updated after your last quote.\n"
                        f"New summary: {_format_job_summary(job)}\n"
                        "Please review and reply START again to confirm.",
                        job,
                    )

            # Admin override fills safe defaults on missing settings
            if not via_customer_start and not job.get("settings_confirmed"):
                for it in job.get("items") or []:
                    conn.execute(
                        """
                        UPDATE job_items SET
                            copies = CASE WHEN COALESCE(copies, 0) < 1 THEN 1 ELSE copies END,
                            color_mode = COALESCE(color_mode, 'bw'),
                            duplex_mode = COALESCE(duplex_mode, 'single'),
                            paper_size = COALESCE(paper_size, 'A4')
                        WHERE id = ?
                        """,
                        (it["id"],),
                    )
                job = _recalculate_job(conn, job_id)

            default_printer = str(get_setting("default_printer", "Virtual Printer (XeroxFlow Simulator)"))
            now = utc_now_iso()

            if queue_paused:
                conn.execute(
                    """
                    UPDATE jobs SET
                        status = 'Ready to Print',
                        start_command_received = ?,
                        start_message_id = COALESCE(?, start_message_id),
                        confirmed_settings_hash = COALESCE(NULLIF(settings_hash, ''), confirmed_settings_hash),
                        approved_by = ?,
                        printer_name = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (1 if via_customer_start else job.get("start_command_received", 0), start_message_id, actor, default_printer, now, job_id),
                )
                updated = serialize_job_with_items(conn, conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())
                held = True
            else:
                conn.execute(
                    """
                    UPDATE jobs SET
                        status = 'Printing',
                        start_command_received = ?,
                        start_message_id = COALESCE(?, start_message_id),
                        confirmed_settings_hash = COALESCE(NULLIF(settings_hash, ''), confirmed_settings_hash),
                        approved_by = ?,
                        printer_name = ?,
                        print_attempts = print_attempts + 1,
                        started_at = ?,
                        error_message = '',
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (1 if via_customer_start else job.get("start_command_received", 0), start_message_id, actor, default_printer, now, now, job_id),
                )
                updated = serialize_job_with_items(conn, conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())
                held = False

    if held:
        log_audit(actor, "queued_paused", "Authorized for print, held because queue is paused.", job_id=job_id, job_code=updated["job_code"])
        await emit_event("job_updated", {"job_id": job_id, "job_code": updated["job_code"], "status": "Ready to Print"})
        return True, f"Queue is currently paused. Job {updated['job_code']} is confirmed and marked Ready to Print.", updated

    log_audit(
        actor,
        "print_started",
        f"Started printing {len(updated.get('items') or [])} set(s) ({_format_job_summary(updated)}).",
        job_id=job_id,
        job_code=updated["job_code"],
    )
    await emit_event("job_updated", {"job_id": job_id, "job_code": updated["job_code"], "status": "Printing"})
    loop = asyncio.get_running_loop()
    _schedule_spool_job(job_id, loop, only_item_id=only_item_id)
    return True, f"Printing started successfully for {updated['job_code']}. Please collect your copies from the shop.", updated


async def dispatch_ready_jobs_after_resume() -> int:
    """When queue is resumed and emergency stop is off, send ONLY owner-approved 'Ready to Print' jobs."""
    if bool(get_setting("emergency_stop", False)) or bool(get_setting("queue_paused", False)):
        return 0
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT id FROM jobs
            WHERE status = 'Ready to Print'
              AND (approved_by LIKE 'admin:%' OR approved_by LIKE 'admin_retry:%' OR approved_by LIKE 'admin_retry_item:%' OR approved_by = 'queue_resume')
            ORDER BY id ASC
            """
        ).fetchall()
        ids = [int(r["id"]) for r in rows]
    started = 0
    for jid in ids:
        ok, _, _ = await trigger_job_print(jid, actor="queue_resume", via_customer_start=False)
        if ok:
            started += 1
    return started


def _select_target_job(pending: List[dict], ref: Optional[str]) -> Tuple[Optional[dict], str]:
    """Resolve optional reference ('1', 'XF-1002') against a sender's pending jobs."""
    if not pending:
        return None, "none"
    if not ref:
        if len(pending) == 1:
            return pending[0], "ok"
        return None, "multiple"
    upper = ref.upper()
    if upper.startswith("XF-"):
        for j in pending:
            if j["job_code"].upper() == upper:
                return j, "ok"
        return None, "not_found"
    if upper.isdigit():
        idx = int(upper) - 1
        if 0 <= idx < len(pending):
            return pending[idx], "ok"
        return None, "not_found"
    return None, "not_found"


async def process_incoming_text(
    phone: str,
    name: str,
    text: str,
    source: str = "simulation",
    external_message_id: Optional[str] = None,
) -> dict:
    """Process incoming WhatsApp text message according to strict safety rules."""
    norm_phone = normalize_phone(phone)
    customer = upsert_customer(norm_phone, name)
    display_name = customer["display_name"]

    msg_id = _record_message(
        phone=norm_phone,
        name=display_name,
        direction="inbound",
        message_type="text",
        body=text,
        source=source,
        external_message_id=external_message_id,
    )
    if msg_id is None and external_message_id:
        return {"status": "duplicate_ignored", "reply": ""}

    parsed = parse_message(text)
    pending = _get_pending_jobs(norm_phone)

    # --- HELP ---
    if parsed.intent == "help":
        reply = await _reply_to_customer(norm_phone, display_name, _format_rate_card())
        return {"status": "ok", "intent": "help", "reply": reply["body"]}

    # --- STATUS ---
    if parsed.intent == "status":
        with db_session() as conn:
            recent_rows = conn.execute(
                "SELECT * FROM jobs WHERE customer_phone = ? ORDER BY id DESC LIMIT 5",
                (norm_phone,),
            ).fetchall()
            recent = [serialize_job(r) for r in recent_rows]
        if not recent:
            reply_text = "You have no print requests yet. Send a PDF or image to get started!"
        else:
            lines = ["Your recent print jobs:"]
            for j in recent:
                lines.append(f"• {j['job_code']} — {j['original_filename']}: {j['status']} (₹{float(j.get('estimated_cost') or 0):.2f})")
            reply_text = "\n".join(lines)
        reply = await _reply_to_customer(norm_phone, display_name, reply_text)
        return {"status": "ok", "intent": "status", "reply": reply["body"]}

    # --- CANCEL (Safety Rule 7) ---
    if parsed.intent == "cancel":
        if not pending:
            reply = await _reply_to_customer(norm_phone, display_name, "You have no pending print jobs to cancel.")
            return {"status": "ok", "intent": "cancel", "reply": reply["body"]}

        if (parsed.target_job_ref or "").upper() == "ALL":
            cancelled_codes = []
            with db_session() as conn:
                for j in pending:
                    conn.execute(
                        "UPDATE jobs SET status = 'Cancelled', settings_confirmed = 0, updated_at = ? WHERE id = ?",
                        (utc_now_iso(), j["id"]),
                    )
                    conn.execute(
                        "UPDATE job_items SET status = 'Cancelled', updated_at = ? WHERE job_id = ? AND status NOT IN ('Completed')",
                        (utc_now_iso(), j["id"]),
                    )
                    cancelled_codes.append(j["job_code"])
            for j in pending:
                log_audit(norm_phone, "job_cancelled", "Cancelled via customer CANCEL ALL command.", job_id=j["id"], job_code=j["job_code"])
            await emit_event("job_updated", {"customer_phone": norm_phone, "status": "Cancelled"})
            reply = await _reply_to_customer(
                norm_phone, display_name,
                f"Cancelled all pending jobs: {', '.join(cancelled_codes)}. They will not be printed."
            )
            return {"status": "ok", "intent": "cancel", "reply": reply["body"]}

        target, reason = _select_target_job(pending, parsed.target_job_ref)
        if reason == "multiple":
            listing = "\n".join(f"{i + 1}. {j['job_code']} — {j['original_filename']} ({j['status']})" for i, j in enumerate(pending))
            reply = await _reply_to_customer(
                norm_phone, display_name,
                f"You have multiple pending jobs. Reply with which one to cancel:\n{listing}\n\nExample: CANCEL 1 or CANCEL ALL"
            )
            return {"status": "disambiguation_needed", "intent": "cancel", "reply": reply["body"]}
        if not target:
            reply = await _reply_to_customer(norm_phone, display_name, "Could not find that pending job to cancel. Reply STATUS to check your jobs.")
            return {"status": "ok", "intent": "cancel", "reply": reply["body"]}

        with db_session() as conn:
            conn.execute(
                "UPDATE jobs SET status = 'Cancelled', settings_confirmed = 0, updated_at = ? WHERE id = ?",
                (utc_now_iso(), target["id"]),
            )
            conn.execute(
                "UPDATE job_items SET status = 'Cancelled', updated_at = ? WHERE job_id = ? AND status NOT IN ('Completed')",
                (utc_now_iso(), target["id"]),
            )
        log_audit(norm_phone, "job_cancelled", "Cancelled via customer CANCEL command.", job_id=target["id"], job_code=target["job_code"])
        await emit_event("job_updated", {"job_id": target["id"], "job_code": target["job_code"], "status": "Cancelled"})
        reply = await _reply_to_customer(
            norm_phone, display_name,
            f"Job {target['job_code']} ({target['original_filename']}) has been CANCELLED and will not be printed.",
            related_job_id=target["id"],
        )
        return {"status": "ok", "intent": "cancel", "reply": reply["body"]}

    # --- Customer START (NEVER auto-prints — marks order confirmed for shop owner review!) ---
    if parsed.intent == "start":
        if not pending:
            with db_session() as conn:
                last_row = conn.execute(
                    "SELECT * FROM jobs WHERE customer_phone = ? ORDER BY id DESC LIMIT 1",
                    (norm_phone,),
                ).fetchone()
            if last_row:
                last_job = serialize_job(last_row)
                if last_job["status"] in ("Printing", "Completed"):
                    reply = await _reply_to_customer(
                        norm_phone, display_name,
                        f"Your job {last_job['job_code']} ({last_job['original_filename']}) is already {last_job['status'].lower()}. "
                        "No duplicate job was created.",
                        related_job_id=last_job["id"],
                    )
                    return {"status": "duplicate_start_blocked", "intent": "start", "reply": reply["body"]}
                if last_job["status"] == "Cancelled":
                    reply = await _reply_to_customer(
                        norm_phone, display_name,
                        f"Your last job {last_job['job_code']} was CANCELLED and cannot be started. Please send the document again to create a new job.",
                        related_job_id=last_job["id"],
                    )
                    return {"status": "cancelled_blocked", "intent": "start", "reply": reply["body"]}
            reply = await _reply_to_customer(
                norm_phone, display_name,
                "No pending document found for your number. Please send your PDF or image first!"
            )
            return {"status": "no_pending_job", "intent": "start", "reply": reply["body"]}

        target, reason = _select_target_job(pending, parsed.target_job_ref)
        if reason == "multiple":
            listing = "\n".join(
                f"{i + 1}. {j['job_code']} — {j['original_filename']} ({j['page_count']}p, {j['status']})"
                for i, j in enumerate(pending)
            )
            reply = await _reply_to_customer(
                norm_phone, display_name,
                "You have multiple pending documents. Please tell me which one you are confirming:\n"
                f"{listing}\n\nReply e.g. START 1 or START {pending[0]['job_code']}"
            )
            return {"status": "disambiguation_needed", "intent": "start", "reply": reply["body"]}

        if not target:
            reply = await _reply_to_customer(
                norm_phone, display_name,
                f"Job '{parsed.target_job_ref}' was not found in your pending queue. Reply STATUS to check your jobs."
            )
            return {"status": "not_found", "intent": "start", "reply": reply["body"]}

        if target["status"] == "Cancelled":
            reply = await _reply_to_customer(
                norm_phone, display_name,
                f"Job {target['job_code']} was CANCELLED and cannot be confirmed.",
                related_job_id=target["id"],
            )
            return {"status": "blocked", "intent": "start", "reply": reply["body"]}

        if not target.get("settings_confirmed"):
            missing = ", ".join(target.get("missing_fields") or ["settings"])
            reply = await _reply_to_customer(
                norm_phone, display_name,
                f"Job {target['job_code']} is missing required settings: {missing}. Please provide them so our operator can review your order.",
                related_job_id=target["id"],
            )
            return {"status": "blocked", "intent": "start", "reply": reply["body"]}

        # Rule 4: Verify quote hash — if shop owner updated settings, re-quote customer first!
        curr_hash = str(target.get("settings_hash") or "")
        conf_hash = str(target.get("confirmed_settings_hash") or "")
        if not conf_hash or curr_hash != conf_hash:
            _mark_quote_confirmed(target["id"], curr_hash)
            reply_msg = (
                f"Settings for {target['job_code']} were updated after your last quote.\n"
                f"New summary: {_format_job_summary(target)}\n"
                "Please review and reply START again to confirm."
            )
            reply = await _reply_to_customer(norm_phone, display_name, reply_msg, related_job_id=target["id"])
            return {"status": "blocked", "intent": "start", "reply": reply["body"], "reason": reply_msg}

        if target.get("start_command_received") and target["status"] == "Ready to Print":
            reply = await _reply_to_customer(
                norm_phone, display_name,
                f"Your confirmation for {target['job_code']} is already noted. It is waiting for our shop owner to inspect and click Start Print.",
                related_job_id=target["id"],
            )
            return {"status": "awaiting_owner_approval", "intent": "start", "job": target, "reply": reply["body"]}

        # Mark as customer-confirmed ('Ready to Print'), NEVER trigger printing automatically!
        with db_session() as conn:
            conn.execute(
                """
                UPDATE jobs SET
                    status = 'Ready to Print',
                    start_command_received = 1,
                    start_message_id = COALESCE(?, start_message_id),
                    updated_at = ?
                WHERE id = ?
                """,
                (external_message_id, utc_now_iso(), target["id"]),
            )
            updated = serialize_job_with_items(conn, conn.execute("SELECT * FROM jobs WHERE id = ?", (target["id"],)).fetchone())

        log_audit(
            f"customer:{norm_phone}",
            "customer_confirmed_awaiting_owner",
            f"Customer confirmed quote for {updated['job_code']}. Held safely for shop owner inspection & Start Print.",
            job_id=updated["id"],
            job_code=updated["job_code"],
        )
        await emit_event("job_updated", {"job_id": updated["id"], "job_code": updated["job_code"], "status": "Ready to Print"})

        msg = (
            f"Thank you! Your order {updated['job_code']} ({updated['original_filename']}) is confirmed "
            "and queued for our shop owner to inspect before printing.\n"
            f"{_format_job_summary(updated)}\n"
            "Nothing will be printed until the operator verifies your document and clicks Start Print."
        )
        reply = await _reply_to_customer(norm_phone, display_name, msg, related_job_id=updated["id"])
        return {"status": "awaiting_owner_approval", "intent": "start", "job": updated, "reply": reply["body"]}

    # --- Natural Language Print Instructions (Safety Rule 2: NEVER prints) ---
    if parsed.intent == "instructions":
        if not pending:
            reply = await _reply_to_customer(
                norm_phone, display_name,
                "Got your instructions! Please send your PDF or image document now, and our operator will review and start printing."
            )
            return {"status": "awaiting_document", "intent": "instructions", "reply": reply["body"]}

        target = pending[-1]
        if len(pending) > 1:
            needing_info = [j for j in pending if not j.get("settings_confirmed")]
            target = needing_info[-1] if needing_info else pending[-1]

        updated, ambiguity_notes = _apply_parsed_to_job(target["id"], parsed, text)
        log_audit(
            norm_phone,
            "instructions_parsed",
            f"Parsed '{text}' -> {updated.get('variant_count', 1)} set(s), copies={updated.get('copies')}, "
            f"color={updated.get('color_mode')}, duplex={updated.get('duplex_mode')}, size={updated.get('paper_size')}",
            job_id=updated["id"],
            job_code=updated["job_code"],
        )
        await emit_event("job_updated", {"job_id": updated["id"], "job_code": updated["job_code"]})

        if ambiguity_notes:
            reply_text = (
                f"Thanks! For {updated['job_code']} ({updated['original_filename']}):\n"
                + "\n".join(f"• {n}" for n in ambiguity_notes)
                + "\nPlease clarify so our shop operator can review your order."
            )
        elif updated["settings_confirmed"]:
            _mark_quote_confirmed(updated["id"], updated["settings_hash"])
            if len(pending) > 1:
                extra = f"\n(You have {len(pending)} pending jobs. Reply START {updated['job_code']} to confirm this one for operator review.)"
            else:
                extra = "\nReply START to confirm these details. Our shop operator will inspect and start printing."
            reply_text = (
                f"Your document '{updated['original_filename']}' ({updated['job_code']}) is ready for shop review.\n"
                f"{_format_job_summary(updated)}{extra}"
            )
        else:
            reply_text = _format_missing_prompt(updated)

        reply = await _reply_to_customer(norm_phone, display_name, reply_text, related_job_id=updated["id"])
        return {"status": "ok", "intent": "instructions", "job": updated, "reply": reply["body"]}

    # --- UNKNOWN MESSAGE ---
    if parsed.notes:
        reply_text = " ".join(parsed.notes)
    elif pending:
        latest = pending[-1]
        if latest["settings_confirmed"]:
            _mark_quote_confirmed(latest["id"], latest["settings_hash"])
            reply_text = (
                f"Your job {latest['job_code']} ({latest['original_filename']}) is waiting for shop review.\n"
                f"{_format_job_summary(latest)}\n"
                "Reply START to confirm details, send updated instructions, or reply CANCEL. Printing starts only when our shop operator clicks Start Print."
            )
        else:
            reply_text = _format_missing_prompt(latest)
    else:
        reply_text = "Welcome to XeroxFlow! Send a PDF or image to begin printing, or reply HELP for rates & instructions."

    reply = await _reply_to_customer(norm_phone, display_name, reply_text)
    return {"status": "ok", "intent": "unknown", "reply": reply["body"]}

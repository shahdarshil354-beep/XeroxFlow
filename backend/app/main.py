"""XeroxFlow FastAPI application: REST API, WebSocket live updates, Webhook & SPA serving."""
from __future__ import annotations

import asyncio
import csv
import io
import json
import mimetypes
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .auth import (
    create_session_token,
    extract_token_from_request,
    hash_password,
    mask_secret,
    verify_password,
    verify_session_token,
)
from .bridge import (
    ack_bridge_outbox,
    ensure_bridge_table_and_secret,
    fetch_pending_bridge_outbox,
    verify_bridge_secret,
)
from .config import (
    DATA_DIR,
    DEFAULT_OWNER_PASSWORD,
    FRONTEND_DIST_DIR,
    IS_FROZEN,
    PREVIEW_DIR,
    UPLOAD_DIR,
    VIRTUAL_PRINT_DIR,
    ensure_directories,
)
from .database import (
    db_session,
    get_all_settings,
    get_pricing,
    get_setting,
    init_db,
    log_audit,
    serialize_job,
    serialize_job_with_items,
    serialize_jobs_with_items,
    set_setting,
    utc_now_iso,
)
from .models import (
    ChangePasswordRequest,
    DefaultPrinterRequest,
    EmergencyStopRequest,
    JobItemsReplaceRequest,
    JobUpdateRequest,
    LoginRequest,
    PaymentUpdateRequest,
    PricingUpdateRequest,
    PrinterRoutingRequest,
    QueuePauseRequest,
    SettingsUpdateRequest,
    SimulateFailRequest,
    SimulatorTextRequest,
)
from .printer import detect_printers
from .relay_client import (
    build_wa_qr_link,
    check_hub_connection,
    generate_qr_svg,
    relay_background_loop,
    sync_once_from_hub,
)
from .retention import cleanup_expired_files
from .security import safe_storage_path
from .whatsapp import download_whatsapp_media, verify_webhook_signature
from .workflow import (
    _recalculate_job,
    _sync_single_item_from_job,
    dispatch_ready_jobs_after_resume,
    emit_event,
    process_incoming_document,
    process_incoming_text,
    register_broadcaster,
    replace_job_items,
    trigger_job_print,
)


# --- WebSocket Connection Hub ---
class ConnectionHub:
    def __init__(self) -> None:
        self._clients: Set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    async def broadcast(self, message: dict) -> None:
        dead: List[WebSocket] = []
        raw = json.dumps(message)
        for ws in list(self._clients):
            try:
                await ws.send_text(raw)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)


hub = ConnectionHub()


async def _retention_loop() -> None:
    while True:
        try:
            await asyncio.sleep(3600)
            cleanup_expired_files()
        except asyncio.CancelledError:
            break
        except Exception:
            pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_directories()
    init_db()
    ensure_bridge_table_and_secret()
    register_broadcaster(hub.broadcast)
    retention_task = asyncio.create_task(_retention_loop())
    relay_task = asyncio.create_task(relay_background_loop())
    yield
    relay_task.cancel()
    retention_task.cancel()


app = FastAPI(title="XeroxFlow API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _get_secret() -> str:
    return str(get_setting("session_secret", "xeroxflow-local-dev-secret"))


def require_owner(request: Request) -> dict:
    token = extract_token_from_request(request)
    payload = verify_session_token(token or "", _get_secret())
    if not payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    return payload


# ======================== HEALTH ========================
@app.get("/api/health")
def health_check():
    return {
        "status": "ok",
        "app": "XeroxFlow",
        "version": "1.0.0",
        "is_frozen": IS_FROZEN,
        "data_dir": str(DATA_DIR),
        "whatsapp_mode": get_setting("whatsapp_mode", "simulation"),
        "emergency_stop": bool(get_setting("emergency_stop", False)),
        "queue_paused": bool(get_setting("queue_paused", False)),
        "ts": utc_now_iso(),
    }


# ======================== AUTH ========================
@app.post("/api/auth/login")
def login(body: LoginRequest, response: Response):
    with db_session() as conn:
        user = conn.execute("SELECT * FROM users WHERE username = ?", (body.username.strip(),)).fetchone()
    if not user or not verify_password(body.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid username or password.")
    token = create_session_token(user["username"], user["role"], _get_secret())
    response.set_cookie("xf_token", token, httponly=True, samesite="lax", max_age=16 * 3600)
    log_audit(user["username"], "login", "Shop owner signed in.")
    return {
        "token": token,
        "username": user["username"],
        "role": user["role"],
        "require_password_change": bool(get_setting("require_default_password_change", False))
        and body.password == DEFAULT_OWNER_PASSWORD,
    }


@app.post("/api/auth/logout")
def logout(response: Response):
    response.delete_cookie("xf_token")
    return {"ok": True}


@app.get("/api/auth/me")
def me(owner: dict = Depends(require_owner)):
    return {
        "username": owner["u"],
        "role": owner["r"],
        "shop_name": get_setting("shop_name", "XeroxFlow Shop"),
        "require_password_change": bool(get_setting("require_default_password_change", False)),
    }


@app.post("/api/auth/change-password")
def change_password(body: ChangePasswordRequest, owner: dict = Depends(require_owner)):
    with db_session() as conn:
        user = conn.execute("SELECT * FROM users WHERE username = ?", (owner["u"],)).fetchone()
        if not user or not verify_password(body.current_password, user["password_hash"]):
            raise HTTPException(status_code=400, detail="Current password is incorrect.")
        conn.execute(
            "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
            (hash_password(body.new_password), utc_now_iso(), user["id"]),
        )
    set_setting("require_default_password_change", False)
    log_audit(owner["u"], "password_changed", "Owner password updated.")
    return {"ok": True}


# ======================== DASHBOARD OVERVIEW ========================
@app.get("/api/dashboard/summary")
def dashboard_summary(owner: dict = Depends(require_owner)):
    today_prefix = datetime.now().strftime("%Y-%m-%d")
    with db_session() as conn:
        all_rows = conn.execute("SELECT * FROM jobs ORDER BY id DESC").fetchall()
        jobs = [serialize_job(r) for r in all_rows]
        cust_count = conn.execute("SELECT COUNT(*) AS c FROM customers").fetchone()["c"]

    today_jobs = [j for j in jobs if str(j.get("created_at", "")).startswith(today_prefix)]
    completed_today = [j for j in today_jobs if j["status"] == "Completed"]
    pending_statuses = {"New Request", "Document Received", "Waiting for START", "Ready to Print", "Partially Completed"}

    status_counts: Dict[str, int] = {}
    for j in jobs:
        status_counts[j["status"]] = status_counts.get(j["status"], 0) + 1

    # Last 7 days volume & revenue for chart
    days = []
    for offset in range(6, -1, -1):
        day_str = (datetime.now() - timedelta(days=offset)).strftime("%Y-%m-%d")
        label = (datetime.now() - timedelta(days=offset)).strftime("%d %b")
        day_completed = [j for j in jobs if j["status"] == "Completed" and str(j.get("completed_at") or j.get("created_at", "")).startswith(day_str)]
        days.append({
            "date": day_str,
            "label": label,
            "jobs": len(day_completed),
            "sheets": sum(int(j.get("total_sheets") or 0) for j in day_completed),
            "revenue": round(sum(float(j.get("estimated_cost") or 0) for j in day_completed), 2),
        })

    settings = get_all_settings()
    return {
        "queue_paused": bool(settings.get("queue_paused", False)),
        "emergency_stop": bool(settings.get("emergency_stop", False)),
        "emergency_stop_reason": settings.get("emergency_stop_reason", ""),
        "whatsapp_mode": settings.get("whatsapp_mode", "simulation"),
        "default_printer": settings.get("default_printer", ""),
        "shop_name": settings.get("shop_name", ""),
        "metrics": {
            "active_queue": sum(1 for j in jobs if j["status"] in pending_statuses or j["status"] == "Printing"),
            "waiting_for_start": status_counts.get("Waiting for START", 0),
            "printing_now": status_counts.get("Printing", 0),
            "failed_jobs": status_counts.get("Failed", 0) + status_counts.get("Partially Completed", 0),
            "completed_today": len(completed_today),
            "total_copies_today": sum(int(j.get("copies") or 0) for j in completed_today),
            "total_sheets_today": sum(int(j.get("total_sheets") or 0) for j in completed_today),
            "revenue_today": round(sum(float(j.get("estimated_cost") or 0) for j in completed_today), 2),
            "pending_revenue_today": round(sum(float(j.get("estimated_cost") or 0) for j in today_jobs if j["status"] in pending_statuses), 2),
            "total_customers": int(cust_count),
        },
        "status_counts": status_counts,
        "daily_trend": days,
    }


# ======================== JOBS ========================
@app.get("/api/jobs")
def list_jobs(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    search: Optional[str] = None,
    phone: Optional[str] = None,
    limit: int = Query(default=150, le=500),
    owner: dict = Depends(require_owner),
):
    clauses: List[str] = []
    params: List[Any] = []
    if status_filter and status_filter != "all":
        if status_filter == "active":
            clauses.append("status IN ('New Request','Document Received','Waiting for START','Ready to Print','Printing','Partially Completed')")
        else:
            clauses.append("status = ?")
            params.append(status_filter)
    if phone:
        clauses.append("customer_phone = ?")
        params.append(phone)
    if search:
        like = f"%{search.strip()}%"
        clauses.append("(job_code LIKE ? OR customer_name LIKE ? OR customer_phone LIKE ? OR original_filename LIKE ?)")
        params.extend([like, like, like, like])

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db_session() as conn:
        rows = conn.execute(f"SELECT * FROM jobs {where} ORDER BY id DESC LIMIT ?", [*params, limit]).fetchall()
        jobs = serialize_jobs_with_items(conn, rows)
    return {"jobs": jobs}


@app.get("/api/jobs/{job_id}")
def get_job_detail(job_id: int, owner: dict = Depends(require_owner)):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found.")
        job = serialize_job_with_items(conn, row)
        logs = conn.execute("SELECT * FROM audit_logs WHERE job_id = ? ORDER BY id DESC LIMIT 50", (job_id,)).fetchall()
        msgs = conn.execute(
            "SELECT * FROM messages WHERE customer_phone = ? ORDER BY id DESC LIMIT 40",
            (job["customer_phone"],),
        ).fetchall()
    return {
        "job": job,
        "audit_logs": [dict(l) for l in logs],
        "messages": [dict(m) for m in reversed(msgs)],
    }


@app.patch("/api/jobs/{job_id}")
async def update_job(job_id: int, body: JobUpdateRequest, owner: dict = Depends(require_owner)):
    print_fields = ("copies", "color_mode", "duplex_mode", "paper_size", "page_range", "printer_name", "collate", "binding", "staple")
    has_print_fields = any(getattr(body, f) is not None for f in print_fields)

    with db_session() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found.")
        job = serialize_job_with_items(conn, row)

        if job["status"] in ("Printing", "Completed", "Cancelled") and has_print_fields:
            raise HTTPException(
                status_code=400,
                detail=f"Cannot modify print settings when job is {job['status']}. Payment status only may be updated.",
            )
        if has_print_fields and len(job.get("items") or []) > 1:
            raise HTTPException(
                status_code=400,
                detail="This job has multiple print sets. Use PUT /api/jobs/{id}/items (or the Print Sets editor) to modify them.",
            )

        updates: Dict[str, Any] = {}
        for field in ("copies", "color_mode", "duplex_mode", "paper_size", "page_range", "printer_name", "payment_status", "payment_method"):
            val = getattr(body, field)
            if val is not None:
                updates[field] = val
        for field in ("collate", "binding", "staple"):
            val = getattr(body, field)
            if val is not None:
                updates[field] = 1 if val else 0

        if updates:
            updates["updated_at"] = utc_now_iso()
            set_clause = ", ".join(f'"{k}" = ?' for k in updates.keys())
            conn.execute(f"UPDATE jobs SET {set_clause} WHERE id = ?", [*updates.values(), job_id])
            refreshed = serialize_job(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())
            if has_print_fields:
                _sync_single_item_from_job(conn, refreshed)
        updated = _recalculate_job(conn, job_id)

    log_audit(owner["u"], "job_updated", f"Updated fields: {', '.join(updates.keys())}", job_id=job_id, job_code=updated["job_code"])
    await emit_event("job_updated", {"job_id": job_id, "job_code": updated["job_code"]})
    return {"job": updated}


@app.put("/api/jobs/{job_id}/items")
async def update_job_items(job_id: int, body: JobItemsReplaceRequest, owner: dict = Depends(require_owner)):
    ok, msg, updated = replace_job_items(
        job_id=job_id,
        items_data=[it.model_dump() for it in body.items],
        actor=f"admin:{owner['u']}",
    )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    await emit_event("job_updated", {"job_id": job_id, "job_code": updated["job_code"] if updated else ""})
    return {"ok": True, "message": msg, "job": updated}


@app.post("/api/jobs/{job_id}/items/{item_id}/retry")
async def retry_single_job_item(job_id: int, item_id: int, owner: dict = Depends(require_owner)):
    if bool(get_setting("emergency_stop", False)):
        reason = get_setting("emergency_stop_reason", "") or "Emergency stop active"
        raise HTTPException(status_code=400, detail=f"Printing blocked by Master Emergency Stop ({reason}).")
    with db_session() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found.")
        job_status = str(row["status"])
        if job_status == "Cancelled":
            raise HTTPException(status_code=400, detail=f"Job {row['job_code']} was CANCELLED and cannot be retried.")
        if job_status == "Completed":
            raise HTTPException(status_code=400, detail=f"Job {row['job_code']} is already Completed.")
        it_row = conn.execute("SELECT * FROM job_items WHERE id = ? AND job_id = ?", (item_id, job_id)).fetchone()
        if not it_row:
            raise HTTPException(status_code=404, detail="Print set not found.")
        if it_row["status"] == "Completed":
            raise HTTPException(status_code=400, detail="This print set is already completed.")
        if it_row["status"] == "Cancelled":
            raise HTTPException(status_code=400, detail="This print set was cancelled and cannot be retried.")
        conn.execute(
            "UPDATE job_items SET status = 'Pending', error_message = '', updated_at = ? WHERE id = ?",
            (utc_now_iso(), item_id),
        )
        conn.execute(
            "UPDATE jobs SET status = 'Ready to Print', error_message = '', updated_at = ? WHERE id = ?",
            (utc_now_iso(), job_id),
        )
    ok, msg, updated = await trigger_job_print(
        job_id,
        actor=f"admin_retry_item:{owner['u']}",
        via_customer_start=False,
        only_item_id=item_id,
    )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg, "job": updated}


@app.post("/api/jobs/{job_id}/payment")
async def update_payment(job_id: int, body: PaymentUpdateRequest, owner: dict = Depends(require_owner)):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found.")
        conn.execute(
            "UPDATE jobs SET payment_status = ?, payment_method = ?, updated_at = ? WHERE id = ?",
            (body.payment_status, body.payment_method, utc_now_iso(), job_id),
        )
        updated = serialize_job(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())
    log_audit(owner["u"], "payment_updated", f"Payment marked {body.payment_status} ({body.payment_method or 'n/a'}).", job_id=job_id, job_code=updated["job_code"])
    await emit_event("job_updated", {"job_id": job_id, "job_code": updated["job_code"]})
    return {"job": updated}


@app.post("/api/jobs/{job_id}/admin-print")
async def admin_approve_print(job_id: int, owner: dict = Depends(require_owner)):
    ok, msg, job = await trigger_job_print(job_id, actor=f"admin:{owner['u']}", via_customer_start=False)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg, "job": job}


@app.post("/api/jobs/{job_id}/retry")
async def retry_job(job_id: int, owner: dict = Depends(require_owner)):
    if bool(get_setting("emergency_stop", False)):
        reason = get_setting("emergency_stop_reason", "") or "Emergency stop active"
        raise HTTPException(status_code=400, detail=f"Printing blocked by Master Emergency Stop ({reason}).")
    with db_session() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found.")
        job = serialize_job(row)
        if job["status"] not in ("Failed", "Partially Completed"):
            raise HTTPException(status_code=400, detail="Only Failed or Partially Completed jobs can be retried.")
        conn.execute(
            "UPDATE jobs SET status = 'Ready to Print', error_message = '', updated_at = ? WHERE id = ?",
            (utc_now_iso(), job_id),
        )
    ok, msg, updated = await trigger_job_print(job_id, actor=f"admin_retry:{owner['u']}", via_customer_start=False)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg, "job": updated}


@app.post("/api/jobs/{job_id}/cancel")
async def cancel_job(job_id: int, owner: dict = Depends(require_owner)):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found.")
        job = serialize_job(row)
        if job["status"] == "Completed":
            raise HTTPException(status_code=400, detail="Completed job cannot be cancelled.")
        conn.execute(
            "UPDATE jobs SET status = 'Cancelled', settings_confirmed = 0, updated_at = ? WHERE id = ?",
            (utc_now_iso(), job_id),
        )
        updated = serialize_job(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())
    log_audit(owner["u"], "job_cancelled", "Cancelled by shop owner from dashboard.", job_id=job_id, job_code=updated["job_code"])
    await emit_event("job_updated", {"job_id": job_id, "job_code": updated["job_code"], "status": "Cancelled"})
    return {"ok": True, "job": updated}


@app.get("/api/jobs/{job_id}/preview/{page_num}")
def get_job_preview(job_id: int, page_num: int, owner: dict = Depends(require_owner)):
    with db_session() as conn:
        row = conn.execute("SELECT job_code FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found.")
        job_code = row["job_code"]
    target = safe_storage_path(PREVIEW_DIR, f"{job_code}_p{page_num}.png")
    if not target.exists():
        raise HTTPException(status_code=404, detail="Preview not available.")
    return FileResponse(str(target), media_type="image/png")


@app.get("/api/jobs/{job_id}/file")
def download_job_file(job_id: int, owner: dict = Depends(require_owner)):
    with db_session() as conn:
        row = conn.execute("SELECT stored_filename, original_filename FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found.")
    target = safe_storage_path(UPLOAD_DIR, row["stored_filename"])
    if not target.exists():
        raise HTTPException(status_code=404, detail="File has been removed by retention cleanup.")
    mime, _ = mimetypes.guess_type(row["original_filename"])
    return FileResponse(
        str(target),
        media_type=mime or "application/octet-stream",
        filename=row["original_filename"],
    )


@app.get("/api/jobs/{job_id}/receipt")
def get_receipt_data(job_id: int, owner: dict = Depends(require_owner)):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found.")
        job = serialize_job_with_items(conn, row)
    settings = get_all_settings()
    return {
        "job": job,
        "shop": {
            "name": settings.get("shop_name", ""),
            "address": settings.get("shop_address", ""),
            "phone": settings.get("shop_phone", ""),
            "gstin": settings.get("shop_gstin", ""),
        },
        "generated_at": utc_now_iso(),
    }


# ======================== QUEUE & EMERGENCY CONTROLS ========================
@app.post("/api/queue/pause")
async def set_queue_pause(body: QueuePauseRequest, owner: dict = Depends(require_owner)):
    set_setting("queue_paused", body.paused)
    log_audit(owner["u"], "queue_paused" if body.paused else "queue_resumed", f"Queue paused={body.paused}")
    started = 0
    if not body.paused:
        started = await dispatch_ready_jobs_after_resume()
    await emit_event("queue_state", {"queue_paused": body.paused, "started": started})
    return {"queue_paused": body.paused, "resumed_jobs_started": started}


@app.post("/api/queue/emergency-stop")
async def set_emergency_stop(body: EmergencyStopRequest, owner: dict = Depends(require_owner)):
    set_setting("emergency_stop", body.active)
    set_setting("emergency_stop_reason", body.reason if body.active else "")
    if body.active:
        set_setting("queue_paused", True)
        # Immediately halt anything not yet completed back to Ready to Print? Keep explicit audit.
        log_audit(owner["u"], "emergency_stop_on", f"MASTER EMERGENCY STOP ACTIVATED. Reason: {body.reason or 'manual'}")
    else:
        log_audit(owner["u"], "emergency_stop_off", "Master Emergency Stop cleared by owner.")
    await emit_event("emergency_stop", {"active": body.active, "reason": body.reason})
    return {"emergency_stop": body.active, "queue_paused": bool(get_setting("queue_paused", False))}


# ======================== PRINTERS ========================
@app.get("/api/printers")
def get_printers(owner: dict = Depends(require_owner)):
    printers = detect_printers()
    default_printer = str(get_setting("default_printer", "Virtual Printer (XeroxFlow Simulator)"))
    artifacts = []
    if VIRTUAL_PRINT_DIR.exists():
        for p in sorted(VIRTUAL_PRINT_DIR.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True)[:25]:
            try:
                artifacts.append(json.loads(p.read_text(encoding="utf-8")))
            except Exception:
                pass
    return {
        "printers": printers,
        "default_printer": default_printer,
        "routing": {
            "default_printer": default_printer,
            "default_bw_printer": str(get_setting("default_bw_printer", "")),
            "default_color_printer": str(get_setting("default_color_printer", "")),
            "default_a3_printer": str(get_setting("default_a3_printer", "")),
        },
        "simulate_printer_fail_next": bool(get_setting("simulate_printer_fail_next", False)),
        "simulate_print_seconds": float(get_setting("simulate_print_seconds", 1.2) or 1.2),
        "virtual_artifacts": artifacts,
    }


@app.post("/api/printers/default")
async def set_default_printer(body: DefaultPrinterRequest, owner: dict = Depends(require_owner)):
    set_setting("default_printer", body.printer_name)
    log_audit(owner["u"], "printer_selected", f"Default printer changed to '{body.printer_name}'.")
    await emit_event("settings_updated", {"default_printer": body.printer_name})
    return {"default_printer": body.printer_name}


@app.post("/api/printers/routing")
async def set_printer_routing(body: PrinterRoutingRequest, owner: dict = Depends(require_owner)):
    updates = {}
    for k in ("default_printer", "default_bw_printer", "default_color_printer", "default_a3_printer"):
        val = getattr(body, k)
        if val is not None:
            set_setting(k, val.strip())
            updates[k] = val.strip()
    log_audit(owner["u"], "printer_routing_updated", f"Updated printer routing: {updates}")
    await emit_event("settings_updated", {"routing": updates})
    return {
        "routing": {
            "default_printer": str(get_setting("default_printer", "Virtual Printer (XeroxFlow Simulator)")),
            "default_bw_printer": str(get_setting("default_bw_printer", "")),
            "default_color_printer": str(get_setting("default_color_printer", "")),
            "default_a3_printer": str(get_setting("default_a3_printer", "")),
        }
    }


@app.post("/api/printers/simulate-fail")
def set_simulate_fail(body: SimulateFailRequest, owner: dict = Depends(require_owner)):
    set_setting("simulate_printer_fail_next", body.fail_next)
    return {"simulate_printer_fail_next": body.fail_next}


# ======================== CUSTOMERS, HISTORY & REPORTS ========================
@app.get("/api/customers")
def list_customers(owner: dict = Depends(require_owner)):
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM customers ORDER BY last_seen_at DESC").fetchall()
    return {"customers": [dict(r) for r in rows]}


@app.get("/api/reports/export-csv")
def export_csv(owner: dict = Depends(require_owner)):
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM jobs ORDER BY id DESC").fetchall()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Job Code", "Date", "Customer Name", "Phone", "File", "Pages", "Variants", "Copies",
        "Color", "Sides", "Size", "Page Range", "Sheets", "Binding", "Staple",
        "Discount (INR)", "GST (INR)", "Amount (INR)", "Payment", "Payment Method", "Status", "Printer", "Error",
    ])
    for r in rows:
        writer.writerow([
            r["job_code"], r["created_at"], r["customer_name"], r["customer_phone"],
            r["original_filename"], r["page_count"], r["variant_count"], r["copies"], r["color_mode"],
            r["duplex_mode"], r["paper_size"], r["page_range"], r["total_sheets"],
            "Yes" if r["binding"] else "No", "Yes" if r["staple"] else "No",
            r["discount"], r["gst_amount"], r["estimated_cost"],
            r["payment_status"], r["payment_method"], r["status"], r["printer_name"], r["error_message"],
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=xeroxflow_report.csv"},
    )


@app.get("/api/audit-logs")
def list_audit_logs(limit: int = Query(default=100, le=300), owner: dict = Depends(require_owner)):
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return {"logs": [dict(r) for r in rows]}


# ======================== PRICING & SETTINGS ========================
@app.get("/api/pricing")
def read_pricing(owner: dict = Depends(require_owner)):
    return {"pricing": get_pricing()}


@app.put("/api/pricing")
async def update_pricing(body: PricingUpdateRequest, owner: dict = Depends(require_owner)):
    current = get_pricing()
    current.update(body.pricing)
    set_setting("pricing", current)
    log_audit(owner["u"], "pricing_updated", "Shop pricing table updated.")
    await emit_event("settings_updated", {"pricing": True})
    return {"pricing": current}


@app.get("/api/settings")
def read_settings(owner: dict = Depends(require_owner)):
    raw = get_all_settings()
    safe = dict(raw)
    safe.pop("session_secret", None)
    safe.pop("pricing", None)
    # Mask sensitive WhatsApp credentials in responses
    safe["whatsapp_access_token_masked"] = mask_secret(str(raw.get("whatsapp_access_token", "")))
    safe["whatsapp_app_secret_masked"] = mask_secret(str(raw.get("whatsapp_app_secret", "")))
    safe["hub_api_key_masked"] = mask_secret(str(raw.get("hub_api_key", "")))
    safe["whatsapp_access_token"] = ""
    safe["whatsapp_app_secret"] = ""
    safe["hub_api_key"] = ""
    # Compute live bridge_connected staleness (heartbeat older than 30s -> disconnected)
    last_seen = str(safe.get("bridge_last_seen_at") or "").strip()
    if last_seen:
        try:
            seen_dt = datetime.fromisoformat(last_seen.replace("Z", "+00:00"))
            now_dt = datetime.now(seen_dt.tzinfo) if seen_dt.tzinfo else datetime.now()
            safe["bridge_connected"] = (now_dt - seen_dt).total_seconds() <= 30.0
        except Exception:
            safe["bridge_connected"] = False
    else:
        safe["bridge_connected"] = False
    return {"settings": safe}


@app.put("/api/settings")
async def update_settings(body: SettingsUpdateRequest, owner: dict = Depends(require_owner)):
    allowed_keys = {
        "shop_name", "shop_address", "shop_phone", "shop_gstin",
        "whatsapp_mode", "hub_url", "hub_shop_code", "hub_api_key", "hub_whatsapp_number",
        "whatsapp_phone_number_id", "whatsapp_access_token",
        "whatsapp_verify_token", "whatsapp_app_secret", "whatsapp_api_version",
        "default_printer", "default_bw_printer", "default_color_printer", "default_a3_printer",
        "strict_instruction_confirmation",
        "auto_default_paper_size", "retention_hours", "simulate_print_seconds",
    }
    valid_wa_modes = {"simulation", "local_bridge", "managed_hub", "cloud_api"}
    changed = []
    for k, v in body.updates.items():
        if k not in allowed_keys:
            continue
        if k == "whatsapp_mode" and str(v) not in valid_wa_modes:
            raise HTTPException(status_code=400, detail=f"Invalid whatsapp_mode '{v}'. Must be one of: {', '.join(sorted(valid_wa_modes))}.")
        if k == "retention_hours":
            try:
                hours = int(v)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="retention_hours must be an integer between 1 and 720.")
            if hours < 1 or hours > 720:
                raise HTTPException(status_code=400, detail="retention_hours must be between 1 and 720.")
            v = hours
        if k == "simulate_print_seconds":
            try:
                secs = float(v)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="simulate_print_seconds must be between 0 and 10.")
            if secs < 0 or secs > 10:
                raise HTTPException(status_code=400, detail="simulate_print_seconds must be between 0 and 10.")
            v = secs
        if k == "auto_default_paper_size" and str(v).upper() not in {"A4", "A3", "LETTER", "LEGAL"}:
            raise HTTPException(status_code=400, detail=f"Invalid paper size '{v}'.")
        # Preserve stored secrets if UI sends blank string
        if k in ("whatsapp_access_token", "whatsapp_app_secret", "hub_api_key") and not str(v).strip():
            continue
        set_setting(k, v)
        changed.append(k)
    log_audit(owner["u"], "settings_updated", f"Updated settings: {', '.join(changed)}")
    await emit_event("settings_updated", {"keys": changed})
    return {"ok": True, "updated": changed}


# ======================== MANAGED HUB CLIENT & COUNTER QR ========================
@app.get("/api/hub-client/status")
def hub_client_status(owner: dict = Depends(require_owner)):
    settings = get_all_settings()
    code = str(settings.get("hub_shop_code", "SHOP101")).strip().upper()
    wa_num = str(settings.get("hub_whatsapp_number", "918849019419")).strip()
    return {
        "whatsapp_mode": settings.get("whatsapp_mode", "simulation"),
        "hub_url": settings.get("hub_url", ""),
        "shop_code": code,
        "shop_name": settings.get("shop_name", ""),
        "whatsapp_number": wa_num,
        "wa_qr_link": build_wa_qr_link(wa_num, code),
        "hub_status": settings.get("hub_status", "not_configured"),
        "hub_last_sync_at": settings.get("hub_last_sync_at", ""),
        "hub_last_error": settings.get("hub_last_error", ""),
        "has_api_key": bool(str(settings.get("hub_api_key", "")).strip()),
    }


@app.post("/api/hub-client/sync-now")
async def hub_client_sync_now(owner: dict = Depends(require_owner)):
    info = await check_hub_connection()
    if info.get("ok"):
        sync_res = await sync_once_from_hub()
        info["sync"] = sync_res
    await emit_event("hub_status", {"status": info.get("status")})
    return info


@app.get("/api/hub-client/qr.svg")
def hub_client_qr_svg(owner: dict = Depends(require_owner)):
    code = str(get_setting("hub_shop_code", "SHOP101")).strip().upper()
    wa_num = str(get_setting("hub_whatsapp_number", "918849019419")).strip()
    link = build_wa_qr_link(wa_num, code)
    svg = generate_qr_svg(link, size=260)
    return Response(content=svg, media_type="image/svg+xml")


# ======================== LOCAL WHATSAPP QR BRIDGE (LOOPBACK ONLY) ========================
def _require_local_bridge(request: Request) -> None:
    host = request.client.host if request.client else ""
    if host not in {"127.0.0.1", "::1", "testclient"}:
        raise HTTPException(status_code=403, detail="Bridge endpoints accept loopback connections only.")
    secret = request.headers.get("X-Bridge-Secret", "")
    if not verify_bridge_secret(secret):
        raise HTTPException(status_code=401, detail="Invalid bridge secret.")


@app.post("/api/bridge/heartbeat")
async def bridge_heartbeat(request: Request):
    _require_local_bridge(request)
    set_setting("bridge_connected", True)
    set_setting("bridge_last_seen_at", utc_now_iso())
    if get_setting("whatsapp_mode", "simulation") != "local_bridge":
        set_setting("whatsapp_mode", "local_bridge")
    await emit_event("settings_updated", {"whatsapp_mode": "local_bridge", "bridge_connected": True})
    return {"ok": True, "whatsapp_mode": "local_bridge"}


@app.post("/api/bridge/text")
async def bridge_inbound_text(request: Request, body: SimulatorTextRequest):
    _require_local_bridge(request)
    set_setting("bridge_connected", True)
    set_setting("bridge_last_seen_at", utc_now_iso())
    if get_setting("whatsapp_mode", "simulation") != "local_bridge":
        set_setting("whatsapp_mode", "local_bridge")
    return await process_incoming_text(
        phone=body.phone,
        name=body.name,
        text=body.text,
        source="local_bridge",
        external_message_id=body.external_message_id,
    )


@app.post("/api/bridge/document")
async def bridge_inbound_document(
    request: Request,
    phone: str = Form(...),
    name: str = Form(default=""),
    caption: str = Form(default=""),
    external_message_id: str = Form(default=""),
    file: UploadFile = File(...),
):
    _require_local_bridge(request)
    set_setting("bridge_connected", True)
    set_setting("bridge_last_seen_at", utc_now_iso())
    if get_setting("whatsapp_mode", "simulation") != "local_bridge":
        set_setting("whatsapp_mode", "local_bridge")
    data = await file.read()
    return await process_incoming_document(
        phone=phone,
        name=name,
        filename=file.filename or "document.pdf",
        file_bytes=data,
        caption=caption,
        source="local_bridge",
        external_message_id=external_message_id or None,
    )


@app.get("/api/bridge/outbox")
def bridge_get_outbox(request: Request):
    _require_local_bridge(request)
    set_setting("bridge_connected", True)
    set_setting("bridge_last_seen_at", utc_now_iso())
    return {"messages": fetch_pending_bridge_outbox(limit=25)}


@app.post("/api/bridge/outbox/ack")
def bridge_ack_outbox(request: Request, payload: Dict[str, List[int]]):
    _require_local_bridge(request)
    ids = payload.get("ids") or []
    return {"acked": ack_bridge_outbox(ids)}


@app.post("/api/retention/run")
def run_retention(owner: dict = Depends(require_owner)):
    result = cleanup_expired_files()
    return result


# ======================== MESSAGES ========================
@app.get("/api/messages")
def get_messages(phone: Optional[str] = None, limit: int = Query(default=100, le=300), owner: dict = Depends(require_owner)):
    with db_session() as conn:
        if phone:
            rows = conn.execute(
                "SELECT * FROM messages WHERE customer_phone = ? ORDER BY id ASC LIMIT ?",
                (phone, limit),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM messages ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            rows = list(reversed(rows))
    return {"messages": [dict(r) for r in rows]}


# ======================== META WHATSAPP CLOUD API WEBHOOK ========================
@app.get("/api/webhook/whatsapp")
def whatsapp_webhook_verify(
    hub_mode: Optional[str] = Query(default=None, alias="hub.mode"),
    hub_verify_token: Optional[str] = Query(default=None, alias="hub.verify_token"),
    hub_challenge: Optional[str] = Query(default=None, alias="hub.challenge"),
):
    expected = str(get_setting("whatsapp_verify_token", ""))
    if hub_mode == "subscribe" and hub_verify_token and hub_verify_token == expected:
        return PlainTextResponse(content=hub_challenge or "", status_code=200)
    raise HTTPException(status_code=403, detail="Invalid webhook verify token.")


@app.post("/api/webhook/whatsapp")
async def whatsapp_webhook_receive(request: Request):
    raw_body = await request.body()
    app_secret = str(get_setting("whatsapp_app_secret", ""))
    sig = request.headers.get("X-Hub-Signature-256", "")
    if not verify_webhook_signature(raw_body, sig, app_secret):
        raise HTTPException(status_code=403, detail="Invalid webhook signature.")

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except Exception:
        return {"status": "ignored"}

    # Parse Meta WhatsApp Cloud API payload shape
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            contacts = {c.get("wa_id"): c.get("profile", {}).get("name", "") for c in value.get("contacts", [])}
            for msg in value.get("messages", []):
                sender = str(msg.get("from", ""))
                sender_name = contacts.get(sender, "")
                wamid = msg.get("id")
                mtype = msg.get("type")

                if mtype == "text":
                    body = (msg.get("text") or {}).get("body", "")
                    await process_incoming_text(sender, sender_name, body, source="cloud_api", external_message_id=wamid)
                elif mtype in ("document", "image"):
                    media_obj = msg.get(mtype) or {}
                    media_id = media_obj.get("id")
                    caption = media_obj.get("caption", "")
                    filename = media_obj.get("filename") or (
                        f"photo_{wamid or 'img'}.jpg" if mtype == "image" else f"doc_{wamid or 'file'}.pdf"
                    )
                    if media_id:
                        ok, file_bytes, mime, err = await download_whatsapp_media(media_id)
                        if ok and file_bytes:
                            if mtype == "image" and "." not in filename:
                                ext = mimetypes.guess_extension(mime) or ".jpg"
                                filename += ext
                            await process_incoming_document(
                                sender, sender_name, filename, file_bytes,
                                caption=caption, source="cloud_api", external_message_id=wamid,
                            )
                        else:
                            log_audit(sender, "media_download_failed", err or "Unknown download failure")

    return {"status": "ok"}


# ======================== WEBSOCKET LIVE UPDATES ========================
@app.websocket("/api/ws")
async def websocket_endpoint(ws: WebSocket):
    token = ws.query_params.get("token", "")
    if not verify_session_token(token, _get_secret()):
        await ws.close(code=4401)
        return
    await hub.connect(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        hub.disconnect(ws)
    except Exception:
        hub.disconnect(ws)


# ======================== FRONTEND STATIC SPA SERVING ========================
if FRONTEND_DIST_DIR.exists():
    assets_dir = FRONTEND_DIST_DIR / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found.")
        if full_path:
            try:
                candidate = safe_storage_path(FRONTEND_DIST_DIR, full_path)
                if candidate.is_file():
                    return FileResponse(str(candidate))
            except ValueError:
                pass
        return FileResponse(str(FRONTEND_DIST_DIR / "index.html"))

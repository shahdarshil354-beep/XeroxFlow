"""XeroxFlow Central Managed WhatsApp Relay Hub (Multi-Shop SaaS Router).

The founder configures the official Meta WhatsApp Business Cloud API ONCE here.
Each local photocopy shop only needs a Shop Code (e.g. SHOP101), a Shop Key, and
a printed Counter QR Sticker (`https://wa.me/<number>?text=SHOP101`).
No shop owner ever creates a Meta Developer account, webhook, or tunnel!
"""
from __future__ import annotations

import hashlib
import hmac
import mimetypes
import os
import re
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

import httpx
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field

from .database import (
    MEDIA_DIR,
    db_session,
    ensure_dirs,
    generate_api_key,
    generate_shop_code,
    get_shop_by_code,
    hash_api_key,
    init_hub_db,
    utc_now_iso,
    verify_api_key,
)

# Founder / Cloud API environment configuration
HUB_ADMIN_KEY = os.getenv("XF_HUB_ADMIN_KEY", "xf-hub-admin-dev-key")
HUB_WHATSAPP_NUMBER = re.sub(r"\D+", "", os.getenv("XF_HUB_WHATSAPP_NUMBER", "918849019419"))
META_PHONE_NUMBER_ID = os.getenv("XF_META_PHONE_NUMBER_ID", "")
META_ACCESS_TOKEN = os.getenv("XF_META_ACCESS_TOKEN", "")
META_VERIFY_TOKEN = os.getenv("XF_META_VERIFY_TOKEN", "xf-hub-verify-token")
META_APP_SECRET = os.getenv("XF_META_APP_SECRET", "")
META_API_VERSION = os.getenv("XF_META_API_VERSION", "v21.0")


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_dirs()
    init_hub_db()
    yield


app = FastAPI(title="XeroxFlow Central WhatsApp Relay Hub", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _normalize_phone(phone: str) -> str:
    digits = re.sub(r"\D+", "", phone or "")
    if len(digits) == 10:
        digits = "91" + digits
    return digits or "unknown"


def _meta_configured() -> bool:
    return bool(META_PHONE_NUMBER_ID and META_ACCESS_TOKEN)


def _verify_meta_signature(raw_body: bytes, signature_header: str) -> bool:
    if not META_APP_SECRET:
        return True
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(META_APP_SECRET.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.strip())


def _extract_shop_code(text: str) -> Optional[str]:
    """Detect explicit shop code selection like 'SHOP101', 'HI SHOP102', or 'XF-SHOP103'."""
    if not text:
        return None
    m = re.search(r"\b(?:XF[-_\s]?)?(SHOP\s*\d{2,6})\b", text, flags=re.IGNORECASE)
    if not m:
        return None
    return re.sub(r"\s+", "", m.group(1)).upper()


def _wa_link(shop_code: str) -> str:
    return f"https://wa.me/{HUB_WHATSAPP_NUMBER}?text={shop_code}"


async def _send_central_whatsapp(to_phone: str, body: str, shop_code: str = "HUB") -> dict:
    """Send message back to customer via single central Meta Cloud API (or log locally in dev)."""
    if not _meta_configured():
        with db_session() as conn:
            conn.execute(
                "INSERT INTO outbound_log (shop_code, to_phone, body, mode, status, info, created_at) VALUES (?, ?, ?, 'simulation', 'logged', 'Meta credentials not set on Hub', ?)",
                (shop_code, to_phone, body, utc_now_iso()),
            )
        return {"ok": True, "mode": "simulation", "info": "logged_in_hub"}

    url = f"https://graph.facebook.com/{META_API_VERSION}/{META_PHONE_NUMBER_ID}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to_phone,
        "type": "text",
        "text": {"preview_url": False, "body": body},
    }
    headers = {"Authorization": f"Bearer {META_ACCESS_TOKEN}", "Content-Type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, json=payload, headers=headers)
            ok = 200 <= resp.status_code < 300
            info = resp.text[:250] if not ok else (resp.json().get("messages", [{}])[0].get("id", "sent"))
    except Exception as exc:
        ok = False
        info = f"Network error: {exc}"

    with db_session() as conn:
        conn.execute(
            "INSERT INTO outbound_log (shop_code, to_phone, body, mode, status, info, created_at) VALUES (?, ?, ?, 'cloud_api', ?, ?, ?)",
            (shop_code, to_phone, body, "sent" if ok else "failed", info, utc_now_iso()),
        )
    return {"ok": ok, "mode": "cloud_api", "info": info}


async def _download_meta_media(media_id: str) -> tuple[bool, bytes, str, str]:
    if not META_ACCESS_TOKEN:
        return False, b"", "", "META_ACCESS_TOKEN not configured on Hub."
    headers = {"Authorization": f"Bearer {META_ACCESS_TOKEN}"}
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            meta_r = await client.get(f"https://graph.facebook.com/{META_API_VERSION}/{media_id}", headers=headers)
            if meta_r.status_code != 200:
                return False, b"", "", f"Meta media lookup failed: HTTP {meta_r.status_code}"
            meta = meta_r.json()
            dl_url = meta.get("url")
            mime = meta.get("mime_type", "")
            if not dl_url:
                return False, b"", "", "Meta media URL missing."
            file_r = await client.get(dl_url, headers=headers)
            if file_r.status_code != 200:
                return False, b"", "", f"Meta media download failed: HTTP {file_r.status_code}"
            return True, file_r.content, mime, ""
    except Exception as exc:
        return False, b"", "", str(exc)


def require_hub_admin(x_hub_admin_key: Optional[str] = Header(default=None)) -> None:
    if not x_hub_admin_key or not hmac.compare_digest(x_hub_admin_key, HUB_ADMIN_KEY):
        raise HTTPException(status_code=401, detail="Invalid Hub admin key.")


def require_shop_agent(
    x_shop_code: Optional[str] = Header(default=None),
    x_shop_key: Optional[str] = Header(default=None),
) -> dict:
    if not x_shop_code or not x_shop_key:
        raise HTTPException(status_code=401, detail="Missing X-Shop-Code or X-Shop-Key header.")
    shop = get_shop_by_code(x_shop_code)
    if not shop or not shop["active"] or not verify_api_key(x_shop_key, shop["api_key_hash"]):
        raise HTTPException(status_code=401, detail="Invalid or inactive shop credentials.")
    with db_session() as conn:
        conn.execute("UPDATE shops SET last_seen_at = ? WHERE shop_code = ?", (utc_now_iso(), shop["shop_code"]))
    return shop


def _save_relay_media(data: bytes, filename: str) -> str:
    ext = Path(filename or "file.pdf").suffix.lower() or ".bin"
    if not re.match(r"^\.[a-z0-9]{1,8}$", ext):
        ext = ".bin"
    stored = f"{uuid.uuid4().hex}{ext}"
    path = MEDIA_DIR / stored
    path.write_bytes(data)
    return str(path)


async def _route_inbound_event(
    customer_phone: str,
    customer_name: str,
    event_type: str,
    text_body: str = "",
    filename: str = "",
    mime_type: str = "",
    file_bytes: Optional[bytes] = None,
    external_message_id: Optional[str] = None,
) -> dict:
    """
    Core multi-shop routing logic:
    1. If customer message contains a Shop Code (from scanning counter QR), bind customer -> that shop!
    2. Otherwise look up customer's current active shop route.
    3. If customer hasn't selected a shop yet, ask them to scan the shop's QR code / send Shop Code.
    4. Queue the event strictly inside that shop's isolated relay inbox.
    """
    phone = _normalize_phone(customer_phone)
    name = (customer_name or "").strip() or f"+{phone}"
    code_hint = _extract_shop_code(text_body)

    if code_hint:
        shop = get_shop_by_code(code_hint)
        if not shop or not shop["active"]:
            reply = f"Sorry, shop code '{code_hint}' was not found or is inactive. Please scan the QR code on the shop counter."
            await _send_central_whatsapp(phone, reply, shop_code="HUB")
            return {"status": "shop_not_found", "reply": reply}

        with db_session() as conn:
            conn.execute(
                """
                INSERT INTO customer_routes (customer_phone, shop_code, customer_name, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(customer_phone) DO UPDATE SET
                    shop_code = excluded.shop_code,
                    customer_name = excluded.customer_name,
                    updated_at = excluded.updated_at
                """,
                (phone, shop["shop_code"], name, utc_now_iso()),
            )

        # If this was purely a shop-selection message (from tapping the QR link), welcome immediately!
        stripped = re.sub(r"\b(?:hi|hello|hey|xf[-_\s]?|shop\s*\d{2,6}|connect|print)\b", "", text_body, flags=re.IGNORECASE).strip()
        if event_type == "text" and len(stripped) < 4:
            reply = (
                f"Connected to {shop['shop_name']} ({shop['shop_code']})!\n"
                "Now send your PDF or image document, followed by your print instructions.\n"
                "Nothing will be printed until you reply START."
            )
            await _send_central_whatsapp(phone, reply, shop_code=shop["shop_code"])
            return {"status": "connected", "shop_code": shop["shop_code"], "reply": reply}
        target_shop = shop
    else:
        with db_session() as conn:
            route = conn.execute("SELECT * FROM customer_routes WHERE customer_phone = ?", (phone,)).fetchone()
        if not route:
            reply = (
                "Welcome to XeroxFlow!\n"
                "Please scan the QR code on your photocopy shop's counter (or reply with the Shop Code, e.g. SHOP101) "
                "so we send your document to the right shop."
            )
            await _send_central_whatsapp(phone, reply, shop_code="HUB")
            return {"status": "unrouted", "reply": reply}
        target_shop = get_shop_by_code(route["shop_code"])
        if not target_shop or not target_shop["active"]:
            reply = "Your previously selected shop is inactive. Please scan a new shop QR code."
            await _send_central_whatsapp(phone, reply, shop_code="HUB")
            return {"status": "shop_inactive", "reply": reply}

    # Check duplicate delivery
    with db_session() as conn:
        if external_message_id:
            dup = conn.execute(
                "SELECT id FROM relay_events WHERE external_message_id = ?", (external_message_id,)
            ).fetchone()
            if dup:
                return {"status": "duplicate_ignored", "shop_code": target_shop["shop_code"]}

        media_path = ""
        if file_bytes:
            media_path = _save_relay_media(file_bytes, filename or "document.pdf")

        cur = conn.execute(
            """
            INSERT INTO relay_events (
                shop_code, external_message_id, customer_phone, customer_name,
                event_type, text_body, filename, mime_type, media_path, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                target_shop["shop_code"],
                external_message_id,
                phone,
                name,
                event_type,
                text_body,
                filename,
                mime_type,
                media_path,
                utc_now_iso(),
            ),
        )
        event_id = int(cur.lastrowid)

    return {"status": "queued", "shop_code": target_shop["shop_code"], "event_id": event_id}


# ======================== SCHEMAS ========================
class CreateShopRequest(BaseModel):
    shop_name: str = Field(min_length=2, max_length=120)
    owner_phone: str = ""
    shop_code: Optional[str] = None


class PollAckRequest(BaseModel):
    ack_event_ids: list[int] = []
    limit: int = Field(default=20, ge=1, le=50)


class AgentReplyRequest(BaseModel):
    to_phone: str
    body: str


class SimulateInboundRequest(BaseModel):
    customer_phone: str
    customer_name: str = ""
    text: str


# ======================== HEALTH ========================
@app.get("/api/hub/health")
def hub_health():
    return {
        "status": "ok",
        "service": "XeroxFlow Central Relay Hub",
        "version": "1.0.0",
        "meta_configured": _meta_configured(),
        "whatsapp_number": HUB_WHATSAPP_NUMBER,
        "ts": utc_now_iso(),
    }


# ======================== FOUNDER ADMIN API ========================
@app.get("/api/hub/admin/shops")
def admin_list_shops(_: None = Depends(require_hub_admin)):
    with db_session() as conn:
        rows = conn.execute("SELECT shop_code, shop_name, owner_phone, active, last_seen_at, created_at FROM shops ORDER BY created_at DESC").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["active"] = bool(d["active"])
            d["wa_qr_link"] = _wa_link(d["shop_code"])
            out.append(d)
    return {"shops": out}


@app.post("/api/hub/admin/shops")
def admin_create_shop(body: CreateShopRequest, _: None = Depends(require_hub_admin)):
    with db_session() as conn:
        if body.shop_code:
            code = re.sub(r"[^A-Z0-9]", "", body.shop_code.upper())
            if not code:
                raise HTTPException(status_code=400, detail="Invalid shop code.")
            if conn.execute("SELECT 1 FROM shops WHERE shop_code = ?", (code,)).fetchone():
                raise HTTPException(status_code=409, detail=f"Shop code '{code}' already exists.")
        else:
            code = generate_shop_code(conn)
        api_key = generate_api_key()
        now = utc_now_iso()
        conn.execute(
            "INSERT INTO shops (shop_code, shop_name, owner_phone, api_key_hash, active, created_at) VALUES (?, ?, ?, ?, 1, ?)",
            (code, body.shop_name.strip(), body.owner_phone.strip(), hash_api_key(api_key), now),
        )
    return {
        "shop_code": code,
        "shop_name": body.shop_name.strip(),
        "shop_api_key": api_key,
        "whatsapp_number": HUB_WHATSAPP_NUMBER,
        "wa_qr_link": _wa_link(code),
        "note": "Save shop_api_key now — it is hashed in the database and cannot be read again.",
    }


@app.delete("/api/hub/admin/shops/{shop_code}")
def admin_deactivate_shop(shop_code: str, _: None = Depends(require_hub_admin)):
    code = shop_code.upper().strip()
    with db_session() as conn:
        cur = conn.execute("UPDATE shops SET active = 0 WHERE shop_code = ?", (code,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Shop not found.")
    return {"ok": True, "shop_code": code, "active": False}


# ======================== SHOP PC AGENT API ========================
@app.get("/api/hub/agent/info")
def agent_info(shop: dict = Depends(require_shop_agent)):
    return {
        "ok": True,
        "shop_code": shop["shop_code"],
        "shop_name": shop["shop_name"],
        "whatsapp_number": HUB_WHATSAPP_NUMBER,
        "wa_qr_link": _wa_link(shop["shop_code"]),
        "meta_configured": _meta_configured(),
    }


@app.post("/api/hub/agent/poll")
def agent_poll(body: PollAckRequest, shop: dict = Depends(require_shop_agent)):
    code = shop["shop_code"]
    # Acknowledge processed events & wipe temporary relay media bytes immediately for privacy!
    if body.ack_event_ids:
        with db_session() as conn:
            for eid in body.ack_event_ids:
                row = conn.execute(
                    "SELECT media_path FROM relay_events WHERE id = ? AND shop_code = ?",
                    (eid, code),
                ).fetchone()
                if row:
                    mp = row["media_path"]
                    if mp and Path(mp).exists():
                        try:
                            Path(mp).unlink()
                        except Exception:
                            pass
                    conn.execute(
                        "UPDATE relay_events SET delivered = 1, delivered_at = ?, media_path = '' WHERE id = ? AND shop_code = ?",
                        (utc_now_iso(), eid, code),
                    )

    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT id, external_message_id, customer_phone, customer_name,
                   event_type, text_body, filename, mime_type,
                   (CASE WHEN media_path != '' THEN 1 ELSE 0 END) AS has_media,
                   created_at
            FROM relay_events
            WHERE shop_code = ? AND delivered = 0
            ORDER BY id ASC
            LIMIT ?
            """,
            (code, body.limit),
        ).fetchall()
    return {
        "shop_code": code,
        "whatsapp_number": HUB_WHATSAPP_NUMBER,
        "wa_qr_link": _wa_link(code),
        "events": [dict(r) for r in rows],
    }


@app.get("/api/hub/agent/media/{event_id}")
def agent_download_media(event_id: int, shop: dict = Depends(require_shop_agent)):
    with db_session() as conn:
        row = conn.execute(
            "SELECT filename, mime_type, media_path FROM relay_events WHERE id = ? AND shop_code = ?",
            (event_id, shop["shop_code"]),
        ).fetchone()
    if not row or not row["media_path"]:
        raise HTTPException(status_code=404, detail="Media not found.")
    path = Path(row["media_path"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="Media expired or already retrieved.")
    return FileResponse(str(path), media_type=row["mime_type"] or "application/octet-stream", filename=row["filename"] or path.name)


@app.post("/api/hub/agent/reply")
async def agent_reply(body: AgentReplyRequest, shop: dict = Depends(require_shop_agent)):
    return await _send_central_whatsapp(
        to_phone=_normalize_phone(body.to_phone),
        body=body.body,
        shop_code=shop["shop_code"],
    )


# ======================== SINGLE OFFICIAL META WEBHOOK ========================
@app.get("/api/hub/webhook/whatsapp")
def hub_webhook_verify(
    hub_mode: Optional[str] = Query(default=None, alias="hub.mode"),
    hub_verify_token: Optional[str] = Query(default=None, alias="hub.verify_token"),
    hub_challenge: Optional[str] = Query(default=None, alias="hub.challenge"),
):
    if hub_mode == "subscribe" and hub_verify_token == META_VERIFY_TOKEN:
        return PlainTextResponse(content=hub_challenge or "", status_code=200)
    raise HTTPException(status_code=403, detail="Invalid Hub webhook verify token.")


@app.post("/api/hub/webhook/whatsapp")
async def hub_webhook_receive(request: Request):
    import json

    raw = await request.body()
    sig = request.headers.get("X-Hub-Signature-256", "")
    if not _verify_meta_signature(raw, sig):
        raise HTTPException(status_code=403, detail="Invalid webhook signature.")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except Exception:
        return {"status": "ignored"}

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
                    await _route_inbound_event(
                        customer_phone=sender,
                        customer_name=sender_name,
                        event_type="text",
                        text_body=(msg.get("text") or {}).get("body", ""),
                        external_message_id=wamid,
                    )
                elif mtype in ("document", "image"):
                    media_obj = msg.get(mtype) or {}
                    media_id = media_obj.get("id")
                    caption = media_obj.get("caption", "")
                    filename = media_obj.get("filename") or (
                        f"photo_{wamid or 'img'}.jpg" if mtype == "image" else f"doc_{wamid or 'file'}.pdf"
                    )
                    if media_id:
                        ok, content, mime, err = await _download_meta_media(media_id)
                        if ok and content:
                            if mtype == "image" and "." not in filename:
                                filename += mimetypes.guess_extension(mime) or ".jpg"
                            await _route_inbound_event(
                                customer_phone=sender,
                                customer_name=sender_name,
                                event_type=mtype,
                                text_body=caption,
                                filename=filename,
                                mime_type=mime,
                                file_bytes=content,
                                external_message_id=wamid,
                            )
                        else:
                            await _send_central_whatsapp(sender, f"Sorry, could not download your file ({err}). Please try sending it again.")

    return {"status": "ok"}


# ======================== LOCAL MULTI-SHOP TEST SIMULATOR ========================
@app.post("/api/hub/simulate/inbound")
async def hub_simulate_inbound(body: SimulateInboundRequest):
    return await _route_inbound_event(
        customer_phone=body.customer_phone,
        customer_name=body.customer_name,
        event_type="text",
        text_body=body.text,
        external_message_id=f"hubsim_{uuid.uuid4().hex[:12]}",
    )


@app.post("/api/hub/simulate/document")
async def hub_simulate_document(
    customer_phone: str = Form(...),
    customer_name: str = Form(default=""),
    caption: str = Form(default=""),
    file: UploadFile = File(...),
):
    data = await file.read()
    return await _route_inbound_event(
        customer_phone=customer_phone,
        customer_name=customer_name,
        event_type="document",
        text_body=caption,
        filename=file.filename or "document.pdf",
        mime_type=file.content_type or "application/pdf",
        file_bytes=data,
        external_message_id=f"hubsim_{uuid.uuid4().hex[:12]}",
    )


@app.get("/api/hub/outbound-log")
def hub_outbound_log(limit: int = Query(default=50, le=200)):
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM outbound_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return {"messages": [dict(r) for r in rows]}

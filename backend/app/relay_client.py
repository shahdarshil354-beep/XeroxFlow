"""Background Relay Client connecting a local shop PC to the XeroxFlow Central WhatsApp Hub.

Allows any local photocopy shop to receive real WhatsApp messages & PDFs behind
shop Wi-Fi / 4G hotspot NAT with ZERO Meta Developer setup, ZERO tokens to manage,
and ZERO ngrok / port forwarding required!
"""
from __future__ import annotations

import asyncio
import re
from typing import Dict, List, Tuple

import httpx
from reportlab.graphics import renderSVG
from reportlab.graphics.barcode import qr
from reportlab.graphics.shapes import Drawing

from .database import get_all_settings, get_setting, log_audit, set_setting, utc_now_iso

_SYNC_LOCK = asyncio.Lock()


def build_wa_qr_link(whatsapp_number: str, shop_code: str) -> str:
    digits = re.sub(r"\D+", "", whatsapp_number or "") or "918849019419"
    code = (shop_code or "SHOP101").strip().upper()
    return f"https://wa.me/{digits}?text={code}"


def generate_qr_svg(content: str, size: int = 240) -> str:
    """Generate a crisp vector SVG QR code using ReportLab (no native Cairo dependency)."""
    widget = qr.QrCodeWidget(content, barLevel="M")
    bounds = widget.getBounds()
    w = bounds[2] - bounds[0]
    h = bounds[3] - bounds[1]
    scale_x = size / float(w) if w else 1.0
    scale_y = size / float(h) if h else 1.0
    drawing = Drawing(size, size, transform=[scale_x, 0, 0, scale_y, -bounds[0] * scale_x, -bounds[1] * scale_y])
    drawing.add(widget)
    raw = renderSVG.drawToString(drawing)
    return raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)


def _hub_headers(settings: dict) -> Dict[str, str]:
    return {
        "X-Shop-Code": str(settings.get("hub_shop_code", "")).strip().upper(),
        "X-Shop-Key": str(settings.get("hub_api_key", "")).strip(),
    }


def _clean_hub_url(url: str) -> str:
    return str(url or "").strip().rstrip("/")


async def send_reply_via_hub(to_phone: str, body: str) -> Tuple[bool, str, str]:
    """Send an outbound WhatsApp reply through the founder's Central Relay Hub."""
    settings = get_all_settings()
    hub_url = _clean_hub_url(settings.get("hub_url", ""))
    shop_code = str(settings.get("hub_shop_code", "")).strip()
    shop_key = str(settings.get("hub_api_key", "")).strip()
    if not hub_url or not shop_code or not shop_key:
        return False, "managed_hub", "Hub URL, Shop Code, or Shop Key is not configured."

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{hub_url}/api/hub/agent/reply",
                json={"to_phone": to_phone, "body": body},
                headers=_hub_headers(settings),
            )
            if 200 <= resp.status_code < 300:
                data = resp.json()
                return bool(data.get("ok", True)), "managed_hub", str(data.get("info", "sent"))
            return False, "managed_hub", f"Hub HTTP {resp.status_code}: {resp.text[:200]}"
    except Exception as exc:
        return False, "managed_hub", f"Hub network error: {exc}"


async def check_hub_connection() -> dict:
    """Verify credentials & fetch WhatsApp number / QR link from Central Hub."""
    settings = get_all_settings()
    hub_url = _clean_hub_url(settings.get("hub_url", ""))
    shop_code = str(settings.get("hub_shop_code", "")).strip().upper()
    shop_key = str(settings.get("hub_api_key", "")).strip()
    if not hub_url or not shop_code or not shop_key:
        set_setting("hub_status", "not_configured")
        set_setting("hub_last_error", "Enter Hub URL, Shop Code, and Shop Key.")
        return {"ok": False, "status": "not_configured", "error": "Enter Hub URL, Shop Code, and Shop Key."}

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{hub_url}/api/hub/agent/info", headers=_hub_headers(settings))
            if resp.status_code == 200:
                data = resp.json()
                set_setting("hub_status", "connected")
                set_setting("hub_last_error", "")
                set_setting("hub_last_sync_at", utc_now_iso())
                if data.get("whatsapp_number"):
                    set_setting("hub_whatsapp_number", data["whatsapp_number"])
                return {
                    "ok": True,
                    "status": "connected",
                    "shop_code": data.get("shop_code", shop_code),
                    "shop_name": data.get("shop_name", ""),
                    "whatsapp_number": data.get("whatsapp_number", ""),
                    "wa_qr_link": data.get("wa_qr_link", build_wa_qr_link(data.get("whatsapp_number", ""), shop_code)),
                    "meta_configured": bool(data.get("meta_configured", False)),
                }
            msg = f"Hub returned HTTP {resp.status_code}: {resp.text[:160]}"
            set_setting("hub_status", "error")
            set_setting("hub_last_error", msg)
            return {"ok": False, "status": "error", "error": msg}
    except Exception as exc:
        msg = f"Cannot reach Hub: {exc}"
        set_setting("hub_status", "offline")
        set_setting("hub_last_error", msg)
        return {"ok": False, "status": "offline", "error": msg}


async def sync_once_from_hub() -> dict:
    """Poll Central Hub once, ingest pending texts/documents safely, and ACK processed IDs."""
    from .workflow import emit_event, process_incoming_document, process_incoming_text

    if _SYNC_LOCK.locked():
        return {"ok": True, "processed": 0, "skipped": "already_syncing"}

    async with _SYNC_LOCK:
        settings = get_all_settings()
        if settings.get("whatsapp_mode") != "managed_hub":
            return {"ok": False, "processed": 0, "error": "Not in Managed Hub mode."}

        hub_url = _clean_hub_url(settings.get("hub_url", ""))
        shop_code = str(settings.get("hub_shop_code", "")).strip().upper()
        shop_key = str(settings.get("hub_api_key", "")).strip()
        if not hub_url or not shop_code or not shop_key:
            set_setting("hub_status", "not_configured")
            return {"ok": False, "processed": 0, "error": "Hub credentials missing."}

        headers = _hub_headers(settings)
        last_acks: List[int] = list(get_setting("_hub_pending_acks", []) or [])

        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                poll_resp = await client.post(
                    f"{hub_url}/api/hub/agent/poll",
                    json={"ack_event_ids": last_acks, "limit": 20},
                    headers=headers,
                )
                if poll_resp.status_code != 200:
                    err = f"Hub HTTP {poll_resp.status_code}"
                    set_setting("hub_status", "error")
                    set_setting("hub_last_error", err)
                    return {"ok": False, "processed": 0, "error": err}

                data = poll_resp.json()
                set_setting("_hub_pending_acks", [])
                set_setting("hub_status", "connected")
                set_setting("hub_last_error", "")
                set_setting("hub_last_sync_at", utc_now_iso())
                if data.get("whatsapp_number"):
                    set_setting("hub_whatsapp_number", data["whatsapp_number"])

                events = data.get("events") or []
                processed_ids: List[int] = []
                for evt in events:
                    eid = int(evt["id"])
                    phone = str(evt.get("customer_phone", ""))
                    name = str(evt.get("customer_name", ""))
                    wamid = evt.get("external_message_id") or f"hub_evt_{eid}"
                    etype = evt.get("event_type", "text")
                    text_body = str(evt.get("text_body", ""))

                    if etype == "text":
                        await process_incoming_text(
                            phone=phone,
                            name=name,
                            text=text_body,
                            source="managed_hub",
                            external_message_id=wamid,
                        )
                        processed_ids.append(eid)
                    elif etype in ("document", "image"):
                        media_r = await client.get(f"{hub_url}/api/hub/agent/media/{eid}", headers=headers)
                        if media_r.status_code == 200:
                            filename = str(evt.get("filename") or ("photo.jpg" if etype == "image" else "document.pdf"))
                            await process_incoming_document(
                                phone=phone,
                                name=name,
                                filename=filename,
                                file_bytes=media_r.content,
                                caption=text_body,
                                source="managed_hub",
                                external_message_id=wamid,
                            )
                            processed_ids.append(eid)
                        else:
                            log_audit(phone, "hub_media_error", f"Failed to pull Hub media for event {eid}: HTTP {media_r.status_code}")

                if processed_ids:
                    # Immediately acknowledge so Hub wipes buffered customer files from cloud disk!
                    try:
                        await client.post(
                            f"{hub_url}/api/hub/agent/poll",
                            json={"ack_event_ids": processed_ids, "limit": 1},
                            headers=headers,
                        )
                    except Exception:
                        # Retry ACK on next poll tick
                        set_setting("_hub_pending_acks", processed_ids)
                    await emit_event("hub_synced", {"processed": len(processed_ids)})

                return {"ok": True, "processed": len(processed_ids), "status": "connected"}
        except Exception as exc:
            msg = f"Offline / reconnecting: {exc}"
            set_setting("hub_status", "offline")
            set_setting("hub_last_error", msg)
            return {"ok": False, "processed": 0, "error": msg}


async def relay_background_loop() -> None:
    """Continuously sync with Central Hub whenever whatsapp_mode == 'managed_hub'."""
    while True:
        try:
            mode = get_setting("whatsapp_mode", "simulation")
            interval = max(2.0, float(get_setting("hub_poll_seconds", 3.0) or 3.0))
            if mode == "managed_hub":
                await sync_once_from_hub()
            await asyncio.sleep(interval)
        except asyncio.CancelledError:
            break
        except Exception:
            await asyncio.sleep(5.0)

"""WhatsApp Business Cloud API integration + Simulation outbound handler."""
from __future__ import annotations

import hashlib
import hmac
from typing import Optional, Tuple

import httpx

from .database import get_all_settings


def verify_webhook_signature(raw_body: bytes, signature_header: str, app_secret: str) -> bool:
    """Verify Meta X-Hub-Signature-256 HMAC-SHA256 webhook signature."""
    if not app_secret:
        # Allow unsigned payloads only when app_secret is not configured (MVP dev setup)
        return True
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.strip())


async def send_whatsapp_text(to_phone: str, body: str) -> Tuple[bool, str, str]:
    """
    Send a WhatsApp text reply.
    In simulation mode, returns immediately as delivered locally.
    In cloud_api mode, calls Meta Graph API /{phone_number_id}/messages.
    Returns: (ok, source, info_or_error)
    """
    settings = get_all_settings()
    mode = settings.get("whatsapp_mode", "simulation")
    if mode == "local_bridge":
        from .bridge import queue_bridge_outbound
        msg_id = queue_bridge_outbound(to_phone, body)
        return True, "local_bridge", f"queued_outbox_{msg_id}"
    if mode == "managed_hub":
        from .relay_client import send_reply_via_hub
        return await send_reply_via_hub(to_phone, body)

    phone_id = str(settings.get("whatsapp_phone_number_id", "")).strip()
    token = str(settings.get("whatsapp_access_token", "")).strip()
    api_ver = str(settings.get("whatsapp_api_version", "v21.0")).strip() or "v21.0"

    if mode != "cloud_api" or not phone_id or not token:
        return True, "simulation", "delivered_to_simulator"

    url = f"https://graph.facebook.com/{api_ver}/{phone_id}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to_phone,
        "type": "text",
        "text": {"preview_url": False, "body": body},
    }
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, json=payload, headers=headers)
            if 200 <= resp.status_code < 300:
                data = resp.json()
                wamid = ""
                msgs = data.get("messages") or []
                if msgs:
                    wamid = msgs[0].get("id", "")
                return True, "cloud_api", wamid or "sent"
            return False, "cloud_api", f"HTTP {resp.status_code}: {resp.text[:250]}"
    except Exception as exc:
        return False, "cloud_api", f"Network error: {exc}"


async def download_whatsapp_media(media_id: str) -> Tuple[bool, Optional[bytes], str, str]:
    """
    Download an incoming WhatsApp Cloud API media file by ID.
    Returns: (ok, file_bytes, mime_or_filename, error)
    """
    settings = get_all_settings()
    token = str(settings.get("whatsapp_access_token", "")).strip()
    api_ver = str(settings.get("whatsapp_api_version", "v21.0")).strip() or "v21.0"
    if not token:
        return False, None, "", "WhatsApp access token not configured."

    meta_url = f"https://graph.facebook.com/{api_ver}/{media_id}"
    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            meta_resp = await client.get(meta_url, headers=headers)
            if meta_resp.status_code != 200:
                return False, None, "", f"Failed to fetch media URL: HTTP {meta_resp.status_code}"
            meta = meta_resp.json()
            dl_url = meta.get("url")
            mime = meta.get("mime_type", "")
            if not dl_url:
                return False, None, "", "Media metadata missing download URL."
            file_resp = await client.get(dl_url, headers=headers)
            if file_resp.status_code != 200:
                return False, None, "", f"Failed to download media bytes: HTTP {file_resp.status_code}"
            return True, file_resp.content, mime, ""
    except Exception as exc:
        return False, None, "", f"Media download error: {exc}"

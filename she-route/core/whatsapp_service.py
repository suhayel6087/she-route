"""Official WhatsApp Business Cloud API (Meta Graph API) provider integration."""
from __future__ import annotations

import re
from typing import Any

import requests

from core import config

_GRAPH_BASE = "https://graph.facebook.com"
_TIMEOUT_SEC = 10.0


def get_whatsapp_integration_status() -> dict[str, Any]:
    """Return honest configuration state for WhatsApp Business Cloud API."""
    missing: list[str] = []
    if not getattr(config, "WHATSAPP_ACCESS_TOKEN", ""):
        missing.append("SHE_ROUTE_WHATSAPP_ACCESS_TOKEN")
    if not getattr(config, "WHATSAPP_PHONE_NUMBER_ID", ""):
        missing.append("SHE_ROUTE_WHATSAPP_PHONE_NUMBER_ID")

    configured = len(missing) == 0
    template_name = getattr(config, "WHATSAPP_TEMPLATE_NAME", "") or ""
    return {
        "provider": "whatsapp_business_cloud_api",
        "configured": configured,
        "missing_env_vars": missing,
        "api_version": getattr(config, "WHATSAPP_API_VERSION", "v21.0"),
        "template_configured": bool(template_name),
        "template_name": template_name,
        "webhook_verify_configured": bool(getattr(config, "WHATSAPP_WEBHOOK_VERIFY_TOKEN", "")),
        "mode": (
            ("template" if template_name else "text_24h_window")
            if configured
            else "unavailable_credentials_missing"
        ),
        "setup_requirements": [
            "Meta Developer App with WhatsApp Business product enabled and verified business phone number",
            "Environment variables: SHE_ROUTE_WHATSAPP_ACCESS_TOKEN and SHE_ROUTE_WHATSAPP_PHONE_NUMBER_ID",
            "Optional approved utility/alert template: SHE_ROUTE_WHATSAPP_TEMPLATE_NAME (required to initiate alerts outside 24h user-reply window)",
            "Optional SHE_ROUTE_WHATSAPP_WEBHOOK_VERIFY_TOKEN and public HTTPS webhook for real-time 'delivered' receipts",
        ],
    }


def normalize_whatsapp_phone(phone: str, default_country_code: str = "91") -> str | None:
    """Normalize phone into digits-only E.164 format expected by Meta Cloud API."""
    raw = str(phone or "").strip()
    if not raw:
        return None
    digits = re.sub(r"\D+", "", raw)
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 10:
        digits = f"{default_country_code}{digits}"
    elif len(digits) == 11 and digits.startswith("0"):
        digits = f"{default_country_code}{digits[1:]}"
    if len(digits) < 10 or len(digits) > 15:
        return None
    return digits


def send_sos_whatsapp_message(
    *,
    recipient_phone: str,
    traveler_name: str,
    activated_at: str,
    location_text: str,
    status_link: str,
    text_body: str,
) -> dict[str, Any]:
    """
    Send an emergency alert via official WhatsApp Business Cloud API.
    Never claims delivery unless Meta Cloud API responds with accepted message ID.
    """
    status_info = get_whatsapp_integration_status()
    if not status_info["configured"]:
        missing_str = ", ".join(status_info["missing_env_vars"])
        return {
            "delivery_status": "unavailable",
            "provider_name": "whatsapp_business_cloud_api",
            "provider_message_id": "",
            "status_detail": f"WhatsApp Cloud API not configured (missing: {missing_str}). Message not sent automatically.",
        }

    e164_phone = normalize_whatsapp_phone(recipient_phone)
    if not e164_phone:
        return {
            "delivery_status": "failed",
            "provider_name": "whatsapp_business_cloud_api",
            "provider_message_id": "",
            "status_detail": "Contact has no valid phone number in international format for WhatsApp Cloud API.",
        }

    url = f"{_GRAPH_BASE}/{config.WHATSAPP_API_VERSION}/{config.WHATSAPP_PHONE_NUMBER_ID}/messages"
    headers = {
        "Authorization": f"Bearer {config.WHATSAPP_ACCESS_TOKEN}",
        "Content-Type": "application/json",
    }

    template_name = getattr(config, "WHATSAPP_TEMPLATE_NAME", "").strip()
    if template_name:
        payload: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": e164_phone,
            "type": "template",
            "template": {
                "name": template_name,
                "language": {"code": getattr(config, "WHATSAPP_TEMPLATE_LANG", "en_US") or "en_US"},
                "components": [
                    {
                        "type": "body",
                        "parameters": [
                            {"type": "text", "text": str(traveler_name or "SHE-Route Traveler")[:60]},
                            {"type": "text", "text": str(activated_at)[:32]},
                            {"type": "text", "text": str(location_text or "Unavailable")[:120]},
                            {"type": "text", "text": str(status_link)[:180]},
                        ],
                    }
                ],
            },
        }
    else:
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": e164_phone,
            "type": "text",
            "text": {"preview_url": False, "body": text_body[:4000]},
        }

    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=_TIMEOUT_SEC)
    except requests.RequestException as exc:
        return {
            "delivery_status": "failed",
            "provider_name": "whatsapp_business_cloud_api",
            "provider_message_id": "",
            "status_detail": f"WhatsApp Cloud API network error ({exc.__class__.__name__}).",
        }

    try:
        body = resp.json()
    except ValueError:
        body = {}

    if resp.ok and isinstance(body.get("messages"), list) and body["messages"]:
        msg_id = str(body["messages"][0].get("id") or "")
        return {
            "delivery_status": "sent",
            "provider_name": "whatsapp_business_cloud_api",
            "provider_message_id": msg_id,
            "status_detail": (
                f"Accepted by Meta WhatsApp Cloud API (id={msg_id}). Delivery receipt awaits webhook confirmation."
            ),
        }

    err_obj = body.get("error") if isinstance(body, dict) else None
    err_msg = (
        f"Meta API error {err_obj.get('code')}: {err_obj.get('message')}"
        if isinstance(err_obj, dict)
        else f"WhatsApp Cloud API returned HTTP {resp.status_code}."
    )
    return {
        "delivery_status": "failed",
        "provider_name": "whatsapp_business_cloud_api",
        "provider_message_id": "",
        "status_detail": err_msg,
    }


def extract_webhook_status_updates(payload: dict[str, Any]) -> list[dict[str, str]]:
    """Extract (provider_message_id, delivery_status, detail) tuples from Meta Cloud API webhook payload."""
    updates: list[dict[str, str]] = []
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            val = change.get("value") or {}
            for st in val.get("statuses") or []:
                mid = str(st.get("id") or "").strip()
                raw_status = str(st.get("status") or "").strip().lower()
                if not mid:
                    continue
                if raw_status in ("sent", "delivered", "read", "failed"):
                    mapped = "delivered" if raw_status in ("delivered", "read") else raw_status
                    errs = st.get("errors") or []
                    err_detail = str(errs[0].get("title") or errs[0].get("message") or "") if errs else ""
                    updates.append({
                        "provider_message_id": mid,
                        "delivery_status": mapped,
                        "status_detail": err_detail or f"WhatsApp status callback: {raw_status}",
                    })
    return updates

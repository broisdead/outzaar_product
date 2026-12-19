"""WhatsApp Cloud API: webhook signature check, inbound/status parsing, outbound send."""
import hashlib
import hmac
import logging
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import settings
from backend.app.models.messaging import Message, WhatsAppAccount
from backend.app.services.messaging_service import SendError, add_inbound, apply_status, utcnow

log = logging.getLogger("outzaar.whatsapp")

RETRYABLE_CODES = {130429, 131056}  # Meta throughput / pair rate limits


def verify_signature(raw: bytes, header: str | None) -> bool:
    """Check Meta's X-Hub-Signature-256 (HMAC-SHA256 of the raw body with the App Secret)."""
    secret = settings.WHATSAPP_APP_SECRET
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), header[7:].encode())


def resolve_account_by_phone_id(db: Session, phone_number_id: str) -> WhatsAppAccount | None:
    if not phone_number_id:
        return None
    return db.scalar(
        select(WhatsAppAccount).where(
            WhatsAppAccount.phone_number_id == phone_number_id,
            WhatsAppAccount.active.is_(True),
        )
    )


def resolve_account_for_tenant(db: Session, tenant_id: str) -> WhatsAppAccount | None:
    if not tenant_id:
        return None
    return db.scalar(
        select(WhatsAppAccount)
        .where(
            WhatsAppAccount.tenant_id == tenant_id,
            WhatsAppAccount.active.is_(True),
        )
        .order_by(WhatsAppAccount.created_at.desc())
        .limit(1)
    )


def _post_message(
    payload: dict,
    *,
    phone_number_id: str | None = None,
    access_token: str | None = None,
) -> str:
    """POST a WhatsApp Cloud API message payload; returns wamid or raises SendError."""
    token = access_token or settings.WHATSAPP_ACCESS_TOKEN
    pid = phone_number_id or settings.WHATSAPP_PHONE_NUMBER_ID
    if not (token and pid):
        raise SendError("WhatsApp is not configured", retryable=False)
    url = f"https://graph.facebook.com/{settings.WHATSAPP_API_VERSION}/{pid}/messages"
    try:
        r = httpx.post(
            url, json=payload, timeout=15,
            headers={"Authorization": f"Bearer {token}"},
        )
    except (httpx.ConnectError, httpx.ConnectTimeout) as e:
        raise SendError(f"connection failed: {e.__class__.__name__}", retryable=True)  # nothing was sent
    except httpx.HTTPError as e:
        # e.g. read timeout: WhatsApp may have accepted it, so do NOT auto-retry (would duplicate).
        raise SendError(f"no response, delivery unconfirmed: {e.__class__.__name__}", retryable=False)
    if r.status_code == 200:
        try:
            return r.json()["messages"][0]["id"]
        except (KeyError, IndexError, TypeError, ValueError):
            raise SendError("unexpected response from WhatsApp", retryable=False)
    try:
        err = (r.json() or {}).get("error") or {}
    except ValueError:
        err = {}
    code = err.get("code")
    detail = err.get("error_data", {}).get("details") if isinstance(err.get("error_data"), dict) else None
    raise SendError(
        f"{r.status_code} code={code}: {detail or err.get('message') or r.text[:200]}",
        retryable=r.status_code == 429 or r.status_code >= 500 or code in RETRYABLE_CODES,
    )


def send_text(
    to: str,
    body: str,
    *,
    phone_number_id: str | None = None,
    access_token: str | None = None,
) -> str:
    """Send a free-form text message (valid within 24h customer service window)."""
    return _post_message(
        {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "text",
            "text": {"preview_url": False, "body": body[:4096]},
        },
        phone_number_id=phone_number_id,
        access_token=access_token,
    )


def send_template(
    to: str,
    template_name: str,
    language_code: str = "en_US",
    body_params: list[str] | None = None,
    *,
    phone_number_id: str | None = None,
    access_token: str | None = None,
) -> str:
    """Send an approved WhatsApp template message (required outside 24h service window)."""
    template: dict = {"name": template_name, "language": {"code": language_code}}
    if body_params:
        template["components"] = [{
            "type": "body",
            "parameters": [{"type": "text", "text": p[:1024]} for p in body_params],
        }]
    return _post_message(
        {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "template",
            "template": template,
        },
        phone_number_id=phone_number_id,
        access_token=access_token,
    )


def is_within_service_window(db: Session, conversation_id: str) -> bool:
    """Return True if the prospect sent an inbound WhatsApp message within the last 24 hours."""
    cutoff = utcnow() - timedelta(hours=24)
    latest_inbound = db.scalar(
        select(Message.sent_at)
        .where(
            Message.conversation_id == conversation_id,
            Message.channel == "whatsapp",
            Message.sender == "prospect",
        )
        .order_by(Message.sent_at.desc())
        .limit(1)
    )
    return bool(latest_inbound and latest_inbound >= cutoff)


def _inbound_body(m: dict) -> str | None:
    t = m.get("type")
    if t == "reaction":
        return None
    if t == "text":
        return (m.get("text") or {}).get("body") or None
    if t == "button":
        return (m.get("button") or {}).get("text") or None
    if t == "interactive":
        i = m.get("interactive") or {}
        return (i.get("button_reply") or i.get("list_reply") or {}).get("title") or None
    media = m.get(t) if isinstance(m.get(t), dict) else {}
    caption = media.get("caption")
    return f"[{t}] {caption}" if caption else f"[{t}]"


def process_payload(db: Session, payload: dict) -> None:
    """Handle one webhook POST. Idempotent: Meta redelivers, so duplicates are harmless.

    Malformed items are logged and skipped; database errors propagate so the route
    returns 500 and Meta retries the delivery.
    """
    if payload.get("object") != "whatsapp_business_account":
        return
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            if change.get("field") != "messages":
                continue
            value = change.get("value") or {}
            pid = str((value.get("metadata") or {}).get("phone_number_id") or "")
            account = resolve_account_by_phone_id(db, pid)
            if account is not None:
                tenant_id = account.tenant_id
            elif settings.WHATSAPP_PHONE_NUMBER_ID and pid != settings.WHATSAPP_PHONE_NUMBER_ID:
                continue
            else:
                tenant_id = "default"
            names = {c.get("wa_id"): (c.get("profile") or {}).get("name", "") for c in value.get("contacts") or []}

            for m in value.get("messages") or []:
                try:
                    body = _inbound_body(m)
                    if not body:
                        continue
                    sender = m["from"]
                    sent_at = datetime.fromtimestamp(int(m["timestamp"]), timezone.utc).replace(tzinfo=None)
                    add_inbound(
                        db,
                        "whatsapp",
                        sender,
                        body,
                        m["id"],
                        names.get(sender, ""),
                        sent_at,
                        tenant_id=tenant_id,
                        phone_number_id=pid,
                    )
                except (KeyError, TypeError, ValueError, AttributeError):
                    log.warning("skipping malformed WhatsApp message")

            for s in value.get("statuses") or []:
                try:
                    status = s["status"]
                    if status not in ("sent", "delivered", "read", "failed"):
                        continue
                    errs = s.get("errors") or [{}]
                    err = None
                    if status == "failed":
                        e = errs[0]
                        err = f"{e.get('code')}: {e.get('title') or e.get('message')}"
                    apply_status(db, "whatsapp", s["id"], status, err)
                except (KeyError, TypeError, ValueError, AttributeError):
                    log.warning("skipping malformed WhatsApp status")
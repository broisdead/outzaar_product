from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.tenant import get_tenant_id
from backend.app.models.messaging import Conversation, Message
from backend.app.services import email_service, whatsapp_service
from backend.app.services.llm_provider import get_llm_provider
from backend.app.services.messaging_service import (
    conversation_out, create_outbound, get_or_create_conversation,
    list_conversations, message_out, normalize_address, utcnow,
)
from backend.app.services.outbound import deliver

router = APIRouter()


class NewConversation(BaseModel):
    channel: Literal["email", "whatsapp"]
    address: str  # phone number (with country code) or email address
    name: str = ""
    title: str = ""
    company: str = ""
    industry: str = ""
    context: str = ""
    subject: str = ""


class NewMessage(BaseModel):
    body: str
    channel: str | None = None  # accepted for UI compatibility; the conversation's channel is used


class MeetingRequest(BaseModel):
    slot: str
    channel: str | None = None


@router.get("/conversations")
def get_conversations(tenant_id: str = Depends(get_tenant_id), db: Session = Depends(get_db)):
    return list_conversations(db, tenant_id=tenant_id)


@router.post("/conversations")
def start_conversation(data: NewConversation, tenant_id: str = Depends(get_tenant_id), db: Session = Depends(get_db)):
    """Create (or fetch) the thread for a prospect so you can message them first."""
    address = normalize_address(data.channel, data.address)
    if data.channel == "whatsapp":
        if len(address) == 11 and address.startswith("0"):
            address = "91" + address[1:]
        elif len(address) == 10:
            address = "91" + address
        if not 8 <= len(address) <= 15:
            raise HTTPException(status_code=422, detail="Phone must include country code (8-15 digits)")
    if data.channel == "email" and not email_service.EMAIL_RE.match(address):
        raise HTTPException(status_code=422, detail="Invalid email address")

    phone_number_id = ""
    if data.channel == "whatsapp":
        acc = whatsapp_service.resolve_account_for_tenant(db, tenant_id)
        if acc is not None:
            phone_number_id = acc.phone_number_id

    conv = get_or_create_conversation(
        db, data.channel, address, data.name,
        tenant_id=tenant_id, phone_number_id=phone_number_id,
        title=data.title, company=data.company, industry=data.industry,
        context=data.context, subject=email_service.clean_subject(data.subject),
    )
    db.commit()
    return {"id": conv.id, "channel": conv.channel, "address": conv.address}


@router.post("/conversations/{conversation_id}/messages")
def send_message(
    conversation_id: str,
    data: NewMessage,
    background: BackgroundTasks,
    tenant_id: str = Depends(get_tenant_id),
    db: Session = Depends(get_db),
):
    conv = db.get(Conversation, conversation_id)
    if conv is None or conv.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    body = data.body.strip()
    if not body or len(body) > 4096:
        raise HTTPException(status_code=422, detail="Message must be 1-4096 characters")
    msg = create_outbound(db, conv, body)
    background.add_task(deliver, msg.id)  # sends with retries; status updates arrive via webhook
    return message_out(msg)


@router.post("/conversations/{conversation_id}/read")
def mark_read(conversation_id: str, tenant_id: str = Depends(get_tenant_id), db: Session = Depends(get_db)):
    conv = db.get(Conversation, conversation_id)
    if conv is None or conv.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    conv.unread = False
    db.commit()
    return {"ok": True}


@router.post("/conversations/{conversation_id}/analyze")
def analyze_conversation(
    conversation_id: str,
    tenant_id: str = Depends(get_tenant_id),
    db: Session = Depends(get_db),
):
    conv = db.get(Conversation, conversation_id)
    if conv is None or conv.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Conversation not found")

    msgs = sorted(conv.messages, key=lambda m: (m.sent_at, m.created_at))
    transcript = "\n".join(f"{m.sender}: {m.body}" for m in msgs[-15:]) or "No messages sent yet."
    llm = get_llm_provider()
    if llm.is_available():
        prompt = (
            "Analyze this B2B sales conversation and return ONLY a JSON object with keys:\n"
            '"intent": short intent label (string),\n'
            '"confidence": integer 0-100,\n'
            '"summary": 1-2 sentence summary (string),\n'
            '"recommendedAction": concise next step (string),\n'
            '"actionKind": one of "meeting" | "send_info" | "follow_up" | "close" | "wait",\n'
            '"suggestedResponse": ready-to-send reply message (string),\n'
            '"signals": list of {"label": string, "tone": "positive" | "neutral" | "negative"}.\n\n'
            f"Prospect: {conv.contact_name} ({conv.company}, {conv.industry})\n"
            f"Context: {conv.context}\n"
            f"Transcript:\n{transcript}\nJSON:"
        )
        data = llm.generate_json(prompt, temperature=0.2, timeout=25)
        if isinstance(data, dict) and data.get("summary"):
            kind = str(data.get("actionKind") or "follow_up")
            if kind not in ("meeting", "send_info", "follow_up", "close", "wait"):
                kind = "follow_up"
            sigs = [
                {"label": str(s.get("label") or ""), "tone": s.get("tone") if s.get("tone") in ("positive", "neutral", "negative") else "neutral"}
                for s in (data.get("signals") or [])
                if isinstance(s, dict) and s.get("label")
            ][:4]
            return {
                "intent": str(data.get("intent") or "Evaluating"),
                "confidence": max(0, min(100, int(data.get("confidence") or 75))),
                "summary": str(data.get("summary")),
                "recommendedAction": str(data.get("recommendedAction") or "Send a concise follow-up."),
                "actionKind": kind,
                "suggestedResponse": str(data.get("suggestedResponse") or ""),
                "signals": sigs,
            }

    has_inbound = any(m.sender == "prospect" for m in msgs)
    return {
        "intent": "Active reply" if has_inbound else "Awaiting first response",
        "confidence": 72 if has_inbound else 55,
        "summary": f"Thread with {conv.contact_name} at {conv.company or 'prospect'}.",
        "recommendedAction": "Follow up with a short value proposition or meeting link." if has_inbound else "Send initial outreach message.",
        "actionKind": "follow_up" if has_inbound else "wait",
        "suggestedResponse": conv.context or f"Hi {conv.contact_name}, would love to connect briefly this week.",
        "signals": [{"label": "Inbound reply received", "tone": "positive"}] if has_inbound else [],
    }


@router.post("/conversations/{conversation_id}/meetings")
def book_meeting(
    conversation_id: str,
    data: MeetingRequest,
    tenant_id: str = Depends(get_tenant_id),
    db: Session = Depends(get_db),
):
    conv = db.get(Conversation, conversation_id)
    if conv is None or conv.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    slot = data.slot.strip()
    if not slot:
        raise HTTPException(status_code=422, detail="Meeting slot is required")

    now = utcnow()
    msg = Message(
        conversation_id=conv.id,
        sender="system",
        channel=conv.channel,
        body=f"Meeting invite logged for {slot}",
        sent_at=now,
    )
    db.add(msg)
    conv.status = "meeting"
    conv.last_message_at = now
    db.commit()
    return message_out(msg)
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.app.core.database import get_db
from backend.app.core.tenant import get_tenant_id
from backend.app.discovery import get_store
from backend.app.models.messaging import Conversation
from backend.app.services.messaging_service import utcnow

router = APIRouter()


def _build_snapshot(
    *,
    prospects_total: int,
    convs: list[Conversation],
    days: int,
) -> dict:
    cutoff = utcnow() - timedelta(days=days)
    recent_convs = [c for c in convs if c.created_at >= cutoff or c.last_message_at >= cutoff]
    sent = sum(1 for c in recent_convs for m in c.messages if m.sender == "outzaar" and m.sent_at >= cutoff)
    replies = sum(1 for c in recent_convs for m in c.messages if m.sender == "prospect" and m.sent_at >= cutoff)
    meetings = sum(1 for c in recent_convs if c.status == "meeting")
    engaged = sum(1 for c in recent_convs if any(m.sender == "prospect" for m in c.messages))
    contacted = sum(1 for c in recent_convs if any(m.sender == "outzaar" for m in c.messages))

    return {
        "metrics": [
            {"id": "prospects", "label": "Prospects in DB", "value": prospects_total, "delta": 0, "trend": "flat", "series": [prospects_total] * 7},
            {"id": "contacts", "label": "Active threads", "value": len(recent_convs), "delta": len(recent_convs), "trend": "up" if recent_convs else "flat", "series": [0, 0, 0, 0, 0, 0, len(recent_convs)]},
            {"id": "sent", "label": "Messages sent", "value": sent, "delta": sent, "trend": "up" if sent else "flat", "series": [0, 0, 0, 0, 0, 0, sent]},
            {"id": "replies", "label": "Replies", "value": replies, "delta": replies, "trend": "up" if replies else "flat", "series": [0, 0, 0, 0, 0, 0, replies]},
            {"id": "meetings", "label": "Meetings", "value": meetings, "delta": meetings, "trend": "up" if meetings else "flat", "series": [0, 0, 0, 0, 0, 0, meetings]},
        ],
        "pipeline": [
            {"id": "prospects", "label": "Prospects", "description": "Companies available in your database", "count": prospects_total},
            {"id": "dms", "label": "Queued", "description": "Prospects moved to outreach", "count": len(recent_convs)},
            {"id": "contacted", "label": "Contacted", "description": "Received a first message", "count": contacted},
            {"id": "engaged", "label": "Engaged", "description": "Replied on WhatsApp or Email", "count": engaged},
            {"id": "meetings", "label": "Meetings", "description": "Meeting booked or proposed", "count": meetings},
        ],
    }


@router.get("/dashboard")
def get_dashboard(
    tenant_id: str = Depends(get_tenant_id),
    db: Session = Depends(get_db),
):
    prospects_total = get_store().count_companies()
    convs = list(
        db.scalars(
            select(Conversation)
            .where(Conversation.tenant_id == tenant_id)
            .options(selectinload(Conversation.messages))
            .order_by(Conversation.last_message_at.desc())
        ).all()
    )

    now = utcnow()
    activities = []
    for c in convs[:6]:
        mins = max(1, int((now - c.last_message_at).total_seconds() // 60))
        kind = "meeting" if c.status == "meeting" else "message"
        activities.append({
            "id": f"act-{c.id}",
            "kind": kind,
            "text": f"Outreach thread with {c.contact_name} ({c.company or c.address})",
            "minutesAgo": mins,
        })

    attention = []
    for c in convs:
        if c.unread or c.status in ("meeting", "interested", "followup"):
            tone = "green" if c.status in ("meeting", "interested") else "amber"
            attention.append({
                "conversationId": c.id,
                "name": c.contact_name,
                "company": c.company or c.address,
                "title": c.title or c.channel.upper(),
                "reason": "Unread reply" if c.unread else f"Status: {c.status}",
                "note": c.context or "Open thread to follow up.",
                "tone": tone,
            })
        if len(attention) >= 5:
            break

    return {
        "ranges": {
            "30d": _build_snapshot(prospects_total=prospects_total, convs=convs, days=30),
            "7d": _build_snapshot(prospects_total=prospects_total, convs=convs, days=7),
        },
        "activities": activities,
        "attention": attention,
    }

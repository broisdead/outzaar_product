"""Tests for WhatsApp Cloud API (templates, 24h window, webhooks, outbound) and SSE EventBus."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.core.config import settings
from backend.app.core.database import Base, get_db
from backend.app.main import app
from backend.app.models.messaging import Conversation, Message, WhatsAppAccount
from backend.app.services import outbound, whatsapp_service
from backend.app.services.events import EventBus
from backend.app.services.messaging_service import SendError, utcnow


def _mem_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autocommit=False, autoflush=False)()


def test_verify_signature(monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_APP_SECRET", "top-secret")
    raw = b'{"object":"whatsapp_business_account"}'
    sig = "sha256=" + hmac.new(b"top-secret", raw, hashlib.sha256).hexdigest()
    assert whatsapp_service.verify_signature(raw, sig) is True
    assert whatsapp_service.verify_signature(raw, "sha256=wrong") is False
    monkeypatch.setattr(settings, "WHATSAPP_APP_SECRET", "")
    assert whatsapp_service.verify_signature(raw, sig) is False


def test_send_template_payload(monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_ACCESS_TOKEN", "tok")
    monkeypatch.setattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "12345")
    captured = {}

    class _Resp:
        status_code = 200

        def json(self):
            return {"messages": [{"id": "wamid.tpl.1"}]}

    def _fake_post(url, json=None, timeout=None, headers=None):
        captured["url"] = url
        captured["json"] = json
        return _Resp()

    monkeypatch.setattr(whatsapp_service.httpx, "post", _fake_post)
    wamid = whatsapp_service.send_template("919876543210", "intro_outreach", "en_US", ["Hello!"])
    assert wamid == "wamid.tpl.1"
    assert captured["json"]["type"] == "template"
    assert captured["json"]["template"]["name"] == "intro_outreach"
    assert captured["json"]["template"]["components"][0]["parameters"][0]["text"] == "Hello!"


def test_service_window_and_outbound_routing(monkeypatch):
    db = _mem_session()
    conv = Conversation(channel="whatsapp", address="919876543210", contact_name="Asha")
    db.add(conv)
    db.commit()

    # No inbound message yet -> outside 24h window
    assert whatsapp_service.is_within_service_window(db, conv.id) is False

    # Outbound without template fails cleanly with clear message
    monkeypatch.setattr(settings, "WHATSAPP_DEFAULT_TEMPLATE", "")
    msg1 = Message(conversation_id=conv.id, sender="outzaar", channel="whatsapp", body="Hi", delivery="sending")
    db.add(msg1)
    db.commit()
    try:
        outbound._send(db, conv, msg1)
        assert False, "Expected SendError when outside 24h window without template"
    except SendError as e:
        assert "WHATSAPP_DEFAULT_TEMPLATE" in str(e)
        assert e.retryable is False

    # With WHATSAPP_DEFAULT_TEMPLATE configured -> routes to send_template
    monkeypatch.setattr(settings, "WHATSAPP_DEFAULT_TEMPLATE", "hello_world")
    monkeypatch.setattr(whatsapp_service, "send_template", lambda *a, **kw: "wamid.tpl.2")
    assert outbound._send(db, conv, msg1) == "wamid.tpl.2"

    # Recent inbound message -> within 24h window -> routes to send_text
    db.add(Message(
        conversation_id=conv.id, sender="prospect", channel="whatsapp",
        body="Yes?", sent_at=utcnow() - timedelta(hours=2), external_id="wamid.in.1",
    ))
    db.commit()
    assert whatsapp_service.is_within_service_window(db, conv.id) is True
    monkeypatch.setattr(whatsapp_service, "send_text", lambda *a, **kw: "wamid.txt.1")
    assert outbound._send(db, conv, msg1) == "wamid.txt.1"


def test_whatsapp_webhook_handshake_and_receive(monkeypatch):
    db = _mem_session()
    monkeypatch.setattr("backend.app.api.routes.webhooks.SessionLocal", lambda: db)
    monkeypatch.setattr(settings, "WHATSAPP_VERIFY_TOKEN", "verify-me")
    monkeypatch.setattr(settings, "WHATSAPP_APP_SECRET", "app-sec")
    monkeypatch.setattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "999")

    client = TestClient(app)
    r_get = client.get("/api/webhooks/whatsapp", params={
        "hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "12345",
    })
    assert r_get.status_code == 200
    assert r_get.text == "12345"

    payload = {
        "object": "whatsapp_business_account",
        "entry": [{
            "changes": [{
                "field": "messages",
                "value": {
                    "metadata": {"phone_number_id": "999"},
                    "contacts": [{"wa_id": "919876543210", "profile": {"name": "Rohan"}}],
                    "messages": [{
                        "from": "919876543210",
                        "id": "wamid.in.99",
                        "timestamp": "1733500000",
                        "type": "text",
                        "text": {"body": "Interested in demo"},
                    }],
                },
            }],
        }],
    }
    raw = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(b"app-sec", raw, hashlib.sha256).hexdigest()
    r_post = client.post("/api/webhooks/whatsapp", content=raw, headers={"X-Hub-Signature-256": sig})
    assert r_post.status_code == 200
    assert r_post.json() == {"status": "ok"}


def test_event_bus_publish_subscribe():
    bus = EventBus()

    async def _run():
        with bus.subscribe() as q:
            bus.publish({"type": "message.status", "delivery": "delivered"})
            await asyncio.sleep(0.01)
            item = q.get_nowait()
            assert '"delivered"' in item

    asyncio.run(_run())


def test_multitenant_webhook_and_outbound_routing(monkeypatch):
    db = _mem_session()
    db.add_all([
        WhatsAppAccount(
            tenant_id="client_a",
            phone_number_id="111",
            access_token="tok-a",
            default_template="tpl_a",
            business_name="Client A",
        ),
        WhatsAppAccount(
            tenant_id="client_b",
            phone_number_id="222",
            access_token="tok-b",
            default_template="tpl_b",
            business_name="Client B",
        ),
    ])
    db.commit()

    # Inbound messages from the SAME prospect phone to two different client phone_number_ids stay isolated
    payload = {
        "object": "whatsapp_business_account",
        "entry": [{
            "changes": [
                {
                    "field": "messages",
                    "value": {
                        "metadata": {"phone_number_id": "111"},
                        "contacts": [{"wa_id": "919876543210", "profile": {"name": "Asha"}}],
                        "messages": [{"from": "919876543210", "id": "wamid.a.1", "timestamp": "1733500000", "type": "text", "text": {"body": "Hi A"}}],
                    },
                },
                {
                    "field": "messages",
                    "value": {
                        "metadata": {"phone_number_id": "222"},
                        "contacts": [{"wa_id": "919876543210", "profile": {"name": "Asha"}}],
                        "messages": [{"from": "919876543210", "id": "wamid.b.1", "timestamp": "1733500001", "type": "text", "text": {"body": "Hi B"}}],
                    },
                },
            ],
        }],
    }
    whatsapp_service.process_payload(db, payload)

    convs = db.query(Conversation).order_by(Conversation.tenant_id).all()
    assert len(convs) == 2
    assert [(c.tenant_id, c.phone_number_id, c.address) for c in convs] == [
        ("client_a", "111", "919876543210"),
        ("client_b", "222", "919876543210"),
    ]

    # Outbound uses the owning client's phone_number_id and access_token
    sent_calls = []

    def _fake_post(url, json=None, timeout=None, headers=None):
        sent_calls.append((url, headers["Authorization"], json))

        class _Resp:
            status_code = 200
            def json(self):
                return {"messages": [{"id": f"wamid.out.{len(sent_calls)}"}]}
        return _Resp()

    monkeypatch.setattr(whatsapp_service.httpx, "post", _fake_post)
    for conv in convs:
        m = Message(conversation_id=conv.id, sender="outzaar", channel="whatsapp", body="Reply", delivery="sending")
        db.add(m)
        db.commit()
        outbound._send(db, conv, m)

    assert len(sent_calls) == 2
    assert "/111/messages" in sent_calls[0][0] and sent_calls[0][1] == "Bearer tok-a"
    assert "/222/messages" in sent_calls[1][0] and sent_calls[1][1] == "Bearer tok-b"


def test_whatsapp_accounts_endpoints():
    db = _mem_session()

    def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)
        r_post = client.post(
            "/api/whatsapp/accounts",
            headers={"X-Tenant-Id": "acme"},
            json={
                "phone_number_id": "555123",
                "access_token": "secret-token",
                "business_name": "Acme Corp",
                "default_template": "intro_v1",
            },
        )
        assert r_post.status_code == 200
        body = r_post.json()
        assert body["tenantId"] == "acme"
        assert body["phoneNumberId"] == "555123"
        assert body["hasToken"] is True
        assert "access_token" not in body and "accessToken" not in body

        r_get = client.get("/api/whatsapp/accounts", headers={"X-Tenant-Id": "acme"})
        assert r_get.status_code == 200
        assert len(r_get.json()) == 1

        # Other tenant cannot see or claim the same phone_number_id
        r_conflict = client.post(
            "/api/whatsapp/accounts",
            headers={"X-Tenant-Id": "other"},
            json={"phone_number_id": "555123", "access_token": "steal"},
        )
        assert r_conflict.status_code == 409
    finally:
        app.dependency_overrides.clear()

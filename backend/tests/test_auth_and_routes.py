"""Tests for Supabase JWT auth, Fernet token encryption, dashboard, analyze, and meetings routes."""
from __future__ import annotations

import jwt
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.core.config import settings
from backend.app.core.crypto import decrypt_token, encrypt_token
from backend.app.core.database import Base, get_db
from backend.app.main import app
from backend.app.models.messaging import Conversation, Message


def _mem_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autocommit=False, autoflush=False)()


def test_token_encryption_roundtrip(monkeypatch):
    key = Fernet.generate_key().decode()
    monkeypatch.setattr(settings, "TOKEN_ENCRYPTION_KEY", key)
    enc = encrypt_token("EAAG-secret-token")
    assert enc.startswith("enc:")
    assert "EAAG-secret-token" not in enc
    assert decrypt_token(enc) == "EAAG-secret-token"


def test_supabase_jwt_auth_enforced_when_configured(monkeypatch):
    secret = "test-supabase-jwt-secret-1234567890"
    monkeypatch.setattr(settings, "SUPABASE_JWT_SECRET", secret)

    db = _mem_session()

    def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)
        # Missing token -> 401
        r_unauth = client.get("/api/conversations")
        assert r_unauth.status_code == 401

        # Valid Supabase JWT -> 200 and scoped to `sub`
        token = jwt.encode(
            {"sub": "user-uuid-1", "aud": "authenticated"},
            secret,
            algorithm="HS256",
        )
        r_auth = client.get("/api/conversations", headers={"Authorization": f"Bearer {token}"})
        assert r_auth.status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_dashboard_analyze_and_meetings(monkeypatch):
    db = _mem_session()
    conv = Conversation(
        tenant_id="default",
        channel="whatsapp",
        address="919876543210",
        contact_name="Asha",
        company="Style Union",
        industry="Clothing store",
    )
    db.add(conv)
    db.commit()
    db.add(Message(conversation_id=conv.id, sender="prospect", channel="whatsapp", body="Can we meet tomorrow?"))
    db.commit()

    def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)
        r_dash = client.get("/api/dashboard")
        assert r_dash.status_code == 200
        dash = r_dash.json()
        assert "30d" in dash["ranges"] and "7d" in dash["ranges"]
        assert len(dash["activities"]) >= 1

        r_an = client.post(f"/api/conversations/{conv.id}/analyze")
        assert r_an.status_code == 200
        assert "summary" in r_an.json() and "suggestedResponse" in r_an.json()

        r_mt = client.post(f"/api/conversations/{conv.id}/meetings", json={"slot": "Tue 3:00 PM"})
        assert r_mt.status_code == 200
        assert "Tue 3:00 PM" in r_mt.json()["body"]
    finally:
        app.dependency_overrides.clear()

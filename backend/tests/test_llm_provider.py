"""Tests for Gemini primary + Groq fallback LLM provider and AI/health routes."""
from __future__ import annotations

from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.services.llm_provider import FallbackLLMProvider, GeminiProvider, GroqProvider


def test_fallback_uses_gemini_when_available(monkeypatch):
    gemini = GeminiProvider(api_key="gem-key", model="gemini-2.5-flash")
    groq = GroqProvider(api_key="groq-key", model="llama-3.3-70b-versatile")
    calls: list[str] = []

    def fake_gemini_json(prompt: str, *, temperature: float = 0.2, timeout: int = 30):
        calls.append("gemini")
        return {"ok": True}

    def fake_groq_json(prompt: str, *, temperature: float = 0.2, timeout: int = 30):
        calls.append("groq")
        return {"ok": "fallback"}

    monkeypatch.setattr(gemini, "generate_json", fake_gemini_json)
    monkeypatch.setattr(groq, "generate_json", fake_groq_json)

    chain = FallbackLLMProvider([gemini, groq])
    assert chain.is_available() is True
    res = chain.generate_json("hello")
    assert res == {"ok": True}
    assert calls == ["gemini"]
    assert chain.name == "gemini"


def test_fallback_switches_to_groq_when_gemini_fails(monkeypatch):
    gemini = GeminiProvider(api_key="gem-key", model="gemini-2.5-flash")
    groq = GroqProvider(api_key="groq-key", model="llama-3.3-70b-versatile")
    calls: list[str] = []

    def fail_gemini_text(prompt: str, *, temperature: float = 0.3, timeout: int = 30):
        calls.append("gemini")
        return None

    def ok_groq_text(prompt: str, *, temperature: float = 0.3, timeout: int = 30):
        calls.append("groq")
        return "Groq reply"

    monkeypatch.setattr(gemini, "generate_text", fail_gemini_text)
    monkeypatch.setattr(groq, "generate_text", ok_groq_text)

    chain = FallbackLLMProvider([gemini, groq])
    res = chain.generate_text("hello")
    assert res == "Groq reply"
    assert calls == ["gemini", "groq"]
    assert chain.name == "groq"
    assert chain.model == "llama-3.3-70b-versatile"


def test_health_and_ai_routes(monkeypatch):
    client = TestClient(app)
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    body = r_health.json()
    assert body["ai"]["primary"]["provider"] == "gemini"
    assert body["ai"]["fallback"]["provider"] == "groq"

    gemini = GeminiProvider(api_key="gem-key")
    groq = GroqProvider(api_key="")
    monkeypatch.setattr(gemini, "generate_text", lambda *a, **kw: "Hi from Gemini")
    monkeypatch.setattr(
        "backend.app.api.routes.ai.get_llm_provider",
        lambda: FallbackLLMProvider([gemini, groq]),
    )
    r_chat = client.post("/api/ai/chat", json={"message": "Hello"})
    assert r_chat.status_code == 200
    assert r_chat.json()["response"] == "Hi from Gemini"
    assert r_chat.json()["provider"] == "gemini"

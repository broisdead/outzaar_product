"""Tests for database-first hybrid prospect search, ICP analysis/improvement, and Ollama fallback."""
from __future__ import annotations

from fastapi.testclient import TestClient

from backend.app.discovery.search_engine import (
    analyze_icp_profile,
    improve_icp_text,
    search_prospects_db,
)
from backend.app.discovery.store import Store
from backend.app.main import app


class _OfflineLLM:
    name = "offline-stub"
    model = "none"

    def is_available(self) -> bool:
        return False

    def generate_json(self, prompt: str, *, temperature: float = 0.2, timeout: int = 30):
        return None

    def generate_text(self, prompt: str, *, temperature: float = 0.3, timeout: int = 30):
        return None

    def embed(self, texts: list[str], *, timeout: int = 20):
        return None


class _FakeOllamaLLM:
    name = "ollama"
    model = "llama3.2:1b"

    def is_available(self) -> bool:
        return True

    def generate_json(self, prompt: str, *, temperature: float = 0.2, timeout: int = 30):
        if "improved_icp" in prompt:
            return {
                "improved_icp": "Here is the improved ICP: We sell cloud ERP software to Indian pharmaceutical manufacturers in Mumbai and Hyderabad with 50-500 employees."
            }
        if "Extract a structured Ideal Customer Profile" in prompt:
            return {
                "industry": "Pharmaceutical Manufacturing",
                "location": "Mumbai, Hyderabad",
                "companySize": "50-500",
                "potentialNeed": "ERP and batch inventory automation",
                "decisionMakers": ["COO", "Head of IT", "VP Manufacturing"],
                "buyingSignals": ["Multiple facilities", "Digital transformation"],
                "keywords": ["pharma", "formulations", "erp", "batch"],
            }
        return {
            "fit_score": 92,
            "why_identified": "Strong formulations manufacturer in target headcount band.",
            "outreach_angle": "Ask how they synchronize batch inventory across facilities.",
            "pain_points": ["Fragmented plant spreadsheets", "Slow month-end close"],
        }

    def generate_text(self, prompt: str, *, temperature: float = 0.3, timeout: int = 30):
        return "We sell cloud ERP software to Indian pharmaceutical manufacturers in Mumbai and Hyderabad with 50-500 employees."

    def embed(self, texts: list[str], *, timeout: int = 20):
        return None


def test_analyze_icp_fallback_returns_full_profile():
    profile, spec = analyze_icp_profile(
        "I sell ERP software to Indian pharmaceutical manufacturers with 50-500 employees.",
        llm=_OfflineLLM(),
    )
    assert "pharma" in profile["industryKeys"]
    assert profile["companySize"] == "50-500"
    assert profile["potentialNeed"]
    assert len(profile["decisionMakers"]) >= 2
    assert len(profile["buyingSignals"]) >= 2


def test_analyze_icp_with_llm():
    profile, spec = analyze_icp_profile(
        "I sell ERP software to pharma companies.",
        llm=_FakeOllamaLLM(),
    )
    assert profile["industry"] == "Pharmaceutical Manufacturing"
    assert "pharma" in profile["industryKeys"]
    assert spec.source == "ollama:llama3.2:1b"


def test_improve_icp_text():
    res = improve_icp_text("We sell ERP to pharma", llm=_FakeOllamaLLM())
    assert "text" in res and len(res["text"]) > 20
    assert not res["text"].lower().startswith("here is")
    assert "profile" in res and "pharma" in res["profile"]["industryKeys"]


def test_hybrid_search_ranks_pharma_first():
    store = Store(":memory:")
    results = search_prospects_db(
        store,
        "I sell ERP software to Indian pharmaceutical manufacturers with 50-500 employees.",
        llm=_OfflineLLM(),
    )
    assert len(results) >= 4
    industries = {r["company"]["industryKey"] for r in results}
    assert "saas" not in industries
    assert "pharma" in industries
    top_names = [r["company"]["name"] for r in results[:4]]
    assert "MedCore Pharmaceuticals" in top_names
    assert results[0]["fitScore"] >= 70
    assert len(results[0]["fitReasoning"]) == 4


def test_hybrid_search_ranks_diagnostics_in_mumbai_hyderabad():
    store = Store(":memory:")
    results = search_prospects_db(
        store,
        "We sell quality-management software to diagnostics and healthcare labs in Mumbai and Hyderabad with 50-200 employees.",
        llm=_OfflineLLM(),
    )
    assert len(results) >= 2
    cities = {r["company"]["city"] for r in results}
    assert cities <= {"Mumbai", "Hyderabad"}
    top2 = [r["company"]["name"] for r in results[:2]]
    assert "MetroDiag Precision Labs" in top2
    assert "Deccan Clinical Diagnostics" in top2
    assert results[0]["fitScore"] >= 75


def test_hybrid_search_ranks_saas_in_bengaluru():
    store = Store(":memory:")
    results = search_prospects_db(
        store,
        "We sell an HR platform to SaaS companies in Bengaluru with 50-300 employees.",
        llm=_OfflineLLM(),
    )
    assert len(results) >= 4
    assert all(r["company"]["city"] == "Bengaluru" for r in results)
    assert all(r["company"]["industryKey"] == "saas" for r in results)
    assert results[0]["fitScore"] >= 75


def test_api_endpoints_end_to_end(monkeypatch):
    monkeypatch.setattr("backend.app.discovery.search_engine.get_llm_provider", lambda: _FakeOllamaLLM())
    client = TestClient(app)

    r1 = client.post("/api/icp/analyze", json={"text": "ERP for Indian pharmaceutical manufacturers 50-500 employees"})
    assert r1.status_code == 200
    prof = r1.json()
    assert "pharma" in prof["industryKeys"]

    r2 = client.post("/api/icp/improve", json={"text": "ERP for pharma"})
    assert r2.status_code == 200
    assert "text" in r2.json() and "profile" in r2.json()

    r3 = client.post(
        "/api/prospects/search",
        json={"icp": prof, "icp_text": "ERP for Indian pharmaceutical manufacturers 50-500 employees"},
    )
    assert r3.status_code == 200
    prospects = r3.json()
    assert len(prospects) > 0
    assert prospects[0]["fitScore"] >= 70

    r_locs = client.get("/api/prospects/locations")
    assert r_locs.status_code == 200
    assert "Mumbai" in r_locs.json()

    r_mumbai = client.post(
        "/api/prospects/search",
        json={
            "icp": prof,
            "icp_text": "ERP for Indian pharmaceutical manufacturers 50-500 employees",
            "location": "Mumbai",
            "min_fit_score": 70,
        },
    )
    assert r_mumbai.status_code == 200
    mumbai_res = r_mumbai.json()
    assert len(mumbai_res) >= 1
    assert all(p["company"]["city"] == "Mumbai" for p in mumbai_res)
    assert all(p["fitScore"] >= 70 for p in mumbai_res)

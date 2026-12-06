"""Swappable LLM provider abstraction.

Currently backed by local Ollama (`OllamaProvider`), designed so another
cloud provider (OpenAI, Anthropic, Gemini) can be plugged in via `get_llm_provider()`.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Protocol

import httpx


class LLMProvider(Protocol):
    name: str
    model: str

    def is_available(self) -> bool: ...
    def generate_json(self, prompt: str, *, temperature: float = 0.2, timeout: int = 30) -> dict[str, Any] | None: ...
    def generate_text(self, prompt: str, *, temperature: float = 0.3, timeout: int = 30) -> str | None: ...
    def embed(self, texts: list[str], *, timeout: int = 20) -> list[list[float]] | None: ...


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    """Strip reasoning tags/markdown fences and parse the first JSON object."""
    if not raw:
        return None
    cleaned = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if not match:
        return None
    try:
        parsed = json.loads(match.group(0))
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


class OllamaProvider:
    name = "ollama"

    def __init__(self, base_url: str | None = None, model: str | None = None) -> None:
        self.base_url = (base_url or os.environ.get("OLLAMA_BASE_URL") or "http://localhost:11434").rstrip("/")
        self.configured_model = model or os.environ.get("OLLAMA_MODEL") or "llama3.2:1b"
        self._resolved_model: str | None = None

    @property
    def model(self) -> str:
        return self._resolved_model or self.configured_model

    def _list_models(self, timeout: float = 3.0) -> list[str]:
        try:
            with httpx.Client(timeout=timeout) as client:
                r = client.get(f"{self.base_url}/api/tags")
                r.raise_for_status()
                return [m.get("name", "") for m in r.json().get("models", []) if m.get("name")]
        except Exception:
            return []

    def _resolve_model(self) -> str:
        if self._resolved_model:
            return self._resolved_model
        installed = self._list_models()
        if not installed:
            return self.configured_model
        if self.configured_model in installed:
            self._resolved_model = self.configured_model
            return self._resolved_model
        # Prefer fast non-thinking chat models first when configured model is absent
        for preferred in ("llama3.2:1b", "llama3.2:3b", "llama3.1:8b", "llama3.1"):
            if preferred in installed:
                self._resolved_model = preferred
                return self._resolved_model
        for m in installed:
            if "embed" not in m.lower():
                self._resolved_model = m
                return self._resolved_model
        self._resolved_model = installed[0]
        return self._resolved_model

    def is_available(self) -> bool:
        return len(self._list_models()) > 0

    def generate_text(self, prompt: str, *, temperature: float = 0.3, timeout: int = 30) -> str | None:
        model = self._resolve_model()
        try:
            with httpx.Client(timeout=timeout) as client:
                r = client.post(
                    f"{self.base_url}/api/generate",
                    json={
                        "model": model,
                        "prompt": prompt,
                        "stream": False,
                        "keep_alive": "10m",
                        "options": {"temperature": temperature},
                    },
                )
                r.raise_for_status()
                text = r.json().get("response", "")
                return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
        except Exception:
            return None

    def generate_json(self, prompt: str, *, temperature: float = 0.2, timeout: int = 30) -> dict[str, Any] | None:
        model = self._resolve_model()
        try:
            with httpx.Client(timeout=timeout) as client:
                r = client.post(
                    f"{self.base_url}/api/generate",
                    json={
                        "model": model,
                        "prompt": prompt,
                        "stream": False,
                        "format": "json",
                        "keep_alive": "10m",
                        "options": {"temperature": temperature},
                    },
                )
                r.raise_for_status()
                return _extract_json_object(r.json().get("response", ""))
        except Exception:
            return None

    def embed(self, texts: list[str], *, timeout: int = 20) -> list[list[float]] | None:
        if not texts:
            return []
        embed_model = os.environ.get("OLLAMA_EMBED_MODEL") or self._resolve_model()
        try:
            with httpx.Client(timeout=timeout) as client:
                r = client.post(
                    f"{self.base_url}/api/embed",
                    json={"model": embed_model, "input": texts},
                )
                if r.status_code == 200:
                    embs = r.json().get("embeddings")
                    if isinstance(embs, list) and len(embs) == len(texts):
                        return embs
        except Exception:
            pass
        return None


_default_provider: LLMProvider | None = None


def get_llm_provider() -> LLMProvider:
    """Factory for the active LLM provider. Swap here when moving off local Ollama."""
    global _default_provider
    if _default_provider is None:
        _default_provider = OllamaProvider()
    return _default_provider

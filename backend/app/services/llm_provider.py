"""Swappable LLM provider abstraction.

Backed by Google Gemini API (`GeminiProvider`) as primary with automatic
Groq API (`GroqProvider`) fallback via `FallbackLLMProvider`.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Protocol

import httpx

from backend.app.core.config import settings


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


class GeminiProvider:
    name = "gemini"
    _BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        embed_model: str | None = None,
    ) -> None:
        self.api_key = (api_key if api_key is not None else (os.environ.get("GEMINI_API_KEY") or settings.GEMINI_API_KEY)).strip()
        self.model = (model or os.environ.get("GEMINI_MODEL") or settings.GEMINI_MODEL or "gemini-2.5-flash").strip()
        self.embed_model = (embed_model or os.environ.get("GEMINI_EMBED_MODEL") or settings.GEMINI_EMBED_MODEL or "text-embedding-004").strip()

    def is_available(self) -> bool:
        return bool(self.api_key)

    def _generate(self, prompt: str, *, temperature: float, timeout: int, json_mode: bool) -> str | None:
        if not self.api_key:
            return None
        gen_config: dict[str, Any] = {"temperature": temperature}
        if json_mode:
            gen_config["responseMimeType"] = "application/json"
        try:
            with httpx.Client(timeout=timeout) as client:
                r = client.post(
                    f"{self._BASE_URL}/{self.model}:generateContent",
                    params={"key": self.api_key},
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": gen_config,
                    },
                )
                r.raise_for_status()
                data = r.json()
            candidates = data.get("candidates") or []
            if not candidates:
                return None
            parts = (candidates[0].get("content") or {}).get("parts") or []
            text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
            return text.strip() or None
        except Exception:
            return None

    def generate_text(self, prompt: str, *, temperature: float = 0.3, timeout: int = 30) -> str | None:
        return self._generate(prompt, temperature=temperature, timeout=timeout, json_mode=False)

    def generate_json(self, prompt: str, *, temperature: float = 0.2, timeout: int = 30) -> dict[str, Any] | None:
        raw = self._generate(prompt, temperature=temperature, timeout=timeout, json_mode=True)
        return _extract_json_object(raw) if raw else None

    def embed(self, texts: list[str], *, timeout: int = 20) -> list[list[float]] | None:
        if not texts:
            return []
        if not self.api_key:
            return None
        try:
            with httpx.Client(timeout=timeout) as client:
                r = client.post(
                    f"{self._BASE_URL}/{self.embed_model}:batchEmbedContents",
                    params={"key": self.api_key},
                    json={
                        "requests": [
                            {
                                "model": f"models/{self.embed_model}",
                                "content": {"parts": [{"text": t}]},
                            }
                            for t in texts
                        ]
                    },
                )
                r.raise_for_status()
                embs = [e.get("values") for e in (r.json().get("embeddings") or [])]
                if len(embs) == len(texts) and all(isinstance(v, list) for v in embs):
                    return embs
        except Exception:
            pass
        return None


class GroqProvider:
    name = "groq"
    _ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        self.api_key = (api_key if api_key is not None else (os.environ.get("GROQ_API_KEY") or settings.GROQ_API_KEY)).strip()
        self.model = (model or os.environ.get("GROQ_MODEL") or settings.GROQ_MODEL or "llama-3.3-70b-versatile").strip()

    def is_available(self) -> bool:
        return bool(self.api_key)

    def _chat(self, prompt: str, *, temperature: float, timeout: int, json_mode: bool) -> str | None:
        if not self.api_key:
            return None
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self.api_key}"}
        try:
            with httpx.Client(timeout=timeout) as client:
                r = client.post(self._ENDPOINT, headers=headers, json=payload)
                if r.status_code == 400 and json_mode:
                    payload.pop("response_format", None)
                    r = client.post(self._ENDPOINT, headers=headers, json=payload)
                r.raise_for_status()
                choices = r.json().get("choices") or []
                if not choices:
                    return None
                content = ((choices[0].get("message") or {}).get("content") or "").strip()
                return re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip() or None
        except Exception:
            return None

    def generate_text(self, prompt: str, *, temperature: float = 0.3, timeout: int = 30) -> str | None:
        return self._chat(prompt, temperature=temperature, timeout=timeout, json_mode=False)

    def generate_json(self, prompt: str, *, temperature: float = 0.2, timeout: int = 30) -> dict[str, Any] | None:
        raw = self._chat(prompt, temperature=temperature, timeout=timeout, json_mode=True)
        return _extract_json_object(raw) if raw else None

    def embed(self, texts: list[str], *, timeout: int = 20) -> list[list[float]] | None:
        return None


class FallbackLLMProvider:
    """Tries configured cloud providers in order (Gemini primary -> Groq fallback)."""

    def __init__(self, providers: list[LLMProvider]) -> None:
        self.providers = providers
        self._active: LLMProvider | None = None

    @property
    def name(self) -> str:
        target = self._active or next((p for p in self.providers if p.is_available()), self.providers[0])
        return target.name

    @property
    def model(self) -> str:
        target = self._active or next((p for p in self.providers if p.is_available()), self.providers[0])
        return target.model

    def is_available(self) -> bool:
        return any(p.is_available() for p in self.providers)

    def generate_text(self, prompt: str, *, temperature: float = 0.3, timeout: int = 30) -> str | None:
        for p in self.providers:
            if not p.is_available():
                continue
            res = p.generate_text(prompt, temperature=temperature, timeout=timeout)
            if res:
                self._active = p
                return res
        return None

    def generate_json(self, prompt: str, *, temperature: float = 0.2, timeout: int = 30) -> dict[str, Any] | None:
        for p in self.providers:
            if not p.is_available():
                continue
            res = p.generate_json(prompt, temperature=temperature, timeout=timeout)
            if res is not None:
                self._active = p
                return res
        return None

    def embed(self, texts: list[str], *, timeout: int = 20) -> list[list[float]] | None:
        for p in self.providers:
            if not p.is_available():
                continue
            res = p.embed(texts, timeout=timeout)
            if res is not None:
                self._active = p
                return res
        return None


def get_llm_provider() -> LLMProvider:
    """Factory for the active LLM provider (Gemini primary with Groq fallback)."""
    return FallbackLLMProvider([GeminiProvider(), GroqProvider()])

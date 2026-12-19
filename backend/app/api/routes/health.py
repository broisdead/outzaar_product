from fastapi import APIRouter

from backend.app.core.config import settings
from backend.app.services.llm_provider import GeminiProvider, GroqProvider

router = APIRouter()


@router.get("/health")
def health_check():
    gemini = GeminiProvider()
    groq = GroqProvider()

    return {
        "status": "ok",
        "service": settings.APP_NAME,
        "environment": settings.APP_ENV,
        "ai": {
            "primary": {"provider": "gemini", "available": gemini.is_available(), "model": gemini.model},
            "fallback": {"provider": "groq", "available": groq.is_available(), "model": groq.model},
        },
    }


@router.get("/ai")
def ai_status():
    gemini = GeminiProvider()
    groq = GroqProvider()

    return {
        "available": gemini.is_available() or groq.is_available(),
        "primary": {"provider": "gemini", "available": gemini.is_available(), "model": gemini.model},
        "fallback": {"provider": "groq", "available": groq.is_available(), "model": groq.model},
    }

from fastapi import APIRouter, HTTPException

from backend.app.schemas.ai import AIMessageRequest
from backend.app.services.llm_provider import get_llm_provider

router = APIRouter()


@router.post("/chat")
def chat_with_ai(request: AIMessageRequest):
    llm = get_llm_provider()
    if not llm.is_available():
        raise HTTPException(
            status_code=503,
            detail="No AI provider configured. Set GEMINI_API_KEY or GROQ_API_KEY.",
        )

    response = llm.generate_text(request.message, timeout=60)
    if not response:
        raise HTTPException(
            status_code=502,
            detail="AI request failed across configured providers (Gemini / Groq).",
        )

    return {
        "success": True,
        "response": response,
        "provider": llm.name,
        "model": llm.model,
    }

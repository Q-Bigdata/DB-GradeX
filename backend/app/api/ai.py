from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.app.models.ai import AIChatRequest, AIChatResponse
from backend.app.services.ai_gateway.service import AIGatewayError, chat, get_status

router = APIRouter(prefix="/ai", tags=["ai"])


@router.get("/status")
def ai_status() -> dict:
    return get_status()


@router.post("/chat", response_model=AIChatResponse)
def ai_chat(payload: AIChatRequest) -> AIChatResponse:
    try:
        result = chat(
            messages=[m.model_dump() for m in payload.messages],
            model=payload.model,
            temperature=payload.temperature,
            max_tokens=payload.max_tokens,
        )
    except AIGatewayError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail) from e
    return AIChatResponse(**result)


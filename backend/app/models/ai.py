from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class AIChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(default_factory=list)
    model: str | None = None
    temperature: float = 0.2
    max_tokens: int = 1200


class AIChatResponse(BaseModel):
    provider: str
    model: str
    configured: bool
    answer: str
    usage: dict | None = None


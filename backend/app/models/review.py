from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ReviewQuestionUpdate(BaseModel):
    normalized_text: str | None = None
    answer_pack: dict[str, Any] | None = None
    max_score: int | None = Field(default=None, ge=0)
    reviewer_note: str | None = None


class ConfirmPaperRequest(BaseModel):
    reviewer: str = "teacher"


class AddSolutionRequest(BaseModel):
    sql: str
    notes: str = ""


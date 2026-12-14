from __future__ import annotations

from pydantic import BaseModel


class NovelDecisionRequest(BaseModel):
    reviewer: str = "teacher"
    comment: str = ""


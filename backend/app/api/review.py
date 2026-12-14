from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.app.models.review import AddSolutionRequest, ConfirmPaperRequest, ReviewQuestionUpdate
from backend.app.services.review_workflow.service import (
    ReviewWorkflowError,
    add_solution_to_question,
    confirm_paper,
    get_paper,
    get_question,
    list_papers,
    reset_working_copy,
    update_question,
)

router = APIRouter(prefix="/review", tags=["review"])


def _run_or_http(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ReviewWorkflowError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail) from e


@router.get("/papers")
def api_list_papers() -> list[dict]:
    return _run_or_http(list_papers)


@router.get("/papers/{paper}")
def api_get_paper(paper: str) -> dict:
    return _run_or_http(get_paper, paper)


@router.post("/papers/{paper}/reset")
def api_reset_paper(paper: str) -> dict:
    return _run_or_http(reset_working_copy, paper)


@router.get("/papers/{paper}/questions/{question_id}")
def api_get_question(paper: str, question_id: str) -> dict:
    return _run_or_http(get_question, paper, question_id)


@router.put("/papers/{paper}/questions/{question_id}")
def api_update_question(paper: str, question_id: str, payload: ReviewQuestionUpdate) -> dict:
    return _run_or_http(
        update_question,
        paper,
        question_id,
        payload.model_dump(exclude_none=True),
    )


@router.post("/papers/{paper}/confirm")
def api_confirm_paper(paper: str, payload: ConfirmPaperRequest) -> dict:
    return _run_or_http(confirm_paper, paper, payload.reviewer)


@router.post("/papers/{paper}/questions/{question_id}/add-solution")
def api_add_solution(paper: str, question_id: str, payload: AddSolutionRequest) -> dict:
    """Add an expert solution to a question. Works even when paper is confirmed."""
    if not payload.sql.strip():
        raise HTTPException(status_code=400, detail="SQL不能为空")
    return _run_or_http(add_solution_to_question, paper, question_id, payload.sql, payload.notes)

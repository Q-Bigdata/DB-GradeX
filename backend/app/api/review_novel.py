from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from backend.app.models.novel_solution import NovelDecisionRequest
from backend.app.services.review_workflow.novel_service import (
    decide_candidate,
    get_candidate,
    list_candidates,
)
from backend.app.services.review_workflow.service import ReviewWorkflowError

router = APIRouter(prefix="/review/novel", tags=["review-novel"])


def _run_or_http(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ReviewWorkflowError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail) from e


@router.get("/candidates")
def api_list_candidates(
    status: str | None = Query(default=None),
    paper: str | None = Query(default=None),
) -> list[dict]:
    return _run_or_http(list_candidates, status, paper)


@router.get("/candidates/{candidate_id}")
def api_get_candidate(candidate_id: str) -> dict:
    return _run_or_http(get_candidate, candidate_id)


@router.post("/candidates/{candidate_id}/approve")
def api_approve_candidate(candidate_id: str, payload: NovelDecisionRequest) -> dict:
    return _run_or_http(
        decide_candidate,
        candidate_id,
        True,
        payload.reviewer,
        payload.comment,
    )


@router.post("/candidates/{candidate_id}/reject")
def api_reject_candidate(candidate_id: str, payload: NovelDecisionRequest) -> dict:
    return _run_or_http(
        decide_candidate,
        candidate_id,
        False,
        payload.reviewer,
        payload.comment,
    )


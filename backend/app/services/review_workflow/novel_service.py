from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.app.core.config import get_settings
from backend.app.services.review_workflow.service import (
    ReviewWorkflowError,
    ensure_working_copy,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _paths() -> dict[str, Path]:
    settings = get_settings()
    artifacts_dir = Path(settings.artifacts_dir).resolve()
    novel_dir = artifacts_dir / "08_new_solutions"
    pool_path = novel_dir / "candidate_pool.json"
    review_log = novel_dir / "candidate_review_log.json"
    answer_candidate_dir = artifacts_dir / "03_reference_answers" / "candidates"
    answer_candidate_dir.mkdir(parents=True, exist_ok=True)
    return {
        "pool": pool_path,
        "log": review_log,
        "answer_candidate_dir": answer_candidate_dir,
    }


def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _sync_group_files(pool: list[dict[str, Any]]) -> None:
    p = _paths()
    a = [x for x in pool if x.get("paper") == "A"]
    b = [x for x in pool if x.get("paper") == "B"]
    _write_json(p["answer_candidate_dir"] / "exam_A_candidates.json", a)
    _write_json(p["answer_candidate_dir"] / "exam_B_candidates.json", b)


def register_candidate(candidate: dict[str, Any]) -> dict[str, Any]:
    p = _paths()
    pool = _load_json(p["pool"], [])
    candidate_id = candidate.get("candidate_id")
    if candidate_id:
        for item in pool:
            if item.get("candidate_id") == candidate_id:
                return item

    payload = {
        **candidate,
        "status": candidate.get("status", "pending"),
        "created_at_utc": candidate.get("created_at_utc", _utc_now()),
    }
    pool.append(payload)
    _write_json(p["pool"], pool)
    _sync_group_files(pool)

    log = _load_json(p["log"], [])
    log.append(
        {
            "candidate_id": payload.get("candidate_id"),
            "decision": "submitted",
            "paper": payload.get("paper"),
            "question_id": payload.get("question_id"),
            "reviewer": "system",
            "comment": payload.get("reason", ""),
            "reviewed_at_utc": _utc_now(),
        }
    )
    _write_json(p["log"], log)
    return payload


def list_candidates(status: str | None = None, paper: str | None = None) -> list[dict[str, Any]]:
    pool = _load_json(_paths()["pool"], [])
    out = pool
    if status:
        out = [x for x in out if x.get("status") == status]
    if paper:
        p = paper.upper()
        out = [x for x in out if x.get("paper") == p]
    return out


def get_candidate(candidate_id: str) -> dict[str, Any]:
    pool = _load_json(_paths()["pool"], [])
    for c in pool:
        if c.get("candidate_id") == candidate_id:
            return c
    raise ReviewWorkflowError(status_code=404, detail=f"Candidate not found: {candidate_id}")


def _append_to_working_reference(candidate: dict[str, Any]) -> str:
    paper = candidate["paper"]
    qid = candidate["question_id"]
    wp = ensure_working_copy(paper)
    doc = _load_json(wp, {})
    target = None
    for q in doc.get("questions", []):
        if q.get("question_id") == qid:
            target = q
            break
    if target is None:
        raise ReviewWorkflowError(status_code=404, detail=f"Question {qid} not found in working paper {paper}")

    answer_pack = target.get("answer_pack", {})
    eq = answer_pack.get("equivalent_solutions", [])
    eq.append(
        {
            "sql": "\n".join(candidate.get("proposed_sql", [])),
            "notes": (
                f"Approved novel solution from student {candidate['student_id']} "
                f"({candidate.get('student_name', 'unknown')}); candidate_id={candidate['candidate_id']}"
            ),
        }
    )
    answer_pack["equivalent_solutions"] = eq
    target["answer_pack"] = answer_pack
    target["novel_solution_last_added_at_utc"] = _utc_now()
    target["novel_solution_last_candidate_id"] = candidate["candidate_id"]
    review_meta = doc.get("review_meta", {}) or {}
    review_meta["status"] = "novel_solution_added"
    review_meta["last_updated_at_utc"] = _utc_now()
    review_meta["last_updated_question"] = qid
    review_meta["last_candidate_id"] = candidate["candidate_id"]
    doc["review_meta"] = review_meta
    _write_json(wp, doc)
    return str(wp)


def append_candidate_to_working_reference(candidate: dict[str, Any]) -> str:
    return _append_to_working_reference(candidate)


def decide_candidate(candidate_id: str, approve: bool, reviewer: str, comment: str) -> dict[str, Any]:
    p = _paths()
    pool = _load_json(p["pool"], [])
    idx = None
    for i, c in enumerate(pool):
        if c.get("candidate_id") == candidate_id:
            idx = i
            break
    if idx is None:
        raise ReviewWorkflowError(status_code=404, detail=f"Candidate not found: {candidate_id}")

    candidate = pool[idx]
    if candidate.get("status") != "pending":
        raise ReviewWorkflowError(status_code=409, detail=f"Candidate already decided: {candidate_id}")

    working_path = None
    if approve:
        working_path = _append_to_working_reference(candidate)
        candidate["status"] = "approved"
    else:
        candidate["status"] = "rejected"

    candidate["reviewer"] = reviewer
    candidate["review_comment"] = comment
    candidate["reviewed_at_utc"] = _utc_now()
    if working_path:
        candidate["applied_working_file"] = working_path

    pool[idx] = candidate
    _write_json(p["pool"], pool)
    _sync_group_files(pool)

    log = _load_json(p["log"], [])
    log.append(
        {
            "candidate_id": candidate_id,
            "decision": candidate["status"],
            "reviewer": reviewer,
            "comment": comment,
            "reviewed_at_utc": candidate["reviewed_at_utc"],
            "paper": candidate.get("paper"),
            "question_id": candidate.get("question_id"),
        }
    )
    _write_json(p["log"], log)
    return candidate

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.app.core.config import get_settings


class ReviewWorkflowError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _paths() -> dict[str, Path]:
                                                    
    project_root = Path(__file__).resolve().parents[4]                                                                               
    artifacts_dir = project_root / "artifacts"
    review_dir = artifacts_dir / "04_teacher_reviewed"
    working_dir = review_dir / "working"
    official_dir = review_dir / "official"
    draft_dir = artifacts_dir / "03_reference_answers" / "draft"
    working_dir.mkdir(parents=True, exist_ok=True)
    official_dir.mkdir(parents=True, exist_ok=True)
    return {
        "artifacts_dir": artifacts_dir,
        "review_dir": review_dir,
        "working_dir": working_dir,
        "official_dir": official_dir,
        "draft_dir": draft_dir,
    }


def _paper_name(paper: str) -> str:
    p = paper.upper().strip()
    if p not in {"A", "B"}:
        raise ReviewWorkflowError(status_code=400, detail=f"Invalid paper: {paper}")
    return p


def _draft_path(paper: str) -> Path:
    p = _paper_name(paper)
    return _paths()["draft_dir"] / f"exam_{p}_reference.json"


def _working_path(paper: str) -> Path:
    p = _paper_name(paper)
    return _paths()["working_dir"] / f"exam_{p}_review.json"


def _official_latest_path(paper: str) -> Path:
    p = _paper_name(paper)
    return _paths()["official_dir"] / f"exam_{p}_reference_official.json"


def _official_versioned_path(paper: str) -> Path:
    p = _paper_name(paper)
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    return _paths()["official_dir"] / f"exam_{p}_reference_v{stamp}.json"


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ReviewWorkflowError(status_code=404, detail=f"File not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _review_status(doc: dict[str, Any]) -> str:
    return str(doc.get("review_meta", {}).get("status", "")).strip().lower()


def ensure_working_copy(paper: str) -> Path:
    wp = _working_path(paper)
    if wp.exists():
        return wp
    dp = _draft_path(paper)
    if not dp.exists():
        raise ReviewWorkflowError(status_code=404, detail=f"Draft paper file not found: {dp}")
    payload = _load_json(dp)
    payload["review_meta"] = {
        "status": "draft_seeded",
        "seeded_at_utc": _utc_now(),
        "source": str(dp),
    }
    _write_json(wp, payload)
    return wp


def list_papers() -> list[dict[str, Any]]:
    items = []
    for p in ("A", "B"):
        dp = _draft_path(p)
        wp = _working_path(p)
        op = _official_latest_path(p)
        items.append(
            {
                "paper": p,
                "draft_exists": dp.exists(),
                "working_exists": wp.exists(),
                "official_exists": op.exists(),
                "draft_path": str(dp),
                "working_path": str(wp),
                "official_path": str(op),
            }
        )
    return items


def get_paper(paper: str) -> dict[str, Any]:
    op = _official_latest_path(paper)
    wp = ensure_working_copy(paper)
    working_doc = _load_json(wp)
    working_status = _review_status(working_doc)

                                                              
                                                                            
    if working_status and working_status != "confirmed":
        working_doc["source"] = "working"
        return working_doc

    if op.exists():
        official_doc = _load_json(op)
        official_doc["source"] = "official"
        return official_doc

    working_doc["source"] = "working"
    return working_doc


def get_question(paper: str, question_id: str) -> dict[str, Any]:
    doc = get_paper(paper)
    for q in doc.get("questions", []):
        if q.get("question_id") == question_id:
            return q
    raise ReviewWorkflowError(status_code=404, detail=f"Question not found: {question_id}")


def update_question(
    paper: str,
    question_id: str,
    patch: dict[str, Any],
) -> dict[str, Any]:
    wp = ensure_working_copy(paper)
    doc = _load_json(wp)
    target = None
    for q in doc.get("questions", []):
        if q.get("question_id") == question_id:
            target = q
            break
    if target is None:
        raise ReviewWorkflowError(status_code=404, detail=f"Question not found: {question_id}")

    if patch.get("normalized_text") is not None:
        target["normalized_text"] = patch["normalized_text"]
    if patch.get("answer_pack") is not None:
        target["answer_pack"] = patch["answer_pack"]
    if patch.get("max_score") is not None:
        target["max_score"] = patch["max_score"]
    if patch.get("reviewer_note") is not None:
        target["reviewer_note"] = patch["reviewer_note"]

    review_meta = doc.get("review_meta", {})
    review_meta["status"] = "editing"
    review_meta["last_updated_at_utc"] = _utc_now()
    review_meta["last_updated_question"] = question_id
    doc["review_meta"] = review_meta

    _write_json(wp, doc)
    return target


def reset_working_copy(paper: str) -> dict[str, Any]:
    dp = _draft_path(paper)
    if not dp.exists():
        raise ReviewWorkflowError(status_code=404, detail=f"Draft paper file not found: {dp}")
    payload = _load_json(dp)
    payload["review_meta"] = {
        "status": "reset_from_draft",
        "reset_at_utc": _utc_now(),
        "source": str(dp),
    }
    wp = _working_path(paper)
    _write_json(wp, payload)
    return payload


def confirm_paper(paper: str, reviewer: str) -> dict[str, Any]:
    wp = ensure_working_copy(paper)
    doc = _load_json(wp)
    confirmed_at = _utc_now()
    review_meta = {
        "status": "confirmed",
        "reviewer": reviewer,
        "confirmed_at_utc": confirmed_at,
        "source_working_file": str(wp),
    }
    doc["review_meta"] = review_meta
    vpath = _official_versioned_path(paper)
    lpath = _official_latest_path(paper)
    _write_json(wp, doc)
    _write_json(vpath, doc)
    _write_json(lpath, doc)
    return {
        "paper": paper.upper(),
        "reviewer": reviewer,
        "confirmed_at_utc": confirmed_at,
        "official_latest_path": str(lpath),
        "official_versioned_path": str(vpath),
    }


def add_solution_to_question(
    paper: str,
    question_id: str,
    sql: str,
    notes: str = "",
) -> dict[str, Any]:
    """Add an equivalent solution to a question. Works in ANY state including confirmed."""
    p = _paper_name(paper)
    wp = ensure_working_copy(p)
    doc = _load_json(wp)

    target = None
    for q in doc.get("questions", []):
        if q.get("question_id") == question_id:
            target = q
            break
    if target is None:
        raise ReviewWorkflowError(status_code=404, detail=f"Question not found: {question_id}")

    answer_pack = target.get("answer_pack", {})
    eq = answer_pack.get("equivalent_solutions", []) or []
    new_solution = {
        "sql": sql.strip(),
        "notes": (notes or "教师新增解法").strip(),
        "added_by": "teacher",
        "added_at_utc": _utc_now(),
    }
    eq.append(new_solution)
    answer_pack["equivalent_solutions"] = eq
    target["answer_pack"] = answer_pack

    review_meta = doc.get("review_meta", {}) or {}
    was_confirmed = review_meta.get("status") == "confirmed"
    review_meta["last_solution_added_at_utc"] = _utc_now()
    review_meta["last_solution_question"] = question_id
    doc["review_meta"] = review_meta
    _write_json(wp, doc)

                                                           
    if was_confirmed:
        lpath = _official_latest_path(p)
        if lpath.exists():
            official_doc = _load_json(lpath)
            for oq in official_doc.get("questions", []):
                if oq.get("question_id") == question_id:
                    oap = oq.get("answer_pack", {})
                    oeq = oap.get("equivalent_solutions", []) or []
                    oeq.append(new_solution)
                    oap["equivalent_solutions"] = oeq
                    oq["answer_pack"] = oap
                    break
            official_doc.setdefault("review_meta", {})["last_solution_added_at_utc"] = _utc_now()
            _write_json(lpath, official_doc)

    return {
        "paper": p,
        "question_id": question_id,
        "solution_count": len(eq),
        "new_solution": new_solution,
        "official_synced": was_confirmed,
    }

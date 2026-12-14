from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List

from fastapi import APIRouter, File, HTTPException, Query, UploadFile

from backend.app.models.novel_solution import NovelDecisionRequest
from backend.app.services.online_grading import (
    build_history_doc,
    grade_student,
    parse_uploaded_answer,
    prepare_runtime,
)
from backend.app.services.online_runtime import (
    activate_online_batch,
    clear_pending_online_batch,
    enqueue_answer_upload,
    get_paper_state,
    has_confirmed_reference,
    list_pending_answer_uploads,
    mark_online_batch_pending,
    mark_answer_graded,
    record_novel_review_event,
    save_alignment_payload,
    save_grading_payload,
    save_latest_batch_log,
    save_parsed_payload,
)
from backend.app.services.online_runtime.expert_scores import (
    save_expert_score,
)
from backend.app.services.review_workflow.novel_service import (
    append_candidate_to_working_reference,
    decide_candidate,
    register_candidate,
)
from backend.app.services.review_workflow.service import ReviewWorkflowError, reset_working_copy

router = APIRouter(prefix="/upload", tags=["upload"])

_tasks: dict[str, dict[str, Any]] = {}
_task_controls: dict[str, dict[str, Any]] = {}


def clear_task_state_for_demo(paper: str = "B") -> dict[str, Any]:
    normalized = _normalize_paper(paper)
    removed_task_ids: list[str] = []

    for task_id, task in list(_tasks.items()):
        task_type = str(task.get("task_type", "")).strip().lower()
        task_paper = str(task.get("paper", "")).upper().strip()
        affects_paper = task_paper == normalized or (task_type == "analyze" and normalized in task_paper)
        if not affects_paper:
            continue
        removed_task_ids.append(task_id)
        _tasks.pop(task_id, None)
        _task_controls.pop(task_id, None)

    return {
        "paper": normalized,
        "removed_task_count": len(removed_task_ids),
        "removed_task_ids": removed_task_ids,
    }


def _root() -> Path:
    return Path(__file__).resolve().parents[3]


def _ts() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _task_sort_key(task: dict[str, Any]) -> str:
    return (
        task.get("completed_at")
        or task.get("started_at")
        or task.get("created_at")
        or ""
    )


def _write_safe(data: bytes, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=str(dst.parent), suffix=dst.suffix)
    try:
        os.write(fd, data)
        os.close(fd)
        if dst.exists():
            try:
                dst.unlink()
            except PermissionError:
                alt = dst.with_stem(f"{dst.stem}_{datetime.now().strftime('%H%M%S')}")
                Path(tmp_path).rename(alt)
                return
        Path(tmp_path).rename(dst)
    except Exception:
        try:
            Path(tmp_path).unlink(missing_ok=True)
        except Exception:
            pass
        raise


def _normalize_paper(paper: str, allow_ab: bool = False) -> str:
    normalized = (paper or "").upper().strip()
    allowed = {"A", "B", "AB"} if allow_ab else {"A", "B"}
    if normalized not in allowed:
        raise HTTPException(
            status_code=400,
            detail=f"paper must be one of: {', '.join(sorted(allowed))}",
        )
    return normalized


def _task_log(task: dict[str, Any], message: str) -> None:
    task.setdefault("logs", []).append(f"[{_ts()}] {message}")


def _state_fields(paper: str | None) -> dict[str, Any]:
    if not paper or paper not in {"A", "B"}:
        return {
            "state_source": None,
            "activation_pending": False,
            "active_batch_id": None,
        }
    state = get_paper_state(paper)
    active = state.get("active_online_batch") or {}
    return {
        "state_source": state.get("display_source", "historical"),
        "activation_pending": bool(state.get("pending_online_batch")),
        "active_batch_id": active.get("task_id"),
    }


def _sync_task_state(task: dict[str, Any]) -> dict[str, Any]:
    task.update(_state_fields(task.get("paper")))
    task.setdefault("requires_review", False)
    task.setdefault("blocked_by_review", False)
    return task


def _task_view(task: dict[str, Any]) -> dict[str, Any]:
    return dict(_sync_task_state(dict(task)))


def _public_candidate(candidate: dict[str, Any]) -> dict[str, Any]:
    return {
        "candidate_id": candidate.get("candidate_id"),
        "review_kind": candidate.get("review_kind"),
        "student_id": candidate.get("student_id"),
        "student_name": candidate.get("student_name"),
        "paper": candidate.get("paper"),
        "question_id": candidate.get("question_id"),
        "question_type": candidate.get("question_type"),
        "reason": candidate.get("reason"),
        "detected_by": candidate.get("detected_by"),
        "score": candidate.get("score"),
        "max_score": candidate.get("max_score"),
        "confidence": candidate.get("confidence"),
        "error_pattern": candidate.get("error_pattern"),
        "sql_preview": "\n".join(candidate.get("sql_blocks", [])[:2]),
        "sql_blocks": candidate.get("sql_blocks", []),
        "created_at_utc": candidate.get("created_at_utc"),
    }
def _run_analyze_in_background(task_id: str, paper: str, root: Path) -> None:
    task = _tasks[task_id]
    task["status"] = "running"
    task["started_at"] = _utc_now()
    for item in (["A", "B"] if paper == "AB" else [paper]):
        mark_online_batch_pending(
            item,
            "analysis",
            task_id,
            {"paper": item, "reference_status": "draft_pending_review"},
        )
    _sync_task_state(task)

    try:
        task["current_stage"] = "ensure_schema"
        _task_log(task, "checking schema knowledge")
        schema_kb = root / "artifacts" / "01_schema" / "schema_knowledge.json"
        if not schema_kb.exists():
            result = subprocess.run(
                [sys.executable, "-m", "scripts.stage2_schema_intel"],
                cwd=str(root),
                capture_output=True,
                text=True,
                timeout=60,
            )
            if result.returncode != 0:
                raise RuntimeError(result.stderr[-200:] or "failed to build schema knowledge")

        task["current_stage"] = "analyze_exam"
        cmd = [sys.executable, "-u", "-m", "scripts.stage3_ai_reference_builder", "--paper", paper]
        proc = subprocess.Popen(
            cmd,
            cwd=str(root),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )

        assert proc.stdout is not None
        for line in iter(proc.stdout.readline, ""):
            line = line.rstrip()
            if not line:
                continue
            _task_log(task, line)
            if "Generating reference for" in line:
                task["current_stage"] = line.split("Generating reference for", 1)[-1].strip()

        proc.wait(timeout=900)
        if proc.returncode != 0:
            raise RuntimeError("reference analysis failed")

        ref_dir = root / "artifacts" / "03_reference_answers" / "draft"
        papers_done = []
        for item in (["A", "B"] if paper == "AB" else [paper]):
            ref_path = ref_dir / f"exam_{item}_reference.json"
            if not ref_path.exists():
                continue
            papers_done.append(item)
            try:
                reset_working_copy(item)
                _task_log(task, f"paper {item} working copy reset from draft")
            except ReviewWorkflowError as exc:
                _task_log(task, f"paper {item} working copy reset failed: {exc.detail}")

        task["status"] = "done"
        task["current_stage"] = "analysis_completed"
        task["completed_at"] = _utc_now()
        task["result"] = {"papers_generated": papers_done}
        _sync_task_state(task)
        _task_log(task, f"reference drafts generated for: {', '.join(papers_done) if papers_done else 'none'}")
    except subprocess.TimeoutExpired:
        for item in (["A", "B"] if paper == "AB" else [paper]):
            clear_pending_online_batch(item)
        task["status"] = "error"
        task["error"] = "analysis timeout"
        _task_log(task, "exam analysis timed out")
    except Exception as exc:
        for item in (["A", "B"] if paper == "AB" else [paper]):
            clear_pending_online_batch(item)
        task["status"] = "error"
        task["error"] = str(exc)
        _task_log(task, f"exam analysis failed: {exc}")


def _request_novel_review(task_id: str, task: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    control = _task_controls.setdefault(task_id, {})
    review_event = threading.Event()
    control["review_event"] = review_event
    control["review_result"] = None
    control["pending_candidate"] = candidate

    if candidate.get("review_kind") == "novel_solution":
        try:
            register_candidate(candidate)
        except Exception:
            pass

    task["status"] = "waiting_review"
    task["current_stage"] = "waiting_teacher_review"
    task["requires_review"] = True
    task["blocked_by_review"] = True
    task["pending_candidate"] = _public_candidate(candidate)
    _sync_task_state(task)
    _task_log(
        task,
        f"teacher review required: {candidate['student_name']}({candidate['student_id']}) / {candidate['question_id']} [{candidate.get('review_kind', 'review')}]",
    )

    review_event.wait()
    decision = control.get("review_result") or {
        "approved": False,
        "score": None,
        "comment": "review not completed",
        "reviewer": "system",
        "approve_as_equivalent": False,
    }

    task["pending_candidate"] = None
    task["blocked_by_review"] = False
    task["status"] = "running"
    task["current_stage"] = "resume_grading"
    _sync_task_state(task)
    return decision


def _run_grading_in_background(task_id: str, paper: str, root: Path) -> None:
    task = _tasks[task_id]
    task["status"] = "running"
    task["started_at"] = _utc_now()
    task["blocked_by_review"] = False
    _sync_task_state(task)

    try:
        pending_uploads = list_pending_answer_uploads(paper)
        if not pending_uploads:
            task["status"] = "error"
            task["error"] = f"No pending online answer uploads for paper {paper}."
            _task_log(task, f"no pending uploads for paper {paper}")
            return

        mark_online_batch_pending(
            paper,
            "grading",
            task_id,
            {"paper": paper, "student_count": len(pending_uploads)},
        )
        _sync_task_state(task)

        task["total_to_grade"] = len(pending_uploads)
        task["graded_count"] = 0
        task["current_stage"] = "prepare_grading"
        _task_log(task, f"start grading paper {paper}: {len(pending_uploads)} student(s)")

        runtime = prepare_runtime()
        student_results: list[dict[str, Any]] = []

        for upload_item in pending_uploads:
            task["current_student"] = {
                "student_id": upload_item["student_id"],
                "student_name": upload_item["student_name"],
            }
            task["current_stage"] = f"parse_answer:{upload_item['student_name']}"
            _task_log(task, f"parse answer: {upload_item['student_name']}({upload_item['student_id']})")

            parsed_payload, alignment_payload = parse_uploaded_answer(upload_item, paper, runtime)
            save_parsed_payload(paper, upload_item["student_id"], parsed_payload)
            save_alignment_payload(paper, upload_item["student_id"], alignment_payload)

            _task_log(
                task,
                f"alignment done: answered={alignment_payload['summary']['answered_count']} missing={alignment_payload['summary']['missing_count']}",
            )

            task["current_stage"] = f"grade_answer:{upload_item['student_name']}"
            student_result, _ = grade_student(
                upload_item=upload_item,
                parsed_payload=parsed_payload,
                alignment_payload=alignment_payload,
                runtime=runtime,
                task_log=lambda message: _task_log(task, message),
                request_novel_review=lambda candidate: _request_novel_review(task_id, task, candidate),
            )
            save_grading_payload(paper, upload_item["student_id"], student_result)
            mark_answer_graded(paper, upload_item["filename"], upload_item["student_id"])

            student_results.append(student_result)
            task["last_student_result"] = student_result
            task["graded_count"] = len(student_results)
            task["requires_review"] = bool(task.get("requires_review")) or bool(student_result.get("requires_review"))
            question_scores = ",".join(str(question["score"]) for question in student_result.get("questions", []))
            _task_log(
                task,
                f"graded {student_result['student_name']}({student_result['student_id']}) scores:[{question_scores}] total:{student_result['total_score']}",
            )

        task["current_student"] = None
        task["current_stage"] = "build_batch_summary"
        task["completed_at"] = _utc_now()
        history_doc = build_history_doc(
            paper=paper,
            started_at=task["started_at"],
            completed_at=task["completed_at"],
            logs=list(task.get("logs", [])),
            student_results=student_results,
        )
        save_latest_batch_log(paper, history_doc)
        activate_online_batch(
            paper,
            task_id,
            {
                "paper": paper,
                "student_count": len(student_results),
                "completed_at": task["completed_at"],
            },
        )

        task["result"] = {
            "paper": paper,
            "student_count": len(student_results),
            "student_ids": [item["student_id"] for item in student_results],
            "history_doc": history_doc,
            "activated": True,
        }
        task["status"] = "done"
        task["current_stage"] = "grading_completed"
        _sync_task_state(task)
        _task_log(task, f"paper {paper} grading completed and display source switched to online")
    except Exception as exc:
        clear_pending_online_batch(paper)
        task["status"] = "error"
        task["error"] = str(exc)
        _task_log(task, f"grading failed: {exc}")
    finally:
        task["current_student"] = None
        task["blocked_by_review"] = False
        _sync_task_state(task)


def _resolve_expert_score(task_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    task = _tasks.get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")
    if task.get("task_type") != "grade":
        raise HTTPException(status_code=400, detail="Expert scoring is only available for grading tasks")

    control = _task_controls.get(task_id)
    if not control or not control.get("pending_candidate"):
        raise HTTPException(status_code=409, detail="This grading task is not waiting for expert scoring")
    if control.get("review_result") is not None:
        raise HTTPException(status_code=409, detail="This candidate has already been scored")

    candidate = control["pending_candidate"]
    review_kind = candidate.get("review_kind", "novel_solution")
    teacher_score = float(payload.get("score", 0))
    max_score = int(candidate.get("max_score", 10) if "max_score" in candidate else 10)
    teacher_score = max(0.0, min(float(max_score), teacher_score))
    reviewer = payload.get("reviewer", "web-teacher")
    comment = payload.get("comment", "")
    approve_as_equivalent = bool(payload.get("approve_as_equivalent", False))

    if review_kind == "novel_solution":
        save_expert_score(
            paper=candidate["paper"],
            question_id=candidate["question_id"],
            sql_blocks=candidate.get("sql_blocks", []),
            teacher_score=teacher_score,
            max_score=max_score,
            reviewer=reviewer,
            comment=comment,
        )
        try:
            decide_candidate(candidate["candidate_id"], approve_as_equivalent, reviewer, comment)
        except ReviewWorkflowError:
            if approve_as_equivalent:
                append_candidate_to_working_reference(candidate)

    event_payload = {
        "candidate_id": candidate["candidate_id"],
        "paper": candidate["paper"],
        "question_id": candidate["question_id"],
        "student_id": candidate["student_id"],
        "student_name": candidate["student_name"],
        "review_kind": review_kind,
        "decision": "expert_scored",
        "teacher_score": teacher_score,
        "reviewer": reviewer,
        "comment": comment,
        "approve_as_equivalent": approve_as_equivalent,
        "reviewed_at_utc": _utc_now(),
    }
    record_novel_review_event(candidate["paper"], event_payload)

    control["review_result"] = {
        "approved": True,
        "score": teacher_score,
        "reviewer": reviewer,
        "comment": comment,
        "approve_as_equivalent": approve_as_equivalent,
    }
    review_event = control.get("review_event")
    if review_event is not None:
        review_event.set()

    task["blocked_by_review"] = False
    task["requires_review"] = True
    _task_log(
        task,
        f"teacher reviewed {candidate['student_name']}({candidate['student_id']}) / {candidate['question_id']} -> {teacher_score}/{max_score}",
    )
    return {
        "task_id": task_id,
        "decision": "expert_scored",
        "score": teacher_score,
        "candidate_id": candidate["candidate_id"],
        "paper": candidate["paper"],
        "review_kind": review_kind,
        "approve_as_equivalent": approve_as_equivalent,
    }
@router.post("/exam")
async def upload_exam(
    file: UploadFile = File(...),
    paper: str = Query("", description="paper: A, B or AB"),
) -> dict[str, Any]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="missing filename")
    ext = Path(file.filename).suffix.lower()
    if ext not in {".docx", ".pdf"}:
        raise HTTPException(status_code=400, detail="exam file must be .docx or .pdf")

    root = _root()
    data = await file.read()
    paper = paper.upper().strip() if paper else ""
    if paper and paper not in {"A", "B", "AB"}:
        raise HTTPException(status_code=400, detail="paper must be A, B or AB")

    if not paper:
        a_exists = any((root / "data" / "exams" / "A").glob("*.docx")) or any((root / "data" / "exams" / "A").glob("*.pdf"))
        paper = "A" if not a_exists else "B"

    saved_paths = []
    for item in (["A", "B"] if paper == "AB" else [paper]):
        dst = root / "data" / "exams" / item / file.filename
        _write_safe(data, dst)
        saved_paths.append(str(dst))

    raw_dst = root / "data" / "raw" / "exams" / file.filename
    _write_safe(data, raw_dst)
    return {"saved_to": saved_paths[0], "paper": paper, "filename": file.filename}


@router.post("/exam/analyze")
async def analyze_exam(
    paper: str = Query("", description="target exam paper"),
) -> dict[str, Any]:
    root = _root()
    normalized = paper.upper().strip() if paper else ""
    if not normalized:
        normalized = "AB"
    if normalized not in {"A", "B", "AB"}:
        raise HTTPException(status_code=400, detail="paper must be A, B or AB")

    task_id = f"analyze-{uuid.uuid4().hex[:8]}"
    _tasks[task_id] = _sync_task_state(
        {
            "task_id": task_id,
            "task_type": "analyze",
            "paper": normalized,
            "created_at": _utc_now(),
            "status": "queued",
            "current_stage": "queued",
            "logs": [f"[{_ts()}] analyze task created (paper={normalized})"],
            "error": None,
            "result": None,
            "requires_review": False,
            "blocked_by_review": False,
        }
    )

    threading.Thread(
        target=_run_analyze_in_background,
        args=(task_id, normalized, root),
        daemon=True,
    ).start()

    return {
        "task_id": task_id,
        "paper": normalized,
        "status": "started",
        "message": f"exam analysis started for {normalized}",
    }


@router.post("/answers")
async def upload_answer(
    file: UploadFile = File(...),
    paper: str = Query(..., description="student paper: A or B"),
) -> dict[str, Any]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="missing filename")
    if Path(file.filename).suffix.lower() != ".sql":
        raise HTTPException(status_code=400, detail="answer file must be .sql")

    normalized = _normalize_paper(paper)
    data = await file.read()
    upload_item = enqueue_answer_upload(normalized, file.filename, data)
    return {
        "filename": file.filename,
        "paper": normalized,
        "student_id": upload_item["student_id"],
        "student_name": upload_item["student_name"],
        "queued_count": len(list_pending_answer_uploads(normalized)),
    }


@router.post("/answers/batch")
async def upload_answers_batch(
    files: List[UploadFile] = File(...),
    paper: str = Query(..., description="student paper: A or B"),
) -> dict[str, Any]:
    normalized = _normalize_paper(paper)
    results = []
    for file in files:
        if not file.filename:
            results.append({"filename": "unknown", "status": "error", "detail": "missing filename"})
            continue
        if Path(file.filename).suffix.lower() != ".sql":
            results.append({"filename": file.filename, "status": "error", "detail": "not .sql"})
            continue
        try:
            data = await file.read()
            upload_item = enqueue_answer_upload(normalized, file.filename, data)
            results.append(
                {
                    "filename": file.filename,
                    "status": "ok",
                    "student_id": upload_item["student_id"],
                    "student_name": upload_item["student_name"],
                }
            )
        except Exception as exc:
            results.append({"filename": file.filename, "status": "error", "detail": str(exc)})

    return {
        "uploaded": len([item for item in results if item["status"] == "ok"]),
        "paper": normalized,
        "queued_count": len(list_pending_answer_uploads(normalized)),
        "results": results,
    }


@router.post("/scores")
async def upload_scores(file: UploadFile = File(...)) -> dict[str, Any]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="missing filename")
    if Path(file.filename).suffix.lower() != ".xlsx":
        raise HTTPException(status_code=400, detail="score file must be .xlsx")

    root = _root()
    data = await file.read()
    dst = root / "data" / "raw" / "scores" / file.filename
    _write_safe(data, dst)
    return {"saved_to": str(dst)}


@router.post("/grade")
async def trigger_grading(
    paper: str = Query(..., description="paper to grade: A or B"),
) -> dict[str, Any]:
    root = _root()
    normalized = _normalize_paper(paper)
    if normalized == "B" and not has_confirmed_reference("B"):
        raise HTTPException(status_code=400, detail="B paper requires an API-generated and teacher-confirmed reference before grading.")

    pending_uploads = list_pending_answer_uploads(normalized)
    if not pending_uploads:
        raise HTTPException(status_code=400, detail=f"No pending online uploads for paper {normalized}.")

    task_id = f"grade-{uuid.uuid4().hex[:8]}"
    _tasks[task_id] = _sync_task_state(
        {
            "task_id": task_id,
            "task_type": "grade",
            "paper": normalized,
            "created_at": _utc_now(),
            "status": "queued",
            "current_stage": "queued",
            "graded_count": 0,
            "total_to_grade": len(pending_uploads),
            "current_student": None,
            "last_student_result": None,
            "pending_candidate": None,
            "logs": [f"[{_ts()}] grading task created (paper={normalized}, count={len(pending_uploads)})"],
            "error": None,
            "result": None,
            "requires_review": False,
            "blocked_by_review": False,
        }
    )

    threading.Thread(
        target=_run_grading_in_background,
        args=(task_id, normalized, root),
        daemon=True,
    ).start()

    return {
        "task_id": task_id,
        "paper": normalized,
        "status": "started",
        "message": f"grading started for paper {normalized}",
        **_state_fields(normalized),
    }


@router.post("/tasks/{task_id}/novel/approve")
async def approve_novel_solution(task_id: str, payload: NovelDecisionRequest) -> dict[str, Any]:
    task = _tasks.get(task_id)
    candidate = (_task_controls.get(task_id) or {}).get("pending_candidate") or {}
    return _resolve_expert_score(
        task_id,
        {
            "score": candidate.get("score", 0),
            "reviewer": payload.reviewer,
            "comment": payload.comment,
            "approve_as_equivalent": True,
        },
    )


@router.post("/tasks/{task_id}/novel/reject")
async def reject_novel_solution(task_id: str, payload: NovelDecisionRequest) -> dict[str, Any]:
    return _resolve_expert_score(
        task_id,
        {
            "score": 0,
            "reviewer": payload.reviewer,
            "comment": payload.comment,
            "approve_as_equivalent": False,
        },
    )


@router.post("/tasks/{task_id}/expert/score")
async def submit_expert_score(task_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    return _resolve_expert_score(task_id, payload)


@router.get("/tasks/{task_id}")
async def get_task(task_id: str) -> dict[str, Any]:
    task = _tasks.get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")
    return _task_view(task)


@router.get("/tasks/latest/{task_type}")
async def get_latest_task(task_type: str, paper: str | None = Query(default=None)) -> dict[str, Any]:
    typed = [task for task in _tasks.values() if task.get("task_type") == task_type]
    if paper:
        typed = [task for task in typed if task.get("paper") == paper.upper().strip()]
    if not typed:
        return {"status": "none", "message": f"no task found for type {task_type}"}
    return _task_view(max(typed, key=_task_sort_key))


@router.get("/tasks")
async def list_tasks() -> dict[str, Any]:
    return {"tasks": [_task_view(task) for task in _tasks.values()]}


@router.get("/grade/status/{task_id}")
async def grading_status(task_id: str) -> dict[str, Any]:
    return await get_task(task_id)


@router.get("/grade/latest")
async def grading_latest(paper: str | None = Query(default=None)) -> dict[str, Any]:
    return await get_latest_task("grade", paper)

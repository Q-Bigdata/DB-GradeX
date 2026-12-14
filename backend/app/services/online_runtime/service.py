from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _project_root() -> Path:
    return Path(__file__).resolve().parents[4]


def online_root() -> Path:
    root = _project_root() / "artifacts" / "online_runtime"
    root.mkdir(parents=True, exist_ok=True)
    return root


def historical_snapshot_root() -> Path:
    root = _project_root() / "artifacts" / "historical_snapshots"
    root.mkdir(parents=True, exist_ok=True)
    return root


def historical_result_dir() -> Path:
    return _project_root() / "artifacts" / "07_grading"


def normalize_paper(paper: str) -> str:
    normalized = (paper or "").upper().strip()
    if normalized not in {"A", "B"}:
        raise ValueError(f"invalid paper: {paper}")
    return normalized


def _historical_display_enabled(paper: str) -> bool:
    return normalize_paper(paper) == "A"


def _historical_result_dirs(paper: str) -> list[Path]:
    normalized = normalize_paper(paper)
    if not _historical_display_enabled(normalized):
        return []

    snapshot_dir = historical_snapshot_root() / normalized / "07_grading"
    if snapshot_dir.exists() and any(snapshot_dir.glob("*_grading.json")):
        return [snapshot_dir]

    legacy_dir = historical_result_dir()
    if legacy_dir.exists():
        return [legacy_dir]

    return []


def _paper_root(paper: str) -> Path:
    root = online_root() / normalize_paper(paper)
    root.mkdir(parents=True, exist_ok=True)
    return root


def online_answer_pending_dir(paper: str) -> Path:
    path = _paper_root(paper) / "answers" / "pending"
    path.mkdir(parents=True, exist_ok=True)
    return path


def online_answer_archive_dir(paper: str) -> Path:
    path = _paper_root(paper) / "answers" / "archive"
    path.mkdir(parents=True, exist_ok=True)
    return path


def online_parsed_dir(paper: str) -> Path:
    path = _paper_root(paper) / "05_answer_parsed"
    path.mkdir(parents=True, exist_ok=True)
    return path


def online_alignment_dir(paper: str) -> Path:
    path = _paper_root(paper) / "06_alignment"
    path.mkdir(parents=True, exist_ok=True)
    return path


def online_result_dir(paper: str) -> Path:
    path = _paper_root(paper) / "07_grading"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _upload_index_path(paper: str) -> Path:
    return _paper_root(paper) / "upload_index.json"


def _novel_review_log_path(paper: str) -> Path:
    return _paper_root(paper) / "novel_review_log.json"


def _latest_batch_log_path(paper: str) -> Path:
    return _paper_root(paper) / "latest_grading_log.json"


def _state_registry_path() -> Path:
    return online_root() / "system_state_registry.json"


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_student_identity(filename: str) -> tuple[str, str]:
    stem = Path(filename).stem
    sid_match = re.search(r"(\d{10,})", stem)
    student_id = sid_match.group(1) if sid_match else stem
    student_name = stem.replace(student_id, "") if sid_match else stem
    student_name = re.sub(r"[_\-\+\.\s]+", "", student_name).strip() or "unknown"
    return student_id, student_name


def _historical_reference_path(paper: str) -> Path | None:
    normalized = normalize_paper(paper)
    official = _project_root() / "artifacts" / "04_teacher_reviewed" / "official" / f"exam_{normalized}_reference_official.json"
    if official.exists():
        return official
    draft = _project_root() / "artifacts" / "03_reference_answers" / "draft" / f"exam_{normalized}_reference.json"
    if draft.exists():
        return draft
    return None


def has_confirmed_reference(paper: str) -> bool:
    normalized = normalize_paper(paper)
    official = _project_root() / "artifacts" / "04_teacher_reviewed" / "official" / f"exam_{normalized}_reference_official.json"
    return official.exists()


def _result_doc_from_path(path: Path, paper_name: str) -> dict[str, Any] | None:
    doc = _read_json(path, None)
    if not doc:
        return None
    return {
        **doc,
        "_paper": paper_name,
        "_path": str(path),
        "_mtime": path.stat().st_mtime,
    }


def _list_results_from_dir(paths: list[Path], paper_name: str) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for base in paths:
        if not base.exists():
            continue
        for path in sorted(base.glob("*_grading.json"), key=lambda item: item.stat().st_mtime):
            doc = _result_doc_from_path(path, paper_name)
            if doc is not None:
                docs.append(doc)
    return docs


def list_historical_results(paper: str | None = None) -> list[dict[str, Any]]:
    target = [normalize_paper(paper)] if paper else ["A", "B"]
    docs: list[dict[str, Any]] = []
    for paper_name in target:
        if not _historical_display_enabled(paper_name):
            continue
        matches = []
        result_dirs = _historical_result_dirs(paper_name)
        if not result_dirs:
            continue
        for path in sorted(result_dirs[0].glob("*_grading.json"), key=lambda item: item.stat().st_mtime):
            doc = _read_json(path, None)
            if not doc or str(doc.get("paper", "")).upper() != paper_name:
                continue
            matches.append(
                {
                    **doc,
                    "_paper": paper_name,
                    "_path": str(path),
                    "_mtime": path.stat().st_mtime,
                }
            )
        docs.extend(matches)
    return docs


def list_online_results(paper: str | None = None) -> list[dict[str, Any]]:
    papers = [normalize_paper(paper)] if paper else ["A", "B"]
    docs: list[dict[str, Any]] = []
    for paper_name in papers:
        docs.extend(_list_results_from_dir([online_result_dir(paper_name)], paper_name))
    return docs


def _default_paper_state(paper: str) -> dict[str, Any]:
    normalized = normalize_paper(paper)
    historical_docs = list_historical_results(normalized)
    historical_ref = _historical_reference_path(normalized)
    historical_dirs = _historical_result_dirs(normalized)
    return {
        "paper": normalized,
        "display_source": "historical",
        "historical_snapshot_ref": {
            "reference_path": str(historical_ref) if historical_ref else "",
            "result_dir": str(historical_dirs[0]) if historical_docs and historical_dirs else "",
            "student_count": len(historical_docs),
        },
        "pending_online_batch": None,
        "active_online_batch": None,
        "activated_at": None,
    }


def get_state_registry() -> dict[str, dict[str, Any]]:
    stored = _read_json(_state_registry_path(), {})
    changed = False
    registry: dict[str, dict[str, Any]] = {}
    for paper_name in ("A", "B"):
        default_state = _default_paper_state(paper_name)
        current = stored.get(paper_name, {})
        merged = {
            **default_state,
            **current,
        }
        merged["historical_snapshot_ref"] = {
            **(current.get("historical_snapshot_ref") or {}),
            **default_state["historical_snapshot_ref"],
        }
        registry[paper_name] = merged
        if merged != current:
            changed = True
    if changed or set(stored.keys()) != {"A", "B"}:
        _write_json(_state_registry_path(), registry)
    return registry


def get_paper_state(paper: str) -> dict[str, Any]:
    normalized = normalize_paper(paper)
    return get_state_registry()[normalized]


def update_paper_state(paper: str, **patch: Any) -> dict[str, Any]:
    normalized = normalize_paper(paper)
    registry = get_state_registry()
    current = dict(registry[normalized])
    current.update(patch)
    registry[normalized] = current
    _write_json(_state_registry_path(), registry)
    return current


def mark_online_batch_pending(
    paper: str,
    batch_type: str,
    task_id: str,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    normalized = normalize_paper(paper)
    pending = {
        "task_id": task_id,
        "batch_type": batch_type,
        "created_at": _utc_now(),
        **(metadata or {}),
    }
    return update_paper_state(normalized, pending_online_batch=pending)


def activate_online_batch(
    paper: str,
    task_id: str,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    normalized = normalize_paper(paper)
    current = get_paper_state(normalized)
    pending = current.get("pending_online_batch") or {}
    active = {
        **pending,
        **(metadata or {}),
        "task_id": task_id,
        "activated_at": _utc_now(),
    }
    return update_paper_state(
        normalized,
        display_source="online",
        active_online_batch=active,
        pending_online_batch=None,
        activated_at=active["activated_at"],
    )


def clear_pending_online_batch(paper: str) -> dict[str, Any]:
    return update_paper_state(normalize_paper(paper), pending_online_batch=None)


def reset_display_sources_to_defaults() -> dict[str, dict[str, Any]]:
    registry = {paper_name: _default_paper_state(paper_name) for paper_name in ("A", "B")}
    _write_json(_state_registry_path(), registry)
    return registry


def get_display_results_for_paper(paper: str) -> list[dict[str, Any]]:
    normalized = normalize_paper(paper)
    state = get_paper_state(normalized)
    source = state.get("display_source", "historical")
    if source == "online":
        docs = list_online_results(normalized)
        if docs:
            return [{**doc, "_display_source": "online"} for doc in docs]
    return [{**doc, "_display_source": "historical"} for doc in list_historical_results(normalized)]


def list_display_results(paper: str | None = None) -> list[dict[str, Any]]:
    papers = [normalize_paper(paper)] if paper else ["A", "B"]
    docs: list[dict[str, Any]] = []
    for paper_name in papers:
        docs.extend(get_display_results_for_paper(paper_name))
    return docs


def get_online_result(student_id: str) -> dict[str, Any] | None:
    for paper in ("A", "B"):
        path = online_result_dir(paper) / f"{student_id}_grading.json"
        if path.exists():
            return _result_doc_from_path(path, paper)
    return None


def get_display_result(student_id: str) -> dict[str, Any] | None:
    for doc in list_display_results():
        if str(doc.get("student_id", "")).strip() == str(student_id).strip():
            return doc
    return None


def get_online_parsed_answer(student_id: str) -> dict[str, Any] | None:
    for paper in ("A", "B"):
        path = online_parsed_dir(paper) / f"{student_id}.json"
        if path.exists():
            return _read_json(path, None)
    return None


def get_online_alignment(student_id: str) -> dict[str, Any] | None:
    for paper in ("A", "B"):
        path = online_alignment_dir(paper) / f"{student_id}_alignment.json"
        if path.exists():
            return _read_json(path, None)
    return None


def find_uploaded_sql(student_id: str) -> str | None:
    for paper in ("A", "B"):
        for item in _read_json(_upload_index_path(paper), []):
            if item.get("student_id") != student_id:
                continue
            archive_path = Path(item.get("archive_path", ""))
            if not archive_path.exists():
                continue
            data = archive_path.read_bytes()
            for encoding in ("utf-8", "utf-8-sig", "gb18030", "gbk", "latin-1"):
                try:
                    return data.decode(encoding)
                except UnicodeDecodeError:
                    continue
            return data.decode("utf-8", errors="replace")
    return None


def enqueue_answer_upload(paper: str, filename: str, data: bytes) -> dict[str, Any]:
    normalized_paper = normalize_paper(paper)
    student_id, student_name = _parse_student_identity(filename)
    pending_path = online_answer_pending_dir(normalized_paper) / filename
    archive_path = online_answer_archive_dir(normalized_paper) / filename
    pending_path.write_bytes(data)
    archive_path.write_bytes(data)

    index_path = _upload_index_path(normalized_paper)
    index = _read_json(index_path, [])
    index = [
        item
        for item in index
        if not (
            item.get("filename") == filename
            or item.get("student_id") == student_id
        )
    ]
    index.append(
        {
            "filename": filename,
            "student_id": student_id,
            "student_name": student_name,
            "paper": normalized_paper,
            "status": "pending",
            "uploaded_at_utc": _utc_now(),
            "pending_path": str(pending_path),
            "archive_path": str(archive_path),
        }
    )
    _write_json(index_path, index)

    result_path = online_result_dir(normalized_paper) / f"{student_id}_grading.json"
    if result_path.exists():
        result_path.unlink()

    return index[-1]


def list_pending_answer_uploads(paper: str) -> list[dict[str, Any]]:
    normalized_paper = normalize_paper(paper)
    index = _read_json(_upload_index_path(normalized_paper), [])
    pending_items = []
    for item in index:
        if item.get("status") != "pending":
            continue
        pending_path = Path(item.get("pending_path", ""))
        if pending_path.exists():
            pending_items.append(item)
    pending_items.sort(key=lambda item: item.get("uploaded_at_utc", ""))
    return pending_items


def mark_answer_graded(paper: str, filename: str, student_id: str) -> None:
    normalized_paper = normalize_paper(paper)
    index_path = _upload_index_path(normalized_paper)
    index = _read_json(index_path, [])
    for item in index:
        if item.get("filename") == filename or item.get("student_id") == student_id:
            item["status"] = "graded"
            item["graded_at_utc"] = _utc_now()
    _write_json(index_path, index)


def save_parsed_payload(paper: str, student_id: str, payload: dict[str, Any]) -> Path:
    path = online_parsed_dir(paper) / f"{student_id}.json"
    _write_json(path, payload)
    return path


def save_alignment_payload(paper: str, student_id: str, payload: dict[str, Any]) -> Path:
    path = online_alignment_dir(paper) / f"{student_id}_alignment.json"
    _write_json(path, payload)
    return path


def save_grading_payload(paper: str, student_id: str, payload: dict[str, Any]) -> Path:
    path = online_result_dir(paper) / f"{student_id}_grading.json"
    _write_json(path, payload)
    return path


def record_novel_review_event(paper: str, payload: dict[str, Any]) -> None:
    normalized_paper = normalize_paper(paper)
    log_path = _novel_review_log_path(normalized_paper)
    events = _read_json(log_path, [])
    events.append(payload)
    _write_json(log_path, events)


def save_latest_batch_log(paper: str, payload: dict[str, Any]) -> Path:
    path = _latest_batch_log_path(paper)
    _write_json(path, payload)
    return path


def get_latest_batch_log(paper: str) -> dict[str, Any] | None:
    return _read_json(_latest_batch_log_path(paper), None)


def _build_batch_log_from_docs(
    paper: str,
    docs: list[dict[str, Any]],
    stage_name: str,
    source: str,
) -> dict[str, Any] | None:
    if not docs:
        return None

    started_at = min((doc.get("generated_at_utc") or "" for doc in docs), default="")
    completed_at = max((doc.get("generated_at_utc") or "" for doc in docs), default="")
    students = []
    logs = [f"当前展示来源: {source}"]
    for doc in docs:
        question_scores = ",".join(str(question.get("score", 0)) for question in doc.get("questions", []) or [])
        logs.append(
            f"Graded {doc.get('student_name', 'unknown')}({doc.get('student_id', '')}) "
            f"scores:[{question_scores}] total:{doc.get('total_score', 0)}"
        )
        students.append(
            {
                "student_id": doc.get("student_id", ""),
                "student_name": doc.get("student_name", ""),
                "total_score": doc.get("total_score", 0),
                "paper": doc.get("_paper", paper),
                "questions": [
                    {
                        "question_id": question.get("question_id", ""),
                        "score": question.get("score", 0),
                        "max_score": question.get("max_score", 0),
                        "status": question.get("status", ""),
                        "summary": question.get("feedback", {}).get("error", ""),
                        "reasoning": question.get("analysis_steps", {}).get("key_differences", ""),
                        "intent": question.get("analysis_steps", {}).get("intent", ""),
                        "reference_logic": question.get("analysis_steps", {}).get("reference_logic", ""),
                        "student_logic": question.get("analysis_steps", {}).get("student_logic", ""),
                        "correction": question.get("feedback", {}).get("correction", ""),
                    }
                    for question in doc.get("questions", []) or []
                ],
            }
        )

    return {
        "paper": paper,
        "started_at": started_at,
        "completed_at": completed_at,
        "generated_at": completed_at or _utc_now(),
        "stages": [
            {
                "stage": "grading",
                "stage_name": stage_name,
                "status": "completed",
                "started_at": started_at,
                "completed_at": completed_at,
                "student_count": len(students),
                "question_count": max((len(student.get("questions", [])) for student in students), default=0),
                "logs": logs,
                "students": students,
            }
        ],
    }


def get_display_batch_log(paper: str) -> dict[str, Any] | None:
    normalized = normalize_paper(paper)
    state = get_paper_state(normalized)
    if state.get("display_source") == "online":
        latest = get_latest_batch_log(normalized)
        if latest is not None:
            return latest
        online_docs = list_online_results(normalized)
        return _build_batch_log_from_docs(normalized, online_docs, f"{normalized}卷在线批改记录", "online")
    historical_docs = list_historical_results(normalized)
    return _build_batch_log_from_docs(normalized, historical_docs, f"{normalized}卷历史批改记录", "historical")

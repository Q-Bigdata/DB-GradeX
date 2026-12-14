from __future__ import annotations

import json
import re
from io import BytesIO
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from backend.app.core.config import get_settings
from backend.app.services.online_runtime import (
    find_uploaded_sql,
    get_display_batch_log,
    get_display_result,
    get_online_alignment,
    get_online_parsed_answer,
    has_confirmed_reference,
    list_display_results,
    get_paper_state,
    get_state_registry,
    reset_display_sources_to_defaults,
)
from backend.app.services.demo_reset import reset_b_demo_state
from backend.app.services.online_grading.execution import evaluate_answer_execution
from backend.app.services.review_workflow.service import (
    ReviewWorkflowError,
    get_paper,
    list_papers,
)

router = APIRouter(prefix="/ui", tags=["ui"])


def _root() -> Path:
    return Path(__file__).resolve().parents[3]


def _safe_read_json(path: Path):
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _safe_read_text(path: Path):
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8")


def _short_text(value: str, limit: int = 140) -> str:
    text = re.sub(r"\s+", " ", (value or "")).strip()
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def _load_grading_docs(paper: str | None = None) -> list[dict[str, Any]]:
    docs = list_display_results(paper)
    target_paper = paper.upper() if paper else None
    results = []
    for doc in docs:
        student_id = str(doc.get("student_id", "")).strip()
        if not student_id:
            continue
        paper_name = str(doc.get("_paper") or doc.get("paper", "")).upper()
        if target_paper and paper_name != target_paper:
            continue
        results.append(
            {
                **doc,
                "_paper": paper_name,
            }
        )
    return results


def _question_log_payload(question: dict[str, Any]) -> dict[str, Any]:
    feedback = question.get("feedback", {}) or {}
    analysis_steps = question.get("analysis_steps", {}) or {}
    rubric_issues = [
        _short_text(item.get("reason", ""), 90)
        for item in question.get("rubric_scores", []) or []
        if not item.get("hit") and item.get("reason")
    ]
    summary = (
        feedback.get("error")
        or analysis_steps.get("key_differences")
        or (rubric_issues[0] if rubric_issues else "")
    )
    reasoning = (
        analysis_steps.get("key_differences")
        or feedback.get("reason")
        or (rubric_issues[0] if rubric_issues else "")
    )
    return {
        "question_id": question.get("question_id", ""),
        "score": question.get("score", 0),
        "max_score": question.get("max_score", 0),
        "status": question.get("status", ""),
        "summary": _short_text(summary, 140),
        "reasoning": _short_text(reasoning, 160),
        "intent": _short_text(analysis_steps.get("intent", ""), 120),
        "reference_logic": _short_text(analysis_steps.get("reference_logic", ""), 120),
        "student_logic": _short_text(analysis_steps.get("student_logic", ""), 140),
        "correction": _short_text(feedback.get("correction", ""), 140),
    }


def _enrich_student_detail_payload(doc: dict[str, Any]) -> dict[str, Any]:
    for question in doc.get("questions", []) or []:
        feedback = question.get("feedback", {}) or {}
        analysis_steps = question.get("analysis_steps", {}) or {}
        question.setdefault("issue_list", [])
        question.setdefault("analysis_steps_full", dict(analysis_steps))
        question.setdefault(
            "detailed_feedback",
            {
                "summary": feedback.get("error") or feedback.get("reason", ""),
                "reason": feedback.get("reason", ""),
                "correction": feedback.get("correction", ""),
                "long_explanation": question.get("ai_comment", ""),
                "issue_list": question.get("issue_list", []),
                "execution_status": question.get("execution_trace", {}).get("status", ""),
                "decision_source": question.get("decision_source", ""),
            },
        )
    return doc


def _live_evaluation_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    valid_rows = [
        row
        for row in rows
        if row.get("teacher_score") is not None and row.get("model_score") is not None
    ]
    if not valid_rows:
        return {
            "count": 0,
            "mae": 0.0,
            "rmse": 0.0,
            "bias": 0.0,
            "within5": 0.0,
            "within10": 0.0,
        }

    abs_sum = 0.0
    sq_sum = 0.0
    diff_sum = 0.0
    within5 = 0
    within10 = 0
    for row in valid_rows:
        diff = float(row["model_score"]) - float(row["teacher_score"])
        abs_sum += abs(diff)
        sq_sum += diff * diff
        diff_sum += diff
        if abs(diff) <= 5:
            within5 += 1
        if abs(diff) <= 10:
            within10 += 1

    total = len(valid_rows)
    return {
        "count": total,
        "mae": round(abs_sum / total, 3),
        "rmse": round((sq_sum / total) ** 0.5, 3),
        "bias": round(diff_sum / total, 3),
        "within5": round(within5 / total, 4),
        "within10": round(within10 / total, 4),
    }


def _comparison_rows_from_docs(docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    teacher_map = _teacher_score_map()
    rows: list[dict[str, Any]] = []
    for doc in docs:
        student_id = doc.get("student_id", "")
        teacher = teacher_map.get(student_id, {})
        teacher_score = teacher.get("teacher_score")
        model_score = doc.get("total_score")
        diff = None
        if teacher_score is not None and model_score is not None:
            diff = round(float(model_score) - float(teacher_score), 2)
        rows.append(
            {
                "student_id": student_id,
                "student_name": doc.get("student_name", "") or teacher.get("student_name", ""),
                "paper": doc.get("_paper", doc.get("paper", "")),
                "teacher_score": teacher_score,
                "model_score": model_score,
                "diff": diff,
            }
        )
    return rows


def _system_status_payload() -> dict[str, Any]:
    from backend.app.api.upload import _tasks

    docs = _load_grading_docs()
    comparison_rows = _comparison_rows_from_docs(docs)
    registry = get_state_registry()
    tasks = list(_tasks.values())

    papers = []
    for paper in ("A", "B"):
        state = registry.get(paper, {})
        paper_docs = [doc for doc in docs if doc.get("_paper") == paper]
        paper_rows = [row for row in comparison_rows if row.get("paper") == paper]
        latest_task = max(
            [task for task in tasks if task.get("paper") == paper and task.get("task_type") == "grade"],
            key=lambda item: item.get("completed_at") or item.get("started_at") or item.get("created_at") or "",
            default=None,
        )
        papers.append(
            {
                "paper": paper,
                "display_source": state.get("display_source", "historical"),
                "historical_snapshot_ref": state.get("historical_snapshot_ref"),
                "pending_online_batch": state.get("pending_online_batch"),
                "active_online_batch": state.get("active_online_batch"),
                "activated_at": state.get("activated_at"),
                "confirmed_reference": has_confirmed_reference(paper),
                "student_count": len(paper_docs),
                "pending_review_count": sum(
                    1 for doc in paper_docs for question in doc.get("questions", []) if question.get("requires_review")
                ),
                "latest_task": {
                    "task_id": latest_task.get("task_id"),
                    "status": latest_task.get("status"),
                    "blocked_by_review": latest_task.get("blocked_by_review", False),
                    "requires_review": latest_task.get("requires_review", False),
                    "completed_at": latest_task.get("completed_at"),
                }
                if latest_task
                else None,
                "metrics": _live_evaluation_metrics(paper_rows),
            }
        )

    return {
        "headline_metrics": _live_evaluation_metrics(comparison_rows),
        "student_count": len(docs),
        "paper_states": papers,
        "registry": registry,
    }


def _generated_question_type(reference_sql: str) -> str:
    sql = (reference_sql or "").lower()
    if "create procedure" in sql:
        return "proc_pagination"
    if "create function" in sql and "precourse" in sql:
        return "func_recursive_precourse"
    if "create function" in sql:
        return "func_course_set_relation"
    return "query"


def _normalize_sql_text(sql: str) -> str:
    return re.sub(r"\s+", " ", (sql or "").strip().lower())


def _validate_generated_exercise(
    exercise: dict[str, Any],
    weak_qs: list[dict[str, Any]],
    paper: str,
) -> tuple[bool, str]:
    reference_sql = exercise.get("reference_sql", "")
    if not reference_sql.strip():
        return False, "missing_reference_sql"

    ref_doc = get_paper(paper)
    source_question_ids = {item.get("question_id") for item in weak_qs}
    source_sqls = {
        _normalize_sql_text((q.get("answer_pack", {}) or {}).get("primary_solution", {}).get("sql", ""))
        for q in ref_doc.get("questions", [])
        if q.get("question_id") in source_question_ids
    }
    if _normalize_sql_text(reference_sql) in source_sqls:
        return False, "duplicate_with_source"

    question_type = _generated_question_type(reference_sql)
    validation = evaluate_answer_execution(
        {
            "answer_pack": {
                "question_type": question_type,
                "primary_solution": {"sql": reference_sql},
                "equivalent_solutions": [],
            }
        },
        [reference_sql],
        10,
    )
    if validation.get("supported") and validation.get("status") in {"passed", "partial"}:
        return True, "validated"
    return False, "execution_failed"


def _build_fallback_grading_log(paper: str) -> dict[str, Any] | None:
    docs = _load_grading_docs(paper)
    if not docs:
        return None

    started_at = min((doc.get("generated_at_utc") or "" for doc in docs), default="")
    completed_at = max((doc.get("generated_at_utc") or "" for doc in docs), default="")
    students = []
    logs = [f"系统未找到最近一批日志文件，以下展示当前在线结果中的 {paper} 卷记录。"]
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
                "questions": [_question_log_payload(question) for question in doc.get("questions", []) or []],
            }
        )

    return {
        "paper": paper,
        "started_at": started_at,
        "completed_at": completed_at,
        "generated_at": completed_at,
        "stages": [
            {
                "stage": "grading",
                "stage_name": f"{paper}卷最近结果",
                "status": "completed",
                "started_at": started_at,
                "completed_at": completed_at,
                "student_count": len(students),
                "question_count": max((len(student["questions"]) for student in students), default=0),
                "logs": logs,
                "students": students,
            }
        ],
    }


def _teacher_score_map() -> dict[str, dict[str, Any]]:
    root = _root()
    score_file = root / "data" / "成绩.xlsx"
    if not score_file.exists():
        fallback = root / "data" / "raw" / "scores"
        if fallback.exists():
            files = sorted(fallback.glob("*.xlsx"))
            if files:
                score_file = files[-1]

    if not score_file.exists():
        return {}

    try:
        import pandas as pd
    except ImportError:
        return {}

    df = pd.read_excel(score_file)
    df.columns = [str(column).strip() for column in df.columns]

    student_id_col = next((column for column in df.columns if "学号" in column), None)
    student_name_col = next((column for column in df.columns if "姓名" in column), None)
    score_col = next((column for column in df.columns if "总分" in column or "理论" in column), None)
    if not student_id_col or not score_col:
        return {}

    result: dict[str, dict[str, Any]] = {}
    for _, row in df.iterrows():
        student_id = str(row.get(student_id_col, "")).strip()
        if not student_id or student_id == "nan":
            continue
        try:
            teacher_score = float(row.get(score_col))
        except (TypeError, ValueError):
            teacher_score = None
        result[student_id] = {
            "student_id": student_id,
            "student_name": str(row.get(student_name_col, "")).strip() if student_name_col else "",
            "teacher_score": teacher_score,
        }
    return result


def _split_raw_sql_into_segments(raw_sql: str) -> list[dict[str, Any]]:
    segments: list[dict[str, Any]] = []
    lines = raw_sql.split("\n")
    current_question = ""
    current_sql: list[str] = []
    patterns = [
        re.compile(r"^\s*--\s*(\d+)\s*[.\)]"),
        re.compile(r"^\s*#\s*(\d+)\s*[.\)]"),
        re.compile(r"^\s*(\d+)\s*[.\)]"),
    ]

    def flush() -> None:
        nonlocal current_question, current_sql
        sql_text = "\n".join(current_sql).strip()
        if sql_text:
            segments.append(
                {
                    "question_id": current_question or f"seg_{len(segments) + 1:03d}",
                    "raw_sql": sql_text,
                    "segment_id": f"seg_{len(segments) + 1:03d}",
                }
            )
        current_sql = []

    for line in lines:
        matched = None
        for pattern in patterns:
            matched = pattern.match(line)
            if matched:
                flush()
                current_question = matched.group(1)
                break
        if not matched:
            current_sql.append(line)

    flush()
    if not segments and raw_sql.strip():
        segments.append(
            {
                "question_id": "raw",
                "raw_sql": raw_sql.strip(),
                "segment_id": "seg_001",
            }
        )
    return segments


@router.get("/overview")
def ui_overview() -> dict[str, Any]:
    root = _root()
    return {
        "project_root": str(root),
        "logo_path": str(root / "logo.jpg"),
        "artifacts": {
            "stage1": (root / "artifacts" / "00_bootstrap" / "stage1_summary.md").exists(),
            "stage2": (root / "artifacts" / "01_schema" / "stage2_summary.md").exists(),
            "stage3": (root / "artifacts" / "03_reference_answers" / "stage3_summary.md").exists(),
            "stage4": (root / "artifacts" / "04_teacher_reviewed" / "official").exists(),
            "online_runtime": (root / "artifacts" / "online_runtime").exists(),
        },
        "system_status": _system_status_payload(),
    }


@router.get("/system-status")
def ui_system_status() -> dict[str, Any]:
    return _system_status_payload()


@router.get("/schema")
def ui_schema() -> dict[str, Any]:
    root = _root()
    kb = _safe_read_json(root / "artifacts" / "01_schema" / "schema_knowledge.json")
    db_understanding = _safe_read_json(root / "artifacts" / "01_schema" / "database_understanding.json")
    report = _safe_read_text(root / "artifacts" / "01_schema" / "schema_report.md")
    if kb is None and db_understanding is None:
        raise HTTPException(status_code=404, detail="Schema knowledge not found.")
    return {"knowledge": kb, "db_understanding": db_understanding, "report_markdown": report}


@router.get("/reference/available")
def ui_reference_available() -> dict[str, Any]:
    papers = []
    for item in list_papers():
        paper = item["paper"]
        status = "missing"
        source = ""
        confirmed = False
        try:
            doc = get_paper(paper)
            review_meta = doc.get("review_meta", {}) or {}
            status = str(review_meta.get("status", "")).strip().lower() or "available"
            source = doc.get("source", "")
            confirmed = status == "confirmed" or source == "official"
        except ReviewWorkflowError:
            pass
        papers.append(
            {
                "paper": paper,
                "draft_exists": item["draft_exists"],
                "working_exists": item["working_exists"],
                "official_exists": item["official_exists"],
                "confirmed": confirmed,
                "status": status,
                "source": source,
            }
        )
    return {"papers": papers}


@router.post("/reference/ai-analysis")
def ui_reference_ai_analysis(body: dict[str, Any]) -> dict[str, Any]:
    """Generate AI analysis for a specific question."""
    paper = body.get("paper", "A").upper()
    question_id = body.get("question_id", "")
    if not question_id:
        raise HTTPException(status_code=400, detail="question_id required")

                            
    try:
        doc = get_paper(paper)
    except Exception:
        raise HTTPException(status_code=404, detail=f"Paper {paper} not found")

    question = None
    for q in doc.get("questions", []):
        if q.get("question_id") == question_id:
            question = q
            break

    if not question:
        raise HTTPException(status_code=404, detail=f"Question {question_id} not found")

    ap = question.get("answer_pack", {}) or {}
    q_text = question.get("normalized_text", "")
    primary_sql = ap.get("primary_solution", {}).get("sql", "")
    knowledge_points = ap.get("knowledge_points", [])
    intent = ap.get("intent_explanation", "")

                                                            
    try:
        from backend.app.services.ai_gateway.service import chat_json
        from scripts.llm_grading import compress_schema_for_prompt, get_lecture_knowledge

        root = _root()
        schema_path = root / "artifacts" / "01_schema" / "schema_knowledge.json"
        schema_summary = ""
        if schema_path.exists():
            schema_kb = json.loads(schema_path.read_text(encoding="utf-8"))
            schema_summary = compress_schema_for_prompt(schema_kb)

        lecture_kb = get_lecture_knowledge()

        messages = [
            {"role": "system", "content": (
                "你是一位数据库课程教师，负责分析SQL考试题目。"
                "请对给定题目进行深度分析，输出纯JSON。"
            )},
            {"role": "user", "content": f"""请分析以下数据库考试题目：

## 数据库Schema
{schema_summary[:2000]}

## 课程知识背景
{lecture_kb[:1500] if lecture_kb else '数据库原理与应用课程'}

## 题目
{q_text}

## 参考答案
```sql
{primary_sql}
```

## 已知知识点
{', '.join(knowledge_points)}

请输出JSON：
{{"题目难度": "简单/中等/较难/困难",
"核心考察点": ["考察点1", "考察点2"],
"涉及SQL知识": ["知识1", "知识2"],
"关键JOIN路径": "描述正确的表连接路径",
"常见错误": ["错误1", "错误2"],
"批改重点": "批改时应特别关注的要点",
"等价写法提示": "本题可能有哪些等价的正确写法",
"解题思路": "分步描述解题思路"}}"""},
        ]

        result = chat_json(
            messages=messages,
            model=get_settings().llm_analysis_model or get_settings().llm_model,
            temperature=0.3,
            max_tokens=1024,
        )

        if result and isinstance(result, dict):
            return {"analysis": result, "source": "ai"}

    except Exception as exc:
        import traceback
        traceback.print_exc()

                                               
    analysis = {
        "题目难度": "中等" if len(knowledge_points) <= 3 else "较难",
        "核心考察点": knowledge_points[:4] if knowledge_points else ["SQL查询"],
        "涉及SQL知识": _infer_sql_concepts(primary_sql),
        "关键JOIN路径": _infer_join_path(primary_sql),
        "常见错误": _infer_common_mistakes(primary_sql, knowledge_points),
        "批改重点": intent or "请检查SQL语义正确性",
        "等价写法提示": "注意：ON/USING、CTE/子查询、EXISTS/IN均为等价写法",
        "解题思路": intent or q_text[:100],
    }
    return {"analysis": analysis, "source": "rule"}


def _infer_sql_concepts(sql: str) -> list[str]:
    """Infer SQL concepts used in a query."""
    concepts = []
    sql_upper = sql.upper()
    if "JOIN" in sql_upper:
        concepts.append("多表连接")
    if "GROUP BY" in sql_upper:
        concepts.append("分组聚合")
    if "HAVING" in sql_upper:
        concepts.append("HAVING筛选")
    if "EXISTS" in sql_upper or "IN (" in sql_upper:
        concepts.append("子查询")
    if "WITH " in sql_upper:
        concepts.append("CTE公用表表达式")
    if "CREATE PROCEDURE" in sql_upper:
        concepts.append("存储过程")
    if "CREATE FUNCTION" in sql_upper:
        concepts.append("自定义函数")
    if "CURSOR" in sql_upper:
        concepts.append("游标")
    if "ORDER BY" in sql_upper:
        concepts.append("排序")
    if "LIMIT" in sql_upper:
        concepts.append("分页")
    if "CASE" in sql_upper:
        concepts.append("条件表达式")
    return concepts or ["基础查询"]


def _infer_join_path(sql: str) -> str:
    """Infer the JOIN path from SQL."""
    tables = []
    for kw in ["grades", "classes", "courses", "teachers", "students", "departments", "areas"]:
        if kw in sql.lower():
            tables.append(kw)
    if tables:
        return " → ".join(tables)
    return "请查看参考答案中的表连接"


def _infer_common_mistakes(sql: str, kps: list[str]) -> list[str]:
    """Infer common mistakes based on the SQL and knowledge points."""
    mistakes = []
    if "classes" in sql.lower() and "grades" in sql.lower():
        mistakes.append("忘记通过grades.classno关联classes表")
    if "GROUP BY" in sql.upper():
        mistakes.append("GROUP BY字段选择错误")
    if "HAVING" in sql.upper():
        mistakes.append("混淆WHERE和HAVING的使用场景")
    if "JOIN" in sql.upper():
        mistakes.append("缺少必要的中间表导致笛卡尔积")
    if len(mistakes) == 0:
        mistakes.append("SQL语法错误")
    return mistakes


@router.get("/reference/{paper}")
def ui_reference(paper: str) -> dict[str, Any]:
    try:
        doc = get_paper(paper)
    except ReviewWorkflowError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return {
        "paper": paper.upper(),
        "source": doc.get("source", "working"),
        "doc": doc,
    }


@router.get("/results/summary")
def ui_results_summary() -> dict[str, Any]:
    docs = _load_grading_docs()
    if not docs:
        raise HTTPException(status_code=404, detail="No online grading data found.")

    students = [
        {
            "student_id": doc.get("student_id", ""),
            "student_name": doc.get("student_name", ""),
            "paper": doc.get("_paper", doc.get("paper", "")),
            "total_score": doc.get("total_score", 0),
            "question_count": len(doc.get("questions", []) or []),
        }
        for doc in docs
    ]
    papers = sorted({student["paper"] for student in students if student["paper"]})
    return {"students": students, "count": len(students), "papers": papers}


@router.get("/results/per-question-summary")
def ui_results_per_question_summary(paper: str | None = None) -> dict[str, Any]:
    docs = _load_grading_docs(paper)
    if not docs:
        raise HTTPException(status_code=404, detail="No online grading data found.")

    accumulator: dict[str, dict[str, float]] = {}
    for doc in docs:
        for question in doc.get("questions", []) or []:
            question_id = question.get("question_id", "")
            if not question_id:
                continue
            bucket = accumulator.setdefault(
                question_id,
                {"sum": 0.0, "count": 0.0, "max": float(question.get("max_score", 0) or 0)},
            )
            bucket["sum"] += float(question.get("score", 0) or 0)
            bucket["count"] += 1.0
            bucket["max"] = max(bucket["max"], float(question.get("max_score", 0) or 0))

    questions = {
        question_id: {
            "avg": round(values["sum"] / values["count"], 3) if values["count"] else 0.0,
            "max": values["max"],
            "count": int(values["count"]),
        }
        for question_id, values in sorted(accumulator.items())
    }
    return {
        "paper": paper.upper() if paper else "ALL",
        "student_count": len(docs),
        "questions": questions,
    }


@router.get("/results/students/{student_id}")
def ui_student_result(student_id: str) -> dict[str, Any]:
    doc = get_display_result(student_id)
    if doc is None:
        raise HTTPException(status_code=404, detail=f"Student grading file not found: {student_id}")
    return _enrich_student_detail_payload(doc)


@router.get("/results/students/{student_id}/answers")
def ui_student_answers(student_id: str) -> dict[str, Any]:
    parsed_doc = get_online_parsed_answer(student_id)
    if parsed_doc is not None:
        return parsed_doc

    alignment_doc = get_online_alignment(student_id)
    if alignment_doc is not None:
        return alignment_doc

    raw_sql = find_uploaded_sql(student_id)
    if raw_sql:
        return {
            "student_id": student_id,
            "segments": _split_raw_sql_into_segments(raw_sql),
            "source": "online_archive",
        }

    return {"student_id": student_id, "segments": [], "source": "not_found"}


@router.get("/results/export/excel")
def ui_export_excel():
    docs = _load_grading_docs()
    if not docs:
        raise HTTPException(status_code=404, detail="No online grading data found.")

    try:
        import openpyxl
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    except ImportError:
        raise HTTPException(status_code=500, detail="openpyxl not installed")

    question_ids: list[str] = []
    sample = docs[0].get("questions", []) or []
    if sample:
        question_ids = [question.get("question_id", "") for question in sample]

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "成绩总表"

    headers = ["序号", "学号", "姓名", "试卷"] + question_ids + ["总分"]
    header_font = Font(name="Microsoft YaHei", bold=True, color="FFFFFF", size=11)
    header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
    header_alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    thin_border = Border(
        left=Side(style="thin"),
        right=Side(style="thin"),
        top=Side(style="thin"),
        bottom=Side(style="thin"),
    )
    data_alignment = Alignment(horizontal="center", vertical="center")

    for col_idx, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_alignment
        cell.border = thin_border

    for row_idx, doc in enumerate(docs, 2):
        score_map = {
            question.get("question_id", ""): question.get("score", 0)
            for question in doc.get("questions", []) or []
        }
        row_data = [
            row_idx - 1,
            doc.get("student_id", ""),
            doc.get("student_name", ""),
            doc.get("_paper", doc.get("paper", "")),
        ]
        row_data += [score_map.get(question_id, 0) for question_id in question_ids]
        row_data += [doc.get("total_score", 0)]

        for col_idx, value in enumerate(row_data, 1):
            cell = ws.cell(row=row_idx, column=col_idx, value=value)
            cell.alignment = data_alignment
            cell.border = thin_border

    ws.freeze_panes = "A2"
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=gradex_scores.xlsx"},
    )


@router.get("/novel/candidates")
def ui_novel_candidates() -> dict[str, Any]:
    root = _root()
    pool = _safe_read_json(root / "artifacts" / "08_new_solutions" / "candidate_pool.json")
    if pool is None:
        raise HTTPException(status_code=404, detail="Novel candidate pool not found.")
    return {"count": len(pool), "candidates": pool}


@router.get("/score-comparison")
def ui_score_comparison() -> dict[str, Any]:
    teacher_map = _teacher_score_map()
    model_map = {
        doc.get("student_id", ""): {
            "total_score": doc.get("total_score", 0),
            "paper": doc.get("_paper", doc.get("paper", "")),
            "student_name": doc.get("student_name", ""),
        }
        for doc in _load_grading_docs()
        if doc.get("student_id")
    }

    all_ids = sorted(set(teacher_map.keys()) | set(model_map.keys()))
    rows = []
    for student_id in all_ids:
        teacher = teacher_map.get(student_id, {})
        model = model_map.get(student_id, {})
        teacher_score = teacher.get("teacher_score")
        model_score = model.get("total_score")
        diff = None
        if teacher_score is not None and model_score is not None:
            diff = round(float(model_score) - float(teacher_score), 2)
        rows.append(
            {
                "student_id": student_id,
                "student_name": model.get("student_name") or teacher.get("student_name", ""),
                "paper": model.get("paper", ""),
                "teacher_score": teacher_score,
                "model_score": model_score,
                "diff": diff,
            }
        )
    return {"students": rows, "count": len(rows)}


@router.get("/evaluation")
def ui_evaluation() -> dict[str, Any]:
    comparison = ui_score_comparison()
    metrics = _live_evaluation_metrics(comparison.get("students", []))
    return {
        "metrics": metrics,
        "report_markdown": "实时误差分析已切换为基于在线上传批改结果的动态计算。",
    }


@router.get("/students/{student_id}/consolidation")
def ui_student_consolidation(student_id: str) -> dict[str, Any]:
                                         
    root = _root()
    static_path = root / "artifacts" / "10_consolidation" / f"{student_id}_consolidation.json"
    static_doc = _safe_read_json(static_path)
    if static_doc and static_doc.get("exercises"):
        return static_doc

                                                           
    result = get_display_result(student_id)
    if result is None:
        return {"student_id": student_id, "exercises": [], "source": "not_found"}

    questions = result.get("questions", [])
    paper = result.get("paper", "A")

                                              
    weak_qs = []
    for q in questions:
        score = q.get("score", 0)
        max_s = q.get("max_score", 10)
        if max_s > 0 and (score / max_s) < 0.7:
            weak_qs.append(q)

    if not weak_qs:
        return {
            "student_id": student_id,
            "student_name": result.get("student_name", ""),
            "paper": paper,
            "total_score": result.get("total_score", 0),
            "weak_knowledge_points": [],
            "exercises": [],
            "source": "dynamic_no_weak",
        }

                                     
    raw_exercises = _generate_personalized_exercises(weak_qs, paper, result)
    active_batch = (get_paper_state(paper).get("active_online_batch") or {}).get("task_id")
    exercises = []
    for exercise in raw_exercises:
        target_error_pattern = exercise.get("target_error_pattern") or weak_qs[0].get("error_pattern") or "通用薄弱点"
        valid, validation_status = _validate_generated_exercise(exercise, weak_qs, paper)
        if not valid:
            continue
        difficulty = exercise.get("difficulty") or ("medium" if len(weak_qs) == 1 else "medium-high")
        exercises.append(
            {
                **exercise,
                "target_error_pattern": target_error_pattern,
                "difficulty": difficulty,
                "validation_status": validation_status,
                "source_batch": active_batch,
                "why_this_exercise": exercise.get("why_this_exercise")
                or f"围绕 {target_error_pattern} 做针对性巩固。",
            }
        )

    doc = {
        "student_id": student_id,
        "student_name": result.get("student_name", ""),
        "paper": paper,
        "total_score": result.get("total_score", 0),
        "weak_knowledge_points": list({
            kp
            for q in weak_qs
            for kp in _extract_knowledge_points(q)
        }),
        "source_weak_questions": [
            {
                "question_id": q["question_id"],
                "score": q["score"],
                "max_score": q["max_score"],
                "knowledge_points": _extract_knowledge_points(q),
            }
            for q in weak_qs
        ],
        "exercises": exercises,
        "source": "dynamic" if exercises else "dynamic_validation_failed",
    }

                                    
    if exercises:
        static_path.parent.mkdir(parents=True, exist_ok=True)
        import json
        static_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    return doc


def _extract_knowledge_points(q: dict) -> list[str]:
    """Extract knowledge points from a question's analysis."""
    kps = []
    steps = q.get("analysis_steps", {}) or {}
    feedback = q.get("feedback", {}) or {}
    rubric = q.get("rubric_scores", []) or []

                                        
    for r in rubric:
        if not r.get("hit", True):
            kps.append(r.get("criterion", ""))

                          
    intent = steps.get("intent", "")
    if "JOIN" in intent.upper() or "连接" in intent:
        kps.append("多表连接查询")
    if "GROUP" in intent.upper() or "分组" in intent:
        kps.append("分组聚合查询")
    if "子查询" in intent or "SUBQUERY" in intent.upper():
        kps.append("子查询")
    if "存储过程" in intent or "PROCEDURE" in intent.upper():
        kps.append("存储过程")
    if "函数" in intent or "FUNCTION" in intent.upper():
        kps.append("自定义函数")
    if "HAVING" in intent.upper():
        kps.append("HAVING条件筛选")

    return list(set(kp for kp in kps if kp))


def _generate_personalized_exercises(
    weak_qs: list[dict], paper: str, result: dict
) -> list[dict]:
    """Generate creative, personalized consolidation exercises.

    Strategy:
    1. Collect ALL weak knowledge points from the student's wrong answers
    2. Combine multiple KPs into composite exercises (not 1:1 mapping)
    3. Each exercise is a brand-new question scenario on mygrades DB
    4. Exercises are unique per student (based on their specific error combination)
    """
                                                               
    all_kps: list[str] = []
    source_info: list[dict] = []
    for q in weak_qs:
        kps = _extract_knowledge_points(q)
        all_kps.extend(kps)
        source_info.append({
            "qid": q.get("question_id", ""),
            "score": q.get("score", 0),
            "max": q.get("max_score", 10),
            "kps": kps,
        })

                                        
    seen = set()
    unique_kps = []
    for kp in all_kps:
        if kp not in seen:
            seen.add(kp)
            unique_kps.append(kp)

    if not unique_kps:
        return []

                                                        
    exercises = []

                                          
    composite = _generate_composite_exercise_llm(unique_kps, source_info)
    if composite:
        exercises.extend(composite)

                                                        
    if len(exercises) < 2:
        template_exercises = _build_composite_exercises(unique_kps, source_info)
        exercises.extend(template_exercises)

                              
    return exercises[:3]


                                           

_EXERCISE_TEMPLATES = [
    {
        "requires": ["多表连接查询", "分组聚合查询"],
        "title": "教学质量综合分析",
        "text": (
            "在mygrades数据库中，学校教务处需要一份教学质量报告。"
            "请编写SQL查询：找出每位教师在每个学期教授的课程数量，以及所教课程的平均成绩。"
            "要求：(1)显示教师姓名、学期、课程数、平均分；"
            "(2)只显示平均分低于70的教师-学期组合；"
            "(3)按平均分升序排列。"
        ),
        "sql": (
            "SELECT t.Name AS 教师, c.Period AS 学期,\n"
            "       COUNT(DISTINCT c.CourseID) AS 课程数,\n"
            "       ROUND(AVG(g.score), 1) AS 平均分\n"
            "FROM teachers t\n"
            "JOIN classes c ON t.TeacherID = c.TeacherID\n"
            "JOIN grades g ON c.Classno = g.classno\n"
            "GROUP BY t.Name, c.Period\n"
            "HAVING AVG(g.score) < 70\n"
            "ORDER BY 平均分;"
        ),
        "hints": [
            "需要连接teachers→classes→grades三张表",
            "GROUP BY要同时按教师和学期分组",
            "HAVING用于过滤分组后的聚合结果，WHERE只适用于行级过滤",
        ],
    },
    {
        "requires": ["多表连接查询", "子查询"],
        "title": "跨学期选课对比分析",
        "text": (
            "在mygrades数据库中，教务处想了解学生的学习持续性。"
            "请编写SQL：找出在'2021-2022-1'和'2021-2022-2'两个学期都有选课记录的学生，"
            "显示他们的学号、姓名，以及两个学期分别选了多少门课。"
            "提示：同一个学生需要在两个学期的classes中都有grades记录。"
        ),
        "sql": (
            "SELECT s.StudentID, s.Name,\n"
            "       SUM(CASE WHEN c.Period='2021-2022-1' THEN 1 ELSE 0 END) AS 学期1课程数,\n"
            "       SUM(CASE WHEN c.Period='2021-2022-2' THEN 1 ELSE 0 END) AS 学期2课程数\n"
            "FROM students s\n"
            "JOIN grades g ON s.StudentID = g.studentid\n"
            "JOIN classes c ON g.classno = c.Classno\n"
            "WHERE c.Period IN ('2021-2022-1','2021-2022-2')\n"
            "GROUP BY s.StudentID, s.Name\n"
            "HAVING SUM(CASE WHEN c.Period='2021-2022-1' THEN 1 ELSE 0 END) > 0\n"
            "   AND SUM(CASE WHEN c.Period='2021-2022-2' THEN 1 ELSE 0 END) > 0;"
        ),
        "hints": [
            "用CASE WHEN在分组内区分不同学期的记录",
            "HAVING双重条件确保两个学期都有选课",
            "也可以用子查询+IN/EXISTS实现：先找学期1的学生集合，再与学期2的交集",
        ],
    },
    {
        "requires": ["HAVING条件筛选"],
        "title": "优秀学生筛选",
        "text": (
            "在mygrades数据库中，学校要评选奖学金候选人。"
            "请编写SQL：找出选修了至少3门课程、且所有课程成绩均不低于75分的学生，"
            "显示学号、姓名、选课门数和最低成绩。"
            "按选课门数降序排列。"
        ),
        "sql": (
            "SELECT s.StudentID, s.Name,\n"
            "       COUNT(*) AS 选课门数,\n"
            "       MIN(g.score) AS 最低分\n"
            "FROM students s\n"
            "JOIN grades g ON s.StudentID = g.studentid\n"
            "GROUP BY s.StudentID, s.Name\n"
            "HAVING COUNT(*) >= 3 AND MIN(g.score) >= 75\n"
            "ORDER BY 选课门数 DESC;"
        ),
        "hints": [
            "HAVING可以同时使用多个聚合条件",
            "MIN(score)>=75 等价于'所有成绩都不低于75'",
            "注意区分WHERE（过滤行）和HAVING（过滤分组）",
        ],
    },
    {
        "requires": ["存储过程"],
        "title": "学生成绩报告生成器",
        "text": (
            "在mygrades数据库中，请创建一个存储过程 GetStudentReport，"
            "输入参数为学号(IN p_sid VARCHAR(20))，"
            "输出参数为总课程数(OUT p_count INT)和平均分(OUT p_avg DECIMAL(5,2))。"
            "过程内需要查询该学生的grades记录，计算总选课数和平均成绩。"
            "如果该学生没有记录，输出参数设为0。"
        ),
        "sql": (
            "DELIMITER $$\n"
            "CREATE PROCEDURE GetStudentReport(\n"
            "    IN p_sid VARCHAR(20),\n"
            "    OUT p_count INT,\n"
            "    OUT p_avg DECIMAL(5,2)\n"
            ")\n"
            "BEGIN\n"
            "    SELECT COUNT(*), IFNULL(AVG(score),0)\n"
            "    INTO p_count, p_avg\n"
            "    FROM grades\n"
            "    WHERE studentid = p_sid;\n"
            "END$$\n"
            "DELIMITER ;"
        ),
        "hints": [
            "IN参数用于输入，OUT参数用于输出结果",
            "SELECT...INTO可以直接将查询结果存入变量",
            "IFNULL处理学生无记录时AVG返回NULL的情况",
        ],
    },
    {
        "requires": ["自定义函数"],
        "title": "成绩等级转换函数",
        "text": (
            "在mygrades数据库中，请创建一个自定义函数 ScoreLevel，"
            "输入参数为成绩(p_score INT)，"
            "返回值为等级字符串(VARCHAR(10))。"
            "规则：90-100为'优秀'，80-89为'良好'，70-79为'中等'，60-69为'及格'，60以下为'不及格'。"
            "然后用该函数查询所有学生的成绩等级。"
        ),
        "sql": (
            "DELIMITER $$\n"
            "CREATE FUNCTION ScoreLevel(p_score INT)\n"
            "RETURNS VARCHAR(10) DETERMINISTIC\n"
            "BEGIN\n"
            "    IF p_score >= 90 THEN RETURN '优秀';\n"
            "    ELSEIF p_score >= 80 THEN RETURN '良好';\n"
            "    ELSEIF p_score >= 70 THEN RETURN '中等';\n"
            "    ELSEIF p_score >= 60 THEN RETURN '及格';\n"
            "    ELSE RETURN '不及格';\n"
            "    END IF;\n"
            "END$$\n"
            "DELIMITER ;\n\n"
            "-- 使用示例：\n"
            "SELECT s.StudentID, s.Name, g.score, ScoreLevel(g.score) AS 等级\n"
            "FROM students s JOIN grades g USING(studentid);"
        ),
        "hints": [
            "函数必须声明RETURNS类型和DETERMINISTIC属性",
            "用IF/ELSEIF实现分段逻辑",
            "函数可以直接在SELECT中调用",
        ],
    },
    {
        "requires": ["多表连接查询"],
        "title": "未选课学生排查",
        "text": (
            "在mygrades数据库中，教务处要排查没有任何选课记录的'幽灵学生'。"
            "请编写SQL：找出在students表中存在但在grades表中没有任何成绩记录的学生，"
            "显示学号和姓名。"
            "要求使用LEFT JOIN实现（不使用NOT IN或NOT EXISTS）。"
        ),
        "sql": (
            "SELECT s.StudentID, s.Name\n"
            "FROM students s\n"
            "LEFT JOIN grades g ON s.StudentID = g.studentid\n"
            "WHERE g.studentid IS NULL;"
        ),
        "hints": [
            "LEFT JOIN保留左表所有记录，右表没匹配的显示NULL",
            "WHERE g.studentid IS NULL 筛选出没有匹配的记录",
            "等价写法：NOT EXISTS (SELECT 1 FROM grades WHERE studentid=s.StudentID)",
        ],
    },
    {
        "requires": ["分组聚合查询", "HAVING条件筛选"],
        "title": "热门课程与冷门课程发现",
        "text": (
            "在mygrades数据库中，学校想了解课程的受欢迎程度。"
            "请编写SQL：统计每门课程的选课人数，找出选课人数最多的前3门课（热门课），"
            "以及选课人数不超过5人的课（冷门课）。"
            "显示课程名称、选课人数，并标注'热门'或'冷门'。"
        ),
        "sql": (
            "-- 热门课程\n"
            "(SELECT co.CourseTitle AS 课程, COUNT(DISTINCT g.studentid) AS 选课人数, '热门' AS 类型\n"
            " FROM courses co\n"
            " JOIN classes c ON co.CourseID = c.CourseID\n"
            " JOIN grades g ON c.Classno = g.classno\n"
            " GROUP BY co.CourseTitle\n"
            " ORDER BY 选课人数 DESC\n"
            " LIMIT 3)\n"
            "UNION ALL\n"
            "-- 冷门课程\n"
            "(SELECT co.CourseTitle, COUNT(DISTINCT g.studentid), '冷门'\n"
            " FROM courses co\n"
            " JOIN classes c ON co.CourseID = c.CourseID\n"
            " JOIN grades g ON c.Classno = g.classno\n"
            " GROUP BY co.CourseTitle\n"
            " HAVING COUNT(DISTINCT g.studentid) <= 5);"
        ),
        "hints": [
            "用UNION ALL合并两个子查询的结果",
            "COUNT(DISTINCT studentid)避免重复计数",
            "LIMIT 3获取前N名；HAVING过滤分组结果",
        ],
    },
]


def _build_composite_exercises(
    kps: list[str], source_info: list[dict]
) -> list[dict]:
    """Build creative composite exercises by matching student's weak KPs to templates."""
    exercises = []
    used_templates = set()
    source_qids = [s["qid"] for s in source_info]
    source_scores = [f"{s['score']}/{s['max']}" for s in source_info]

                                   
    scored_templates = []
    for i, tmpl in enumerate(_EXERCISE_TEMPLATES):
        required = set(tmpl["requires"])
        kp_set = set(kps)
        overlap = len(required & kp_set)
        if overlap > 0:
            scored_templates.append((overlap, i, tmpl))

                                        
    scored_templates.sort(key=lambda x: x[0], reverse=True)

    for overlap, idx, tmpl in scored_templates:
        if idx in used_templates:
            continue
        used_templates.add(idx)

        exercises.append({
            "title": tmpl["title"],
            "knowledge_point": " + ".join(tmpl["requires"]),
            "exercise_text": tmpl["text"],
            "reference_sql": tmpl["sql"],
            "hints": tmpl["hints"],
            "source_questions": source_qids,
            "source_scores": source_scores,
            "why_this_exercise": (
                f"你在{', '.join(tmpl['requires'])}方面需要加强，"
                f"本题综合训练这些知识点"
            ),
        })

        if len(exercises) >= 3:
            break

    return exercises


def _generate_composite_exercise_llm(
    kps: list[str], source_info: list[dict]
) -> list[dict] | None:
    """Try to generate composite exercises via LLM with high-quality prompt."""
    try:
        from backend.app.services.ai_gateway.service import chat_json
    except Exception:
        return None

    kp_text = "、".join(kps[:6])
    source_qids = [s["qid"] for s in source_info]
    source_scores = [f"{s['score']}/{s['max']}" for s in source_info]

                         
    error_lines = []
    for s in source_info:
        error_lines.append(f"- {s['qid']}题得{s['score']}/{s['max']}分，薄弱点：{', '.join(s.get('kps', []))}")
    error_context = "\n".join(error_lines)

    prompt = f"""你是数据库课程的出题专家。根据一位学生的考试批改结果，为他设计个性化的巩固练习。

## 学生薄弱知识点
{kp_text}

## 该学生具体失分情况
{error_context}

## mygrades数据库Schema（必须使用这些表和字段）
- students(StudentID PK, Name, Gender, Birthday, Major, AreaID FK→areas)
- grades(studentid FK→students, classno FK→classes, score) — PK是(studentid,classno)
- classes(Classno PK, CourseID FK→courses, TeacherID FK→teachers, Period, Type)
- courses(CourseID PK, CourseTitle, Credit, CourseType, DeptID FK→departments)
- teachers(TeacherID PK, Name, Gender, DeptID FK→departments)
- departments(DeptID PK, DeptName)
- areas(AreaID PK, AreaName)
- precourses(CourseID FK, PreCourseID FK) — 先修课关系

核心JOIN路径：grades.classno→classes.Classno→courses/teachers

## 出题要求
1. 设计2道全新的综合练习题，每题必须综合该学生的2个以上薄弱知识点
2. 题目必须是全新的实际场景（如"学院要统计..."、"教务处发现..."），绝对不能是原考题的翻版
3. SQL必须严格遵循上面的Schema（表名、字段名区分大小写）
4. 参考答案必须是完整可执行的MySQL SQL
5. 给出2-3个循序渐进的解题提示，帮助学生理解思路

## 好的巩固题示例
题目：学校想评估各专业学生的课程参与度。请编写SQL统计每个专业的学生人数、平均选课门数、以及平均成绩。只显示平均成绩低于70分的专业，按平均成绩升序排列。
参考SQL：
SELECT s.Major, COUNT(DISTINCT s.StudentID) AS 学生数, COUNT(g.classno)*1.0/COUNT(DISTINCT s.StudentID) AS 人均选课, ROUND(AVG(g.score),1) AS 平均分
FROM students s LEFT JOIN grades g ON s.StudentID = g.studentid
GROUP BY s.Major HAVING AVG(g.score) < 70 ORDER BY 平均分;

只输出纯JSON数组（不要markdown标记）：
[
  {{
    "title": "题目标题（4-8字）",
    "knowledge_point": "涉及知识点（逗号分隔）",
    "exercise_text": "完整题目描述（100-200字，包含具体查询要求和显示列）",
    "reference_sql": "完整可执行的MySQL SQL",
    "hints": ["提示1：点明关键思路", "提示2：指出易错点"],
    "why_this_exercise": "综合训练XX和XX知识点"
  }}
]"""

    messages = [
        {"role": "system", "content": (
            "你是一位资深数据库课程教师，精通MySQL语法和教学法。"
            "你的任务是根据学生的具体失分情况，生成高质量的个性化巩固练习。"
            "练习必须基于mygrades数据库的真实Schema，SQL必须可执行。"
            "只输出JSON，绝对不要输出```或任何markdown标记。"
        )},
        {"role": "user", "content": prompt},
    ]

    result = chat_json(
        messages=messages,
        model=get_settings().llm_analysis_model or get_settings().llm_model,
        temperature=0.7,
        max_tokens=2048,
        retries_on_parse_fail=1,
    )

    if result is None:
        return None

                                      
    if isinstance(result, dict):
        result = [result]
    if not isinstance(result, list):
        return None

    for ex in result:
        ex["source_questions"] = source_qids
        ex["source_scores"] = source_scores

    return result[:2]


def _generate_exercise_via_llm(
    qid: str, intent: str, diff: str, correction: str,
    student_sql: str, kps: list[str],
) -> dict | None:
    """Generate a creative, unique exercise via LLM API.

    The exercise should be a BRAND NEW question that tests the same
    knowledge point the student failed on, NOT a rephrasing of the original.
    """
    try:
        from backend.app.services.ai_gateway.service import chat_json
        from scripts.llm_grading import get_lecture_knowledge
    except Exception:
        return None

    kp_str = "、".join(kps) if kps else "SQL查询"
    lecture_kb = get_lecture_knowledge()

    messages = [
        {"role": "system", "content": (
            "你是一位数据库课程教师。你的任务是根据学生的具体错误，创新地出一道全新的SQL练习题。\n"
            "重要规则：\n"
            "1. 必须是全新创意题目，不能简单改写原题\n"
            "2. 题目必须基于mygrades数据库（students/grades/classes/courses/teachers/departments/areas/precourses）\n"
            "3. 题目要精准考察学生薄弱的知识点，验证他是否已经掌握\n"
            "4. 参考答案SQL必须基于mygrades数据库的真实表结构，确保可执行\n"
            "5. 核心连接路径：grades.classno→classes.Classno, classes.CourseID→courses.CourseID, classes.TeacherID→teachers.TeacherID\n"
            "6. 直接输出纯JSON，不要包含任何markdown标记"
        )},
        {"role": "user", "content": f"""这位学生在考试{qid}题暴露了以下问题：

## 原题考察：{intent}
## 学生的具体错误：{diff[:150] if diff else '解答不正确'}
## 改进方向：{correction[:100] if correction else '需要加强练习'}
## 薄弱知识点：{kp_str}
## 学生原始SQL（错误的）：
{student_sql[:300] if student_sql else '未作答'}

{f"## 课程知识参考（摘要）：{lecture_kb[:800]}" if lecture_kb else ""}

请创新出一道**全新的**SQL练习题，要求：
- 题目场景不同于原题，但考察相同的薄弱知识点
- 难度适中，略低于原题（帮助学生逐步掌握）
- 参考答案必须使用mygrades数据库中的真实表名和字段名

输出JSON格式：
{{"title": "简短的题目标题",
"exercise_text": "完整的SQL练习题描述（注明基于mygrades数据库）",
"reference_sql": "可执行的参考答案SQL",
"hints": ["针对该学生错误的具体提示1", "提示2"],
"knowledge_point": "本题考察的核心知识点",
"why_this_exercise": "为什么出这道题（一句话说明与学生错误的关联）"}}"""},
    ]

    try:
        result = chat_json(
            messages=messages,
            model=get_settings().llm_analysis_model or get_settings().llm_model,
            temperature=0.7,
            max_tokens=800,
        )
        if result and isinstance(result, dict) and result.get("exercise_text"):
            result["source_questions"] = [qid]
            return result
    except Exception:
        pass
    return None


@router.get("/grading-log/{paper}")
def ui_grading_log(paper: str) -> dict[str, Any]:
    normalized = paper.upper()
    if normalized not in {"A", "B"}:
        raise HTTPException(status_code=400, detail="paper must be A or B")

    latest_doc = get_display_batch_log(normalized)
    if latest_doc is not None:
        return latest_doc

    fallback = _build_fallback_grading_log(normalized)
    if fallback is None:
        raise HTTPException(status_code=404, detail=f"Grading log for paper {paper} not found.")
    return fallback


@router.post("/auth/login")
def ui_login(username: str, password: str) -> dict[str, Any]:
    if not username or not password:
        raise HTTPException(status_code=400, detail="username/password required")
    from backend.app.api.upload import clear_task_state_for_demo

    demo_reset = reset_b_demo_state()
    task_reset = clear_task_state_for_demo("B")
    reset_display_sources_to_defaults()
    return {
        "token": "local-dev-token",
        "user": {"username": username, "role": "teacher"},
        "demo_reset": {
            **demo_reset,
            **task_reset,
        },
    }

from __future__ import annotations

import hashlib
import json
import uuid
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from backend.app.core.config import get_settings
from backend.app.services.online_runtime.expert_scores import find_similar_expert_score
from backend.app.services.review_workflow.service import get_paper
from backend.app.services.online_grading.execution import evaluate_answer_execution
from scripts.stage5_answer_parser import (
    _load_llm_tools,
    ai_align_segments,
    align_segments_to_questions,
    build_segments,
    infer_paper,
    load_question_bank,
    read_text_best_effort,
)
from scripts.stage6_grading_engine import (
    SCHEMA_KB,
    Metrics,
    _build_analysis_steps,
    _compute_rubric_scores,
    compute_metrics,
    expected_tables_and_keywords,
    feedback_message,
    load_json,
    score_from_metrics,
)

try:
    from scripts.llm_grading import (
        compress_schema_for_prompt,
        fuse_scores,
        llm_grade_question,
        llm_judge_novel_solution,
    )
except Exception:                                       
    compress_schema_for_prompt = None
    fuse_scores = None
    llm_grade_question = None
    llm_judge_novel_solution = None


import logging

_logger = logging.getLogger("online_grading")

LogFn = Callable[[str], None]
NovelReviewFn = Callable[[dict[str, Any]], dict[str, Any]]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


_SQL_FRAGMENT_PATTERNS = [
    r"\bCOUNT\s*\(\s*\*\s*\)\s*=\s*\d+",
    r"\bON\s+[^;\n]+",
    r"\bHAVING\s+[^;\n]+",
    r"\bWHERE\s+[^;\n]+",
    r"\bGROUP\s+BY\s+[^;\n]+",
]


def _compact_inline(value: str, limit: int = 180) -> str:
    text = re.sub(r"\s+", " ", (value or "")).strip()
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def _extract_relevant_sql_fragments(student_sql: str, limit: int = 4) -> list[str]:
    compact_sql = _compact_inline(student_sql, 1200)
    if not compact_sql:
        return []

    fragments: list[str] = []
    seen: set[str] = set()
    for pattern in _SQL_FRAGMENT_PATTERNS:
        for match in re.finditer(pattern, compact_sql, flags=re.IGNORECASE):
            fragment = _compact_inline(match.group(0), 160)
            key = fragment.lower()
            if key and key not in seen:
                seen.add(key)
                fragments.append(fragment)
            if len(fragments) >= limit:
                return fragments

    statements = [part.strip() for part in re.split(r";|\n", student_sql or "") if part.strip()]
    for statement in statements:
        fragment = _compact_inline(statement, 180)
        key = fragment.lower()
        if key and key not in seen:
            seen.add(key)
            fragments.append(fragment)
        if len(fragments) >= limit:
            break
    return fragments


def _normalize_issue_list(
    *,
    llm_result: dict[str, Any] | None,
    student_sql: str,
    metrics: Metrics,
    feedback: dict[str, Any],
    execution_result: dict[str, Any],
    rubric_scores: list[dict[str, Any]],
    score: float,
    max_score: float,
) -> list[dict[str, str]]:
    raw_issues = (llm_result or {}).get("issue_list") or []
    fragments = _extract_relevant_sql_fragments(student_sql)
    fallback_fragment = fragments[0] if fragments else ("未作答" if not student_sql.strip() else _compact_inline(student_sql, 160))
    issues: list[dict[str, str]] = []

    if isinstance(raw_issues, list):
        for item in raw_issues:
            if not isinstance(item, dict):
                continue
            problem = _compact_inline(str(item.get("problem", "") or item.get("reason", "")), 260)
            fix = _compact_inline(str(item.get("fix", "") or item.get("correction", "")), 260)
            offending_sql = _compact_inline(str(item.get("offending_sql", "") or fallback_fragment), 180)
            severity = str(item.get("severity", "") or ("minor" if score >= max_score * 0.85 else "major")).strip()
            if problem or fix:
                issues.append(
                    {
                        "offending_sql": offending_sql,
                        "problem": problem or "该片段与参考要求存在差异。",
                        "fix": fix or feedback.get("correction", "") or "请按题意补齐缺失的表、条件或聚合逻辑。",
                        "severity": severity,
                    }
                )
        if issues:
            return issues[:6]

    if not student_sql.strip():
        return [
            {
                "offending_sql": "未作答",
                "problem": "没有检测到该题的有效 SQL 作答。",
                "fix": "请补充本题 SQL，并尽量按题号分段提交。",
                "severity": "major",
            }
        ]

    if not metrics.syntax_ok:
        return [
            {
                "offending_sql": fallback_fragment,
                "problem": feedback.get("error") or "SQL 主体不完整或语法不成立。",
                "fix": feedback.get("correction") or "先修复 SELECT/FROM/WHERE/JOIN 等基础结构，再重新核对题意。",
                "severity": "major",
            }
        ]

    execution_trace = execution_result.get("trace", {}) or {}
    if execution_result.get("supported") and execution_result.get("status") == "failed":
        issues.append(
            {
                "offending_sql": fallback_fragment,
                "problem": execution_trace.get("error") or feedback.get("reason") or "执行校验未通过，结果与参考答案不一致。",
                "fix": feedback.get("correction") or "请优先核对 JOIN 路径、过滤条件和聚合粒度。",
                "severity": "major",
            }
        )

    if metrics.table_coverage < 0.6:
        issues.append(
            {
                "offending_sql": fallback_fragment,
                "problem": "关键业务表或表间连接路径覆盖不足。",
                "fix": "补齐题目涉及的业务表，并检查 ON 条件是否连接到正确主外键。",
                "severity": "major",
            }
        )

    if metrics.keyword_coverage < 0.5:
        issues.append(
            {
                "offending_sql": fragments[0] if fragments else fallback_fragment,
                "problem": "题目要求的过滤、聚合、排序或过程/函数关键语法覆盖不足。",
                "fix": feedback.get("correction") or "对照题目补齐 WHERE/HAVING/GROUP BY/ORDER BY 等关键逻辑。",
                "severity": "major",
            }
        )

    for item in rubric_scores:
        if item.get("hit", True):
            continue
        issues.append(
            {
                "offending_sql": fragments[min(len(issues), len(fragments) - 1)] if fragments else fallback_fragment,
                "problem": str(item.get("reason") or item.get("criterion") or "该评分点未完全满足。"),
                "fix": feedback.get("correction") or "请根据该评分点补齐对应 SQL 逻辑。",
                "severity": "minor" if score >= max_score * 0.7 else "major",
            }
        )
        if len(issues) >= 6:
            break

    if not issues and score < max_score * 0.85:
        issues.append(
            {
                "offending_sql": fallback_fragment,
                "problem": feedback.get("reason") or feedback.get("error") or "答案与参考要求仍存在局部差异。",
                "fix": feedback.get("correction") or "请重点核对题目条件、输出列和结果是否完全一致。",
                "severity": "minor",
            }
        )

    return issues[:6]


             

def _generate_ai_comment_from_data(
    question_id: str,
    score: float,
    max_score: float,
    status: str,
    feedback: dict[str, Any],
    analysis_steps: dict[str, str],
    rubric_scores: list[dict[str, Any]],
    *,
    student_sql: str = "",
    execution_result: dict[str, Any] | None = None,
    llm_result: dict[str, Any] | None = None,
    issue_list: list[dict[str, str]] | None = None,
    novel_judgment: dict[str, Any] | None = None,
) -> str:
    pct = (score / max_score * 100) if max_score > 0 else 0
    if pct >= 90:
        conclusion = f"本题得分 {score}/{max_score}，整体完成度较高。"
    elif pct >= 70:
        conclusion = f"本题得分 {score}/{max_score}，核心思路基本正确，但仍有细节需要修正。"
    elif pct >= 40:
        conclusion = f"本题得分 {score}/{max_score}，部分关键逻辑尚未满足题意。"
    else:
        conclusion = f"本题得分 {score}/{max_score}，答案与标准要求差距较大。"
    if status == "missing":
        conclusion = f"本题得分 {score}/{max_score}，未检测到该题的有效作答片段。"

    intent = analysis_steps.get("intent", "")
    issue_list = issue_list or []
    issue_lines: list[str] = []
    for issue in issue_list:
        offending_sql = issue.get("offending_sql", "") or "未定位到具体片段"
        problem = issue.get("problem", "") or "该片段与参考要求存在差异。"
        fix = issue.get("fix", "") or feedback.get("correction", "") or "请按题意修正 SQL。"
        issue_lines.append(f"- 片段「{offending_sql}」：{problem} 修正方式：{fix}")
    if not issue_lines:
        if pct >= 90:
            issue_lines.append("- 未发现明显错误；当前 SQL 与参考要求基本一致。")
        else:
            issue_lines.append(f"- {analysis_steps.get('key_differences') or feedback.get('reason') or feedback.get('error') or '答案与参考要求存在差异，但未定位到更具体的 SQL 片段。'}")

    deduction_lines: list[str] = []
    deducted = [item for item in rubric_scores if not item.get("hit", True)]
    if deducted:
        for item in deducted[:6]:
            lost = round(float(item.get("max_points", 0) or 0) - float(item.get("earned", 0) or 0), 1)
            reason = item.get("reason") or item.get("criterion") or "该评分点未完全满足"
            deduction_lines.append(f"- {item.get('criterion', '评分点')}：扣 {lost} 分，原因是 {reason}。")
    else:
        deduction_lines.append("- 未发现需要额外扣分的评分点。")

    fix_lines = [issue.get("fix", "") for issue in issue_list if issue.get("fix")]
    if feedback.get("correction"):
        fix_lines.insert(0, feedback["correction"])
    if not fix_lines and pct >= 90:
        fix_lines.append("保持当前解题思路，继续注意输出列命名、排序要求和 SQL 可读性。")
    elif not fix_lines:
        fix_lines.append("请按题目要求逐项核对业务表、JOIN 条件、过滤条件、聚合粒度和输出列。")
    fix_lines = list(dict.fromkeys(_compact_inline(line, 240) for line in fix_lines if line))

    execution_result = execution_result or {}
    execution_lines: list[str] = []
    if execution_result:
        execution_status = execution_result.get("status", "skipped")
        execution_score = execution_result.get("score", 0)
        execution_lines.append(f"- 执行校验状态：{execution_status}，执行分 {execution_score}/{max_score}。")
        trace = execution_result.get("trace", {}) or {}
        if trace.get("mysql_validated") is not None:
            execution_lines.append(f"- MySQL 校验：{'通过' if trace.get('mysql_validated') else '未通过'}。")
        if trace.get("mysql_error"):
            execution_lines.append(f"- MySQL 错误：{_compact_inline(str(trace.get('mysql_error')), 220)}")
        if trace.get("error"):
            execution_lines.append(f"- 执行错误：{_compact_inline(str(trace.get('error')), 220)}")
    if novel_judgment:
        execution_lines.append(
            "- 新解法判断："
            f"equivalent={bool(novel_judgment.get('is_equivalent'))}, "
            f"novel={bool(novel_judgment.get('is_novel'))}, "
            f"confidence={novel_judgment.get('confidence', 0)}。"
        )
        if novel_judgment.get("explanation"):
            execution_lines.append(f"- 说明：{_compact_inline(str(novel_judgment.get('explanation')), 240)}")
    if llm_result and llm_result.get("long_explanation"):
        execution_lines.append(f"- AI 详细判断：{_compact_inline(str(llm_result.get('long_explanation')), 280)}")

    sections = [
        "结论\n" + conclusion + (f"\n题意：{intent}" if intent else ""),
        "问题定位\n" + "\n".join(issue_lines),
        "扣分点\n" + "\n".join(deduction_lines),
        "如何修正\n" + "\n".join(f"- {line}" for line in fix_lines[:5]),
    ]
    if execution_lines:
        sections.append("执行校验/新解法说明\n" + "\n".join(execution_lines))
    return "\n\n".join(sections)


def _generate_ai_comment_via_llm(
    question_id: str,
    question_text: str,
    score: float,
    max_score: float,
    student_sql: str,
    analysis_steps: dict[str, str],
    feedback: dict[str, Any],
    rubric_scores: list[dict[str, Any]],
    chat_json_fn: Any,
) -> str:
    if not chat_json_fn:
        return _generate_ai_comment_from_data(
            question_id,
            score,
            max_score,
            "graded",
            feedback,
            analysis_steps,
            rubric_scores,
        )

    rubric_summary = "; ".join(
        f"{item.get('criterion', '')}({item.get('earned', 0)}/{item.get('max_points', 0)})"
        for item in rubric_scores
    ) or "none"

    messages = [
        {
            "role": "system",
            "content": (
                "你是数据库课程的批改助教。"
                "请根据结构化批改结果输出简洁、自然、可执行的中文评语。"
                "不要输出 JSON。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"题目: {question_text[:120]}\n"
                f"得分: {score}/{max_score}\n"
                f"学生 SQL: {student_sql[:300] if student_sql else '未作答'}\n"
                f"题意理解: {analysis_steps.get('intent', 'N/A')}\n"
                f"关键差异: {analysis_steps.get('key_differences', 'N/A')}\n"
                f"评分点: {rubric_summary}\n"
                f"改进建议: {feedback.get('correction', '') or feedback.get('reason', '')}\n"
                "请直接输出 80 字以内的中文评语。"
            ),
        },
    ]

    try:
        result = chat_json_fn(
            messages=messages,
            model=get_settings().llm_fast_model or get_settings().llm_model,
            temperature=0.3,
            max_tokens=220,
        )
        if isinstance(result, str):
            text = result.strip()
            if text:
                return text
        if isinstance(result, dict):
            for key in ("comment", "评语", "text"):
                value = result.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
            joined = "\n".join(f"{key}: {value}" for key, value in result.items() if value)
            if joined:
                return joined
    except Exception as exc:
        _logger.warning("[grade] failed to generate llm comment for %s: %s", question_id, exc)

    return _generate_ai_comment_from_data(
        question_id,
        score,
        max_score,
        "graded",
        feedback,
        analysis_steps,
        rubric_scores,
    )


def _build_analysis_steps_full(
    *,
    ref_question: dict[str, Any],
    student_sql: str,
    llm_result: dict[str, Any] | None,
    feedback: dict[str, Any],
    issue_list: list[dict[str, str]],
) -> dict[str, Any]:
    answer_pack = ref_question.get("answer_pack", {}) or {}
    llm_steps = (llm_result or {}).get("analysis_steps") or {}
    return {
        "intent": llm_steps.get("intent") or answer_pack.get("intent_explanation") or ref_question.get("normalized_text", ""),
        "reference_logic": llm_steps.get("reference_logic") or answer_pack.get("primary_solution", {}).get("notes", ""),
        "student_logic": llm_steps.get("student_logic") or student_sql or "No valid SQL answer detected.",
        "key_differences": llm_steps.get("key_differences") or feedback.get("reason") or feedback.get("error", ""),
        "long_explanation": (llm_result or {}).get("long_explanation", ""),
        "issue_list": issue_list,
    }


def _build_detailed_feedback(
    *,
    ai_comment: str,
    feedback: dict[str, Any],
    issue_list: list[dict[str, str]],
    execution_result: dict[str, Any],
    llm_result: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "summary": feedback.get("error") or feedback.get("reason", ""),
        "reason": feedback.get("reason", ""),
        "correction": feedback.get("correction", ""),
        "long_explanation": (llm_result or {}).get("long_explanation") or ai_comment,
        "issue_list": issue_list,
        "execution_status": execution_result.get("status", "skipped"),
        "decision_source": feedback.get("decision_source", ""),
    }


def _short_text(value: str, limit: int = 140) -> str:
    text = " ".join((value or "").split()).strip()
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def _llm_grade_cache_key(
    *,
    question_text: str,
    schema_summary: str,
    reference_sql: str,
    equivalent_sqls: list[str],
    student_sql: str,
    max_score: int,
    rubric: list[dict[str, Any]],
) -> str:
    payload = {
        "question_text": _compact_inline(question_text, 2000),
        "schema": hashlib.sha256((schema_summary or "").encode("utf-8")).hexdigest()[:16],
        "reference_sql": _compact_inline(reference_sql, 4000),
        "equivalent_sqls": [_compact_inline(sql, 4000) for sql in equivalent_sqls],
        "student_sql": _compact_inline(student_sql, 4000),
        "max_score": max_score,
        "rubric": rubric,
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def prepare_runtime() -> dict[str, Any]:
    question_bank = load_question_bank()
    schema = load_json(SCHEMA_KB)
    known_tables = set((schema.get("tables") or {}).keys())
    chat_json_fn = _load_llm_tools()

    llm_available = (
        llm_grade_question is not None
        and fuse_scores is not None
        and compress_schema_for_prompt is not None
    )
    schema_summary = compress_schema_for_prompt(schema) if llm_available else ""
    mysql_runner = None
    mysql_available = False
    try:
        from backend.app.services.sql_execution import get_mysql_runner

        mysql_runner = get_mysql_runner()
        mysql_available = bool(mysql_runner.test_connection())
    except Exception as exc:
        _logger.debug("[grade] mysql availability check skipped: %s", exc)

    return {
        "question_bank": question_bank,
        "schema": schema,
        "known_tables": known_tables,
        "chat_json_fn": chat_json_fn,
        "llm_available": llm_available,
        "novel_judge_available": llm_available and llm_judge_novel_solution is not None,
        "schema_summary": schema_summary,
        "mysql_runner": mysql_runner,
        "mysql_available": mysql_available,
        "llm_grade_cache": {},
    }


def load_reference_doc(paper: str) -> dict[str, Any]:
    return get_paper(paper)


def parse_uploaded_answer(
    upload_item: dict[str, Any],
    paper: str,
    runtime: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    source_path = Path(upload_item["pending_path"])
    text, encoding = read_text_best_effort(source_path)
    text = text.replace("\r\n", "\n")
    segments = build_segments(text)
    paper_hint = infer_paper(text)
    aligned = align_segments_to_questions(paper, segments, runtime["question_bank"])

    low_conf_count = sum(
        1
        for item in aligned["question_alignment"]
        if item["status"] == "missing" or item["final_confidence"] < 0.3
    )
    chat_json_fn = runtime.get("chat_json_fn")
    if chat_json_fn and low_conf_count >= 3 and len(segments) >= 3:
        ai_mapping = ai_align_segments(
            segments,
            runtime["question_bank"][paper],
            paper,
            chat_json_fn,
        )
        if ai_mapping:
            valid_seg_ids = {segment.segment_id for segment in segments}
            for item in aligned["question_alignment"]:
                question_id = item["question_id"]
                if question_id not in ai_mapping:
                    continue
                if item["status"] != "missing" and item["final_confidence"] >= 0.3:
                    continue
                matched = [segment_id for segment_id in ai_mapping[question_id] if segment_id in valid_seg_ids]
                if not matched:
                    continue
                item["matched_segments"] = matched
                item["final_confidence"] = 0.6
                item["status"] = "ai_aligned"
                item["rationales"] = sorted(set((item.get("rationales") or []) + ["ai_alignment"]))
            missing = [item["question_id"] for item in aligned["question_alignment"] if item["status"] == "missing"]
            answered = [item["question_id"] for item in aligned["question_alignment"] if item["status"] != "missing"]
            aligned["summary"]["answered_count"] = len(answered)
            aligned["summary"]["missing_count"] = len(missing)
            aligned["summary"]["missing_questions"] = missing

    parsed_payload = {
        "student_id": upload_item["student_id"],
        "student_name": upload_item["student_name"],
        "source_file": str(source_path),
        "encoding_guess": encoding,
        "paper_hint": paper_hint,
        "paper_selected": paper,
        "empty": len(text.strip()) == 0,
        "segments": [
            {
                "segment_id": segment.segment_id,
                "explicit_question_no": segment.explicit_question_no,
                "raw_text": segment.raw_text,
                "sql_blocks": segment.sql_blocks,
                "sql_count": segment.sql_count,
                "length": segment.length,
            }
            for segment in segments
        ],
    }
    alignment_payload = {
        "student_id": upload_item["student_id"],
        "student_name": upload_item["student_name"],
        "paper": paper,
        "question_alignment": aligned["question_alignment"],
        "summary": aligned["summary"],
        "empty": len(text.strip()) == 0,
    }
    return parsed_payload, alignment_payload


def _status_from_score(score: float, max_score: int) -> str:
    if score >= max_score * 0.85:
        return "correct"
    if score >= max_score * 0.4:
        return "partial"
    return "incorrect"


def _llm_score_value(llm_result: dict[str, Any] | None) -> float | None:
    if not llm_result:
        return None
    try:
        return float(llm_result.get("total_score", 0))
    except (TypeError, ValueError):
        return None


def _llm_confidence_value(llm_result: dict[str, Any] | None, default: float = 0.0) -> float:
    if not llm_result:
        return default
    try:
        return max(0.0, min(1.0, float(llm_result.get("confidence", default))))
    except (TypeError, ValueError):
        return default


def _review_score_gap_threshold(max_score: int) -> float:
    return max(2.5, float(max_score) * 0.3)


def _should_probe_novel_solution(
    *,
    student_sql_blocks: list[str],
    status: str,
    metrics: Metrics,
    execution_result: dict[str, Any],
    llm_result: dict[str, Any] | None,
) -> bool:
    if not student_sql_blocks or status not in {"correct", "partial"}:
        return False
    if not metrics.syntax_ok:
        return False
    if metrics.table_coverage < 0.6 or metrics.keyword_coverage < 0.5:
        return False
    if execution_result.get("supported") and execution_result.get("status") == "failed":
        return False
    if llm_result and llm_result.get("is_novel_solution"):
        return True
    return metrics.best_similarity < 0.35 and metrics.alignment_confidence >= 0.55


def _judge_novel_solution(
    *,
    runtime: dict[str, Any],
    ref_question: dict[str, Any],
    answer_pack: dict[str, Any],
    student_sql: str,
    metrics: Metrics,
) -> dict[str, Any] | None:
    if not runtime.get("novel_judge_available"):
        return None
    try:
        result = llm_judge_novel_solution(
            question_text=ref_question.get("normalized_text", ""),
            schema_summary=runtime["schema_summary"],
            reference_sql=answer_pack.get("primary_solution", {}).get("sql", ""),
            equivalent_sqls=[
                item.get("sql", "")
                for item in answer_pack.get("equivalent_solutions", []) or []
                if item.get("sql")
            ],
            student_sql=student_sql,
            auto_metrics=metrics.__dict__,
        )
    except Exception as exc:
        _logger.warning("[grade] novel-solution judging failed for %s: %s", ref_question.get("question_id", "?"), exc)
        return None

    if not isinstance(result, dict):
        return None

    confidence = _llm_confidence_value(result)
    return {
        **result,
        "confidence": confidence,
        "is_equivalent": bool(result.get("is_equivalent")),
        "is_novel": bool(result.get("is_novel")),
        "novelty_type": str(result.get("novelty_type", "") or "").strip(),
        "explanation": str(result.get("explanation", "") or "").strip(),
    }


def _is_ai_confirmed_novel_solution(
    *,
    llm_result: dict[str, Any] | None,
    novel_judgment: dict[str, Any] | None,
    execution_result: dict[str, Any],
    question_score: float,
    max_score: int,
) -> tuple[bool, str, str]:
    if novel_judgment:
        if (
            novel_judgment.get("is_equivalent")
            and novel_judgment.get("is_novel")
            and float(novel_judgment.get("confidence", 0.0) or 0.0) >= 0.7
        ):
            reason = novel_judgment.get("explanation") or novel_judgment.get("novelty_type") or "AI 判定为语义正确的新解法。"
            return True, str(reason), "ai_novel_judge"
        return False, "", ""

    llm_confidence = _llm_confidence_value(llm_result)
    if (
        llm_result
        and llm_result.get("is_novel_solution")
        and llm_result.get("is_semantically_equivalent")
        and llm_confidence >= 0.85
        and (
            execution_result.get("status") in {"passed", "partial"}
            or question_score >= float(max_score) * 0.75
        )
    ):
        reason = llm_result.get("novel_reason") or "AI 判定该答案为语义正确但实现思路明显不同的新解法。"
        return True, str(reason), "llm_grading"
    return False, "", ""


def _ai_scoring_unstable(
    *,
    execution_result: dict[str, Any],
    llm_result: dict[str, Any] | None,
    rule_score: float,
    llm_score: float | None,
    question_score: float,
    max_score: int,
) -> bool:
    execution_supported = bool(execution_result.get("supported"))
    execution_status = str(execution_result.get("status", "skipped"))
    execution_score = float(execution_result.get("score", 0.0) or 0.0)
    execution_pass = execution_supported and execution_status == "passed"
    llm_confidence = _llm_confidence_value(llm_result)
    score_gap = abs(rule_score - llm_score) if llm_score is not None else 0.0
    dominant_score = max(rule_score, llm_score or 0.0, execution_score, question_score)

    if (
        llm_score is not None
        and score_gap > _review_score_gap_threshold(max_score)
        and not execution_pass
        and dominant_score >= float(max_score) * 0.5
        and (
            llm_confidence < 0.7
            or min(rule_score, llm_score) <= float(max_score) * 0.05
        )
    ):
        return True

    if (
        not execution_supported
        and execution_result.get("trace", {}).get("error")
        and (llm_score is None or llm_confidence < 0.45)
    ):
        return True

    return False


def _merge_scores(
    *,
    rule_score: float,
    rule_status: str,
    execution_result: dict[str, Any],
    llm_result: dict[str, Any] | None,
    max_score: int,
) -> tuple[float, str, str, dict[str, Any], float | None]:
    llm_score = _llm_score_value(llm_result)
    execution_score = float(execution_result.get("score", 0.0) or 0.0)
    execution_status = str(execution_result.get("status", "skipped"))
    execution_supported = bool(execution_result.get("supported"))

    if execution_supported and execution_status == "passed":
        final_score = max(rule_score, execution_score, llm_score or 0.0, max_score * 0.9)
        final_score = round(min(float(max_score), final_score), 1)
        feedback = {
            "error": "",
            "reason": "本地执行校验通过，结果与参考答案一致或满足程序题验证条件。",
            "correction": "当前作答已满足主要评分要求，可继续关注命名规范和结果展示细节。",
            "rule_score": rule_score,
            "execution_score": execution_score,
            "llm_score": llm_score,
            "decision_source": "execution_pass",
        }
        return final_score, "correct", "execution_pass", feedback, llm_score

    fused_score = rule_score
    fused_status = rule_status
    fused_feedback = {
        "error": "",
        "reason": "未命中可用的 LLM 语义评分结果，沿用规则评分。",
        "correction": "",
        "rule_score": rule_score,
        "llm_score": llm_score,
    }
    if llm_result is not None and fuse_scores is not None:
        fused_score, fused_status, fused_feedback = fuse_scores(
            rule_score=rule_score,
            llm_result=llm_result,
            max_score=max_score,
            alpha=0.6,
        )

    decision_source = "rule_llm_fusion" if llm_result is not None else "rule"
    final_score = fused_score
    final_status = fused_status

    if execution_supported and execution_status == "partial":
        final_score = max(final_score, execution_score)
        final_status = _status_from_score(final_score, max_score)
        decision_source = f"{decision_source}+execution_partial"
    elif execution_supported and execution_status == "failed":
        final_score = round(max(execution_score, min(final_score, max_score * 0.8)), 1)
        final_status = _status_from_score(final_score, max_score)
        decision_source = f"{decision_source}+execution_failed"
    else:
        decision_source = f"{decision_source}+execution_skipped"

    merged_feedback = {
        **fused_feedback,
        "rule_score": rule_score,
        "execution_score": execution_score,
        "llm_score": llm_score,
        "decision_source": decision_source,
    }
    return round(final_score, 1), final_status, decision_source, merged_feedback, llm_score


def _infer_error_pattern(
    *,
    question_type: str,
    metrics: Metrics,
    feedback: dict[str, Any],
    execution_result: dict[str, Any],
    student_sql: str,
) -> str:
    normalized_sql = (student_sql or "").lower()
    if question_type in {"proc_pagination", "func_recursive_precourse", "func_course_set_relation"}:
        return "过程/函数定义错误"
    if not metrics.syntax_ok:
        return "SQL语法或主体不完整"
    if metrics.table_coverage < 0.6:
        return "JOIN 路径错误"
    if ("having" in normalized_sql or "group by" in normalized_sql) and metrics.keyword_coverage < 0.6:
        return "GROUP BY / HAVING 粒度错误"
    if execution_result.get("supported") and execution_result.get("status") == "failed":
        return "过滤条件漏/错"
    feedback_text = f"{feedback.get('error', '')} {feedback.get('reason', '')}".lower()
    if "别名" in feedback_text or "输出" in feedback_text:
        return "输出列或别名不达标"
    if metrics.keyword_coverage < 0.55:
        return "过滤条件漏/错"
    return "输出列或别名不达标"


def _confidence_score(
    *,
    alignment_confidence: float,
    execution_result: dict[str, Any],
    llm_result: dict[str, Any] | None,
    rule_score: float,
    llm_score: float | None,
    is_novel: bool,
) -> float:
    confidence = max(0.0, min(1.0, alignment_confidence))
    if execution_result.get("supported") and execution_result.get("status") == "passed":
        confidence = max(confidence, 0.92)
    elif execution_result.get("supported") and execution_result.get("status") == "partial":
        confidence = max(confidence, 0.72)
    elif not execution_result.get("supported"):
        confidence = min(confidence, 0.55)

    if llm_result is not None:
        try:
            confidence = (confidence + float(llm_result.get("confidence", 0.5))) / 2
        except (TypeError, ValueError):
            pass

    if llm_score is not None and abs(rule_score - llm_score) > 2:
        confidence = min(confidence, 0.55)
    if is_novel:
        confidence = min(confidence, 0.5)
    return round(max(0.0, min(1.0, confidence)), 3)


def _needs_review(
    *,
    alignment_confidence: float,
    execution_result: dict[str, Any],
    llm_result: dict[str, Any] | None,
    rule_score: float,
    llm_score: float | None,
    question_score: float,
    max_score: int,
    is_novel: bool,
) -> bool:
    if is_novel:
        return True
    execution_pass = bool(execution_result.get("supported")) and execution_result.get("status") == "passed"
    if alignment_confidence < 0.45 and not execution_pass and question_score >= float(max_score) * 0.6:
        return True
    if _ai_scoring_unstable(
        execution_result=execution_result,
        llm_result=llm_result,
        rule_score=rule_score,
        llm_score=llm_score,
        question_score=question_score,
        max_score=max_score,
    ):
        return True
    return False


def _build_review_candidate(
    *,
    review_kind: str,
    student_id: str,
    student_name: str,
    paper: str,
    question_id: str,
    question_type: str,
    score: float,
    max_score: int,
    student_sql_blocks: list[str],
    reason: str,
    detected_by: str,
    metrics: Metrics,
    error_pattern: str,
    execution_result: dict[str, Any],
    llm_score: float | None,
    confidence: float,
) -> dict[str, Any]:
    return {
        "candidate_id": f"inline-{uuid.uuid4().hex[:10]}",
        "review_kind": review_kind,
        "student_id": student_id,
        "student_name": student_name,
        "paper": paper,
        "question_id": question_id,
        "question_type": question_type,
        "score": score,
        "max_score": max_score,
        "metrics": metrics.__dict__,
        "sql_blocks": student_sql_blocks,
        "proposed_sql": student_sql_blocks,
        "reason": reason,
        "detected_by": detected_by,
        "error_pattern": error_pattern,
        "execution_trace": execution_result.get("trace", {}),
        "execution_score": execution_result.get("score"),
        "llm_score": llm_score,
        "confidence": confidence,
        "created_at_utc": _utc_now(),
    }


def _build_novel_candidate(
    student_id: str,
    student_name: str,
    paper: str,
    question_id: str,
    question_type: str,
    metrics: Metrics,
    score: float,
    student_sql_blocks: list[str],
    reason: str,
    detected_by: str,
) -> dict[str, Any]:
    return {
        "candidate_id": f"inline-{uuid.uuid4().hex[:10]}",
        "student_id": student_id,
        "student_name": student_name,
        "paper": paper,
        "question_id": question_id,
        "question_type": question_type,
        "score": score,
        "metrics": metrics.__dict__,
        "sql_blocks": student_sql_blocks,
        "proposed_sql": student_sql_blocks,
        "reason": reason,
        "detected_by": detected_by,
        "created_at_utc": _utc_now(),
    }


def grade_student(
    upload_item: dict[str, Any],
    parsed_payload: dict[str, Any],
    alignment_payload: dict[str, Any],
    runtime: dict[str, Any],
    task_log: LogFn,
    request_novel_review: NovelReviewFn,
) -> tuple[dict[str, Any], bool]:
    paper = alignment_payload["paper"]
    reference_doc = load_reference_doc(paper)
    ref_by_qid = {question["question_id"]: question for question in reference_doc.get("questions", [])}
    seg_by_id = {segment["segment_id"]: segment for segment in parsed_payload.get("segments", [])}

    student_result = {
        "student_id": upload_item["student_id"],
        "student_name": upload_item["student_name"],
        "paper": paper,
        "questions": [],
        "total_score": 0.0,
        "requires_review": False,
        "generated_at_utc": _utc_now(),
    }

    reference_updated = False

    for question_alignment in alignment_payload.get("question_alignment", []):
        question_id = question_alignment["question_id"]
        ref_question = ref_by_qid.get(question_id)
        if ref_question is None:
            continue

        max_score = int(ref_question.get("max_score", 10))
        answer_pack = ref_question.get("answer_pack", {}) or {}
        rubric = answer_pack.get("scoring_rubric", []) or []
        question_type = answer_pack.get("question_type", "query")
        alignment_confidence = float(question_alignment.get("final_confidence", 0.0) or 0.0)
        expected_tables, expected_keywords, ref_sqls = expected_tables_and_keywords(
            ref_question,
            runtime["known_tables"],
        )

        matched_segment_ids = question_alignment.get("matched_segments", []) or []
        student_sql_blocks: list[str] = []
        for segment_id in matched_segment_ids:
            segment = seg_by_id.get(segment_id)
            if segment:
                student_sql_blocks.extend(segment.get("sql_blocks", []) or [])

        llm_result: dict[str, Any] | None = None
        execution_result: dict[str, Any] = {
            "supported": False,
            "status": "skipped",
            "score": 0.0,
            "trace": {},
        }
        metrics = Metrics(False, 0.0, 0.0, 0.0, alignment_confidence)
        rule_score = 0.0
        rule_status = "missing"
        feedback: dict[str, Any] = {
            "error": "未检测到有效作答片段",
            "reason": "当前题号对齐后没有可评分 SQL。",
            "correction": "请补充该题 SQL，并尽量按题号分段书写。",
        }
        question_score = 0.0
        status = "missing"
        decision_source = "missing"
        llm_score: float | None = None

        if student_sql_blocks:
            metrics = compute_metrics(
                student_sql_blocks=student_sql_blocks,
                expected_tables=expected_tables,
                expected_keywords=expected_keywords,
                reference_sql_candidates=ref_sqls,
                known_tables=runtime["known_tables"],
                alignment_confidence=alignment_confidence,
            )
            rule_score, rule_status = score_from_metrics(metrics, max_score, question_type)
            feedback = feedback_message(
                rule_status,
                metrics,
                expected_tables,
                expected_keywords,
                "\n".join(student_sql_blocks),
            )
            execution_result = evaluate_answer_execution(
                ref_question,
                student_sql_blocks,
                max_score,
                mysql_available=runtime.get("mysql_available"),
                mysql_runner=runtime.get("mysql_runner"),
            )

            should_call_llm = bool(runtime["llm_available"] and metrics.syntax_ok)
            if should_call_llm and execution_result.get("supported") and execution_result.get("status") == "passed":
                should_call_llm = _should_probe_novel_solution(
                    student_sql_blocks=student_sql_blocks,
                    status=rule_status,
                    metrics=metrics,
                    execution_result=execution_result,
                    llm_result=None,
                )

            if should_call_llm:
                question_text = ref_question.get("normalized_text", "")
                reference_sql = answer_pack.get("primary_solution", {}).get("sql", "")
                equivalent_sqls = [
                    item.get("sql", "")
                    for item in answer_pack.get("equivalent_solutions", []) or []
                    if item.get("sql")
                ]
                student_sql_for_llm = "\n".join(student_sql_blocks)
                grade_cache = runtime.setdefault("llm_grade_cache", {})
                cache_key = _llm_grade_cache_key(
                    question_text=question_text,
                    schema_summary=runtime["schema_summary"],
                    reference_sql=reference_sql,
                    equivalent_sqls=equivalent_sqls,
                    student_sql=student_sql_for_llm,
                    max_score=max_score,
                    rubric=rubric,
                )
                cached_result = grade_cache.get(cache_key) if isinstance(grade_cache, dict) else None
                if cached_result is not None:
                    llm_result = cached_result
                    task_log(f"llm grading cache hit {upload_item['student_id']}/{question_id}")
                else:
                    try:
                        llm_result = llm_grade_question(
                            question_text=question_text,
                            schema_summary=runtime["schema_summary"],
                            reference_sql=reference_sql,
                            equivalent_sqls=equivalent_sqls,
                            student_sql=student_sql_for_llm,
                            max_score=max_score,
                            rubric=rubric,
                        )
                        if isinstance(llm_result, dict) and isinstance(grade_cache, dict):
                            grade_cache[cache_key] = llm_result
                    except Exception as exc:
                        _logger.warning("[grade] llm grading failed for %s: %s", question_id, exc)
                        llm_result = None

            question_score, status, decision_source, feedback, llm_score = _merge_scores(
                rule_score=rule_score,
                rule_status=rule_status,
                execution_result=execution_result,
                llm_result=llm_result,
                max_score=max_score,
            )

        analysis_steps = _build_analysis_steps(ref_question, student_sql_blocks, llm_result, feedback)

        llm_rubric_scores = (llm_result or {}).get("rubric_scores") or []
        if llm_rubric_scores and len(llm_rubric_scores) == len(rubric):
            rubric_scores = [
                {
                    "criterion": item.get("criterion", ""),
                    "max_points": item.get("max_points", 0),
                    "earned": item.get("earned", 0),
                    "hit": item.get("earned", 0) >= item.get("max_points", 1) * 0.6,
                    "reason": item.get("reason", ""),
                }
                for item in llm_rubric_scores
            ]
        else:
            rubric_scores = _compute_rubric_scores(rubric, metrics, question_score, max_score)

        student_sql = "\n".join(student_sql_blocks) if student_sql_blocks else ""
        error_pattern = _infer_error_pattern(
            question_type=question_type,
            metrics=metrics,
            feedback=feedback,
            execution_result=execution_result,
            student_sql=student_sql,
        )

        possible_novel = _should_probe_novel_solution(
            student_sql_blocks=student_sql_blocks,
            status=status,
            metrics=metrics,
            execution_result=execution_result,
            llm_result=llm_result,
        )
        novel_judgment: dict[str, Any] | None = None
        if possible_novel and student_sql:
            novel_judgment = _judge_novel_solution(
                runtime=runtime,
                ref_question=ref_question,
                answer_pack=answer_pack,
                student_sql=student_sql,
                metrics=metrics,
            )
            if novel_judgment:
                task_log(
                    f"novel judge {upload_item['student_id']}/{question_id}: "
                    f"equivalent={novel_judgment.get('is_equivalent')} "
                    f"novel={novel_judgment.get('is_novel')} "
                    f"conf={novel_judgment.get('confidence', 0)} "
                    f"type={novel_judgment.get('novelty_type', '')}"
                )

        is_novel, novel_reason, novel_detected_by = _is_ai_confirmed_novel_solution(
            llm_result=llm_result,
            novel_judgment=novel_judgment,
            execution_result=execution_result,
            question_score=question_score,
            max_score=max_score,
        )

        confidence = _confidence_score(
            alignment_confidence=alignment_confidence,
            execution_result=execution_result,
            llm_result=llm_result,
            rule_score=rule_score,
            llm_score=llm_score,
            is_novel=is_novel,
        )
        review_requested = bool(student_sql_blocks) and _needs_review(
            alignment_confidence=alignment_confidence,
            execution_result=execution_result,
            llm_result=llm_result,
            rule_score=rule_score,
            llm_score=llm_score,
            question_score=question_score,
            max_score=max_score,
            is_novel=is_novel,
        )

        if is_novel and student_sql_blocks:
            expert_match = find_similar_expert_score(
                paper=paper,
                question_id=question_id,
                sql_blocks=student_sql_blocks,
            )
            if expert_match is not None:
                question_score = round(float(expert_match["teacher_score"]), 1)
                status = _status_from_score(question_score, max_score)
                decision_source = "expert_memory"
                confidence = 0.95
                feedback = {
                    **feedback,
                    "reason": "命中专家记忆，复用已确认过的相似解法评分。",
                    "correction": feedback.get("correction", ""),
                    "decision_source": decision_source,
                    "expert_comment": expert_match.get("comment", ""),
                }
                review_requested = False
                task_log(
                    f"expert memory hit: {question_id} / {upload_item['student_name']}({upload_item['student_id']})"
                    f" -> {question_score}/{max_score}"
                )

        if review_requested and student_sql_blocks:
            review_kind = "novel_solution" if is_novel else "low_confidence_score"
            reason = "评分证据冲突，需要教师确认。"
            detected_by = "rule"
            if is_novel:
                reason = novel_reason or "AI 判定该答案可能是语义正确但实现思路不同的新解法，需教师确认是否纳入等价解。"
                detected_by = novel_detected_by or "ai_novel_judge"
            elif alignment_confidence < 0.45:
                reason = "题号对齐置信度过低。"
                detected_by = "alignment"
            elif llm_score is not None and abs(rule_score - llm_score) > _review_score_gap_threshold(max_score):
                reason = "规则分与 LLM 分差异过大，且当前证据无法稳定收敛。"
                detected_by = "rule+llm"
            elif not execution_result.get("supported"):
                reason = "本地执行校验出现异常，且 AI 置信度不足，无法稳定自动给分。"
                detected_by = "execution"

            candidate = _build_review_candidate(
                review_kind=review_kind,
                student_id=upload_item["student_id"],
                student_name=upload_item["student_name"],
                paper=paper,
                question_id=question_id,
                question_type=question_type,
                score=question_score,
                max_score=max_score,
                student_sql_blocks=student_sql_blocks,
                reason=reason,
                detected_by=detected_by,
                metrics=metrics,
                error_pattern=error_pattern,
                execution_result=execution_result,
                llm_score=llm_score,
                confidence=confidence,
            )
            decision = request_novel_review(candidate)
            if decision.get("score") is not None:
                question_score = round(float(decision["score"]), 1)
                status = _status_from_score(question_score, max_score)
                decision_source = f"teacher_review:{review_kind}"
                confidence = 1.0
                feedback = {
                    **feedback,
                    "reason": f"教师已完成复核，采用教师确认分数 ({review_kind})。",
                    "correction": feedback.get("correction", ""),
                    "decision_source": decision_source,
                    "teacher_comment": decision.get("comment", ""),
                }
                if decision.get("approve_as_equivalent"):
                    reference_updated = True
                    reference_doc = load_reference_doc(paper)
                    ref_by_qid = {
                        question["question_id"]: question
                        for question in reference_doc.get("questions", [])
                    }
            else:
                feedback = {
                    **feedback,
                    "reason": "教师复核未返回有效分数，保留系统分数。",
                    "decision_source": decision_source,
                }

        issue_list = _normalize_issue_list(
            llm_result=llm_result,
            student_sql=student_sql,
            metrics=metrics,
            feedback=feedback,
            execution_result=execution_result,
            rubric_scores=rubric_scores,
            score=question_score,
            max_score=max_score,
        )
        ai_comment = _generate_ai_comment_from_data(
            question_id=question_id,
            score=question_score,
            max_score=max_score,
            status=status,
            feedback=feedback,
            analysis_steps=analysis_steps,
            rubric_scores=rubric_scores,
            student_sql=student_sql,
            execution_result=execution_result,
            llm_result=llm_result,
            issue_list=issue_list,
            novel_judgment=novel_judgment,
        )
        analysis_steps_full = _build_analysis_steps_full(
            ref_question=ref_question,
            student_sql=student_sql,
            llm_result=llm_result,
            feedback=feedback,
            issue_list=issue_list,
        )
        detailed_feedback = _build_detailed_feedback(
            ai_comment=ai_comment,
            feedback=feedback,
            issue_list=issue_list,
            execution_result=execution_result,
            llm_result=llm_result,
        )

        question_result = {
            "question_id": question_id,
            "max_score": max_score,
            "score": question_score,
            "rule_score": round(rule_score, 1),
            "execution_score": round(float(execution_result.get("score", 0.0) or 0.0), 1),
            "llm_score": llm_score,
            "final_score": question_score,
            "status": status,
            "alignment_confidence": alignment_confidence,
            "confidence": confidence,
            "requires_review": review_requested,
            "decision_source": decision_source,
            "execution_trace": execution_result.get("trace", {}),
            "error_pattern": error_pattern,
            "metrics": metrics.__dict__,
            "novel_judgment": novel_judgment,
            "feedback": feedback,
            "analysis_steps": analysis_steps,
            "analysis_steps_full": analysis_steps_full,
            "matched_segments": matched_segment_ids,
            "student_sql": student_sql,
            "rubric_scores": rubric_scores,
            "ai_comment": ai_comment,
            "detailed_feedback": detailed_feedback,
            "issue_list": issue_list,
        }
        student_result["questions"].append(question_result)

        task_log(f"reasoning {upload_item['student_id']}/{question_id} intent: {analysis_steps.get('intent', '')}")
        task_log(f"reasoning {upload_item['student_id']}/{question_id} student: {analysis_steps.get('student_logic', '')}")
        task_log(f"reasoning {upload_item['student_id']}/{question_id} diff: {analysis_steps.get('key_differences', '')}")
        task_log(
            f"score {upload_item['student_id']}/{question_id}: "
            f"rule={question_result['rule_score']} exec={question_result['execution_score']} "
            f"llm={question_result['llm_score']} final={question_score}/{max_score} "
            f"source={decision_source} conf={confidence}"
        )

    student_result["total_score"] = round(sum(question["score"] for question in student_result["questions"]), 1)
    student_result["requires_review"] = any(question.get("requires_review") for question in student_result["questions"])
    return student_result, reference_updated


def build_history_doc(
    paper: str,
    started_at: str,
    completed_at: str,
    logs: list[str],
    student_results: list[dict[str, Any]],
) -> dict[str, Any]:
    students = []
    for result in student_results:
        questions = []
        for question in result.get("questions", []):
            feedback = question.get("feedback", {}) or {}
            analysis_steps = question.get("analysis_steps", {}) or {}
            questions.append(
                {
                    "question_id": question.get("question_id", ""),
                    "score": question.get("score", 0),
                    "max_score": question.get("max_score", 0),
                    "status": question.get("status", ""),
                    "confidence": question.get("confidence", 0),
                    "requires_review": question.get("requires_review", False),
                    "decision_source": question.get("decision_source", ""),
                    "summary": _short_text(
                        feedback.get("error")
                        or analysis_steps.get("key_differences")
                        or feedback.get("reason", "")
                    ),
                    "reasoning": _short_text(
                        analysis_steps.get("key_differences")
                        or feedback.get("reason", "")
                    ),
                    "intent": _short_text(analysis_steps.get("intent", ""), 120),
                    "reference_logic": _short_text(analysis_steps.get("reference_logic", ""), 120),
                    "student_logic": _short_text(analysis_steps.get("student_logic", ""), 140),
                    "correction": _short_text(feedback.get("correction", ""), 140),
                }
            )
        students.append(
            {
                "student_id": result.get("student_id", ""),
                "student_name": result.get("student_name", ""),
                "total_score": result.get("total_score", 0),
                "paper": result.get("paper", paper),
                "requires_review": result.get("requires_review", False),
                "questions": questions,
            }
        )

    return {
        "paper": paper,
        "started_at": started_at,
        "completed_at": completed_at,
        "generated_at": _utc_now(),
        "stages": [
            {
                "stage": "grading",
                "stage_name": f"{paper} paper grading batch",
                "status": "completed",
                "started_at": started_at,
                "completed_at": completed_at,
                "student_count": len(students),
                "question_count": max((len(student.get("questions", [])) for student in students), default=0),
                "logs": logs,
                "students": students,
            },
            {
                "stage": "evaluation",
                "stage_name": f"{paper} paper display state refreshed",
                "status": "completed",
                "started_at": completed_at,
                "completed_at": completed_at,
                "logs": [
                    f"Synchronized {len(students)} {paper} paper student results into the active display state.",
                ],
                "metrics": {},
            },
        ],
    }

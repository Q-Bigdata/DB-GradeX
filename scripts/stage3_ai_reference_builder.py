"""Stage 3 AI Reference Builder — uses Tongyi Qianwen to generate reference answers.

Replaces the hardcoded reference answer generation with AI-driven analysis.
Falls back to the original stage3_exam_reference_builder.py if AI is unavailable.

Flow:
  1. Parse exam docx into structured questions (reuses existing docx parsing)
  2. Load schema knowledge base
  3. For each question, call Qwen to generate a complete answer_pack
  4. Output in the exact same format as the original stage3
"""

from __future__ import annotations

import json
import hashlib
import logging
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET
from zipfile import ZipFile

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
logger = logging.getLogger("stage3_ai")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCHEMA_KB = ROOT / "artifacts" / "01_schema" / "schema_knowledge.json"
EXAM_OUT = ROOT / "artifacts" / "02_exam_parsed"
REF_OUT = ROOT / "artifacts" / "03_reference_answers" / "draft"
REFERENCE_CACHE_PATH = ROOT / "artifacts" / "03_reference_answers" / "reference_cache.json"

from backend.app.core.config import get_settings
from backend.app.services.ai_gateway.service import chat_json
from scripts.llm_grading import compress_schema_for_prompt


                                                                
                                         
                                                                

def parse_docx_lines(path: Path) -> list[str]:
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with ZipFile(path) as zf:
        xml = zf.read("word/document.xml")
    root = ET.fromstring(xml)
    lines: list[str] = []
    for p in root.findall(".//w:p", ns):
        chunks = []
        for t in p.findall(".//w:t", ns):
            if t.text:
                chunks.append(t.text)
        if chunks:
            line = "".join(chunks).strip()
            if line:
                lines.append(line)
    return lines


def split_exam_sections(lines: list[str]) -> dict[str, list[str]]:
    a_idx = next((i for i, s in enumerate(lines) if "试题A" in s), None)
    b_idx = next((i for i, s in enumerate(lines) if "试题B" in s), None)
    if a_idx is None or b_idx is None:
        raise ValueError("无法在试卷中找到'试题A'和'试题B'标记")
    return {
        "A": lines[a_idx:b_idx],
        "B": lines[b_idx:],
    }


def clean_question_line(s: str) -> str:
    s = re.sub(r"^\s*\d+[.、]\s*", "", s)
    return s.strip()


def _stable_text(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip())


def _schema_digest(schema_summary: str) -> str:
    return hashlib.sha256((schema_summary or "").encode("utf-8")).hexdigest()[:16]


def _reference_cache_key(question: dict[str, Any], schema_summary: str) -> str:
    payload = {
        "paper": str(question.get("paper", "")).upper(),
        "text": _stable_text(question.get("normalized_text", "") or question.get("raw_text", "")),
        "schema": _schema_digest(schema_summary),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _safe_load_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("[stage3_ai] Failed to load %s: %s", path, exc)
        return None


def _seed_reference_paths(paper: str) -> list[tuple[str, Path]]:
    normalized = paper.upper()
    return [
        (
            "official",
            ROOT / "artifacts" / "04_teacher_reviewed" / "official" / f"exam_{normalized}_reference_official.json",
        ),
        (
            "working",
            ROOT / "artifacts" / "04_teacher_reviewed" / "working" / f"exam_{normalized}_review.json",
        ),
        (
            "draft",
            ROOT / "artifacts" / "03_reference_answers" / "draft" / f"exam_{normalized}_reference.json",
        ),
    ]


def _cache_entry_from_question(
    question: dict[str, Any],
    schema_summary: str,
    *,
    source: str,
) -> tuple[str, dict[str, Any]] | None:
    answer_pack = question.get("answer_pack")
    if not isinstance(answer_pack, dict) or not answer_pack:
        return None
    if question.get("scope_review_required") or question.get("scope_guard") in {"failed", "fallback"}:
        return None
    if source == "draft" and not (
        question.get("scope_guard") in {"passed", "cache_hit", "cache_confirmed"}
        or question.get("lecture_context_refs")
    ):
        return None

    key = _reference_cache_key(question, schema_summary)
    return key, {
        "answer_pack": answer_pack,
        "lecture_context_refs": question.get("lecture_context_refs", []),
        "scope_guard": question.get("scope_guard") or ("cache_confirmed" if source == "official" else "cache_hit"),
        "scope_guard_reason": question.get("scope_guard_reason") or f"reused from {source} reference",
        "scope_guard_details": question.get("scope_guard_details", {}),
        "scope_review_required": False,
        "source": source,
        "cached_at_utc": question.get("generated_at_utc") or datetime.now(timezone.utc).isoformat(),
    }


def _load_reference_cache(schema_summary: str, papers: list[str]) -> dict[str, dict[str, Any]]:
    entries: dict[str, dict[str, Any]] = {}
    digest = _schema_digest(schema_summary)

    cache_doc = _safe_load_json(REFERENCE_CACHE_PATH)
    if cache_doc and cache_doc.get("schema_digest") == digest:
        raw_entries = cache_doc.get("entries", {})
        if isinstance(raw_entries, dict):
            entries.update({
                str(key): value
                for key, value in raw_entries.items()
                if isinstance(value, dict)
            })

    for paper in papers:
        for source, path in _seed_reference_paths(paper):
            doc = _safe_load_json(path)
            if not doc:
                continue
            for question in doc.get("questions", []) or []:
                seeded = _cache_entry_from_question(question, schema_summary, source=source)
                if seeded is None:
                    continue
                key, entry = seeded
                if key not in entries or source == "official":
                    entries[key] = entry

    return entries


def _save_reference_cache(schema_summary: str, entries: dict[str, dict[str, Any]]) -> None:
    REFERENCE_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    REFERENCE_CACHE_PATH.write_text(
        json.dumps(
            {
                "schema_digest": _schema_digest(schema_summary),
                "updated_at_utc": datetime.now(timezone.utc).isoformat(),
                "entries": entries,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def _cached_reference_for_question(
    cache_entries: dict[str, dict[str, Any]],
    question: dict[str, Any],
    schema_summary: str,
) -> dict[str, Any] | None:
    entry = cache_entries.get(_reference_cache_key(question, schema_summary))
    if not entry:
        return None
    answer_pack = entry.get("answer_pack")
    if not isinstance(answer_pack, dict) or not answer_pack:
        return None
    return {
        "answer_pack": answer_pack,
        "lecture_context_refs": entry.get("lecture_context_refs", []),
        "scope_guard": entry.get("scope_guard", "cache_hit"),
        "scope_guard_reason": entry.get("scope_guard_reason", "reference cache hit"),
        "scope_guard_details": entry.get("scope_guard_details", {}),
        "scope_review_required": bool(entry.get("scope_review_required", False)),
        "cache_source": entry.get("source", "cache"),
    }


def _cache_generated_reference(
    cache_entries: dict[str, dict[str, Any]],
    question: dict[str, Any],
    schema_summary: str,
    generated: dict[str, Any],
) -> None:
    if generated.get("scope_review_required") or generated.get("scope_guard") in {"failed", "fallback"}:
        return
    answer_pack = generated.get("answer_pack")
    if not isinstance(answer_pack, dict) or not answer_pack:
        return
    cache_entries[_reference_cache_key(question, schema_summary)] = {
        "answer_pack": answer_pack,
        "lecture_context_refs": generated.get("lecture_context_refs", []),
        "scope_guard": generated.get("scope_guard", "passed"),
        "scope_guard_reason": generated.get("scope_guard_reason", ""),
        "scope_guard_details": generated.get("scope_guard_details", {}),
        "scope_review_required": False,
        "source": "ai_generated",
        "cached_at_utc": datetime.now(timezone.utc).isoformat(),
    }


def _question_doc_from_generated(question: dict[str, Any], generated: dict[str, Any]) -> dict[str, Any]:
    return {
        **question,
        "answer_pack": generated["answer_pack"],
        "max_score": 10,
        "lecture_context_refs": generated.get("lecture_context_refs", []),
        "scope_guard": generated.get("scope_guard", "passed"),
        "scope_guard_reason": generated.get("scope_guard_reason", ""),
        "scope_guard_details": generated.get("scope_guard_details", {}),
        "scope_review_required": bool(generated.get("scope_review_required")),
        "cache_source": generated.get("cache_source", ""),
    }


def extract_questions(block: list[str], paper: str) -> list[dict[str, Any]]:
    section = ""
    raw_questions: list[dict[str, Any]] = []
    for line in block:
        if "试题" in line:
            continue
        if line.startswith("浙江理工大学"):
            continue
        if re.match(r"^[一二三四五六七八九十]+、", line):
            section = line
            continue
        if len(line) < 8:
            continue
        if line.startswith("《数据库实训》"):
            continue
        if "学年第" in line:
            continue
        raw_questions.append({"section": section, "text": clean_question_line(line)})

    if len(raw_questions) > 10:
        raw_questions = raw_questions[-10:]

    out: list[dict[str, Any]] = []
    for i, q in enumerate(raw_questions, start=1):
        out.append({
            "paper": paper,
            "question_no": i,
            "question_id": f"{paper}{i:02d}",
            "section": q["section"],
            "raw_text": q["text"],
            "normalized_text": q["text"],
        })
    return out


                                                                
                                                           
                                                                

_REFERENCE_SYSTEM_PROMPT = """你是一位拥有15年MySQL教学经验的数据库课程资深教师。
你正在为一场数据库实训考试编写标准参考答案。

## 你的职责
1. 深刻理解每道题的考查意图和知识点
2. 编写语法严格正确、逻辑完整的 MySQL 参考SQL
3. 提供多种其他解法，覆盖不同的SQL实现策略
4. 明确常见学生错误及其原因
5. 制定公平、细致的评分标准

## 你的专业标准
- SQL必须基于给定的数据库Schema，表名和字段名必须完全匹配
- 考虑MySQL 8.0语法特性（支持CTE、窗口函数、EXCEPT等）
- 对于存储过程/函数题，必须包含完整的DELIMITER定义和调用示例
- 评分细则必须可操作，每项都有明确的判定标准
- 其他解法至少2种，体现不同的SQL设计思路（如JOIN vs 子查询、CTE vs 派生表等）"""


_SQL_CONSTRUCT_PATTERNS: dict[str, str] = {
    "join": r"\bjoin\b",
    "group by": r"\bgroup\s+by\b",
    "having": r"\bhaving\b",
    "subquery": r"\bexists\b|\bin\s*\(",
    "with recursive": r"\bwith\s+recursive\b",
    "window function": r"\brank\s*\(|\bdense_rank\s*\(|\brow_number\s*\(",
    "procedure": r"\bcreate\s+procedure\b|\bdelimiter\b|\bcall\b",
    "function": r"\bcreate\s+function\b|\breturns\b",
    "cursor": r"\bcursor\b|\bfetch\b",
    "trigger": r"\bcreate\s+trigger\b",
    "view": r"\bcreate\s+view\b|\bview\b",
    "union": r"\bunion\b",
    "json": r"\bjson\b|\bjson_extract\b",
}

_SQL_CONSTRUCT_ALIASES: dict[str, tuple[str, ...]] = {
    "join": ("join", "连接", "杩炴帴"),
    "group by": ("groupby", "分组", "聚合", "鍒嗙粍", "鑱氬悎"),
    "having": ("having", "聚合过滤", "分组过滤", "鍒嗙粍杩囨护"),
    "subquery": ("subquery", "子查询", "瀛愭煡璇", "exists", "in"),
    "with recursive": ("withrecursive", "递归", "recursive", "cte", "閫掑綊"),
    "window function": ("window", "窗口", "绐楀彛", "rank", "dense_rank", "row_number"),
    "procedure": ("procedure", "存储过程", "瀛樺偍杩囩▼", "delimiter", "call"),
    "function": ("function", "函数", "鑷畾涔夊嚱鏁", "returns"),
    "cursor": ("cursor", "游标", "娓告爣", "fetch"),
    "trigger": ("trigger", "触发器", "瑙﹀彂鍣"),
    "view": ("view", "视图", "瑙嗗浘"),
    "union": ("union", "并集", "鍚堝苟"),
    "json": ("json", "json_extract"),
}


def _normalize_match_text(value: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", (value or "").lower())


def _ensure_rag_knowledge_available() -> None:
    from backend.app.services.rag_knowledge import build_knowledge_base, query_knowledge

    try:
        probe = query_knowledge("数据库 SQL", top_k=1)
    except Exception:
        probe = []
    if probe:
        return

    logger.info("[stage3_ai] RAG knowledge base missing, starting auto-build")
    build_knowledge_base(force=False)
    probe = query_knowledge("数据库 SQL", top_k=1)
    if not probe:
        raise RuntimeError("RAG knowledge base is unavailable after auto-build")


def _get_lecture_context(question_text: str, top_k: int = 4) -> tuple[str, list[dict[str, Any]]]:
    from backend.app.services.rag_knowledge import query_knowledge

    chunks = query_knowledge(f"数据库实训题：{question_text}", top_k=top_k)
    if not chunks:
        raise RuntimeError("No lecture knowledge retrieved for reference generation")

    refs: list[dict[str, Any]] = []
    lines: list[str] = []
    for index, chunk in enumerate(chunks, start=1):
        metadata = chunk.get("metadata", {}) or {}
        ref = {
            "index": index,
            "chunk_id": chunk.get("chunk_id", ""),
            "chapter": metadata.get("chapter"),
            "chapter_title": metadata.get("chapter_title", ""),
            "section": metadata.get("section", ""),
            "tags": [item.strip() for item in str(metadata.get("tags", "")).split(",") if item.strip()],
            "page_start": metadata.get("page_start"),
            "page_end": metadata.get("page_end"),
            "relevance_score": chunk.get("relevance_score", 0.0),
        }
        refs.append(ref)

        header = f"[{index}] Chapter {ref['chapter'] or '?'} {ref['chapter_title']}".strip()
        if ref["section"]:
            header += f" / {ref['section']}"
        if ref["page_start"] and ref["page_end"]:
            header += f" (pp.{ref['page_start']}-{ref['page_end']})"
        lines.append(header)
        if ref["tags"]:
            lines.append(f"Tags: {', '.join(ref['tags'])}")
        lines.append((chunk.get("text", "") or "").strip()[:520])
        lines.append("")

    return "\n".join(lines).strip(), refs


def _allowed_capabilities_from_refs(refs: list[dict[str, Any]]) -> list[str]:
    capabilities: list[str] = []
    for ref in refs:
        capabilities.extend(ref.get("tags", []) or [])
        if ref.get("section"):
            capabilities.append(str(ref["section"]))
        if ref.get("chapter_title"):
            capabilities.append(str(ref["chapter_title"]))
    seen: set[str] = set()
    ordered: list[str] = []
    for capability in capabilities:
        key = capability.strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        ordered.append(capability.strip())
    return ordered


def _extract_sql_constructs(text: str) -> list[str]:
    sql_text = text or ""
    return [
        name
        for name, pattern in _SQL_CONSTRUCT_PATTERNS.items()
        if re.search(pattern, sql_text, re.IGNORECASE)
    ]


def _term_has_evidence(term: str, normalized_evidence: str) -> bool:
    normalized = _normalize_match_text(term)
    if not normalized:
        return True
    return normalized in normalized_evidence


def _construct_has_evidence(construct: str, normalized_evidence: str) -> bool:
    aliases = _SQL_CONSTRUCT_ALIASES.get(construct, (construct,))
    return any(_normalize_match_text(alias) in normalized_evidence for alias in aliases if alias)


def _evaluate_scope_guard(
    question_text: str,
    answer_pack: dict[str, Any],
    lecture_context: str,
    lecture_refs: list[dict[str, Any]],
) -> dict[str, Any]:
    evidence_blob = "\n".join(
        [
            question_text,
            lecture_context,
            "\n".join(_allowed_capabilities_from_refs(lecture_refs)),
        ]
    )
    normalized_evidence = _normalize_match_text(evidence_blob)
    unsupported_knowledge_points = [
        point
        for point in answer_pack.get("knowledge_points", []) or []
        if not _term_has_evidence(str(point), normalized_evidence)
    ]

    construct_sources = [
        answer_pack.get("primary_solution", {}).get("sql", ""),
        " ".join(
            f"{item.get('example', '')} {item.get('reason', '')}"
            for item in answer_pack.get("wrong_examples", []) or []
        ),
    ]
    detected_constructs = sorted(
        {
            construct
            for source in construct_sources
            for construct in _extract_sql_constructs(source)
        }
    )
    unsupported_constructs = [
        construct
        for construct in detected_constructs
        if not _construct_has_evidence(construct, normalized_evidence)
    ]
    passed = not unsupported_knowledge_points and not unsupported_constructs

    reason_parts: list[str] = []
    if unsupported_knowledge_points:
        reason_parts.append(
            "unsupported knowledge points: " + ", ".join(unsupported_knowledge_points[:4])
        )
    if unsupported_constructs:
        reason_parts.append(
            "unsupported SQL constructs: " + ", ".join(unsupported_constructs[:4])
        )

    return {
        "passed": passed,
        "reason": "; ".join(reason_parts) if reason_parts else "lecture evidence matched",
        "unsupported_knowledge_points": unsupported_knowledge_points,
        "unsupported_constructs": unsupported_constructs,
    }


def _validate_answer_pack(result: dict[str, Any], question_id: str) -> dict[str, Any] | None:
    required_keys = [
        "question_type",
        "intent_explanation",
        "primary_solution",
        "scoring_rubric",
        "knowledge_points",
    ]
    for key in required_keys:
        if key not in result:
            logger.warning(
                "[stage3_ai] Missing key '%s' in AI response for %s",
                key,
                question_id,
            )
            return None

    rubric = result.get("scoring_rubric", [])
    total_pts = sum(item.get("points", 0) for item in rubric)
    if total_pts != 10 and rubric:
        scale = 10.0 / total_pts if total_pts > 0 else 1.0
        for item in rubric:
            item["points"] = round(item["points"] * scale, 1)

    _format_answer_pack_sql(result)

    kps = result.get("knowledge_points", [])
    primary_sql = result.get("primary_solution", {}).get("sql", "")
    intent = result.get("intent_explanation", "")
    result["ai_analysis"] = {
        "difficulty": _infer_difficulty(kps, primary_sql),
        "core_knowledge_points": kps[:4] if kps else ["SQL basics"],
        "sql_topics": _infer_sql_topics(primary_sql),
        "join_path": _infer_join_chain(primary_sql),
        "common_mistakes": _infer_mistakes(primary_sql, kps),
        "grading_focus": intent[:120] if intent else "Check SQL semantics and result correctness.",
        "equivalent_solution_hint": "Equivalent forms may include ON/USING, CTE/subquery, or EXISTS/IN when supported by lecture evidence.",
        "solution_approach": result.get("primary_solution", {}).get("notes", intent[:100]),
    }
    return result


def _build_reference_prompt(
    question_text: str,
    schema_summary: str,
    question_no: int,
    paper: str,
    lecture_context: str,
    lecture_refs: list[dict[str, Any]],
    lecture_only: bool = False,
) -> list[dict[str, str]]:
    """Build prompt for generating reference answer for one question."""

                                                 
    is_proc = "存储过程" in question_text
    is_func = "函数" in question_text and "创建" in question_text
    is_programmable = is_proc or is_func

    if is_programmable:
        score_hint = """评分细则建议（存储过程/函数题，总分10分）：
  1. 过程/函数定义语法正确（3分）
  2. 核心业务逻辑满足题目所有约束（4分）
  3. 给出调用示例且输出正确（2分）
  4. 边界条件处理完整（1分）"""
        extra_requirements = """
- 对于存储过程/函数题，primary_solution的sql必须包含：
  a) DROP IF EXISTS 语句
  b) DELIMITER $$ ... END$$ 完整定义
  c) DELIMITER ; 恢复
  d) 调用示例（CALL 或 SELECT）
- partial_credit_rules 应侧重定义语法、主体逻辑、调用验证三个层次"""
    else:
        score_hint = """评分细则建议（查询题，总分10分）：
  1. 关联核心业务表与主键路径正确（3分）
  2. 过滤条件完整且与题意一致（2分）
  3. 聚合/窗口/分组逻辑正确（2分）
  4. 结果列与命名符合题目要求（2分）
  5. SQL可执行且结果正确（1分）"""
        extra_requirements = """
- 对于查询题，确保JOIN路径正确，不要遗漏中间表
- 如果涉及多表连接，说明连接路径"""

    user_prompt = f"""请为以下考试题目生成完整的参考答案包。

## 数据库 Schema
{schema_summary}

## 题目信息
- 试卷: {paper}卷  第{question_no}题
- 题目原文: {question_text}

## {score_hint}
{extra_requirements}

## 输出要求
请只输出纯JSON（不要包含任何markdown标记或解释文字）。

必须严格按以下格式：
{{
  "question_type": "题目类型标识（如query_join、proc_pagination、func_recursive等）",
  "params": {{"从题目中提取的关键参数": "值"}},
  "intent_explanation": "2-3句话深度解读题意，说明考查的核心技能",
  "knowledge_points": ["考点1", "考点2", "考点3"],
  "primary_solution": {{
    "sql": "完整的MySQL参考SQL（必须可直接执行）",
    "notes": "简要解题思路说明"
  }},
  "equivalent_solutions": [
    {{
      "sql": "其他解法1的完整SQL",
      "notes": "该解法的不同之处"
    }},
    {{
      "sql": "其他解法2的完整SQL",
      "notes": "该解法的不同之处"
    }}
  ],
  "wrong_examples": [
    {{
      "example": "常见错误描述",
      "reason": "错误原因分析"
    }},
    {{
      "example": "另一个常见错误",
      "reason": "错误原因分析"
    }}
  ],
  "scoring_rubric": [
    {{"criterion": "评分标准项", "points": 分值数字}}
  ],
  "partial_credit_rules": [
    {{"rule": "部分分情况描述", "score_range": "分数范围如3-5"}}
  ],
  "validation": {{
    "method": "验证方法（如'执行结果对比'）",
    "checks": ["校验项1", "校验项2"]
  }}
}}

## 关键约束
1. SQL中的表名和字段名必须与上面Schema完全一致（区分大小写）
2. equivalent_solutions 至少包含2个其他解法
3. wrong_examples 至少包含2个常见错误
4. scoring_rubric 各项 points 之和必须等于 10
5. 所有SQL必须是合法的MySQL 8.0语法
6. 如果题目涉及特定值（如课程名、教师名、学期），必须从题目原文中准确提取"""

    lecture_ref_lines = []
    for ref in lecture_refs:
        ref_line = (
            f"- chunk {ref.get('chunk_id', '')}: "
            f"chapter {ref.get('chapter', '?')} {ref.get('chapter_title', '')}"
        )
        if ref.get("section"):
            ref_line += f" / {ref['section']}"
        if ref.get("tags"):
            ref_line += f" | tags={', '.join(ref['tags'])}"
        lecture_ref_lines.append(ref_line)

    scope_lines = [
        "",
        "## Lecture RAG Evidence",
        lecture_context,
        "",
        "## Lecture Sources",
        "\n".join(lecture_ref_lines) if lecture_ref_lines else "- none",
        "",
        "## Allowed Capabilities",
        ", ".join(_allowed_capabilities_from_refs(lecture_refs)) or "Only use capabilities directly supported by the lecture evidence above.",
        "",
        "## Scope Guard",
        "- Use only knowledge points and SQL capabilities supported by the lecture evidence above.",
        "- If lecture evidence is insufficient, keep the answer conservative and mark it as teacher review material instead of inventing extra-syllabus content.",
        "- Do not introduce unsupported constructs, extra chapters, or advanced SQL techniques that are not evidenced by the retrieved lecture chunks.",
    ]
    if lecture_only:
        scope_lines.extend(
            [
                "- This is a constrained retry. Rewrite the answer strictly inside the retrieved lecture evidence.",
                "- Remove any unsupported knowledge point, unsupported SQL construct, or speculative wrong example.",
            ]
        )
    user_prompt += "\n" + "\n".join(scope_lines)

    return [
        {"role": "system", "content": _REFERENCE_SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]


def _format_sql(sql: str) -> str:
    """Add line breaks before major SQL keywords so the SQL is readable."""
    if not sql or "\n" in sql:
        return sql                              
                                              
    kw = r"\b(SELECT|FROM|JOIN|INNER\s+JOIN|LEFT\s+JOIN|RIGHT\s+JOIN|CROSS\s+JOIN|WHERE|AND|OR|GROUP\s+BY|HAVING|ORDER\s+BY|LIMIT|UNION|EXCEPT|INTERSECT|SET|VALUES|INTO|ON|DELIMITER|BEGIN|END|DECLARE|IF|ELSEIF|ELSE|THEN|RETURN|CALL|WITH|RECURSIVE)\b"
    formatted = re.sub(kw, r"\n\1", sql, flags=re.IGNORECASE)
                                                                  
    formatted = re.sub(r"\n{2,}", "\n", formatted).strip()
                                                                             
    indent_kw = {"SELECT", "FROM", "JOIN", "INNER", "LEFT", "RIGHT", "CROSS",
                 "WHERE", "GROUP", "HAVING", "ORDER", "LIMIT", "UNION", "EXCEPT",
                 "INTERSECT", "SET", "VALUES", "INTO", "DELIMITER", "BEGIN", "END",
                 "DECLARE", "IF", "ELSEIF", "ELSE", "THEN", "RETURN", "CALL", "WITH", "RECURSIVE"}
    lines_f = formatted.split("\n")
    result = []
    for line in lines_f:
        stripped = line.strip()
        first_word = stripped.split()[0].upper() if stripped.split() else ""
        if first_word in {"AND", "OR", "ON"}:
            result.append("  " + stripped)
        elif first_word not in indent_kw and result:
            result.append("  " + stripped)
        else:
            result.append(stripped)
    return "\n".join(result)


def _format_answer_pack_sql(pack: dict[str, Any]) -> None:
    """Format all SQL fields in an answer_pack in-place."""
    ps = pack.get("primary_solution")
    if ps and isinstance(ps.get("sql"), str):
        ps["sql"] = _format_sql(ps["sql"])
    for eq in pack.get("equivalent_solutions", []):
        if isinstance(eq.get("sql"), str):
            eq["sql"] = _format_sql(eq["sql"])


def generate_reference_for_question(
    question: dict[str, Any],
    schema_summary: str,
    model: str | None = None,
) -> dict[str, Any] | None:
    """Generate AI reference answer_pack plus scope metadata for a single question."""
    settings = get_settings()
    selected_model = model or settings.llm_analysis_model or settings.llm_model or "qwen-plus-latest"
    lecture_context, lecture_refs = _get_lecture_context(question["normalized_text"], top_k=4)

    def _run_attempt(lecture_only: bool) -> dict[str, Any] | None:
        messages = _build_reference_prompt(
            question_text=question["normalized_text"],
            schema_summary=schema_summary,
            question_no=question["question_no"],
            paper=question["paper"],
            lecture_context=lecture_context,
            lecture_refs=lecture_refs,
            lecture_only=lecture_only,
        )
        result = chat_json(
            messages=messages,
            model=selected_model,
            temperature=0.15 if not lecture_only else 0.05,
            max_tokens=4096,
            retries_on_parse_fail=1,
            timeout=60.0,
        )
        if result is None:
            return None
        return _validate_answer_pack(result, question["question_id"])

    first_pack = _run_attempt(lecture_only=False)
    if first_pack is None:
        return None

    first_guard = _evaluate_scope_guard(
        question_text=question["normalized_text"],
        answer_pack=first_pack,
        lecture_context=lecture_context,
        lecture_refs=lecture_refs,
    )
    if first_guard["passed"]:
        return {
            "answer_pack": first_pack,
            "lecture_context_refs": lecture_refs,
            "scope_guard": "passed",
            "scope_guard_reason": first_guard["reason"],
            "scope_review_required": False,
            "scope_guard_details": first_guard,
        }

    logger.warning(
        "[stage3_ai] scope guard retry for %s: %s",
        question["question_id"],
        first_guard["reason"],
    )
    retry_pack = _run_attempt(lecture_only=True)
    final_pack = retry_pack or first_pack
    final_guard = first_guard
    scope_status = "failed"
    if retry_pack is not None:
        final_guard = _evaluate_scope_guard(
            question_text=question["normalized_text"],
            answer_pack=retry_pack,
            lecture_context=lecture_context,
            lecture_refs=lecture_refs,
        )
        if final_guard["passed"]:
            scope_status = "passed_after_retry"
        else:
            logger.warning(
                "[stage3_ai] scope guard failed after retry for %s: %s",
                question["question_id"],
                final_guard["reason"],
            )

    return {
        "answer_pack": final_pack,
        "lecture_context_refs": lecture_refs,
        "scope_guard": scope_status,
        "scope_guard_reason": final_guard["reason"],
        "scope_review_required": scope_status == "failed",
        "scope_guard_details": final_guard,
    }


def _infer_difficulty(kps: list[str], sql: str) -> str:
    score = len(kps)
    if "CURSOR" in sql.upper() or "PROCEDURE" in sql.upper():
        score += 2
    if "CTE" in " ".join(kps) or "HAVING" in sql.upper():
        score += 1
    if score <= 2:
        return "简单"
    if score <= 4:
        return "中等"
    if score <= 6:
        return "较难"
    return "困难"


def _infer_sql_topics(sql: str) -> list[str]:
    topics = []
    u = sql.upper()
    if "JOIN" in u: topics.append("多表连接")
    if "GROUP BY" in u: topics.append("分组聚合")
    if "HAVING" in u: topics.append("HAVING筛选")
    if "EXISTS" in u or "IN (" in u: topics.append("子查询")
    if "WITH " in u: topics.append("CTE")
    if "CREATE PROCEDURE" in u: topics.append("存储过程")
    if "CREATE FUNCTION" in u: topics.append("自定义函数")
    if "CURSOR" in u: topics.append("游标")
    if "TRIGGER" in u: topics.append("触发器")
    if "VIEW" in u: topics.append("视图")
    return topics or ["基础查询"]


def _infer_join_chain(sql: str) -> str:
    tables = []
    for t in ["students", "grades", "classes", "courses", "teachers", "departments", "areas"]:
        if t in sql.lower():
            tables.append(t)
    return " → ".join(tables) if tables else "请参考SQL中的表连接"


def _infer_mistakes(sql: str, kps: list[str]) -> list[str]:
    m = []
    if "JOIN" in sql.upper(): m.append("缺少必要的中间表")
    if "GROUP BY" in sql.upper(): m.append("GROUP BY字段选择错误")
    if "HAVING" in sql.upper(): m.append("混淆WHERE和HAVING")
    return m or ["SQL语法或逻辑错误"]


def _short_text(value: str, limit: int = 90) -> str:
    text = re.sub(r"\s+", " ", (value or "")).strip()
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


                                                                
                                                  
                                                                

def _fallback_reference(question: dict[str, Any]) -> dict[str, Any]:
    """Use original hardcoded stage3 as fallback."""
    try:
        from scripts.stage3_exam_reference_builder import build_reference_pack
        return build_reference_pack(question)
    except Exception as e:
        logger.error(f"[stage3_ai] Fallback also failed: {e}")
        return {
            "question_type": "unknown",
            "params": {},
            "intent_explanation": "参考答案生成失败，需教师手动补充。",
            "knowledge_points": [],
            "primary_solution": {"sql": "-- TODO: 需手动编写", "notes": "AI和规则引擎均未能生成"},
            "equivalent_solutions": [],
            "wrong_examples": [],
            "scoring_rubric": [{"criterion": "待定", "points": 10}],
            "partial_credit_rules": [],
            "validation": {"method": "teacher_review_required", "checks": []},
        }


                                                                
                                                      
                                                                

def to_markdown(reference_doc: dict[str, Any]) -> str:
    lines = [
        f"# {reference_doc['paper']}卷 参考答案草案（AI生成）",
        "",
        f"- generated_at_utc: `{reference_doc['generated_at_utc']}`",
        f"- question_count: `{len(reference_doc['questions'])}`",
        f"- generation_method: `AI (Tongyi Qianwen)`",
        "",
    ]
    for q in reference_doc["questions"]:
        ap = q["answer_pack"]
        lines.append(f"## {q['question_id']} {q['section']}")
        lines.append(f"- 题目：{q['normalized_text']}")
        lines.append(f"- 题意解释：{ap.get('intent_explanation', '')}")
        lines.append(f"- 考点：{', '.join(ap.get('knowledge_points', []))}")
        lines.append("- 主参考答案：")
        lines.append("```sql")
        lines.append(ap.get("primary_solution", {}).get("sql", ""))
        lines.append("```")
        if ap.get("equivalent_solutions"):
            lines.append("- 其他解法：")
            for i, eq in enumerate(ap["equivalent_solutions"], start=1):
                lines.append(f"  - 解法{i}：{eq.get('notes', '')}")
                lines.append("```sql")
                lines.append(eq.get("sql", ""))
                lines.append("```")
        lines.append("- 常见错误与原因：")
        for w in ap.get("wrong_examples", []):
            lines.append(f"  - 错误：{w.get('example', '')}；原因：{w.get('reason', '')}")
        lines.append("- 评分细则：")
        for r in ap.get("scoring_rubric", []):
            lines.append(f"  - {r.get('criterion', '')}（{r.get('points', 0)}分）")
        lines.append("- 部分分规则：")
        for r in ap.get("partial_credit_rules", []):
            lines.append(f"  - {r.get('rule', '')}（{r.get('score_range', '')}）")
        lines.append("- 结果校验：")
        v = ap.get("validation", {})
        lines.append(f"  - 方法：{v.get('method', '')}")
        for c in v.get("checks", []):
            lines.append(f"  - 校验项：{c}")
        lines.append("")
    return "\n".join(lines)


                                                                
      
                                                                

def find_exam_docx() -> Path | None:
    """Find exam docx in the expected locations."""
    search_dirs = [
        ROOT / "data" / "raw" / "exams",
        ROOT / "data",
    ]
    for d in search_dirs:
        if not d.exists():
            continue
        for f in sorted(d.glob("*.docx")):
            if f.name.startswith("~$"):
                continue
            return f
    return None


def main(target_paper: str = "AB", model: str | None = None) -> None:
    EXAM_OUT.mkdir(parents=True, exist_ok=True)
    REF_OUT.mkdir(parents=True, exist_ok=True)
    settings = get_settings()
    selected_model = model or settings.llm_analysis_model or settings.llm_model or "qwen-plus-latest"

                 
    if not SCHEMA_KB.exists():
        raise FileNotFoundError(f"Missing Stage-2 output: {SCHEMA_KB}")
    schema_kb = json.loads(SCHEMA_KB.read_text(encoding="utf-8"))
    schema_summary = compress_schema_for_prompt(schema_kb)

                         
    exam_path = find_exam_docx()
    if exam_path is None:
        raise FileNotFoundError("No exam docx found in data/raw/exams/ or data/")
    logger.info(f"[stage3_ai] Using exam file: {exam_path}")

    lines = parse_docx_lines(exam_path)
    split = split_exam_sections(lines)
    qA = extract_questions(split["A"], "A")
    qB = extract_questions(split["B"], "B")

                                                              
    (EXAM_OUT / "exam_A_questions.json").write_text(
        json.dumps(qA, ensure_ascii=False, indent=2), encoding="utf-8")
    (EXAM_OUT / "exam_B_questions.json").write_text(
        json.dumps(qB, ensure_ascii=False, indent=2), encoding="utf-8")

                                        
    papers_to_gen = []
    if "A" in target_paper:
        papers_to_gen.append((qA, "A"))
    if "B" in target_paper:
        papers_to_gen.append((qB, "B"))

    if not papers_to_gen:
        logger.error(f"[stage3_ai] Invalid target_paper: {target_paper}")
        return

    logger.info(f"[stage3_ai] Using model: {selected_model}")
    logger.info(f"[stage3_ai] Generating references for paper(s): {[p[1] for p in papers_to_gen]}")
    _ensure_rag_knowledge_available()
    selected_papers = [paper_label for _, paper_label in papers_to_gen]
    reference_cache = _load_reference_cache(schema_summary, selected_papers)
    cache_dirty = False

                                                  
    ai_success = 0
    cache_hit_count = 0
    fallback_count = 0

    for paper_q, paper_label in papers_to_gen:
        ref_doc = {
            "paper": paper_label,
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "generation_method": "ai",
            "questions": [],
        }

        generated_questions: dict[str, dict[str, Any]] = {}
        pending_questions: list[dict[str, Any]] = []
        for q in paper_q:
            cached = _cached_reference_for_question(reference_cache, q, schema_summary)
            if cached is None:
                pending_questions.append(q)
                continue
            cache_hit_count += 1
            generated_questions[q["question_id"]] = _question_doc_from_generated(q, cached)
            logger.info(
                "[stage3_ai] Reference cache hit for %s (%s)",
                q["question_id"],
                cached.get("cache_source", "cache"),
            )

        worker_count = max(1, min(3, int(get_settings().llm_analysis_workers or 1)))
        try:
            from backend.app.services.ai_gateway.service import get_key_pool_size
            pool_size = get_key_pool_size()
            if pool_size > 1:
                worker_count = max(worker_count, min(pool_size, 3))
                logger.info("[stage3_ai] Scaling workers to %d (key pool size=%d)", worker_count, pool_size)
        except Exception:
            pass
        if pending_questions:
            with ThreadPoolExecutor(max_workers=worker_count) as executor:
                future_map = {
                    executor.submit(generate_reference_for_question, q, schema_summary, selected_model): q
                    for q in pending_questions
                }
                for future in as_completed(future_map):
                    q = future_map[future]
                    logger.info(f"[stage3_ai] Generating reference for {q['question_id']}...")
                    generated: dict[str, Any] | None
                    try:
                        generated = future.result()
                    except Exception as exc:
                        logger.warning(
                            "[stage3_ai] AI generation failed for %s: %s",
                            q["question_id"],
                            exc,
                        )
                        generated = None

                    if generated is not None:
                        ai_success += 1
                        answer_pack = generated["answer_pack"]
                        _cache_generated_reference(reference_cache, q, schema_summary, generated)
                        cache_dirty = True
                        logger.info(f"[stage3_ai] AI generated reference for {q['question_id']}")
                        logger.info(
                            f"[stage3_ai] {q['question_id']} intent: "
                            f"{_short_text(answer_pack.get('intent_explanation', q.get('normalized_text', '')))}"
                        )
                        logger.info(
                            f"[stage3_ai] {q['question_id']} points: "
                            f"{', '.join(answer_pack.get('knowledge_points', [])[:4]) or 'n/a'}"
                        )
                        logger.info(
                            f"[stage3_ai] {q['question_id']} validation: "
                            f"{_short_text(answer_pack.get('validation', {}).get('method', '')) or 'n/a'}"
                        )
                        if generated.get("scope_review_required"):
                            logger.warning(
                                "[stage3_ai] %s marked for teacher review by scope guard: %s",
                                q["question_id"],
                                generated.get("scope_guard_reason", "scope guard failed"),
                            )
                        generated_questions[q["question_id"]] = _question_doc_from_generated(q, generated)
                    else:
                        logger.warning(f"[stage3_ai] AI failed for {q['question_id']}, using fallback")
                        fallback_count += 1
                        generated_questions[q["question_id"]] = {
                            **q,
                            "answer_pack": _fallback_reference(q),
                            "max_score": 10,
                            "lecture_context_refs": [],
                            "scope_guard": "fallback",
                            "scope_guard_reason": "ai_generation_failed",
                            "scope_guard_details": {},
                            "scope_review_required": True,
                        }
        else:
            logger.info("[stage3_ai] All %s paper references served from cache", paper_label)

        ref_doc["questions"] = [
            generated_questions[q["question_id"]]
            for q in paper_q
            if q["question_id"] in generated_questions
        ]

                       
        ref_json = REF_OUT / f"exam_{paper_label}_reference.json"
        ref_md = REF_OUT / f"exam_{paper_label}_reference.md"
        ref_json.write_text(json.dumps(ref_doc, ensure_ascii=False, indent=2), encoding="utf-8")
        ref_md.write_text(to_markdown(ref_doc), encoding="utf-8")

                            
        per_q_dir = REF_OUT / paper_label
        per_q_dir.mkdir(parents=True, exist_ok=True)
        for q in ref_doc["questions"]:
            p = per_q_dir / f"{q['question_id']}.json"
            p.write_text(json.dumps(q, ensure_ascii=False, indent=2), encoding="utf-8")

        logger.info(f"[stage3_ai] Wrote {ref_json}")

    if reference_cache:
        if cache_dirty or not REFERENCE_CACHE_PATH.exists():
            _save_reference_cache(schema_summary, reference_cache)

             
    stage3_summary = ROOT / "artifacts" / "03_reference_answers" / "stage3_summary.md"
    stage3_summary.parent.mkdir(parents=True, exist_ok=True)
    stage3_summary.write_text(
        "\n".join([
            "# Stage 3 Summary (AI-Enhanced)",
            "",
            "## Completed",
            f"- Generated references for paper(s): {target_paper}",
            f"- Used Tongyi Qianwen ({selected_model}) to generate reference answer packages",
            "- Built scoring rubric + partial credit + validation per question",
            "- Wrote JSON and Markdown outputs for teacher review",
            "",
            "## Generation Stats",
            f"- Reference cache hits: {cache_hit_count}",
            f"- AI-generated references: {ai_success}",
            f"- Fallback (hardcoded) references: {fallback_count}",
            f"- Total questions: {cache_hit_count + ai_success + fallback_count}",
            "",
            "## Output Files",
            f"- `{EXAM_OUT / 'exam_A_questions.json'}`",
            f"- `{EXAM_OUT / 'exam_B_questions.json'}`",
            f"- `{REF_OUT / 'exam_A_reference.json'}`",
            f"- `{REF_OUT / 'exam_B_reference.json'}`",
        ]),
        encoding="utf-8",
    )

    print(f"[stage3_ai] Done! Cache={cache_hit_count}, AI={ai_success}, Fallback={fallback_count}")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--paper", default="AB", help="Which paper(s) to generate: A, B, or AB")
    parser.add_argument("--model", default=None, help="Optional LLM model override")
    args = parser.parse_args()
    main(target_paper=args.paper.upper(), model=args.model)

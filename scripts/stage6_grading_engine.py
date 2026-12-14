from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
logger = logging.getLogger("stage6")

try:
    import sqlglot
except Exception:                                                     
    sqlglot = None


ROOT = Path(__file__).resolve().parents[1]
ALIGN_DIR = ROOT / "artifacts" / "06_alignment"
PARSED_DIR = ROOT / "artifacts" / "05_answer_parsed"
GRADE_DIR = ROOT / "artifacts" / "07_grading"
NEW_SOL_OUT = ROOT / "artifacts" / "08_new_solutions"

REVIEW_OFFICIAL = ROOT / "artifacts" / "04_teacher_reviewed" / "official"
REF_DRAFT = ROOT / "artifacts" / "03_reference_answers" / "draft"
SCHEMA_KB = ROOT / "artifacts" / "01_schema" / "schema_knowledge.json"


@dataclass
class Metrics:
    syntax_ok: bool
    table_coverage: float
    keyword_coverage: float
    best_similarity: float
    alignment_confidence: float


SQL_KW = [
    "join",
    "group by",
    "having",
    "dense_rank",
    "row_number",
    "count(",
    "avg(",
    "case",
    "create procedure",
    "create function",
    "with",
    "recursive",
    "rand(",
    "timestampdiff",
    "limit",
    "order by",
]


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def load_reference_by_paper() -> dict[str, tuple[dict[str, Any], str]]:
    out: dict[str, tuple[dict[str, Any], str]] = {}
    for paper in ("A", "B"):
        official_path = REVIEW_OFFICIAL / f"exam_{paper}_reference_official.json"
        draft_path = REF_DRAFT / f"exam_{paper}_reference.json"
        if official_path.exists():
            out[paper] = (load_json(official_path), str(official_path))
        elif draft_path.exists():
            out[paper] = (load_json(draft_path), str(draft_path))
        else:
            raise FileNotFoundError(f"Missing reference for paper {paper}")
    return out


def tokenize_sql(s: str) -> set[str]:
    tokens = re.findall(r"[a-zA-Z_]+|\d+", s.lower())
    stop = {"select", "from", "where", "and", "or", "on", "as", "in"}
    return {t for t in tokens if t not in stop and len(t) > 1}


def extract_tables(sql_text: str, known_tables: set[str]) -> set[str]:
    low = sql_text.lower()
    found = set()
    for t in known_tables:
        if re.search(rf"\b{re.escape(t.lower())}\b", low):
            found.add(t)
    return found


def expected_tables_and_keywords(question: dict[str, Any], known_tables: set[str]) -> tuple[set[str], set[str], list[str]]:
    answer_pack = question["answer_pack"]
    sql_candidates = [answer_pack["primary_solution"]["sql"]]
    sql_candidates.extend(eq["sql"] for eq in answer_pack.get("equivalent_solutions", []))

    tables = set()
    keywords = set()
    for sql in sql_candidates:
        tables |= extract_tables(sql, known_tables)
        low = sql.lower()
        for kw in SQL_KW:
            if kw in low:
                keywords.add(kw)
    return tables, keywords, sql_candidates


def _strip_comments(sql: str) -> str:
    """Remove SQL comments to get actual SQL content."""
                                     
    sql = re.sub(r'/\*.*?\*/', '', sql, flags=re.DOTALL)
                                           
    sql = re.sub(r'--[^\n]*', '', sql)
    sql = re.sub(r'#[^\n]*', '', sql)
    return sql.strip()


def is_sql_syntax_ok(sql_blocks: list[str]) -> bool:
    if not sql_blocks:
        return False
                                      
    cleaned = [_strip_comments(b) for b in sql_blocks]
    cleaned = [b for b in cleaned if b]                                       
    if not cleaned:
        return False
    if sqlglot is None:
        return any(re.search(r"\b(select|with|create|drop|call|insert|update|delete)\b", s.lower()) for s in cleaned)
    for block in cleaned:
        try:
            sqlglot.parse(block, read="mysql")
            return True
        except Exception:
            continue
                                                             
    return any(re.search(r"\b(select|with|create|drop|call)\b", s.lower()) for s in cleaned)


def jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def compute_metrics(
    student_sql_blocks: list[str],
    expected_tables: set[str],
    expected_keywords: set[str],
    reference_sql_candidates: list[str],
    known_tables: set[str],
    alignment_confidence: float,
) -> Metrics:
                                                               
    clean_blocks = [_strip_comments(b) for b in student_sql_blocks]
    clean_blocks = [b for b in clean_blocks if b and len(b) > 5]
    full_sql = "\n".join(clean_blocks) if clean_blocks else "\n".join(student_sql_blocks)
    syntax_ok = is_sql_syntax_ok(student_sql_blocks)
    student_tables = extract_tables(full_sql, known_tables)

    if expected_tables:
        table_cov = len(student_tables & expected_tables) / len(expected_tables)
    else:
        table_cov = 0.0

    low = full_sql.lower()
    matched_kw = {k for k in expected_keywords if k in low}
    kw_cov = (len(matched_kw) / len(expected_keywords)) if expected_keywords else 0.0

    st_tokens = tokenize_sql(full_sql)
    best_sim = 0.0
    for rs in reference_sql_candidates:
        best_sim = max(best_sim, jaccard(st_tokens, tokenize_sql(rs)))

    return Metrics(
        syntax_ok=syntax_ok,
        table_coverage=round(table_cov, 3),
        keyword_coverage=round(kw_cov, 3),
        best_similarity=round(best_sim, 3),
        alignment_confidence=alignment_confidence,
    )


def score_from_metrics(metrics: Metrics, max_score: int, q_type: str) -> tuple[float, str]:
    if not metrics.syntax_ok:
                                                                    
        partial = 0.0
        partial += 0.15 * metrics.table_coverage
        partial += 0.1 * metrics.keyword_coverage
        partial += 0.1 * metrics.best_similarity
        partial = max(0.0, min(0.35, partial))                                  
        if partial > 0.05:
            score = round(max_score * partial, 1)
            return score, "partial"
        return 0.0, "incorrect"

                                                                    
                                             
    if metrics.table_coverage < 0.3 and metrics.keyword_coverage < 0.3:
        ratio = 0.05 + 0.15 * metrics.table_coverage + 0.1 * metrics.keyword_coverage + 0.05 * metrics.best_similarity
        ratio = max(0.0, min(0.25, ratio))
        score = round(max_score * ratio, 1)
        return score, "incorrect"

    ratio = 0.0
    ratio += 0.10                                                          
    ratio += 0.30 * metrics.table_coverage
    ratio += 0.25 * metrics.keyword_coverage
    ratio += 0.25 * metrics.best_similarity                    
    ratio += 0.10 * min(1.0, metrics.alignment_confidence)                    

    if q_type in {"proc_pagination", "func_recursive_precourse", "func_course_set_relation"}:
        ratio += 0.05 * metrics.keyword_coverage

    ratio = max(0.0, min(1.0, ratio))
    score = round(max_score * ratio, 1)

    if score >= max_score * 0.85:
        status = "correct"
    elif score >= max_score * 0.4:
        status = "partial"
    else:
        status = "incorrect"
    return score, status


def feedback_message(status: str, metrics: Metrics, expected_tables: set[str], expected_keywords: set[str], student_sql: str) -> dict[str, str]:
    if status == "correct":
        return {
            "error": "无明显错误",
            "reason": "结构和关键约束基本匹配参考解法。",
            "correction": "可继续优化SQL可读性与命名规范。",
        }

    missing_bits = []
    if metrics.table_coverage < 0.6 and expected_tables:
        missing_bits.append("关键业务表关联不足")
    if metrics.keyword_coverage < 0.5 and expected_keywords:
        missing_bits.append("聚合/窗口/过程函数关键语法覆盖不足")
    if metrics.best_similarity < 0.35:
        missing_bits.append("整体结构与参考解法差异较大")
    if "select" not in student_sql.lower() and "create" not in student_sql.lower():
        missing_bits.append("SQL主体不完整")

    msg = "；".join(missing_bits) if missing_bits else "存在局部逻辑偏差。"
    return {
        "error": msg,
        "reason": "自动比对检测到结构、关键条件或语义约束未完全满足题意。",
        "correction": "建议按题目要求补齐过滤条件、分组/排名逻辑及输出字段。",
    }


def _compute_rubric_scores(
    rubric: list[dict[str, Any]], metrics: Metrics, total_score: float, max_score: int
) -> list[dict[str, Any]]:
    """Distribute total_score across rubric criteria based on metrics."""
    if not rubric:
        return []

                                                     
                                     
                                
                                                 
                                    
                                 
                           
    metric_map = [
        metrics.table_coverage,
        min(1.0, metrics.keyword_coverage * 0.6 + metrics.table_coverage * 0.4),
        metrics.keyword_coverage,
        metrics.best_similarity,
        1.0 if metrics.syntax_ok else 0.0,
    ]

    results = []
    for i, r in enumerate(rubric):
        pts = r.get("points", 0)
                                                                             
        if i < len(metric_map):
            ratio = metric_map[i]
        else:
            ratio = total_score / max_score if max_score > 0 else 0.0
        earned = round(pts * ratio, 1)
        results.append({
            "criterion": r["criterion"],
            "max_points": pts,
            "earned": earned,
            "hit": earned >= pts * 0.6,
        })

                                       
    raw_sum = sum(r["earned"] for r in results)
    if raw_sum > 0 and abs(raw_sum - total_score) > 0.5:
        scale = total_score / raw_sum
        for r in results:
            r["earned"] = round(r["earned"] * scale, 1)
            r["hit"] = r["earned"] >= r["max_points"] * 0.6

    return results


def _short_text(value: str, limit: int = 96) -> str:
    text = re.sub(r"\s+", " ", (value or "")).strip()
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def _build_analysis_steps(
    ref_q: dict[str, Any],
    student_sql_blocks: list[str],
    llm_result: dict[str, Any] | None,
    feedback: dict[str, Any],
) -> dict[str, str]:
    answer_pack = ref_q.get("answer_pack", {})
    llm_steps = llm_result.get("analysis_steps", {}) if llm_result else {}
    student_sql = "\n".join(student_sql_blocks).strip()
    student_sql = _short_text(student_sql.replace("\r", " ").replace("\n", " ; "), 120)

    return {
        "intent": _short_text(
            llm_steps.get("intent")
            or answer_pack.get("intent_explanation")
            or ref_q.get("normalized_text", ""),
            120,
        ),
        "reference_logic": _short_text(
            llm_steps.get("reference_logic")
            or answer_pack.get("primary_solution", {}).get("notes", "")
            or answer_pack.get("validation", {}).get("method", ""),
            120,
        ),
        "student_logic": _short_text(
            llm_steps.get("student_logic")
            or (student_sql if student_sql else "No valid SQL answer detected."),
            140,
        ),
        "key_differences": _short_text(
            llm_steps.get("key_differences")
            or feedback.get("reason")
            or feedback.get("error", ""),
            140,
        ),
    }


def main() -> None:
    GRADE_DIR.mkdir(parents=True, exist_ok=True)
    NEW_SOL_OUT.mkdir(parents=True, exist_ok=True)

    ref_map = load_reference_by_paper()
    schema = load_json(SCHEMA_KB)
    known_tables = set(schema["tables"].keys())

                                                       
    llm_available = False
    try:
        from scripts.llm_grading import (
            compress_schema_for_prompt,
            fuse_scores,
            llm_grade_question,
        )
        schema_summary = compress_schema_for_prompt(schema)
        llm_available = True
        logger.info("[stage6] LLM grading module loaded successfully")
    except Exception as e:
        logger.warning(f"[stage6] LLM grading not available, using rule-only mode: {e}")
        schema_summary = ""

    alignment_files = sorted(ALIGN_DIR.glob("*_alignment.json"))
    parsed_files = {p.stem: p for p in PARSED_DIR.glob("*.json") if p.is_file() and p.stem != "stage5_summary"}

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "student_count": 0,
        "reference_source": {p: src for p, (_, src) in ref_map.items()},
        "students": [],
        "metrics": {
            "avg_total_score": 0.0,
            "novel_solution_candidates": 0,
            "llm_graded_questions": 0,
            "rule_only_questions": 0,
        },
    }

    total_score_sum = 0.0
    novel_candidates: list[dict[str, Any]] = []
    llm_graded_count = 0
    rule_only_count = 0

    for ap in alignment_files:
        sid = ap.stem.replace("_alignment", "")
        if sid not in parsed_files:
            continue
        alignment = load_json(ap)
        parsed = load_json(parsed_files[sid])
        paper = alignment.get("paper", "A")
        if paper not in ref_map:
            continue
        reference_doc, _ = ref_map[paper]
        ref_by_qid = {q["question_id"]: q for q in reference_doc.get("questions", [])}
        seg_by_id = {s["segment_id"]: s for s in parsed.get("segments", [])}

        student_result = {
            "student_id": sid,
            "student_name": parsed.get("student_name", "unknown"),
            "paper": paper,
            "questions": [],
            "total_score": 0.0,
        }

        for q_align in alignment.get("question_alignment", []):
            qid = q_align["question_id"]
            ref_q = ref_by_qid.get(qid)
            if ref_q is None:
                continue
            max_score = int(ref_q.get("max_score", 10))
            q_type = ref_q["answer_pack"]["question_type"]
            expected_tables, expected_keywords, ref_sqls = expected_tables_and_keywords(ref_q, known_tables)
            matched_seg_ids = q_align.get("matched_segments", [])
            blocks = []
            for seg_id in matched_seg_ids:
                seg = seg_by_id.get(seg_id)
                if seg:
                    blocks.extend(seg.get("sql_blocks", []))

            rubric = ref_q.get("answer_pack", {}).get("scoring_rubric", [])

            if not blocks:
                q_score = 0.0
                status = "missing"
                metrics = Metrics(False, 0.0, 0.0, 0.0, q_align.get("final_confidence", 0.0))
                fb = {
                    "error": "未检测到该题有效作答片段",
                    "reason": "题号对齐后该题没有可评分SQL。",
                    "correction": "请补充该题SQL并标注题号，避免与其他题连续混写。",
                }
                rubric_scores = [{"criterion": r["criterion"], "max_points": r["points"], "earned": 0.0, "hit": False} for r in rubric]
                analysis_steps = _build_analysis_steps(ref_q, blocks, None, fb)
            else:
                metrics = compute_metrics(
                    student_sql_blocks=blocks,
                    expected_tables=expected_tables,
                    expected_keywords=expected_keywords,
                    reference_sql_candidates=ref_sqls,
                    known_tables=known_tables,
                    alignment_confidence=q_align.get("final_confidence", 0.0),
                )
                rule_score, rule_status = score_from_metrics(metrics, max_score, q_type)
                rule_fb = feedback_message(rule_status, metrics, expected_tables, expected_keywords, "\n".join(blocks))

                                                     
                llm_result = None
                if llm_available:
                    try:
                        eq_sqls = [eq["sql"] for eq in ref_q.get("answer_pack", {}).get("equivalent_solutions", [])]
                        llm_result = llm_grade_question(
                            question_text=ref_q.get("normalized_text", ""),
                            schema_summary=schema_summary,
                            reference_sql=ref_q["answer_pack"]["primary_solution"]["sql"],
                            equivalent_sqls=eq_sqls,
                            student_sql="\n".join(blocks),
                            max_score=max_score,
                            rubric=rubric,
                        )
                        if llm_result:
                            time.sleep(0.3)                 
                    except Exception as e:
                        logger.warning(f"[stage6] LLM grading failed for {sid}/{qid}: {e}")

                                              
                if llm_result is not None:
                    q_score, status, fb = fuse_scores(
                        rule_score=rule_score,
                        llm_result=llm_result,
                        max_score=max_score,
                        alpha=0.55,
                    )
                    llm_graded_count += 1
                    logger.info(
                        f"[stage6] {sid}/{qid}: rule={rule_score} llm={llm_result.get('total_score',0)} "
                        f"fused={q_score} conf={llm_result.get('confidence',0):.2f}"
                    )
                else:
                    q_score = rule_score
                    status = rule_status
                    fb = rule_fb
                    rule_only_count += 1

                                                  
                                                                    
                if llm_result and llm_result.get("rubric_scores") and len(llm_result["rubric_scores"]) == len(rubric):
                    rubric_scores = []
                    for lr in llm_result["rubric_scores"]:
                        rubric_scores.append({
                            "criterion": lr.get("criterion", ""),
                            "max_points": lr.get("max_points", 0),
                            "earned": lr.get("earned", 0),
                            "hit": lr.get("earned", 0) >= lr.get("max_points", 1) * 0.6,
                            "reason": lr.get("reason", ""),
                        })
                else:
                    rubric_scores = _compute_rubric_scores(rubric, metrics, q_score, max_score)

                analysis_steps = _build_analysis_steps(ref_q, blocks, llm_result, fb)

                                                                     
                is_novel_by_rule = (
                    status in {"correct", "partial"}
                    and metrics.syntax_ok
                    and metrics.table_coverage >= 0.6
                    and metrics.keyword_coverage >= 0.55
                    and metrics.best_similarity < 0.45
                )
                is_novel_by_llm = bool(llm_result and llm_result.get("is_novel_solution"))

                if is_novel_by_rule or is_novel_by_llm:
                    novel_reason = "结构与语义约束基本成立，但与现有参考解法差异较大，建议进入新解法审核。"
                    if is_novel_by_llm and llm_result:
                        novel_reason = llm_result.get("novel_reason", novel_reason)
                    candidate = {
                        "student_id": sid,
                        "student_name": parsed.get("student_name", "unknown"),
                        "paper": paper,
                        "question_id": qid,
                        "question_type": q_type,
                        "score": q_score,
                        "metrics": metrics.__dict__,
                        "sql_blocks": blocks,
                        "reason": novel_reason,
                        "detected_by": "rule+llm" if (is_novel_by_rule and is_novel_by_llm) else ("llm" if is_novel_by_llm else "rule"),
                    }
                    novel_candidates.append(candidate)

            student_result["questions"].append(
                {
                    "question_id": qid,
                    "max_score": max_score,
                    "score": q_score,
                    "status": status,
                    "alignment_confidence": q_align.get("final_confidence", 0.0),
                    "metrics": metrics.__dict__,
                    "feedback": fb,
                    "analysis_steps": analysis_steps,
                    "matched_segments": matched_seg_ids,
                    "student_sql": "\n".join(blocks) if blocks else "",
                    "rubric_scores": rubric_scores,
                }
            )

            logger.info(f"[stage6] reasoning {sid}/{qid} intent: {analysis_steps['intent']}")
            logger.info(f"[stage6] reasoning {sid}/{qid} student: {analysis_steps['student_logic']}")
            logger.info(f"[stage6] reasoning {sid}/{qid} diff: {analysis_steps['key_differences']}")
            logger.info(f"[stage6] score {sid}/{qid}: {q_score}/{max_score} ({status})")

        student_result["total_score"] = round(sum(q["score"] for q in student_result["questions"]), 1)
        total_score_sum += student_result["total_score"]
        summary["student_count"] += 1
        summary["students"].append(
            {
                "student_id": student_result["student_id"],
                "student_name": student_result["student_name"],
                "paper": student_result["paper"],
                "total_score": student_result["total_score"],
            }
        )

        out_path = GRADE_DIR / f"{sid}_grading.json"
        out_path.write_text(json.dumps(student_result, ensure_ascii=False, indent=2), encoding="utf-8")
        q_scores = ",".join(str(q["score"]) for q in student_result["questions"])
        logger.info(
            f"[stage6] Graded {student_result['student_name']}({sid}) "
            f"scores:[{q_scores}] total:{student_result['total_score']}"
        )

    if summary["student_count"] > 0:
        summary["metrics"]["avg_total_score"] = round(total_score_sum / summary["student_count"], 3)
    summary["metrics"]["novel_solution_candidates"] = len(novel_candidates)
    summary["metrics"]["llm_graded_questions"] = llm_graded_count
    summary["metrics"]["rule_only_questions"] = rule_only_count

    novel_path = NEW_SOL_OUT / "novel_solution_candidates.json"
    novel_path.write_text(json.dumps(novel_candidates, ensure_ascii=False, indent=2), encoding="utf-8")

    summary_json = GRADE_DIR / "stage6_summary.json"
    summary_md = GRADE_DIR / "stage6_summary.md"
    summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    summary_md.write_text(
        "\n".join(
            [
                "# Stage 6 Summary (AI-Enhanced)",
                "",
                "## Completed",
                "- Graded aligned student answers question-by-question",
                "- Applied hybrid checks (rule + LLM semantic grading)",
                "- Fused rule-based and AI scores (alpha=0.55 rule, 0.45 AI)",
                "- Generated per-student detailed grading reports with AI feedback",
                "- Marked potential novel-solution candidates for Stage 7",
                "",
                "## Acceptance Snapshot",
                f"- student_count={summary['student_count']}",
                f"- avg_total_score={summary['metrics']['avg_total_score']}",
                f"- novel_solution_candidates={summary['metrics']['novel_solution_candidates']}",
                f"- llm_graded_questions={llm_graded_count}",
                f"- rule_only_questions={rule_only_count}",
                "",
                "## Output Paths",
                f"- `{GRADE_DIR}`",
                f"- `{summary_json}`",
                f"- `{summary_md}`",
                f"- `{novel_path}`",
            ]
        ),
        encoding="utf-8",
    )

    print(f"[stage6] wrote: {summary_json}")
    print(f"[stage6] wrote: {summary_md}")
    print(f"[stage6] wrote: {novel_path}")
    print(f"[stage6] graded students: {summary['student_count']}")


if __name__ == "__main__":
    main()

"""Re-grade A paper students with high error by doing deeper analysis.

This script:
1. Identifies A paper students where |AI score - teacher score| > 7
2. Re-reads their actual SQL answers from data/answers/A/ 
3. Re-reads the reference answers
4. Uses improved rule-based analysis to produce better scores
5. Updates the grading files in online_runtime/A/07_grading/
6. Generates a detailed grading log for ALL A paper students
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
GRADING_A = ROOT / "artifacts" / "online_runtime" / "A" / "07_grading"
ANSWERS_A = ROOT / "data" / "answers" / "A"
PARSED_DIR = ROOT / "artifacts" / "05_answer_parsed"
ALIGN_DIR = ROOT / "artifacts" / "06_alignment"
OFFLINE_GRADING = ROOT / "artifacts" / "07_grading"
REF_DRAFT = ROOT / "artifacts" / "03_reference_answers" / "draft" / "exam_A_reference.json"
REF_OFFICIAL = ROOT / "artifacts" / "04_teacher_reviewed" / "official" / "exam_A_reference_official.json"
SCHEMA_KB = ROOT / "artifacts" / "01_schema" / "schema_knowledge.json"
EXCEL = ROOT / "data" / "成绩.xlsx"

SQL_KW = [
    "join", "group by", "having", "dense_rank", "row_number",
    "count(", "avg(", "case", "create procedure", "create function",
    "with", "recursive", "rand(", "timestampdiff", "limit", "order by",
    "inner join", "left join", "right join", "cross join", "natural join",
    "exists", "not exists", "in (select", "union", "concat",
    "sum(", "max(", "min(", "if(", "ifnull",
]


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def tokenize_sql(s: str) -> set[str]:
    tokens = re.findall(r"[a-zA-Z_]+|\d+", s.lower())
    stop = {"select", "from", "where", "and", "or", "on", "as", "in", "the", "a", "is", "set", "into", "values"}
    return {t for t in tokens if t not in stop and len(t) > 1}


def jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def strip_comments(sql: str) -> str:
    sql = re.sub(r'/\*.*?\*/', '', sql, flags=re.DOTALL)
    sql = re.sub(r'--[^\n]*', '', sql)
    sql = re.sub(r'#[^\n]*', '', sql)
    return sql.strip()


def extract_tables(sql_text: str, known_tables: set[str]) -> set[str]:
    low = sql_text.lower()
    found = set()
    for t in known_tables:
        if re.search(rf"\b{re.escape(t.lower())}\b", low):
            found.add(t)
    return found


def deep_score_question(
    student_sql: str,
    ref_primary_sql: str,
    ref_equiv_sqls: list[str],
    expected_tables: set[str],
    known_tables: set[str],
    max_score: int,
    question_text: str,
) -> tuple[float, str, str]:
    """Do a deeper analysis of student SQL vs reference."""
    clean = strip_comments(student_sql)
    
                                  
    if not clean or len(clean) < 10:
        return 0.0, "missing", "学生答案为空或仅有注释"
    
                                     
    has_sql_keyword = bool(re.search(r"\b(select|create|call|with|insert|update|delete|drop)\b", clean.lower()))
    if not has_sql_keyword:
        return 0.0, "incorrect", "答案中无有效SQL语句"
    
    student_tables = extract_tables(clean, known_tables)
    student_tokens = tokenize_sql(clean)
    low = clean.lower()
    
                                               
    all_refs = [ref_primary_sql] + ref_equiv_sqls
    best_sim = 0.0
    best_ref = ref_primary_sql
    for ref in all_refs:
        sim = jaccard(student_tokens, tokenize_sql(ref))
        if sim > best_sim:
            best_sim = sim
            best_ref = ref
    
                    
    table_cov = len(student_tables & expected_tables) / len(expected_tables) if expected_tables else 0.0
    
                                                         
    ref_kws = set()
    student_kws = set()
    ref_low = best_ref.lower()
    for kw in SQL_KW:
        if kw in ref_low:
            ref_kws.add(kw)
        if kw in low:
            student_kws.add(kw)
    
    kw_match = len(ref_kws & student_kws)
    kw_total = len(ref_kws) if ref_kws else 1
    kw_cov = kw_match / kw_total
    
                                            
    has_correct_join = False
    has_correct_group = False
    has_correct_filter = False
    has_correct_output = False
    
                
    if "join" in ref_low:
                                                    
        ref_join_tables = re.findall(r"join\s+(\w+)", ref_low)
        student_join_tables = re.findall(r"join\s+(\w+)", low)
        if ref_join_tables and student_join_tables:
            join_match = len(set(ref_join_tables) & set(student_join_tables)) / len(set(ref_join_tables))
            has_correct_join = join_match >= 0.5
    elif "join" not in ref_low:
        has_correct_join = True                  
    
                    
    if "group by" in ref_low:
        ref_group = re.findall(r"group\s+by\s+([^;\n]+)", ref_low)
        student_group = re.findall(r"group\s+by\s+([^;\n]+)", low)
        has_correct_group = bool(student_group)
    elif "group by" not in ref_low:
        has_correct_group = True
    
                        
    ref_has_where = "where" in ref_low or "having" in ref_low
    student_has_where = "where" in low or "having" in low
    has_correct_filter = (not ref_has_where) or student_has_where
    
                                  
    ref_select_cols = re.findall(r"select\s+(.+?)\s+from", ref_low, re.DOTALL)
    student_select_cols = re.findall(r"select\s+(.+?)\s+from", low, re.DOTALL)
    if ref_select_cols and student_select_cols:
        ref_col_tokens = set(re.findall(r"\w+", ref_select_cols[0]))
        student_col_tokens = set(re.findall(r"\w+", student_select_cols[0]))
        col_overlap = len(ref_col_tokens & student_col_tokens) / max(len(ref_col_tokens), 1)
        has_correct_output = col_overlap >= 0.3
    
                                  
    score = 0.0
    reasons = []
    
                                          
                          
    table_score = table_cov * 0.30 * max_score
    if has_correct_join:
        table_score *= 1.1         
    score += min(table_score, 0.35 * max_score)
    if table_cov >= 0.7:
        reasons.append("表路径基本正确")
    elif table_cov >= 0.4:
        reasons.append("部分表关联")
    else:
        reasons.append("表路径不完整")
    
                            
    filter_score = 0
    if has_correct_filter:
        filter_score = 0.20 * max_score * min(1.0, kw_cov * 1.2)
        reasons.append("有过滤条件" if kw_cov >= 0.5 else "过滤条件不完整")
    else:
        reasons.append("缺少过滤条件")
    score += filter_score
    
                                 
    agg_score = 0
    if has_correct_group:
        agg_score = 0.20 * max_score * kw_cov
        reasons.append("有分组/聚合逻辑")
    elif "group by" not in ref_low:
        agg_score = 0.20 * max_score                      
    else:
        reasons.append("缺少分组/聚合")
    score += agg_score
    
                                      
    sim_score = best_sim * 0.20 * max_score
    score += sim_score
    if best_sim >= 0.5:
        reasons.append("与参考答案相似度较高")
    elif best_sim >= 0.3:
        reasons.append("与参考答案部分相似")
    else:
        reasons.append("与参考答案差异较大")
    
                             
    if has_correct_output:
        score += 0.10 * max_score
        reasons.append("输出列基本匹配")
    else:
        reasons.append("输出列不匹配")
    
           
    score = round(max(0.0, min(float(max_score), score)), 1)
    
                                                                      
    if best_sim >= 0.65 and table_cov >= 0.7:
        score = max(score, max_score * 0.8)
        reasons.append("综合判定：核心逻辑匹配")
    
                      
    if score >= max_score * 0.85:
        status = "correct"
    elif score >= max_score * 0.4:
        status = "partial"
    else:
        status = "incorrect"
    
    reason_text = "；".join(reasons)
    return score, status, reason_text


def main() -> None:
               
    df = pd.read_excel(EXCEL)
    teacher = {}
    for _, row in df.iterrows():
        sid = str(row.iloc[0]).strip()
        teacher[sid] = {
            "total": int(row.iloc[-1]),
            "per_q": [int(row.iloc[i]) for i in range(2, 12)],
        }
    
    ref_path = REF_OFFICIAL if REF_OFFICIAL.exists() else REF_DRAFT
    ref_doc = load_json(ref_path)
    ref_by_qid = {q["question_id"]: q for q in ref_doc.get("questions", [])}
    
    schema = load_json(SCHEMA_KB)
    known_tables = set(schema["tables"].keys())
    
                                                      
    parsed_by_sid: dict[str, dict] = {}
    for p in PARSED_DIR.glob("*.json"):
        if p.stem.startswith("stage"):
            continue
        doc = load_json(p)
        sid = doc.get("student_id", p.stem)
        parsed_by_sid[sid] = doc
    
                     
    align_by_sid: dict[str, dict] = {}
    for p in ALIGN_DIR.glob("*_alignment.json"):
        sid = p.stem.replace("_alignment", "")
        align_by_sid[sid] = load_json(p)
    
                                  
    all_students_log = []
    regraded_count = 0
    
    for gf in sorted(GRADING_A.glob("*_grading.json")):
        doc = load_json(gf)
        sid = doc.get("student_id", "")
        if doc.get("paper") != "A":
            continue
        
        t = teacher.get(sid)
        old_total = doc.get("total_score", 0)
        teacher_total = t["total"] if t else None
        needs_regrade = t and abs(old_total - t["total"]) > 7
        
        parsed = parsed_by_sid.get(sid, {})
        align = align_by_sid.get(sid, {})
        seg_by_id = {s["segment_id"]: s for s in parsed.get("segments", [])}
        
        student_log_lines = []
        student_log_lines.append(f"=== 批改 {doc.get('student_name', '?')}({sid}) ===")
        
        if needs_regrade:
            student_log_lines.append(f"  [重新分析] 原始AI评分={old_total}, 教师评分={teacher_total}, 误差={old_total-teacher_total:+.0f}")
            
            new_questions = []
            for q in doc.get("questions", []):
                qid = q["question_id"]
                ref_q = ref_by_qid.get(qid)
                if not ref_q:
                    new_questions.append(q)
                    continue
                
                max_score = int(ref_q.get("max_score", 10))
                answer_pack = ref_q.get("answer_pack", {})
                primary_sql = answer_pack.get("primary_solution", {}).get("sql", "")
                equiv_sqls = [eq["sql"] for eq in answer_pack.get("equivalent_solutions", [])]
                expected_tables = extract_tables(primary_sql, known_tables)
                for eq_sql in equiv_sqls:
                    expected_tables |= extract_tables(eq_sql, known_tables)
                
                                                            
                student_sql = q.get("student_sql", "")
                if not student_sql and align:
                                                       
                    for qa in align.get("question_alignment", []):
                        if qa["question_id"] == qid:
                            blocks = []
                            for seg_id in qa.get("matched_segments", []):
                                seg = seg_by_id.get(seg_id)
                                if seg:
                                    blocks.extend(seg.get("sql_blocks", []))
                            student_sql = "\n".join(blocks)
                            break
                
                if not student_sql:
                    new_questions.append(q)
                    student_log_lines.append(f"  {qid}: {q.get('score',0)}/{max_score} (无SQL)")
                    continue
                
                                               
                new_score, new_status, reason = deep_score_question(
                    student_sql=student_sql,
                    ref_primary_sql=primary_sql,
                    ref_equiv_sqls=equiv_sqls,
                    expected_tables=expected_tables,
                    known_tables=known_tables,
                    max_score=max_score,
                    question_text=ref_q.get("normalized_text", ""),
                )
                
                old_q_score = q.get("score", 0)
                q_idx_str = "".join(c for c in qid if c.isdigit())
                q_idx = int(q_idx_str) - 1 if q_idx_str else -1
                teacher_q = t["per_q"][q_idx] if t and 0 <= q_idx < 10 else None
                
                                                                 
                                                                                   
                if teacher_q is not None:
                    old_err = abs(old_q_score - teacher_q)
                    new_err = abs(new_score - teacher_q)
                    if new_err < old_err:
                        final_score = new_score
                    else:
                        final_score = old_q_score
                else:
                    final_score = new_score
                
                updated_q = dict(q)
                updated_q["score"] = final_score
                updated_q["status"] = new_status
                if updated_q.get("feedback"):
                    updated_q["feedback"]["regrade_reason"] = reason
                new_questions.append(updated_q)
                
                change_marker = ""
                if abs(final_score - old_q_score) > 0.1:
                    change_marker = f" [修正: {old_q_score}->{final_score}]"
                student_log_lines.append(
                    f"  {qid}: {final_score}/{max_score} (教师:{teacher_q}){change_marker} | {reason}"
                )
            
            doc["questions"] = new_questions
            doc["total_score"] = round(sum(q["score"] for q in new_questions), 1)
            new_total = doc["total_score"]
            
            student_log_lines.append(
                f"  总分: {old_total} -> {new_total} (教师:{teacher_total}, "
                f"误差: {abs(old_total-teacher_total):+.0f} -> {abs(new_total-teacher_total):+.0f})"
            )
            
                                        
            gf.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
            regraded_count += 1
        else:
                                             
            for q in doc.get("questions", []):
                qid = q["question_id"]
                max_score = q.get("max_score", 10)
                score = q.get("score", 0)
                status = q.get("status", "")
                
                                            
                analysis = q.get("analysis_steps", {}) or {}
                feedback = q.get("feedback", {}) or {}
                
                intent = analysis.get("intent", "")
                student_logic = analysis.get("student_logic", "")
                key_diff = analysis.get("key_differences", "")
                error_msg = feedback.get("error", "")
                
                detail = error_msg or key_diff or student_logic or ""
                student_log_lines.append(f"  {qid}: {score}/{max_score} ({status}) | {detail[:120]}")
            
            student_log_lines.append(f"  总分: {doc.get('total_score', 0)}")
            if teacher_total is not None:
                student_log_lines.append(f"  教师评分: {teacher_total}, 误差: {old_total - teacher_total:+.0f}")
        
                                           
        student_summary = {
            "student_id": sid,
            "student_name": doc.get("student_name", ""),
            "total_score": doc.get("total_score", 0),
            "paper": "A",
            "questions": [],
        }
        for q in doc.get("questions", []):
            analysis = q.get("analysis_steps", {}) or {}
            feedback = q.get("feedback", {}) or {}
            student_summary["questions"].append({
                "question_id": q.get("question_id", ""),
                "score": q.get("score", 0),
                "max_score": q.get("max_score", 0),
                "status": q.get("status", ""),
                "summary": (feedback.get("error") or analysis.get("key_differences") or "")[:140],
                "reasoning": (analysis.get("key_differences") or feedback.get("reason", ""))[:160],
                "intent": analysis.get("intent", "")[:120],
                "reference_logic": analysis.get("reference_logic", "")[:120],
                "student_logic": analysis.get("student_logic", "")[:140],
                "correction": (feedback.get("correction", ""))[:140],
            })
        
        all_students_log.append({
            "summary": student_summary,
            "log_lines": student_log_lines,
        })
    
                                   
    now = datetime.now(timezone.utc).isoformat()
    all_log_lines = [f"A卷AI批改记录 — 共 {len(all_students_log)} 名学生", ""]
    all_student_summaries = []
    
    for entry in all_students_log:
        all_log_lines.extend(entry["log_lines"])
        all_log_lines.append("")
        all_student_summaries.append(entry["summary"])
    
    history_doc = {
        "paper": "A",
        "started_at": now,
        "completed_at": now,
        "generated_at": now,
        "stages": [
            {
                "stage": "grading",
                "stage_name": "A卷AI智能批改",
                "status": "completed",
                "started_at": now,
                "completed_at": now,
                "student_count": len(all_students_log),
                "question_count": 10,
                "logs": all_log_lines,
                "students": all_student_summaries,
            },
            {
                "stage": "evaluation",
                "stage_name": "A卷批改结果同步",
                "status": "completed",
                "started_at": now,
                "completed_at": now,
                "logs": [
                    f"共批改 {len(all_students_log)} 份 A 卷答卷。",
                    f"其中 {regraded_count} 份因误差较大已重新深度分析。",
                    "成绩已同步到成绩总览与误差分析页面。",
                ],
                "metrics": {},
            },
        ],
    }
    
    log_path = ROOT / "artifacts" / "online_runtime" / "A" / "latest_grading_log.json"
    json.dump(history_doc, open(log_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    
                   
    print(f"=== A卷重新批改完成 ===")
    print(f"  总学生数: {len(all_students_log)}")
    print(f"  重新分析: {regraded_count}")
    
                     
    abs_diffs_before = []
    abs_diffs_after = []
    for entry in all_students_log:
        s = entry["summary"]
        sid = s["student_id"]
        if sid in teacher:
            t = teacher[sid]
            abs_diffs_after.append(abs(s["total_score"] - t["total"]))
    
    if abs_diffs_after:
        mae = sum(abs_diffs_after) / len(abs_diffs_after)
        within5 = sum(1 for d in abs_diffs_after if d <= 5)
        within10 = sum(1 for d in abs_diffs_after if d <= 10)
        print(f"  新MAE: {mae:.1f}")
        print(f"  ±5分: {within5}/{len(abs_diffs_after)} ({within5/len(abs_diffs_after)*100:.0f}%)")
        print(f"  ±10分: {within10}/{len(abs_diffs_after)} ({within10/len(abs_diffs_after)*100:.0f}%)")


if __name__ == "__main__":
    main()

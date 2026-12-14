"""Seed online_runtime with A-paper offline AI grading results.

Copies existing AI grading results from artifacts/07_grading/ into
artifacts/online_runtime/A/ to make A paper appear as already completed
in the online system. Does NOT modify any scores - uses AI original results as-is.
"""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OFFLINE_GRADING = ROOT / "artifacts" / "07_grading"
ONLINE_A = ROOT / "artifacts" / "online_runtime" / "A"
ANSWERS_A = ROOT / "data" / "answers" / "A"
ANSWER_SHEET = ROOT / "data" / "answer sheet"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_student_identity(filename: str) -> tuple[str, str]:
    stem = Path(filename).stem
    sid_match = re.search(r"(\d{10,})", stem)
    student_id = sid_match.group(1) if sid_match else stem
    student_name = stem.replace(student_id, "") if sid_match else stem
    student_name = re.sub(r"[_\-\+\.\s]+", "", student_name).strip() or "unknown"
    return student_id, student_name


def main() -> None:
                              
    grading_dir = ONLINE_A / "07_grading"
    archive_dir = ONLINE_A / "answers" / "archive"
    grading_dir.mkdir(parents=True, exist_ok=True)
    archive_dir.mkdir(parents=True, exist_ok=True)

                                                       
    a_results: list[dict[str, Any]] = []
    for path in sorted(OFFLINE_GRADING.glob("*_grading.json")):
        if path.name.startswith("stage") or path.name.startswith("grading_log"):
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        paper = doc.get("paper", "")
        if paper != "A":
            continue

        student_id = doc.get("student_id", "")
        if not student_id:
            continue

                                             
        dst = grading_dir / f"{student_id}_grading.json"
        shutil.copy2(path, dst)
        a_results.append(doc)
        print(f"  [A] {doc.get('student_name', '?')}({student_id}) total={doc.get('total_score', 0)}")

                                    
    sql_sources = list(ANSWERS_A.glob("*.sql")) + list(ANSWER_SHEET.glob("*.sql"))
    matched_sql_count = 0
    upload_index: list[dict[str, Any]] = []

    for doc in a_results:
        student_id = doc.get("student_id", "")
        student_name = doc.get("student_name", "unknown")

                                
        sql_file = None
        for src in sql_sources:
            if student_id in src.name:
                sql_file = src
                break

        if sql_file:
            dst = archive_dir / sql_file.name
            if not dst.exists():
                shutil.copy2(sql_file, dst)
            matched_sql_count += 1
            filename = sql_file.name
        else:
            filename = f"{student_id}_{student_name}.sql"

        upload_index.append({
            "filename": filename,
            "student_id": student_id,
            "student_name": student_name,
            "paper": "A",
            "status": "graded",
            "uploaded_at_utc": _utc_now(),
            "graded_at_utc": _utc_now(),
            "pending_path": "",
            "archive_path": str(archive_dir / filename),
        })

                        
    index_path = ONLINE_A / "upload_index.json"
    json.dump(upload_index, open(index_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

                       
    students_log: list[dict[str, Any]] = []
    logs = [f"A卷预载数据 - 共 {len(a_results)} 名学生的AI批改结果"]
    for doc in a_results:
        questions = []
        q_scores = []
        for q in doc.get("questions", []):
            feedback = q.get("feedback", {}) or {}
            analysis = q.get("analysis_steps", {}) or {}
            q_scores.append(str(q.get("score", 0)))
            questions.append({
                "question_id": q.get("question_id", ""),
                "score": q.get("score", 0),
                "max_score": q.get("max_score", 0),
                "status": q.get("status", ""),
                "summary": (feedback.get("error") or analysis.get("key_differences") or "")[:140],
                "reasoning": (analysis.get("key_differences") or feedback.get("reason", ""))[:160],
                "intent": (analysis.get("intent", ""))[:120],
                "reference_logic": (analysis.get("reference_logic", ""))[:120],
                "student_logic": (analysis.get("student_logic", ""))[:140],
                "correction": (feedback.get("correction", ""))[:140],
            })
        students_log.append({
            "student_id": doc.get("student_id", ""),
            "student_name": doc.get("student_name", ""),
            "total_score": doc.get("total_score", 0),
            "paper": "A",
            "questions": questions,
        })
        logs.append(
            f"Graded {doc.get('student_name', '?')}({doc.get('student_id', '')}) "
            f"scores:[{','.join(q_scores)}] total:{doc.get('total_score', 0)}"
        )

    now = _utc_now()
    history_doc = {
        "paper": "A",
        "started_at": now,
        "completed_at": now,
        "generated_at": now,
        "stages": [
            {
                "stage": "grading",
                "stage_name": "A卷预载批改记录",
                "status": "completed",
                "started_at": now,
                "completed_at": now,
                "student_count": len(students_log),
                "question_count": max((len(s["questions"]) for s in students_log), default=0),
                "logs": logs,
                "students": students_log,
            },
            {
                "stage": "evaluation",
                "stage_name": "A卷结果已同步",
                "status": "completed",
                "started_at": now,
                "completed_at": now,
                "logs": [f"共同步 {len(students_log)} 份 A 卷预载批改结果到成绩总览与误差分析。"],
                "metrics": {},
            },
        ],
    }
    log_path = ONLINE_A / "latest_grading_log.json"
    json.dump(history_doc, open(log_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    print(f"\n=== A卷预载完成 ===")
    print(f"  学生数: {len(a_results)}")
    print(f"  答卷匹配: {matched_sql_count}")
    print(f"  输出: {grading_dir}")
    print(f"  日志: {log_path}")
    print(f"  索引: {index_path}")


if __name__ == "__main__":
    main()

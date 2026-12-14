"""Reset B-paper state so it can walk through the full flow from scratch.

Clears B paper's draft reference answers, working copies, and online runtime data.
Preserves the exam file and student answer files.
"""
from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    to_remove = [
                                       
        ROOT / "artifacts" / "03_reference_answers" / "draft" / "exam_B_reference.json",
        ROOT / "artifacts" / "03_reference_answers" / "draft" / "exam_B_reference.md",
        ROOT / "artifacts" / "03_reference_answers" / "draft" / "B",
                      
        ROOT / "artifacts" / "04_teacher_reviewed" / "working" / "exam_B_review.json",
                  
        ROOT / "artifacts" / "04_teacher_reviewed" / "official" / "exam_B_reference_official.json",
                               
        ROOT / "artifacts" / "online_runtime" / "B" / "07_grading",
        ROOT / "artifacts" / "online_runtime" / "B" / "06_alignment",
        ROOT / "artifacts" / "online_runtime" / "B" / "05_answer_parsed",
        ROOT / "artifacts" / "online_runtime" / "B" / "answers",
        ROOT / "artifacts" / "online_runtime" / "B" / "upload_index.json",
        ROOT / "artifacts" / "online_runtime" / "B" / "latest_grading_log.json",
        ROOT / "artifacts" / "online_runtime" / "B" / "novel_review_log.json",
    ]

    for path in to_remove:
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
            print(f"  Removed dir:  {path}")
        elif path.exists():
            path.unlink()
            print(f"  Removed file: {path}")
        else:
            print(f"  (skip) {path}")

                                                      
    official_dir = ROOT / "artifacts" / "04_teacher_reviewed" / "official"
    if official_dir.exists():
        for f in official_dir.glob("exam_B_reference_v*.json"):
            f.unlink()
            print(f"  Removed versioned: {f}")

    print(f"\n=== B卷已重置 ===")
    print(f"  试卷保留: {ROOT / 'data' / 'exams' / 'B'}")
    print(f"  答卷保留: {ROOT / 'data' / 'answers' / 'B'}")
    print(f"  B卷现在需要重新走：上传试卷 → AI分析 → 审核参考答案 → 上传答卷 → 批改")


if __name__ == "__main__":
    main()

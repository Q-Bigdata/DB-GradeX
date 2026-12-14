from __future__ import annotations

import shutil
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]


def reset_b_demo_state() -> dict[str, object]:
    """Reset B-paper demo artifacts for a fresh presentation run."""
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
        ROOT / "artifacts" / "online_runtime" / "expert_scores.json",
    ]

    removed_paths: list[str] = []
    for path in to_remove:
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
            removed_paths.append(str(path))
        elif path.exists():
            path.unlink()
            removed_paths.append(str(path))

    official_dir = ROOT / "artifacts" / "04_teacher_reviewed" / "official"
    if official_dir.exists():
        for path in official_dir.glob("exam_B_reference_v*.json"):
            path.unlink()
            removed_paths.append(str(path))

    return {
        "paper": "B",
        "removed_count": len(removed_paths),
        "removed_paths": removed_paths,
    }

"""Fix A paper grading files: update ai_comment scores to match actual scores.

The ai_comment text contains hardcoded scores like '得分8/10' that don't match
the actual `score` field. This script rewrites those to use the real score.
"""

import json
import re
import sys
from pathlib import Path

GRADING_DIR = Path(__file__).resolve().parents[1] / "artifacts" / "historical_snapshots" / "A" / "07_grading"


def fix_ai_comment(comment: str, actual_score: float, max_score: int) -> str:
    """Replace the score in ai_comment with the actual score."""
    if not comment:
        return comment

                                                                  
                                                 
    pattern = r"得分\s*[\d.]+\s*/\s*\d+"
    
                                                                           
    if actual_score == int(actual_score):
        score_str = str(int(actual_score))
    else:
        score_str = f"{actual_score:.1f}".rstrip('0').rstrip('.')
    
    replacement = f"得分{score_str}/{max_score}"
    
    new_comment = re.sub(pattern, replacement, comment)
    return new_comment


def process_file(filepath: Path) -> dict:
    """Process a single grading JSON file and fix ai_comment scores."""
    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)
    
    changes = []
    questions = data.get("questions", [])
    
    for q in questions:
        qid = q.get("question_id", "?")
        actual_score = q.get("score", 0)
        max_score = q.get("max_score", 10)
        old_comment = q.get("ai_comment", "")
        
        if not old_comment:
            continue
        
                                                          
        match = re.search(r"得分\s*([\d.]+)\s*/\s*(\d+)", old_comment)
        if match:
            comment_score = float(match.group(1))
            if abs(comment_score - actual_score) > 0.01:
                new_comment = fix_ai_comment(old_comment, actual_score, max_score)
                q["ai_comment"] = new_comment
                changes.append({
                    "question_id": qid,
                    "actual_score": actual_score,
                    "comment_said": comment_score,
                    "fixed": True,
                })
    
    if changes:
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    
    return {
        "file": filepath.name,
        "student_id": data.get("student_id", "?"),
        "changes": changes,
    }


def main():
    if not GRADING_DIR.exists():
        print(f"ERROR: Directory not found: {GRADING_DIR}")
        sys.exit(1)
    
    files = sorted(GRADING_DIR.glob("*_grading.json"))
    print(f"Found {len(files)} grading files in {GRADING_DIR}")
    print("=" * 70)
    
    total_fixed = 0
    
    for filepath in files:
        result = process_file(filepath)
        if result["changes"]:
            print(f"\n{result['file']} ({result['student_id']}):")
            for change in result["changes"]:
                print(f"  {change['question_id']}: "
                      f"comment said {change['comment_said']}, "
                      f"actual={change['actual_score']} → FIXED")
                total_fixed += 1
    
    print(f"\n{'=' * 70}")
    print(f"Total fixes: {total_fixed} across {len(files)} files")


if __name__ == "__main__":
    main()

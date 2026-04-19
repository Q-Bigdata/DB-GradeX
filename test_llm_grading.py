"""Quick test: verify LLM grading pipeline works end-to-end."""
import sys, json
sys.path.insert(0, ".")
from pathlib import Path

from scripts.llm_grading import compress_schema_for_prompt, llm_grade_question, fuse_scores

ROOT = Path(".")
schema = json.loads((ROOT / "artifacts/01_schema/schema_knowledge.json").read_text(encoding="utf-8"))
schema_summary = compress_schema_for_prompt(schema)

# Load AI-generated reference for A01
ref = json.loads((ROOT / "artifacts/03_reference_answers/draft/exam_A_reference.json").read_text(encoding="utf-8"))
q1 = ref["questions"][0]
ap = q1["answer_pack"]

# Simulate a student answer (correct but using implicit join - different style)
student_sql = (
    "SELECT s.StudentID, s.Name, c.Classno, t.Name "
    "FROM students s, grades g, classes c, teachers t "
    "WHERE s.StudentID=g.studentid AND g.classno=c.Classno "
    "AND c.TeacherID=t.TeacherID"
)

print(f"Question: {q1['question_id']} - {q1['normalized_text'][:60]}...")
print(f"Student SQL: {student_sql[:80]}...")
print()
print("Calling Qwen for LLM grading...")

result = llm_grade_question(
    question_text=q1["normalized_text"],
    schema_summary=schema_summary,
    reference_sql=ap["primary_solution"]["sql"],
    equivalent_sqls=[eq["sql"] for eq in ap.get("equivalent_solutions", [])],
    student_sql=student_sql,
    max_score=10,
    rubric=ap.get("scoring_rubric", []),
)

if result:
    print(f"\n=== LLM Grading Result ===")
    print(f"LLM Score: {result['total_score']}/10")
    print(f"Confidence: {result['confidence']}")
    print(f"Semantically Equivalent: {result['is_semantically_equivalent']}")
    print(f"Error Analysis: {result['error_analysis']}")
    print(f"Correction Hint: {result['correction_hint']}")
    print(f"Novel Solution: {result.get('is_novel_solution', False)}")
    
    # Test rubric scores
    print(f"\n=== Per-Rubric Scores ===")
    for rs in result.get("rubric_scores", []):
        print(f"  {rs.get('criterion','?')}: {rs.get('earned',0)}/{rs.get('max_points',0)} - {rs.get('reason','')}")
    
    # Test fusion with rule score
    rule_score = 8.0
    fused, status, fb = fuse_scores(rule_score, result, 10, alpha=0.55)
    print(f"\n=== Score Fusion ===")
    print(f"Rule Score: {rule_score}")
    print(f"LLM Score: {result['total_score']}")
    print(f"Fused Score: {fused}")
    print(f"Alpha Used: {fb['alpha_used']}")
    print(f"Status: {status}")
    print(f"\n✅ LLM grading pipeline test PASSED!")
else:
    print("❌ LLM returned None - check API configuration")

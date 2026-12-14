"""Fix A08 reference SQL: replace IF() in LIMIT with variable-based approach."""
import json, sys
sys.stdout.reconfigure(encoding='utf-8')

path = r'artifacts\04_teacher_reviewed\working\exam_A_review.json'
d = json.load(open(path, 'r', encoding='utf-8'))

for q in d.get('questions', []):
    if q['question_id'] == 'A08':
        old_sql = q['answer_pack']['primary_solution']['sql']
        
                                                                               
        new_sql = """DROP PROCEDURE IF EXISTS p_course_page;
DELIMITER $$
CREATE PROCEDURE p_course_page(
  IN p_student_id VARCHAR(11),
  IN p_period VARCHAR(11),
  IN pageno INT,
  IN pagesize INT
)
BEGIN
  DECLARE v_offset INT DEFAULT 0;

  IF pageno <= 0 THEN SET pageno = 1; END IF;

  IF pagesize <= 0 THEN
    -- pagesize <= 0: show all records (no LIMIT)
    SELECT g.studentid,
           c.Period,
           c.CourseID,
           co.CourseTitle,
           CASE
             WHEN co.Type LIKE '%必修%' THEN CAST(g.score AS CHAR)
             WHEN g.score >= 90 THEN '优秀'
             WHEN g.score >= 80 THEN '良好'
             WHEN g.score >= 70 THEN '中等'
             WHEN g.score >= 60 THEN '及格'
             ELSE '不及格'
           END AS score_display
    FROM grades g
    JOIN classes c ON c.Classno = g.classno
    JOIN courses co ON co.CourseID = c.CourseID
    WHERE g.studentid = p_student_id
      AND c.Period = p_period
    ORDER BY c.CourseID;
  ELSE
    SET v_offset = (pageno - 1) * pagesize;
    SELECT g.studentid,
           c.Period,
           c.CourseID,
           co.CourseTitle,
           CASE
             WHEN co.Type LIKE '%必修%' THEN CAST(g.score AS CHAR)
             WHEN g.score >= 90 THEN '优秀'
             WHEN g.score >= 80 THEN '良好'
             WHEN g.score >= 70 THEN '中等'
             WHEN g.score >= 60 THEN '及格'
             ELSE '不及格'
           END AS score_display
    FROM grades g
    JOIN classes c ON c.Classno = g.classno
    JOIN courses co ON co.CourseID = c.CourseID
    WHERE g.studentid = p_student_id
      AND c.Period = p_period
    ORDER BY c.CourseID
    LIMIT pagesize OFFSET v_offset;
  END IF;
END$$
DELIMITER ;
"""
        q['answer_pack']['primary_solution']['sql'] = new_sql.strip()
        
                                                                    
        for alt in q['answer_pack'].get('alternative_solutions', []):
            if 'LIMIT IF(' in alt.get('sql', ''):
                alt['sql'] = new_sql.strip()

        print(f"Fixed A08 SQL (old={len(old_sql)} chars, new={len(new_sql.strip())} chars)")
        break

with open(path, 'w', encoding='utf-8') as f:
    json.dump(d, f, ensure_ascii=False, indent=2)
print("Saved.")

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
EXAM_DOCX = next((ROOT / "data" / "raw" / "exams").glob("*.docx"))
SCHEMA_KB = ROOT / "artifacts" / "01_schema" / "schema_knowledge.json"

EXAM_OUT = ROOT / "artifacts" / "02_exam_parsed"
REF_OUT = ROOT / "artifacts" / "03_reference_answers" / "draft"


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
    a_idx = next(i for i, s in enumerate(lines) if "试题A" in s)
    b_idx = next(i for i, s in enumerate(lines) if "试题B" in s)
    return {
        "A": lines[a_idx:b_idx],
        "B": lines[b_idx:],
    }


def clean_question_line(s: str) -> str:
    s = re.sub(r"^\s*\d+[.、]\s*", "", s)
    return s.strip()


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
        if "等级划分标准" in line and "选课门数" in line:
                                                                 
            pass
        raw_questions.append({"section": section, "text": clean_question_line(line)})

                                                                                               
                                                                
    if len(raw_questions) > 10:
        raw_questions = raw_questions[-10:]

    out: list[dict[str, Any]] = []
    for i, q in enumerate(raw_questions, start=1):
        out.append(
            {
                "paper": paper,
                "question_no": i,
                "question_id": f"{paper}{i:02d}",
                "section": q["section"],
                "raw_text": q["text"],
                "normalized_text": q["text"],
            }
        )
    return out


def quoted_items(text: str) -> list[str]:
    return re.findall(r"[“\"'‘](.*?)[”\"'’]", text)


def infer_question_type(text: str) -> str:
    if "创建一个存储过程" in text:
        return "proc_pagination"
    if "创建一个用户函数，输入一个课程编码" in text:
        return "func_recursive_precourse"
    if "创建一个函数，输入两个学号" in text:
        return "func_course_set_relation"
    if "55 岁以上授课门数最多的教师" in text:
        return "senior_teacher_max_courses"
    if "随机提取1个学生" in text:
        return "random_student_rank"
    if "至少有 3 门课程的成绩在 90 分以上" in text:
        return "top_rank_high_scores"
    if "每个学生每个学期的选课门数" in text:
        return "period_grade_summary"
    if "重修了" in text:
        return "retake_fail"
    if "至少选了" in text and "两门不同的课" in text:
        return "same_teacher_two_courses"
    if "这个学期选修了" in text and "这门课程" in text:
        return "course_selection_with_teacher"
    return "unknown"


def extract_params(text: str) -> dict[str, Any]:
    quotes = quoted_items(text)
    period_match = re.search(r"\d{4}-\d{4}-\d", text)
    params: dict[str, Any] = {"quotes": quotes}
    if period_match:
        params["period"] = period_match.group(0)
    return params


def query_scoring_rubric() -> list[dict[str, Any]]:
    return [
        {"criterion": "关联核心业务表与主键路径正确", "points": 3},
        {"criterion": "过滤条件完整且与题意一致", "points": 2},
        {"criterion": "聚合/窗口/分组逻辑正确", "points": 2},
        {"criterion": "结果列与命名符合题目要求", "points": 2},
        {"criterion": "SQL可执行且结果正确", "points": 1},
    ]


def programmable_scoring_rubric() -> list[dict[str, Any]]:
    return [
        {"criterion": "过程/函数定义语法正确", "points": 3},
        {"criterion": "核心业务逻辑满足题目所有约束", "points": 4},
        {"criterion": "给出调用示例且输出正确", "points": 2},
        {"criterion": "边界条件处理完整", "points": 1},
    ]


def partial_credit_rules_query() -> list[dict[str, Any]]:
    return [
        {"rule": "仅表连接主路径正确但过滤条件不完整", "score_range": "3-5"},
        {"rule": "过滤条件正确但输出列缺失或别名错误", "score_range": "5-7"},
        {"rule": "结果接近正确，存在轻微排序/去重问题", "score_range": "7-9"},
    ]


def partial_credit_rules_programmable() -> list[dict[str, Any]]:
    return [
        {"rule": "定义头正确但主体逻辑明显缺失", "score_range": "2-4"},
        {"rule": "主体逻辑基本完整但边界条件未覆盖", "score_range": "5-7"},
        {"rule": "逻辑正确但调用验证不足", "score_range": "7-9"},
    ]


def build_reference_pack(question: dict[str, Any]) -> dict[str, Any]:
    text = question["normalized_text"]
    qtype = infer_question_type(text)
    params = extract_params(text)

    quotes = params.get("quotes", [])
    period = params.get("period", "2021-2022-1")
    course_name = quotes[0] if quotes else "数据库原理与应用1"
    teacher_name = quotes[0] if quotes else "梁晓雯"
    major_name = quotes[0] if quotes else "信息管理与信息系统"

    if qtype == "course_selection_with_teacher":
        if quotes:
            course_name = quotes[0]
        primary_sql = f"""SELECT s.StudentID, s.Name, c.Classno, t.Name AS TeacherName
FROM grades g
JOIN classes c ON c.Classno = g.classno
JOIN courses co ON co.CourseID = c.CourseID
JOIN students s ON s.StudentID = g.studentid
JOIN teachers t ON t.TeacherID = c.TeacherID
WHERE c.Period = '{period}'
  AND co.CourseTitle = '{course_name}';"""
        eq1 = f"""WITH target_class AS (
  SELECT c.Classno, c.TeacherID
  FROM classes c
  JOIN courses co ON co.CourseID = c.CourseID
  WHERE c.Period = '{period}' AND co.CourseTitle = '{course_name}'
)
SELECT s.StudentID, s.Name, tc.Classno, t.Name AS TeacherName
FROM target_class tc
JOIN grades g ON g.classno = tc.Classno
JOIN students s ON s.StudentID = g.studentid
JOIN teachers t ON t.TeacherID = tc.TeacherID;"""
        eq2 = f"""SELECT s.StudentID, s.Name, c.Classno, t.Name AS TeacherName
FROM students s
JOIN grades g ON g.studentid = s.StudentID
JOIN classes c ON c.Classno = g.classno
JOIN teachers t ON t.TeacherID = c.TeacherID
WHERE c.Period = '{period}'
  AND EXISTS (
    SELECT 1 FROM courses co
    WHERE co.CourseID = c.CourseID AND co.CourseTitle = '{course_name}'
  );"""
        return {
            "question_type": qtype,
            "params": {"period": period, "course_name": course_name},
            "intent_explanation": "识别某学期某课程的选课学生，并回溯到其选课班级和授课教师。",
            "knowledge_points": ["多表连接", "学期过滤", "课程过滤", "结果列控制"],
            "primary_solution": {"sql": primary_sql, "notes": "沿 grades->classes->courses/students/teachers 主路径连接。"},
            "equivalent_solutions": [
                {"sql": eq1, "notes": "先筛选目标班级后回连成绩。"},
                {"sql": eq2, "notes": "用 EXISTS 替代直接课程连接。"},
            ],
            "wrong_examples": [
                {"example": "仅连接 students 与 courses，忽略 classes/grades。", "reason": "无法确定实际选课班级与教师。"},
                {"example": "未按 period 过滤。", "reason": "跨学期误计导致误判。"},
            ],
            "scoring_rubric": query_scoring_rubric(),
            "partial_credit_rules": partial_credit_rules_query(),
            "validation": {
                "method": "执行结果对比 + 关键列校验",
                "checks": ["行集一致", "列集包含 StudentID/Name/Classno/TeacherName", "period/course 过滤生效"],
            },
        }

    if qtype == "same_teacher_two_courses":
        if quotes:
            teacher_name = quotes[0]
        primary_sql = f"""SELECT DISTINCT x.StudentID, x.Name
FROM (
  SELECT s.StudentID, s.Name, c.Period, COUNT(DISTINCT c.CourseID) AS course_cnt
  FROM grades g
  JOIN students s ON s.StudentID = g.studentid
  JOIN classes c ON c.Classno = g.classno
  JOIN teachers t ON t.TeacherID = c.TeacherID
  WHERE t.Name = '{teacher_name}'
  GROUP BY s.StudentID, s.Name, c.Period
  HAVING COUNT(DISTINCT c.CourseID) >= 2
) x;"""
        eq1 = f"""SELECT s.StudentID, s.Name
FROM grades g
JOIN students s ON s.StudentID = g.studentid
JOIN classes c ON c.Classno = g.classno
JOIN teachers t ON t.TeacherID = c.TeacherID
WHERE t.Name = '{teacher_name}'
GROUP BY s.StudentID, s.Name, c.Period
HAVING COUNT(DISTINCT c.CourseID) >= 2;"""
        return {
            "question_type": qtype,
            "params": {"teacher_name": teacher_name},
            "intent_explanation": "判断学生在同一学期内是否至少选修该教师授课的两门不同课程。",
            "knowledge_points": ["分组统计", "同学期约束", "distinct课程计数"],
            "primary_solution": {"sql": primary_sql, "notes": "先按学期分组判断，再做学生去重输出。"},
            "equivalent_solutions": [{"sql": eq1, "notes": "直接按学生+学期分组返回。"}],
            "wrong_examples": [
                {"example": "COUNT(*) >= 2 未使用 COUNT(DISTINCT CourseID)。", "reason": "同课程多次记录会误判。"},
                {"example": "未按 Period 分组。", "reason": "跨学期累计不符合题意。"},
            ],
            "scoring_rubric": query_scoring_rubric(),
            "partial_credit_rules": partial_credit_rules_query(),
            "validation": {"method": "执行结果对比", "checks": ["学生集合一致", "同学期判定有效"]},
        }

    if qtype == "retake_fail":
        if quotes:
            course_name = quotes[0]
        primary_sql = f"""SELECT s.StudentID, s.Name
FROM students s
JOIN grades g ON g.studentid = s.StudentID
JOIN classes c ON c.Classno = g.classno
JOIN courses co ON co.CourseID = c.CourseID
WHERE co.CourseTitle = '{course_name}'
GROUP BY s.StudentID, s.Name
HAVING COUNT(*) = 2
   AND MAX(g.score) < 60
   AND MIN(g.score) < 60;"""
        eq1 = f"""WITH x AS (
  SELECT g.studentid, g.score
  FROM grades g
  JOIN classes c ON c.Classno = g.classno
  JOIN courses co ON co.CourseID = c.CourseID
  WHERE co.CourseTitle = '{course_name}'
)
SELECT s.StudentID, s.Name
FROM students s
JOIN x ON x.studentid = s.StudentID
GROUP BY s.StudentID, s.Name
HAVING COUNT(*) = 2 AND SUM(CASE WHEN x.score < 60 THEN 1 ELSE 0 END) = 2;"""
        return {
            "question_type": qtype,
            "params": {"course_name": course_name},
            "intent_explanation": "识别指定课程仅重修1次（共2次）且两次都不及格的学生。",
            "knowledge_points": ["重修判定", "分组聚合", "条件过滤"],
            "primary_solution": {"sql": primary_sql, "notes": "按学生分组，控制尝试次数与成绩上界。"},
            "equivalent_solutions": [{"sql": eq1, "notes": "先抽取课程成绩，再统计两次均不及格。"}],
            "wrong_examples": [
                {"example": "只判断存在一次不及格。", "reason": "未满足“两次都不及格”条件。"},
                {"example": "未限制 COUNT(*)=2。", "reason": "违反“只考虑重修1次”。"},
            ],
            "scoring_rubric": query_scoring_rubric(),
            "partial_credit_rules": partial_credit_rules_query(),
            "validation": {"method": "执行结果对比", "checks": ["次数条件正确", "成绩条件正确"]},
        }

    if qtype == "senior_teacher_max_courses":
        primary_sql = """WITH senior AS (
  SELECT TeacherID
  FROM teachers
  WHERE TIMESTAMPDIFF(YEAR, Birthdate, CURDATE()) > 55
),
cnt AS (
  SELECT c.TeacherID, COUNT(DISTINCT c.CourseID) AS course_cnt
  FROM classes c
  JOIN senior s ON s.TeacherID = c.TeacherID
  GROUP BY c.TeacherID
),
picked AS (
  SELECT TeacherID
  FROM cnt
  ORDER BY course_cnt DESC
  LIMIT 1
)
SELECT c.Classno, c.CourseID, co.CourseTitle, COUNT(DISTINCT g.studentid) AS student_count
FROM classes c
JOIN picked p ON p.TeacherID = c.TeacherID
JOIN courses co ON co.CourseID = c.CourseID
LEFT JOIN grades g ON g.classno = c.Classno
GROUP BY c.Classno, c.CourseID, co.CourseTitle;"""
        return {
            "question_type": qtype,
            "params": {},
            "intent_explanation": "先确定55岁以上授课门数最多的教师，再统计其每个选课班级的选课人数。",
            "knowledge_points": ["年龄计算", "分组排名", "连接统计"],
            "primary_solution": {"sql": primary_sql, "notes": "分三步：筛教师、取top1、统计班级学生数。"},
            "equivalent_solutions": [],
            "wrong_examples": [
                {"example": "按班级数而非课程数统计教师授课门数。", "reason": "指标定义错误。"},
                {"example": "选课人数未按班级聚合。", "reason": "结果粒度错误。"},
            ],
            "scoring_rubric": query_scoring_rubric(),
            "partial_credit_rules": partial_credit_rules_query(),
            "validation": {"method": "执行结果比对", "checks": ["Top教师唯一性", "班级粒度与人数正确"]},
        }

    if qtype == "random_student_rank":
        if quotes:
            major_name = quotes[0]
        primary_sql = f"""WITH target_student AS (
  SELECT s.StudentID
  FROM students s
  JOIN departments d ON d.DeptID = s.DeptID
  WHERE s.Grade = 2019
    AND d.DeptName = '{major_name}'
  ORDER BY RAND()
  LIMIT 1
),
target_class AS (
  SELECT c.Classno
  FROM classes c
  JOIN courses co ON co.CourseID = c.CourseID
  WHERE co.CourseTitle = '数据库原理与应用1'
),
ranked AS (
  SELECT g.studentid, g.classno, g.score,
         DENSE_RANK() OVER (PARTITION BY g.classno ORDER BY g.score DESC) AS rk
  FROM grades g
  WHERE g.classno IN (SELECT Classno FROM target_class)
)
SELECT ts.StudentID, COALESCE(MIN(r.rk), 0) AS rank_no
FROM target_student ts
LEFT JOIN ranked r ON r.studentid = ts.StudentID
GROUP BY ts.StudentID;"""
        return {
            "question_type": qtype,
            "params": {"major_name": major_name},
            "intent_explanation": "随机抽样目标专业2019级学生，并计算其在指定课程同班中的成绩排名，无选课返回0。",
            "knowledge_points": ["随机抽样", "窗口函数排名", "空值处理"],
            "primary_solution": {"sql": primary_sql, "notes": "使用 DENSE_RANK 计算排名并通过 LEFT JOIN 实现0兜底。"},
            "equivalent_solutions": [],
            "wrong_examples": [
                {"example": "未随机抽样，固定学号。", "reason": "不符合题意随机性要求。"},
                {"example": "无选课返回 NULL。", "reason": "题目要求返回0。"},
            ],
            "scoring_rubric": query_scoring_rubric(),
            "partial_credit_rules": partial_credit_rules_query(),
            "validation": {"method": "执行+边界用例校验", "checks": ["无选课=0", "排名分区按班级"]},
        }

    if qtype == "top_rank_high_scores":
        primary_sql = """WITH ranked AS (
  SELECT g.studentid, g.classno, g.score,
         DENSE_RANK() OVER (PARTITION BY g.classno ORDER BY g.score DESC) AS rk
  FROM grades g
)
SELECT s.StudentID, s.Name
FROM students s
JOIN ranked r ON r.studentid = s.StudentID
WHERE r.score >= 90 AND r.rk <= 5
GROUP BY s.StudentID, s.Name
HAVING COUNT(*) >= 3;"""
        return {
            "question_type": qtype,
            "params": {},
            "intent_explanation": "定位同时满足“高分(>=90)”和“排名前5”的课程条目，并统计每位学生满足条数。",
            "knowledge_points": ["窗口函数", "条件聚合", "多条件筛选"],
            "primary_solution": {"sql": primary_sql, "notes": "先排名后过滤，最后按学生聚合计数。"},
            "equivalent_solutions": [],
            "wrong_examples": [
                {"example": "排名未分区。", "reason": "会把不同班级成绩混排。"},
                {"example": "只判断>=90，不判断前5。", "reason": "条件缺失。"},
            ],
            "scoring_rubric": query_scoring_rubric(),
            "partial_credit_rules": partial_credit_rules_query(),
            "validation": {"method": "执行结果比对", "checks": ["同时满足两条件", "至少3门课程"]},
        }

    if qtype == "period_grade_summary":
        primary_sql = """SELECT g.studentid,
       s.Name,
       c.Period,
       COUNT(*) AS total_courses,
       SUM(CASE WHEN g.score < 60 THEN 1 ELSE 0 END) AS fail_count,
       SUM(CASE WHEN g.score BETWEEN 60 AND 69 THEN 1 ELSE 0 END) AS pass_count,
       SUM(CASE WHEN g.score BETWEEN 70 AND 79 THEN 1 ELSE 0 END) AS mid_count,
       SUM(CASE WHEN g.score BETWEEN 80 AND 89 THEN 1 ELSE 0 END) AS good_count,
       SUM(CASE WHEN g.score BETWEEN 90 AND 100 THEN 1 ELSE 0 END) AS excellent_count,
       ROUND(AVG(g.score), 2) AS avg_score
FROM grades g
JOIN students s ON s.StudentID = g.studentid
JOIN classes c ON c.Classno = g.classno
GROUP BY g.studentid, s.Name, c.Period
ORDER BY g.studentid, c.Period;"""
        return {
            "question_type": qtype,
            "params": {},
            "intent_explanation": "按学生-学期粒度做成绩分段统计与平均分汇总。",
            "knowledge_points": ["分组汇总", "条件计数", "分段规则实现"],
            "primary_solution": {"sql": primary_sql, "notes": "CASE WHEN 分段统计各等级门数。"},
            "equivalent_solutions": [],
            "wrong_examples": [
                {"example": "未按学期分组。", "reason": "题目要求学生每学期维度。"},
                {"example": "分段区间边界错误。", "reason": "会导致门数统计偏差。"},
            ],
            "scoring_rubric": query_scoring_rubric(),
            "partial_credit_rules": partial_credit_rules_query(),
            "validation": {"method": "执行+断言校验", "checks": ["各等级门数和总门数一致", "区间边界符合要求"]},
        }

    if qtype == "proc_pagination":
        primary_sql = """DROP PROCEDURE IF EXISTS p_course_page;
DELIMITER $$
CREATE PROCEDURE p_course_page(
  IN p_student_id VARCHAR(11),
  IN p_period VARCHAR(11),
  IN pageno INT,
  IN pagesize INT
)
BEGIN
  DECLARE offset_n INT DEFAULT 0;
  IF pageno <= 0 THEN SET pageno = 1; END IF;
  IF pagesize > 0 THEN SET offset_n = (pageno - 1) * pagesize; END IF;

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
  LIMIT IF(pagesize <= 0, 18446744073709551615, pagesize)
  OFFSET IF(pagesize <= 0, 0, offset_n);
END$$
DELIMITER ;"""
        return {
            "question_type": qtype,
            "params": {},
            "intent_explanation": "编写带分页的过程，按课程性质输出分数或五级制，并正确处理页号/页大小边界。",
            "knowledge_points": ["存储过程", "分页", "条件分支", "课程性质判定"],
            "primary_solution": {"sql": primary_sql, "notes": "通过 IF 和 CASE 实现边界与输出格式规则。"},
            "equivalent_solutions": [],
            "wrong_examples": [
                {"example": "pagesize<=0 时仍强制 LIMIT 固定值。", "reason": "未实现“显示全部记录”。"},
                {"example": "未区分必修课与选修课输出格式。", "reason": "核心规则缺失。"},
            ],
            "scoring_rubric": programmable_scoring_rubric(),
            "partial_credit_rules": partial_credit_rules_programmable(),
            "validation": {
                "method": "过程调用回归测试",
                "checks": ["pageno<=0", "pagesize<=0", "必修/选修输出格式", "分页结果稳定"],
            },
        }

    if qtype == "func_recursive_precourse":
        primary_sql = """DROP FUNCTION IF EXISTS f_precourse_chain;
DELIMITER $$
CREATE FUNCTION f_precourse_chain(p_course_id VARCHAR(10))
RETURNS TEXT
DETERMINISTIC
BEGIN
  DECLARE result_text TEXT;
  WITH RECURSIVE pre AS (
    SELECT p.courseid, p.PrecourseID, 1 AS lvl
    FROM precourses p
    WHERE p.courseid = p_course_id AND p.PrecourseID <> ''
    UNION ALL
    SELECT p2.courseid, p2.PrecourseID, pre.lvl + 1
    FROM precourses p2
    JOIN pre ON p2.courseid = pre.PrecourseID
    WHERE p2.PrecourseID <> ''
  )
  SELECT GROUP_CONCAT(DISTINCT c.CourseTitle ORDER BY c.CourseID SEPARATOR ';')
    INTO result_text
  FROM pre
  JOIN courses c ON c.CourseID = pre.PrecourseID;
  RETURN COALESCE(result_text, '');
END$$
DELIMITER ;

-- 调用示例
SELECT co.CourseID, co.CourseTitle, f_precourse_chain(co.CourseID) AS precourse_titles
FROM courses co;"""
        return {
            "question_type": qtype,
            "params": {},
            "intent_explanation": "构造递归函数返回课程各级前修课程名称，并完成全课程调用。",
            "knowledge_points": ["用户函数", "递归CTE", "字符串聚合"],
            "primary_solution": {"sql": primary_sql, "notes": "通过 recursive CTE 自顶向下展开前修链。"},
            "equivalent_solutions": [],
            "wrong_examples": [
                {"example": "仅返回直接前修，不递归。", "reason": "未覆盖“各级前修”。"},
                {"example": "函数中未处理空前修。", "reason": "调用结果不稳定。"},
            ],
            "scoring_rubric": programmable_scoring_rubric(),
            "partial_credit_rules": partial_credit_rules_programmable(),
            "validation": {"method": "函数调用校验", "checks": ["多级链路课程", "无前修课程", "去重聚合"]},
        }

    if qtype == "func_course_set_relation":
        primary_sql = """DROP FUNCTION IF EXISTS f_course_set_relation;
DELIMITER $$
CREATE FUNCTION f_course_set_relation(
  sid1 VARCHAR(11),
  sid2 VARCHAR(11),
  p_period VARCHAR(11)
)
RETURNS INT
DETERMINISTIC
BEGIN
  DECLARE only1 INT DEFAULT 0;
  DECLARE only2 INT DEFAULT 0;

  SELECT COUNT(*) INTO only1
  FROM (
    SELECT DISTINCT c.CourseID
    FROM grades g
    JOIN classes c ON c.Classno = g.classno
    WHERE g.studentid = sid1 AND c.Period = p_period
    EXCEPT
    SELECT DISTINCT c.CourseID
    FROM grades g
    JOIN classes c ON c.Classno = g.classno
    WHERE g.studentid = sid2 AND c.Period = p_period
  ) x;

  SELECT COUNT(*) INTO only2
  FROM (
    SELECT DISTINCT c.CourseID
    FROM grades g
    JOIN classes c ON c.Classno = g.classno
    WHERE g.studentid = sid2 AND c.Period = p_period
    EXCEPT
    SELECT DISTINCT c.CourseID
    FROM grades g
    JOIN classes c ON c.Classno = g.classno
    WHERE g.studentid = sid1 AND c.Period = p_period
  ) y;

  IF only1 = 0 AND only2 = 0 THEN
    RETURN 1;
  ELSEIF only1 = 0 OR only2 = 0 THEN
    RETURN 2;
  ELSE
    RETURN 3;
  END IF;
END$$
DELIMITER ;

-- 调用示例
SELECT s.StudentID
FROM students s
WHERE f_course_set_relation(s.StudentID, '20195400001', '2021-2022-1') = 1;"""
        return {
            "question_type": qtype,
            "params": {},
            "intent_explanation": "实现选课集合关系判定（相等=1，包含=2，其他=3），并完成批量调用筛选。",
            "knowledge_points": ["集合差运算", "用户函数", "逻辑分支"],
            "primary_solution": {"sql": primary_sql, "notes": "使用双向差集判断集合关系。"},
            "equivalent_solutions": [],
            "wrong_examples": [
                {"example": "只做单向包含判断。", "reason": "无法区分“相等”和“包含”。"},
                {"example": "未限制学期。", "reason": "集合定义范围错误。"},
            ],
            "scoring_rubric": programmable_scoring_rubric(),
            "partial_credit_rules": partial_credit_rules_programmable(),
            "validation": {"method": "函数回归测试", "checks": ["相等集合", "单向包含", "互斥集合"]},
        }

              
    return {
        "question_type": "unknown",
        "params": params,
        "intent_explanation": "题目类型未自动识别，需老师人工补全参考答案。",
        "knowledge_points": [],
        "primary_solution": {"sql": "-- TODO", "notes": "待补充"},
        "equivalent_solutions": [],
        "wrong_examples": [],
        "scoring_rubric": query_scoring_rubric(),
        "partial_credit_rules": partial_credit_rules_query(),
        "validation": {"method": "teacher_review_required", "checks": []},
    }


def to_markdown(reference_doc: dict[str, Any]) -> str:
    lines = [
        f"# {reference_doc['paper']}卷 参考答案草案",
        "",
        f"- generated_at_utc: `{reference_doc['generated_at_utc']}`",
        f"- question_count: `{len(reference_doc['questions'])}`",
        "",
    ]
    for q in reference_doc["questions"]:
        ap = q["answer_pack"]
        lines.append(f"## {q['question_id']} {q['section']}")
        lines.append(f"- 题目：{q['normalized_text']}")
        lines.append(f"- 题意解释：{ap['intent_explanation']}")
        lines.append(f"- 考点：{', '.join(ap['knowledge_points'])}")
        lines.append("- 主参考答案：")
        lines.append("```sql")
        lines.append(ap["primary_solution"]["sql"])
        lines.append("```")
        if ap["equivalent_solutions"]:
            lines.append("- 其他解法：")
            for i, eq in enumerate(ap["equivalent_solutions"], start=1):
                lines.append(f"  - 解法{i}：{eq['notes']}")
                lines.append("```sql")
                lines.append(eq["sql"])
                lines.append("```")
        lines.append("- 常见错误与原因：")
        for w in ap["wrong_examples"]:
            lines.append(f"  - 错误：{w['example']}；原因：{w['reason']}")
        lines.append("- 评分细则：")
        for r in ap["scoring_rubric"]:
            lines.append(f"  - {r['criterion']}（{r['points']}分）")
        lines.append("- 部分分规则：")
        for r in ap["partial_credit_rules"]:
            lines.append(f"  - {r['rule']}（{r['score_range']}）")
        lines.append("- 结果校验：")
        lines.append(f"  - 方法：{ap['validation']['method']}")
        for c in ap["validation"]["checks"]:
            lines.append(f"  - 校验项：{c}")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    EXAM_OUT.mkdir(parents=True, exist_ok=True)
    REF_OUT.mkdir(parents=True, exist_ok=True)
    (REF_OUT / "A").mkdir(parents=True, exist_ok=True)
    (REF_OUT / "B").mkdir(parents=True, exist_ok=True)

                                                                 
    if not SCHEMA_KB.exists():
        raise FileNotFoundError(f"Missing Stage-2 output: {SCHEMA_KB}")
    _ = json.loads(SCHEMA_KB.read_text(encoding="utf-8"))

    lines = parse_docx_lines(EXAM_DOCX)
    split = split_exam_sections(lines)
    qA = extract_questions(split["A"], "A")
    qB = extract_questions(split["B"], "B")

    exam_a_path = EXAM_OUT / "exam_A_questions.json"
    exam_b_path = EXAM_OUT / "exam_B_questions.json"
    exam_a_path.write_text(json.dumps(qA, ensure_ascii=False, indent=2), encoding="utf-8")
    exam_b_path.write_text(json.dumps(qB, ensure_ascii=False, indent=2), encoding="utf-8")

    ref_a = {
        "paper": "A",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "questions": [{**q, "answer_pack": build_reference_pack(q), "max_score": 10} for q in qA],
    }
    ref_b = {
        "paper": "B",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "questions": [{**q, "answer_pack": build_reference_pack(q), "max_score": 10} for q in qB],
    }

    ref_a_json = REF_OUT / "exam_A_reference.json"
    ref_b_json = REF_OUT / "exam_B_reference.json"
    ref_a_md = REF_OUT / "exam_A_reference.md"
    ref_b_md = REF_OUT / "exam_B_reference.md"
    ref_a_json.write_text(json.dumps(ref_a, ensure_ascii=False, indent=2), encoding="utf-8")
    ref_b_json.write_text(json.dumps(ref_b, ensure_ascii=False, indent=2), encoding="utf-8")
    ref_a_md.write_text(to_markdown(ref_a), encoding="utf-8")
    ref_b_md.write_text(to_markdown(ref_b), encoding="utf-8")

                               
    for q in ref_a["questions"]:
        p = REF_OUT / "A" / f"{q['question_id']}.json"
        p.write_text(json.dumps(q, ensure_ascii=False, indent=2), encoding="utf-8")
    for q in ref_b["questions"]:
        p = REF_OUT / "B" / f"{q['question_id']}.json"
        p.write_text(json.dumps(q, ensure_ascii=False, indent=2), encoding="utf-8")

    stage3_summary = ROOT / "artifacts" / "03_reference_answers" / "stage3_summary.md"
    stage3_summary.parent.mkdir(parents=True, exist_ok=True)
    stage3_summary.write_text(
        "\n".join(
            [
                "# Stage 3 Summary",
                "",
                "## Completed",
                "- Parsed exam A/B into structured question objects",
                "- Built per-question reference answer packages",
                "- Generated scoring rubric + partial credit + validation strategy",
                "- Wrote JSON and Markdown outputs for teacher review",
                "",
                "## Output Files",
                f"- `{exam_a_path}`",
                f"- `{exam_b_path}`",
                f"- `{ref_a_json}`",
                f"- `{ref_b_json}`",
                f"- `{ref_a_md}`",
                f"- `{ref_b_md}`",
                f"- `{stage3_summary}`",
                "",
                "## Acceptance Snapshot",
                f"- A_question_count={len(qA)}",
                f"- B_question_count={len(qB)}",
                f"- A_reference_count={len(ref_a['questions'])}",
                f"- B_reference_count={len(ref_b['questions'])}",
            ]
        ),
        encoding="utf-8",
    )

    print(f"[stage3] wrote: {exam_a_path}")
    print(f"[stage3] wrote: {exam_b_path}")
    print(f"[stage3] wrote: {ref_a_json}")
    print(f"[stage3] wrote: {ref_b_json}")
    print(f"[stage3] wrote: {ref_a_md}")
    print(f"[stage3] wrote: {ref_b_md}")
    print(f"[stage3] wrote: {stage3_summary}")


if __name__ == "__main__":
    main()


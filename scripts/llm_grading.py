"""LLM-assisted grading module for DB-GradeX.

Uses deeply optimized prompts to call Tongyi Qianwen (Qwen) for:
1. Semantic-level SQL grading (called by stage6)
2. Novel solution equivalence judgment (called by stage7)

Prompt design principles:
- Multi-step chain-of-thought reasoning to reduce randomness
- Strict output schema with field-level constraints
- Embedded grading framework aligned with teacher scoring patterns
- Schema context is pre-compressed to essential info only
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

                                             
try:
    from backend.app.services.ai_gateway.service import chat_json
    from backend.app.core.config import get_settings
except ImportError:
                                                     
    _root = Path(__file__).resolve().parents[1]
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))
    from backend.app.services.ai_gateway.service import chat_json
    from backend.app.core.config import get_settings


                                                                    
                                                        
                                                       
                                                                    

_LECTURE_KNOWLEDGE_CACHE: str | None = None


def _normalize_mygrades_courseid_guidance(text: str) -> str:
    """Keep prompt guidance aligned with the actual generated columns."""
    if not text:
        return text
    text = text.replace(
        "classes表的Period和CourseID是GENERATED虚拟列",
        "classes表和grades表的Period、CourseID都是GENERATED虚拟列",
    )
    text = text.replace(
        "查询学生成绩必须经过grades→classes路径",
        "查询只需要课程信息时可直接用grades.CourseID连接courses.CourseID；需要班级或教师信息时再连接classes",
    )
    text = text.replace(
        "查询学生成绩必须经过grades鈫抍lasses路径",
        "查询只需要课程信息时可直接用grades.CourseID连接courses.CourseID；需要班级或教师信息时再连接classes",
    )
    return text

def get_lecture_knowledge() -> str:
    """Load and cache lecture knowledge summary for prompt injection.

    This is the static fallback used when RAG is not available.
    """
    global _LECTURE_KNOWLEDGE_CACHE
    if _LECTURE_KNOWLEDGE_CACHE is not None:
        return _LECTURE_KNOWLEDGE_CACHE

    _project_root = Path(__file__).resolve().parents[1]
    lk_path = _project_root / "data" / "lecture_knowledge.json"
    if lk_path.exists():
        try:
            lk = json.loads(lk_path.read_text(encoding="utf-8"))
            _LECTURE_KNOWLEDGE_CACHE = _normalize_mygrades_courseid_guidance(lk.get("knowledge_summary", ""))
        except Exception:
            _LECTURE_KNOWLEDGE_CACHE = ""
    else:
        _LECTURE_KNOWLEDGE_CACHE = ""
    return _LECTURE_KNOWLEDGE_CACHE


def get_lecture_knowledge_rag(question_text: str) -> str:
    """Get lecture knowledge via RAG retrieval based on question context.

    Falls back to static knowledge if RAG is not built or unavailable.
    """
    try:
        from backend.app.services.rag_knowledge import get_knowledge_summary_for_grading
        result = get_knowledge_summary_for_grading(question_text)
        if result:
            return _normalize_mygrades_courseid_guidance(result)
    except Exception as exc:
        logger.debug(f"[llm_grading] RAG retrieval failed, using static fallback: {exc}")

    return _normalize_mygrades_courseid_guidance(get_lecture_knowledge())


                                                                    
                                                  
                                                                    

def compress_schema_for_prompt(schema_kb: dict[str, Any], relevant_tables: set[str] | None = None) -> str:
    """Compress schema_knowledge.json into a concise prompt-friendly text.

    Includes full table structure, relationships, and database context.
    """
    tables = schema_kb.get("tables", {})
    lines: list[str] = []

                      
    lines.append("## 数据库背景")
    lines.append("数据库名: mygrades (MySQL 8.0)")
    lines.append("用途: 高校教务管理系统，记录学生选课、成绩、教师授课等信息")
    lines.append("核心业务: 学生(students)通过选课记录(grades)关联到班级(classes)，")
    lines.append("          班级包含课程(courses)和教师(teachers)信息")
    lines.append("")

                                   
    _TABLE_DESC = {
        "students": "学生表 - 存储学生基本信息（学号、姓名、专业、入学年份等）",
        "grades": "选课成绩表 - 学生的选课记录和成绩（核心关联表）",
        "classes": "教学班表 - 每个教学班对应一门课、一个学期、一位教师",
        "courses": "课程表 - 课程基本信息（课程号、课程名、学分等）",
        "teachers": "教师表 - 教师基本信息（工号、姓名、职称等）",
        "departments": "院系表 - 学校院系组织架构",
        "areas": "地区表 - 行政区划信息（省市区层级）",
        "precourses": "前修课程表 - 课程的先修关系",
    }

    lines.append("## 表结构")
    priority = relevant_tables or set(tables.keys())
    for tname in sorted(priority):
        t = tables.get(tname)
        if not t:
            continue
        cols = t.get("columns", [])
        pk = t.get("primary_key", [])
        desc = _TABLE_DESC.get(tname, "")
        lines.append(f"### 表 {tname}" + (f" — {desc}" if desc else ""))
        col_strs = []
        for c in cols:
            extra = ""
            if c["name"] in pk:
                extra = " [PK]"
            if c.get("is_generated"):
                extra += " [GENERATED/虚拟列]"
            col_strs.append(f"  {c['name']} {c.get('data_type', c.get('type', '?'))}{extra}")
        lines.extend(col_strs)
        for fk in t.get("explicit_foreign_keys", []):
            lines.append(f"  FK: ({', '.join(fk['columns'])}) -> {fk['ref_table']}({', '.join(fk['ref_columns'])})")
        lines.append("")

                                 
    lines.append("## 核心表间关系（JOIN路径）")
    lines.append("1. 学生选课: grades.studentid = students.StudentID")
    lines.append("2. 选课班级: grades.classno = classes.Classno")
    lines.append("3. 班级课程: classes.CourseID = courses.CourseID (GENERATED列)")
    lines.append("4. 成绩课程: grades.CourseID = courses.CourseID (GENERATED列，可直接连接)")
    lines.append("5. 班级教师: classes.TeacherID = teachers.TeacherID")
    lines.append("6. 班级学期: classes.Period (GENERATED列, 格式如 '2021-2022-1')")
    lines.append("7. 成绩学期: grades.Period (GENERATED列, 格式如 '2021-2022-1')")
    lines.append("8. 学生院系: students.DeptID = departments.DeptID")
    lines.append("9. 学生籍贯: students.CityID = areas.AreaID")
    lines.append("")
    lines.append("## 重要注意")
    lines.append("- classes表的 Period/CourseID 和 grades表的 Period/CourseID 都是从 classno 中提取的 GENERATED 虚拟列")
    lines.append("- Classno 格式: 课程号+学期+序号 (如 '08305202120221001')")
    lines.append("- grades.CourseID 虽是虚拟列，但可以直接与 courses.CourseID 连接，不应因此扣分")
    lines.append("- 需要班级或教师信息时使用 grades JOIN classes；仅需课程信息时 grades JOIN courses 也是正确路径")
    lines.append("")

                            
    rels = schema_kb.get("inferred_relationships", [])
    if rels:
        lines.append("## 推断的表间关系")
        for r in rels[:15]:
            lines.append(f"  {r['src_table']}.{r['src_column']} -> {r['dst_table']}.{r['dst_column']} (置信度={r['confidence']})")
        lines.append("")

                         
    paths = schema_kb.get("typical_query_paths", [])
    if paths:
        lines.append("## 典型查询路径")
        for p in paths[:8]:
            steps = " -> ".join(
                f"{s['src']} JOIN {s['dst']} ON {s['join']}" for s in p.get("steps", [])
            )
            lines.append(f"  {p.get('path_name', '?')}: {steps}")
        lines.append("")

    return "\n".join(lines)


                                                                    
                                        
                                                                    

_GRADING_SYSTEM_PROMPT = """你是一位经验丰富的数据库课程阅卷教师，拥有10年以上的MySQL教学经验。
你正在批改"数据库原理与应用"课程的SQL实操考试。数据库为MySQL 8.0的mygrades数据库。
你的任务是对学生的SQL答案进行公正、细致的评分。

## 你的评分原则

1. **语义等价优先（最重要）**：只要学生SQL在语义上能得到正确结果，即使写法与参考答案不同，也应给高分甚至满分。
2. **等价写法不扣分**：以下写法均视为等价，不应因此扣分：
   - JOIN ... ON vs JOIN ... USING  
   - 子查询 vs CTE (WITH ... AS)
   - EXISTS vs IN vs JOIN
   - HAVING COUNT(*) >= 2 vs HAVING COUNT(*) > 1
   - 大小写差异（SQL不区分大小写）
   - 列别名差异、列顺序差异
   - 表别名差异
   - 使用不同但等价的WHERE条件表达方式
3. **部分分给予**：即使不完全正确，也应根据知识点掌握程度给予合理的部分分。
4. **关键错误扣分**：表连接路径错误（如缺少中间表导致笛卡尔积）、核心过滤条件缺失/错误、聚合逻辑错误。
5. **一致性**：你的评分应与有经验的教师手动批改结果一致。

## 评分参考案例

案例1：学生只写了SELECT但没有JOIN → 最多2-3分/10分
案例2：学生JOIN路径正确但WHERE条件有遗漏 → 6-7分/10分
案例3：学生核心逻辑完整，只有细节差异 → 8-9.5分/10分
案例4：学生SQL语义完全等价（写法可以不同）→ 满分或9.5+
案例5：学生SQL只有注释或完全无关 → 0分
案例6：学生SQL语法有错但思路正确 → 4-6分/10分
案例7：学生用CTE/子查询替代了参考答案的直接JOIN，但结果相同 → 满分
案例8：学生用USING代替ON，结果相同 → 满分

## 评分框架（请严格逐步分析）

### 第一步：理解题意
- 理解查询目标、约束条件、输出列要求

### 第二步：分析参考答案的核心逻辑路径
- 涉及哪些表、连接方式、过滤条件

### 第三步：分析学生答案
- 逐行阅读学生SQL，判断：
  a) 表连接路径是否正确（可以用不同写法）？
  b) 核心过滤条件是否正确（值可以不同写法但等价）？
  c) 聚合/分组逻辑是否正确？
  d) 输出列是否合理覆盖题目要求？
  e) 整体SQL是否可执行？

### 第四步：逐项打分
- 对每个评分标准给出得分和理由

### 第五步：综合判定
- 语义上是否等价？是否为新其他解法？"""


def build_grading_prompt(
    question_text: str,
    schema_summary: str,
    reference_sql: str,
    equivalent_sqls: list[str],
    student_sql: str,
    max_score: int,
    rubric: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Build the full message list for grading a single question."""

    rubric_text = "\n".join(
        f"  {i+1}. {r['criterion']}（{r['points']}分）"
        for i, r in enumerate(rubric)
    )

    eq_text = ""
    if equivalent_sqls:
        eq_parts = []
        for i, sql in enumerate(equivalent_sqls, 1):
            eq_parts.append(f"其他解法{i}:\n```sql\n{sql}\n```")
        eq_text = "\n".join(eq_parts)
    else:
        eq_text = "（无已知其他解法）"

    lecture_kb = get_lecture_knowledge_rag(question_text)
    lecture_section = f"\n{lecture_kb}\n" if lecture_kb else ""
    detailed_feedback_contract = """

## Detailed feedback fields (required)
In the same JSON object, also include:
- "issue_list": an array of objects with "offending_sql", "problem", "fix", and "severity".
- "offending_sql" must copy the exact wrong student SQL fragment when possible, such as COUNT(*)=2 or WHERE score < 60.
- "long_explanation": a complete Chinese grading explanation that identifies each wrong fragment, explains why it is wrong, and states how to fix it.

If the answer is essentially correct, return an empty issue_list and explain why the SQL is acceptable in long_explanation.
"""

    user_prompt = f"""请对以下学生SQL答案进行评分。

## 数据库 Schema
{schema_summary}
{lecture_section}
## 题目（满分 {max_score} 分）
{question_text}

## 参考答案（主解法）
```sql
{reference_sql}
```

## 已知其他解法
{eq_text}

## 评分细则（总分 {max_score} 分）
{rubric_text}

## 学生答案
```sql
{student_sql}
```

## 评分要求

请你严格按照上述评分框架进行分析，然后输出**纯JSON**（不要包含任何解释文字或markdown标记）。

JSON格式要求：
{{
  "analysis_steps": {{
    "intent": "一句话概括题意",
    "reference_logic": "一句话概括参考答案的核心逻辑路径",
    "student_logic": "一句话概括学生答案的逻辑路径",
    "key_differences": "学生答案与参考答案的关键差异（无差异写'无'）"
  }},
  "total_score": <0到{max_score}之间的数字，精确到0.5>,
  "is_semantically_equivalent": <true或false，判断学生答案在语义上是否能得到正确结果>,
  "rubric_scores": [
    {{"criterion": "评分标准项原文", "max_points": <该项满分>, "earned": <该项得分，精确到0.5>, "reason": "15字以内的扣分/给分理由"}}
  ],
  "error_analysis": "一句话描述学生答案的主要错误（无错误写'无明显错误'）",
  "correction_hint": "一句话给学生的改进建议（正确则写'保持当前解题思路'）",
  "confidence": <0.0到1.0之间的数字，表示你对这次评分的把握程度>,
  "is_novel_solution": <true或false，当学生答案语义正确但与所有已知解法写法显著不同时为true>,
  "novel_reason": "如果is_novel_solution为true，说明这是什么样的新解法（否则写空字符串）"
}}

## 特别注意
1. total_score 必须等于 rubric_scores 中所有 earned 的总和
2. rubric_scores 的数量必须与评分细则数量一致（{len(rubric)}项）
3. 每项 earned 不得超过该项 max_points
4. 如果学生答案为空、只有注释、或完全无关内容，total_score 必须为 0
5. 评分要保守稳健，宁可略低不要虚高——你给出的分数必须与一个严格的教师手动批改误差在2分以内
6. 如果学生SQL语法明显有错（缺少FROM、括号不匹配等），最多给该题50%的分数
7. 只关注SQL逻辑正确性，不因为格式不整齐或注释缺失而扣分"""

    user_prompt += detailed_feedback_contract

    return [
        {"role": "system", "content": _GRADING_SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]


def llm_grade_question(
    question_text: str,
    schema_summary: str,
    reference_sql: str,
    equivalent_sqls: list[str],
    student_sql: str,
    max_score: int,
    rubric: list[dict[str, Any]],
    model: str | None = None,
) -> dict[str, Any] | None:
    """Call Qwen to grade a single student answer.

    Returns parsed dict or None if LLM is unavailable/fails.
    """
    if not student_sql or not student_sql.strip():
        return None

    messages = build_grading_prompt(
        question_text=question_text,
        schema_summary=schema_summary,
        reference_sql=reference_sql,
        equivalent_sqls=equivalent_sqls,
        student_sql=student_sql,
        max_score=max_score,
        rubric=rubric,
    )

    result = chat_json(
        messages=messages,
        model=model or get_settings().llm_grading_model or get_settings().llm_model or "qwen3.6-plus",
        temperature=0.1,
        max_tokens=3072,
        retries_on_parse_fail=1,
    )

    if result is None:
        logger.warning("[llm_grading] LLM returned None, falling back to rule-only scoring")
        return None

                               
    try:
        total = float(result.get("total_score", 0))
        total = max(0.0, min(float(max_score), total))
        result["total_score"] = round(total, 1)

        for rs in result.get("rubric_scores", []):
            earned = float(rs.get("earned", 0))
            max_pts = float(rs.get("max_points", 10))
            rs["earned"] = round(max(0.0, min(max_pts, earned)), 1)

        conf = float(result.get("confidence", 0.5))
        result["confidence"] = max(0.0, min(1.0, conf))

        raw_issues = result.get("issue_list", [])
        normalized_issues: list[dict[str, str]] = []
        if isinstance(raw_issues, list):
            for item in raw_issues:
                if not isinstance(item, dict):
                    continue
                normalized_issues.append(
                    {
                        "offending_sql": str(item.get("offending_sql", "") or "").strip(),
                        "problem": str(item.get("problem", "") or "").strip(),
                        "fix": str(item.get("fix", "") or "").strip(),
                        "severity": str(item.get("severity", "") or "major").strip(),
                    }
                )
        result["issue_list"] = normalized_issues[:8]
        result["long_explanation"] = str(
            result.get("long_explanation")
            or result.get("error_analysis")
            or result.get("correction_hint")
            or ""
        ).strip()

    except (ValueError, TypeError) as e:
        logger.warning(f"[llm_grading] Score validation error: {e}")
        return None

    return result


                                                                    
                                
                                                                    

def fuse_scores(
    rule_score: float,
    llm_result: dict[str, Any],
    max_score: int,
    alpha: float = 0.50,
) -> tuple[float, str, dict[str, Any]]:
    """Fuse rule-based score with LLM score.

    Optimized fusion strategy (v2 - rebalanced):
    - Base weight is 50/50 (alpha=0.50 for rules, 0.50 for LLM)
    - LLM tends to under-score, so rule engine gets higher trust
    - When LLM says semantically equivalent, give near-full marks
    - When scores diverge greatly and rule > LLM, trust rules more
    - Equivalent SQL patterns should not cause score loss
    """
    llm_score = float(llm_result.get("total_score", 0))
    llm_confidence = float(llm_result.get("confidence", 0.5))
    is_equivalent = bool(llm_result.get("is_semantically_equivalent", False))

                                                     
                                                                                
    if is_equivalent and llm_confidence >= 0.6:
        fused = max(llm_score, rule_score, max_score * 0.9)
        fused = min(fused, float(max_score))
        status = "correct"
        feedback = {
            "error": llm_result.get("error_analysis", "无明显错误"),
            "reason": llm_result.get("analysis_steps", {}).get("key_differences", "语义等价"),
            "correction": llm_result.get("correction_hint", "保持当前解题思路"),
            "rule_score": rule_score,
            "llm_score": llm_score,
            "llm_confidence": llm_confidence,
            "alpha_used": 0.0,
            "is_semantically_equivalent": True,
        }
        return round(fused, 1), status, feedback

                                               
    adj_alpha = alpha
    if llm_confidence >= 0.8 and abs(rule_score - llm_score) < max_score * 0.2:
        adj_alpha = 0.40                                                  
    elif llm_confidence >= 0.6:
        adj_alpha = 0.50                
    elif llm_confidence < 0.4:
        adj_alpha = 0.65                                  

    fused = round(adj_alpha * rule_score + (1 - adj_alpha) * llm_score, 1)
    fused = max(0.0, min(float(max_score), fused))

                                                                     
    score_diff = abs(rule_score - llm_score)
    if score_diff > max_score * 0.3:
        higher = max(rule_score, llm_score)
        lower = min(rule_score, llm_score)

                                                                                  
                                                                                 
                                                                               
        if lower <= max_score * 0.05:
            if rule_score >= llm_score:
                if llm_confidence < 0.7:
                    fused = max(fused, rule_score * 0.9)
                else:
                    fused = max(fused, rule_score * 0.78)
            else:
                if llm_confidence >= 0.75:
                    fused = max(fused, llm_score * 0.9)
                else:
                    fused = max(fused, llm_score * 0.78)
        else:
                                                                        
            if rule_score >= llm_score:
                fused = max(fused, rule_score * 0.92)
            else:
                fused = max(fused, higher * 0.88)

        fused = min(fused, float(max_score))

                                                              
    if rule_score <= max_score * 0.1 and llm_score <= max_score * 0.1:
        fused = min(fused, max_score * 0.1)

    fused = round(fused, 1)

                      
    if fused >= max_score * 0.85:
        status = "correct"
    elif fused >= max_score * 0.4:
        status = "partial"
    else:
        status = "incorrect"

                             
    feedback = {
        "error": llm_result.get("error_analysis", ""),
        "reason": llm_result.get("analysis_steps", {}).get("key_differences", ""),
        "correction": llm_result.get("correction_hint", ""),
        "rule_score": rule_score,
        "llm_score": llm_score,
        "llm_confidence": llm_confidence,
        "alpha_used": round(adj_alpha, 3),
        "is_semantically_equivalent": is_equivalent,
    }

    return fused, status, feedback


                                                                    
                            
                                                                    

_NOVEL_SYSTEM_PROMPT = """你是一位数据库课程教师，负责判断学生的SQL答案是否构成一个新的其他解法。

"新其他解法"的判定标准：
1. 学生SQL在语义上能得到与参考答案相同的正确结果
2. 学生SQL的实现方式（写法/思路/策略）与所有已知解法显著不同
3. 仅仅是别名不同、列顺序不同、格式不同，不算新解法
4. 使用了不同的JOIN策略、子查询结构、窗口函数替代等，才算新解法"""


def llm_judge_novel_solution(
    question_text: str,
    schema_summary: str,
    reference_sql: str,
    equivalent_sqls: list[str],
    student_sql: str,
    auto_metrics: dict[str, Any],
    model: str | None = None,
) -> dict[str, Any] | None:
    """Ask LLM to judge if a student solution is truly a novel equivalent."""

    eq_text = "\n".join(
        f"其他解法{i+1}:\n```sql\n{sql}\n```"
        for i, sql in enumerate(equivalent_sqls)
    ) if equivalent_sqls else "（无已知其他解法）"

    user_prompt = f"""请判断以下学生SQL是否构成一个新的其他解法。

## 题目
{question_text}

## 数据库 Schema 摘要
{schema_summary}

## 参考答案
```sql
{reference_sql}
```

## 已知其他解法
{eq_text}

## 学生答案
```sql
{student_sql}
```

## 自动评测指标
- 语法可解析: {auto_metrics.get('syntax_ok', False)}
- 表覆盖率: {auto_metrics.get('table_coverage', 0)}
- 关键词覆盖率: {auto_metrics.get('keyword_coverage', 0)}
- 与参考答案token相似度: {auto_metrics.get('best_similarity', 0)}

请只输出纯JSON（不要包含任何其他文字）：
{{
  "is_equivalent": <true或false，语义上是否能得到正确结果>,
  "is_novel": <true或false，是否为新其他解法>,
  "novelty_type": "新解法的类型（如'子查询替代JOIN'、'CTE重构'等，不是新解法则写空字符串）",
  "explanation": "50字以内的判断理由",
  "confidence": <0.0到1.0>
}}"""

    messages = [
        {"role": "system", "content": _NOVEL_SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    return chat_json(
        messages=messages,
        model=model or get_settings().llm_grading_model or get_settings().llm_model or "qwen3.6-plus",
        temperature=0.1,
        max_tokens=512,
        retries_on_parse_fail=1,
    )

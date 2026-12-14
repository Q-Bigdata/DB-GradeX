from __future__ import annotations

import random
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Any

import sqlparse


_BUILD_LOCK = Lock()
_SUPPORTED_TABLES = [
    "areas",
    "classes",
    "courses",
    "departments",
    "grades",
    "precourses",
    "students",
    "teachers",
]


def _project_root() -> Path:
    return Path(__file__).resolve().parents[4]


def _schema_dump_path() -> Path:
    return _project_root() / "data" / "mygrade.sql"


def _sandbox_db_path() -> Path:
    path = _project_root() / "artifacts" / "online_runtime" / "sandbox" / "mygrades.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _sqlite_type(mysql_decl: str) -> str:
    low = mysql_decl.lower()
    if any(token in low for token in ("int", "tinyint", "bigint")):
        return "INTEGER"
    if any(token in low for token in ("decimal", "float", "double", "real")):
        return "REAL"
    return "TEXT"


def _extract_create_body(sql_text: str, table_name: str) -> str | None:
    match = re.search(
        rf"CREATE TABLE `{re.escape(table_name)}` \((.*?)\)\s*ENGINE=",
        sql_text,
        re.DOTALL | re.IGNORECASE,
    )
    if not match:
        return None
    return match.group(1)


def _build_sqlite_table_ddl(table_name: str, create_body: str) -> str:
    columns: list[str] = []
    primary_key = ""
    for raw_line in create_body.splitlines():
        line = raw_line.strip().rstrip(",")
        if not line:
            continue
        if line.startswith("`"):
            match = re.match(r"`([^`]+)`\s+([^\s,]+)", line)
            if not match:
                continue
            column_name = match.group(1)
            mysql_decl = match.group(2)
            columns.append(f'"{column_name}" {_sqlite_type(mysql_decl)}')
        elif line.upper().startswith("PRIMARY KEY"):
            pk_cols = re.findall(r"`([^`]+)`", line)
            if pk_cols:
                primary_key = ", PRIMARY KEY ({})".format(
                    ", ".join(f'"{column}"' for column in pk_cols)
                )
    ddl = f'CREATE TABLE "{table_name}" ({", ".join(columns)}{primary_key});'
    return ddl


def _extract_insert_statements(sql_text: str, table_name: str) -> list[str]:
    pattern = re.compile(
        rf"INSERT INTO `{re.escape(table_name)}`(?:\s*\(.*?\))?\s*VALUES\s*.*?;",
        re.DOTALL | re.IGNORECASE,
    )
    return [match.group(0) for match in pattern.finditer(sql_text)]


def _hydrate_generated_columns(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        UPDATE classes
        SET Period = substr(Classno, 2, 11),
            CourseID = substr(Classno, 15, 5)
        WHERE Period IS NULL OR Period = '' OR CourseID IS NULL OR CourseID = ''
        """
    )
    conn.execute(
        """
        UPDATE grades
        SET Period = substr(classno, 2, 11),
            CourseID = substr(classno, 15, 5)
        WHERE Period IS NULL OR Period = '' OR CourseID IS NULL OR CourseID = ''
        """
    )


def _prepare_sqlite_sandbox() -> Path:
    dump_path = _schema_dump_path()
    db_path = _sandbox_db_path()
    if db_path.exists() and db_path.stat().st_mtime >= dump_path.stat().st_mtime:
        return db_path

    with _BUILD_LOCK:
        if db_path.exists() and db_path.stat().st_mtime >= dump_path.stat().st_mtime:
            return db_path

        if db_path.exists():
            db_path.unlink()

        sql_text = dump_path.read_text(encoding="utf-8", errors="ignore")
        with sqlite3.connect(db_path) as conn:
            conn.execute("PRAGMA foreign_keys = OFF;")
            for table_name in _SUPPORTED_TABLES:
                create_body = _extract_create_body(sql_text, table_name)
                if not create_body:
                    continue
                conn.execute(_build_sqlite_table_ddl(table_name, create_body))
                for statement in _extract_insert_statements(sql_text, table_name):
                    conn.executescript(statement)
            _hydrate_generated_columns(conn)
            conn.commit()

    return db_path


def _timestampdiff(unit: str, start_value: str | None, end_value: str | None) -> int | None:
    if not unit or start_value is None or end_value is None:
        return None
    try:
        start = datetime.fromisoformat(str(start_value).replace(" ", "T"))
        end = datetime.fromisoformat(str(end_value).replace(" ", "T"))
    except ValueError:
        return None
    unit_upper = str(unit).upper()
    if unit_upper == "YEAR":
        return end.year - start.year - ((end.month, end.day) < (start.month, start.day))
    if unit_upper == "MONTH":
        return (end.year - start.year) * 12 + (end.month - start.month)
    return int((end - start).total_seconds())


def _year(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return datetime.fromisoformat(str(value).replace(" ", "T")).year
    except ValueError:
        return None


def _connect_sandbox() -> sqlite3.Connection:
    conn = sqlite3.connect(_prepare_sqlite_sandbox())
    conn.row_factory = sqlite3.Row
    conn.create_function("RAND", 0, lambda: random.random())
    conn.create_function("CURDATE", 0, lambda: datetime.now().date().isoformat())
    conn.create_function("YEAR", 1, _year)
    conn.create_function("TIMESTAMPDIFF", 3, _timestampdiff)
    conn.create_function("CONCAT", -1, lambda *parts: "".join("" if part is None else str(part) for part in parts))
    return conn


def _strip_comments(sql_text: str) -> str:
    sql_text = re.sub(r"/\*.*?\*/", "", sql_text, flags=re.DOTALL)
    sql_text = re.sub(r"--[^\n]*", "", sql_text)
    sql_text = re.sub(r"#[^\n]*", "", sql_text)
    return sql_text.strip()


def _extract_query_statement(sql_text: str) -> str | None:
    candidates = []
    for statement in sqlparse.split(sql_text):
        stripped = _strip_comments(statement)
        if not stripped:
            continue
        if re.match(r"^(with|select)\b", stripped, re.IGNORECASE):
            candidates.append(stripped)
    return candidates[-1] if candidates else None


def _execute_query(conn: sqlite3.Connection, statement: str) -> dict[str, Any]:
    statement = re.sub(r"TIMESTAMPDIFF\s*\(\s*YEAR\s*,", "TIMESTAMPDIFF('YEAR',", statement, flags=re.IGNORECASE)
    cursor = conn.execute(statement)
    rows = cursor.fetchall()
    return {
        "columns": [item[0] for item in cursor.description or []],
        "rows": [tuple(row) for row in rows],
    }


def _normalize_cell(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 4)
    if value is None:
        return None
    return str(value).strip()


def _normalize_rows(rows: list[tuple[Any, ...]]) -> list[tuple[Any, ...]]:
    return sorted(tuple(_normalize_cell(cell) for cell in row) for row in rows)


def _row_overlap(student_rows: list[tuple[Any, ...]], reference_rows: list[tuple[Any, ...]]) -> float:
    left = set(student_rows)
    right = set(reference_rows)
    if not left and not right:
        return 1.0
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _evaluate_query_answer(
    question_type: str,
    student_sql_blocks: list[str],
    reference_sqls: list[str],
    max_score: int,
) -> dict[str, Any]:
    joined = "\n".join(student_sql_blocks).strip()
    student_query = _extract_query_statement(joined)
    if not student_query:
        return {
            "supported": True,
            "status": "failed",
            "score": 0.0,
            "engine": "sqlite-query",
            "trace": {"error": "no_select_statement"},
        }

    if question_type in {"random_student_rank"}:
        try:
            with _connect_sandbox() as conn:
                result = _execute_query(conn, student_query)
            row_count = len(result["rows"])
            columns = len(result["columns"])
            score = float(max_score) if row_count > 0 and columns >= 2 else float(max_score) * 0.3
            return {
                "supported": True,
                "status": "partial" if score < max_score else "passed",
                "score": round(score, 1),
                "engine": "sqlite-query",
                "trace": {
                    "row_count": row_count,
                    "column_count": columns,
                    "special_case": "random_student_rank",
                },
            }
        except Exception as exc:
            return {
                "supported": False,
                "status": "skipped",
                "score": 0.0,
                "engine": "sqlite-query",
                "trace": {"error": str(exc)},
            }

    try:
        with _connect_sandbox() as conn:
            student_result = _execute_query(conn, student_query)
            normalized_student_rows = _normalize_rows(student_result["rows"])
            best_ratio = 0.0
            matched_reference = None
            reference_shapes: list[dict[str, Any]] = []

            for index, reference_sql in enumerate(reference_sqls):
                reference_query = _extract_query_statement(reference_sql)
                if not reference_query:
                    continue
                reference_result = _execute_query(conn, reference_query)
                normalized_reference_rows = _normalize_rows(reference_result["rows"])
                ratio = _row_overlap(normalized_student_rows, normalized_reference_rows)
                reference_shapes.append(
                    {
                        "index": index,
                        "row_count": len(reference_result["rows"]),
                        "column_count": len(reference_result["columns"]),
                        "overlap": round(ratio, 4),
                    }
                )
                same_columns = len(student_result["columns"]) == len(reference_result["columns"])
                if same_columns and normalized_student_rows == normalized_reference_rows:
                    return {
                        "supported": True,
                        "status": "passed",
                        "score": float(max_score),
                        "engine": "sqlite-query",
                        "trace": {
                            "matched_reference": index,
                            "row_count": len(student_result["rows"]),
                            "column_count": len(student_result["columns"]),
                            "reference_shapes": reference_shapes,
                        },
                    }
                if ratio > best_ratio:
                    best_ratio = ratio
                    matched_reference = index

            score = 0.0
            status = "failed"
            if best_ratio > 0:
                status = "partial"
                score = max_score * min(0.85, 0.3 + best_ratio * 0.55)

            return {
                "supported": True,
                "status": status,
                "score": round(score, 1),
                "engine": "sqlite-query",
                "trace": {
                    "matched_reference": matched_reference,
                    "row_count": len(student_result["rows"]),
                    "column_count": len(student_result["columns"]),
                    "best_overlap": round(best_ratio, 4),
                    "reference_shapes": reference_shapes,
                },
            }
    except Exception as exc:
        return {
            "supported": False,
            "status": "skipped",
            "score": 0.0,
            "engine": "sqlite-query",
            "trace": {"error": str(exc)},
        }


def _reference_symbol_name(reference_sql: str, symbol_kind: str) -> str | None:
    match = re.search(rf"CREATE\s+{symbol_kind}\s+([a-zA-Z0-9_]+)", reference_sql, re.IGNORECASE)
    if not match:
        return None
    return match.group(1)


def _evaluate_program_answer(
    ref_question: dict[str, Any],
    student_sql_blocks: list[str],
    max_score: int,
) -> dict[str, Any]:
    answer_pack = ref_question.get("answer_pack", {}) or {}
    question_type = answer_pack.get("question_type", "query")
    reference_sql = answer_pack.get("primary_solution", {}).get("sql", "")
    student_sql = "\n".join(student_sql_blocks)
    normalized_sql = _strip_comments(student_sql).lower()
    validation_checks = answer_pack.get("validation", {}).get("checks", []) or []
    rubric_count = max(len(validation_checks), 4)
    matched = 0
    trace_checks: dict[str, bool] = {}

    if question_type == "proc_pagination":
        trace_checks = {
            "create_procedure": "create procedure" in normalized_sql,
            "has_limit": "limit" in normalized_sql,
            "has_offset": "offset" in normalized_sql,
            "has_case_or_if": "case" in normalized_sql or "if " in normalized_sql,
        }
    elif question_type == "func_recursive_precourse":
        trace_checks = {
            "create_function": "create function" in normalized_sql,
            "recursive_logic": (
                "with recursive" in normalized_sql
                or "while " in normalized_sql
                or "loop" in normalized_sql
                or "find_in_set" in normalized_sql
            ),
            "uses_precourses": "precourses" in normalized_sql,
            "aggregates_titles": "group_concat" in normalized_sql or "concat" in normalized_sql,
        }
    elif question_type == "func_course_set_relation":
        trace_checks = {
            "create_function": "create function" in normalized_sql,
            "uses_except_or_not_exists": "except" in normalized_sql or "not exists" in normalized_sql,
            "uses_distinct_courses": "distinct" in normalized_sql and "courseid" in normalized_sql,
            "returns_relation_code": "return" in normalized_sql and ("if " in normalized_sql or "case" in normalized_sql),
        }
    else:
        trace_checks = {
            "definition_present": "create " in normalized_sql,
            "reference_keywords": sum(1 for token in ("select", "join", "where") if token in normalized_sql) >= 2,
        }

    matched = sum(1 for value in trace_checks.values() if value)
    symbol_kind = "PROCEDURE" if "proc" in question_type else "FUNCTION"
    expected_name = _reference_symbol_name(reference_sql, symbol_kind)
    if expected_name:
        trace_checks["matching_name"] = expected_name.lower() in normalized_sql
        matched = sum(1 for value in trace_checks.values() if value)

    score = max_score * (matched / max(len(trace_checks), rubric_count))
    if matched == len(trace_checks):
        status = "passed"
        score = float(max_score)
    elif matched >= max(2, len(trace_checks) // 2):
        status = "partial"
    else:
        status = "failed"

    return {
        "supported": True,
        "status": status,
        "score": round(score, 1),
        "engine": "static-program",
        "trace": {
            "question_type": question_type,
            "checks": trace_checks,
            "validation_checks": validation_checks,
        },
    }


def evaluate_answer_execution(
    ref_question: dict[str, Any],
    student_sql_blocks: list[str],
    max_score: int,
    *,
    mysql_available: bool | None = None,
    mysql_runner: Any | None = None,
) -> dict[str, Any]:
    answer_pack = ref_question.get("answer_pack", {}) or {}
    question_type = answer_pack.get("question_type", "query")
    reference_sqls = [answer_pack.get("primary_solution", {}).get("sql", "")]
    reference_sqls.extend(
        item.get("sql", "")
        for item in answer_pack.get("equivalent_solutions", []) or []
        if item.get("sql")
    )

    if question_type in {
        "proc_pagination",
        "func_recursive_precourse",
        "func_course_set_relation",
    }:
        return _evaluate_program_answer(ref_question, student_sql_blocks, max_score)

                                        
    sqlite_result = _evaluate_query_answer(question_type, student_sql_blocks, reference_sqls, max_score)

                                                         
    mysql_result = _try_mysql_evaluation(
        student_sql_blocks,
        reference_sqls,
        max_score,
        mysql_available=mysql_available,
        mysql_runner=mysql_runner,
    )

    if mysql_result is None:
        return sqlite_result

                                                  
    merged = dict(sqlite_result)
    merged["mysql_result"] = mysql_result

    if mysql_result.get("supported") and mysql_result.get("status") in ("passed", "partial"):
                                                                          
        if mysql_result["status"] == "passed":
            merged["status"] = "passed"
            merged["score"] = float(max_score)
        elif mysql_result.get("score", 0) > sqlite_result.get("score", 0):
            merged["status"] = mysql_result["status"]
            merged["score"] = mysql_result["score"]

        merged["engine"] = "sqlite+mysql"
        merged.setdefault("trace", {})["mysql_validated"] = True
    elif mysql_result.get("status") == "failed" and sqlite_result.get("status") == "passed":
                                                            
        merged["status"] = "partial"
        merged["score"] = min(
            sqlite_result.get("score", 0),
            max_score * 0.85,
        )
        merged["engine"] = "sqlite+mysql"
        merged.setdefault("trace", {})["mysql_validated"] = False
        merged.setdefault("trace", {})["mysql_error"] = mysql_result.get("trace", {}).get("error", "")

    return merged


def _try_mysql_evaluation(
    student_sql_blocks: list[str],
    reference_sqls: list[str],
    max_score: int,
    *,
    mysql_available: bool | None = None,
    mysql_runner: Any | None = None,
) -> dict[str, Any] | None:
    """Attempt MySQL direct execution. Returns None if MySQL is unavailable."""
    try:
        from backend.app.services.sql_execution import is_mysql_available, get_mysql_runner

        if mysql_available is False:
            return None
        if mysql_available is None and not is_mysql_available():
            return None

        runner = mysql_runner or get_mysql_runner()
        student_sql = "\n".join(student_sql_blocks).strip()
        if not student_sql:
            return None

        return runner.execute_and_compare(
            student_sql=student_sql,
            reference_sqls=[sql for sql in reference_sqls if sql.strip()],
            max_score=max_score,
        )

    except Exception as exc:
        import logging
        logging.getLogger("execution").debug(f"[mysql] Evaluation attempt failed: {exc}")
        return None

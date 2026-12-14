"""MySQL direct execution runner for SQL verification.

Connects to a real MySQL instance to execute and verify student SQL answers.
Complements the existing SQLite sandbox with full MySQL compatibility.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from typing import Any

import pymysql

from backend.app.core.config import get_settings

logger = logging.getLogger("sql_execution")

_runner_lock = Lock()
_runner_instance: MySQLRunner | None = None


@dataclass
class ExecutionResult:
    """Result of a SQL execution."""
    success: bool
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    error: str = ""
    execution_time_ms: float = 0.0
    row_count: int = 0
    affected_rows: int = 0


def _project_root() -> Path:
    return Path(__file__).resolve().parents[4]


def _schema_dump_path() -> Path:
    return _project_root() / "data" / "mygrade.sql"


class MySQLRunner:
    """MySQL execution engine for SQL verification."""

    def __init__(
        self,
        host: str = "localhost",
        port: int = 3306,
        user: str = "root",
        password: str = "",
        database: str = "mygrades",
    ):
        self.host = host
        self.port = port
        self.user = user
        self.password = password
        self.database = database
        self._reset_lock = Lock()

    def _connect(self, use_database: bool = True) -> pymysql.Connection:
        """Create a new MySQL connection."""
        kwargs: dict[str, Any] = {
            "host": self.host,
            "port": self.port,
            "user": self.user,
            "password": self.password,
            "charset": "utf8mb4",
            "collation": "utf8mb4_0900_ai_ci",
            "connect_timeout": 10,
            "read_timeout": 30,
            "write_timeout": 30,
            "autocommit": True,
        }
        if use_database:
            kwargs["database"] = self.database
        conn = pymysql.connect(**kwargs)
                                                            
                                                                           
        cursor = conn.cursor()
        cursor.execute("SET NAMES utf8mb4 COLLATE utf8mb4_0900_ai_ci")
        cursor.close()
        return conn

    def test_connection(self) -> dict[str, Any]:
        """Test MySQL connectivity."""
        try:
            conn = self._connect(use_database=False)
            cursor = conn.cursor()
            cursor.execute("SELECT VERSION()")
            version = cursor.fetchone()[0]
            conn.close()
            return {
                "connected": True,
                "version": version,
                "host": self.host,
                "port": self.port,
                "database": self.database,
            }
        except Exception as exc:
            return {
                "connected": False,
                "error": str(exc),
                "host": self.host,
                "port": self.port,
            }

    def reset_database(self) -> dict[str, Any]:
        """Reset the database from the SQL dump file.

        Drops and recreates the database, then executes the dump.
        """
        dump_path = _schema_dump_path()
        if not dump_path.exists():
            raise FileNotFoundError(f"SQL dump not found: {dump_path}")

        with self._reset_lock:
            start = time.time()
            try:
                                
                sql_text = dump_path.read_bytes()
                for enc in ("utf-8", "gb18030", "gbk", "latin1"):
                    try:
                        sql_text_str = sql_text.decode(enc)
                        break
                    except UnicodeDecodeError:
                        continue
                else:
                    sql_text_str = sql_text.decode("utf-8", errors="replace")

                                          
                conn = self._connect(use_database=False)
                cursor = conn.cursor()

                                            
                cursor.execute(f"DROP DATABASE IF EXISTS `{self.database}`")
                cursor.execute(
                    f"CREATE DATABASE `{self.database}` "
                    f"DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"
                )
                cursor.execute(f"USE `{self.database}`")

                                         
                                                                            
                statements = self._split_sql_statements(sql_text_str)
                executed = 0
                for stmt in statements:
                    stmt = stmt.strip()
                    if not stmt or stmt.startswith("--") or stmt.startswith("/*"):
                        continue
                                             
                    upper = stmt.upper()
                    if any(upper.startswith(skip) for skip in (
                        "SET ", "LOCK TABLES", "UNLOCK TABLES",
                        "DROP DATABASE", "CREATE DATABASE", "USE ",
                    )):
                        continue
                    try:
                        cursor.execute(stmt)
                        executed += 1
                    except pymysql.Error as exc:
                                                                                
                        if "already exists" not in str(exc).lower():
                            logger.debug(f"[mysql] Skip statement error: {exc}")

                conn.close()
                elapsed = round((time.time() - start) * 1000, 1)

                logger.info(
                    f"[mysql] Database reset complete: {executed} statements, "
                    f"{elapsed}ms"
                )
                return {
                    "success": True,
                    "database": self.database,
                    "statements_executed": executed,
                    "elapsed_ms": elapsed,
                }

            except Exception as exc:
                logger.error(f"[mysql] Database reset failed: {exc}")
                return {
                    "success": False,
                    "error": str(exc),
                    "database": self.database,
                }

    def _split_sql_statements(self, sql_text: str) -> list[str]:
        """Split SQL text into individual statements, handling DELIMITERs."""
                                                                
                                                             
        statements: list[str] = []
        current = ""
        in_quote = False
        quote_char = ""
        i = 0

                                            
        lines = sql_text.split("\n")
        delimiter = ";"
        cleaned_lines: list[str] = []

        for line in lines:
            stripped = line.strip()
            if stripped.upper().startswith("DELIMITER"):
                parts = stripped.split(None, 1)
                if len(parts) > 1:
                    delimiter = parts[1].strip()
                continue
            cleaned_lines.append(line)

        text = "\n".join(cleaned_lines)

                                                
        i = 0
        n = len(text)
        while i < n:
            ch = text[i]
            if ch in ("'", '"', '`'):
                if not in_quote:
                    in_quote = True
                    quote_char = ch
                elif ch == quote_char:
                                             
                    if i + 1 < n and text[i + 1] == ch:
                        current += ch
                        i += 1
                    else:
                        in_quote = False
                current += ch
            elif not in_quote and text[i:i + len(delimiter)] == delimiter:
                stmt = current.strip()
                if stmt:
                    statements.append(stmt)
                current = ""
                i += len(delimiter) - 1
            else:
                current += ch
            i += 1

        if current.strip():
            statements.append(current.strip())

        return statements

    def _strip_delimiter_and_split(self, sql_text: str) -> list[str]:
        """Strip DELIMITER directives and split into executable statements.

        DELIMITER is a mysql CLI-only command that cannot be sent via pymysql.
        This method removes DELIMITER lines, uses the custom delimiter to split
        the SQL body (e.g. stored procedure bodies), then returns clean statements.
        """
        lines = sql_text.split("\n")
        delimiter = ";"
        segments: list[str] = []
        current: list[str] = []

        for line in lines:
            stripped = line.strip()
            if stripped.upper().startswith("DELIMITER"):
                                                          
                body = "\n".join(current).strip()
                if body:
                                                
                    for part in self._split_by_delimiter(body, delimiter):
                        if part.strip():
                            segments.append(part.strip())
                current = []
                                   
                parts = stripped.split(None, 1)
                if len(parts) > 1:
                    delimiter = parts[1].strip()
                continue
            current.append(line)

                         
        body = "\n".join(current).strip()
        if body:
            for part in self._split_by_delimiter(body, delimiter):
                if part.strip():
                    segments.append(part.strip())

        return segments

    @staticmethod
    def _split_by_delimiter(text: str, delimiter: str) -> list[str]:
        """Split text by delimiter, respecting quoted strings."""
        if delimiter == ";":
                                                      
            parts: list[str] = []
            current = ""
            in_quote = False
            quote_char = ""
            i = 0
            n = len(text)
            while i < n:
                ch = text[i]
                if ch in ("'", '"', '`'):
                    if not in_quote:
                        in_quote = True
                        quote_char = ch
                    elif ch == quote_char:
                        if i + 1 < n and text[i + 1] == ch:
                            current += ch
                            i += 1
                        else:
                            in_quote = False
                    current += ch
                elif not in_quote and ch == ";":
                    if current.strip():
                        parts.append(current.strip())
                    current = ""
                else:
                    current += ch
                i += 1
            if current.strip():
                parts.append(current.strip())
            return parts
        else:
                                          
            return [p for p in text.split(delimiter) if p.strip()]

    def execute_sql(
        self,
        sql_text: str,
        timeout: int = 30,
    ) -> ExecutionResult:
        """Execute SQL and return results.

        Handles both queries (SELECT/WITH) and DDL/DML statements.
        Automatically strips DELIMITER directives (mysql CLI-only) and
        executes multi-statement SQL sequentially.
        """
        start = time.time()
        try:
                                                        
            has_delimiter = bool(
                re.search(r"^\s*DELIMITER\s+", sql_text, re.IGNORECASE | re.MULTILINE)
            )

            if has_delimiter:
                statements = self._strip_delimiter_and_split(sql_text)
            else:
                statements = [sql_text]

            if not statements or all(not s.strip() for s in statements):
                return ExecutionResult(
                    success=False,
                    error="Empty SQL statement",
                )

            conn = self._connect()
            cursor = conn.cursor()

                               
            cursor.execute(f"SET SESSION MAX_EXECUTION_TIME = {timeout * 1000}")

                                                                       
                                                           
            last_result: ExecutionResult | None = None

            for stmt in statements:
                stmt = stmt.strip()
                if not stmt:
                    continue
                                    
                check = re.sub(r"--[^\n]*", "", stmt)
                check = re.sub(r"/\*.*?\*/", "", check, flags=re.DOTALL)
                if not check.strip():
                    continue

                cursor.execute(stmt)

                if cursor.description:
                    columns = [desc[0] for desc in cursor.description]
                    rows = cursor.fetchall()
                    elapsed = round((time.time() - start) * 1000, 1)
                    last_result = ExecutionResult(
                        success=True,
                        columns=columns,
                        rows=[tuple(row) for row in rows],
                        row_count=len(rows),
                        execution_time_ms=elapsed,
                    )
                else:
                    elapsed = round((time.time() - start) * 1000, 1)
                    last_result = ExecutionResult(
                        success=True,
                        affected_rows=cursor.rowcount,
                        execution_time_ms=elapsed,
                    )

            conn.close()

            if last_result is not None:
                return last_result

            elapsed = round((time.time() - start) * 1000, 1)
            return ExecutionResult(
                success=True,
                execution_time_ms=elapsed,
            )

        except pymysql.Error as exc:
            elapsed = round((time.time() - start) * 1000, 1)
            return ExecutionResult(
                success=False,
                error=str(exc),
                execution_time_ms=elapsed,
            )
        except Exception as exc:
            elapsed = round((time.time() - start) * 1000, 1)
            return ExecutionResult(
                success=False,
                error=f"Unexpected error: {exc}",
                execution_time_ms=elapsed,
            )

    def execute_and_compare(
        self,
        student_sql: str,
        reference_sqls: list[str],
        max_score: int,
    ) -> dict[str, Any]:
        """Execute student SQL and compare with reference SQL results.

        Returns a dict with status, score, and comparison details.
        """
        student_result = self.execute_sql(student_sql)
        if not student_result.success:
            return {
                "supported": True,
                "status": "failed",
                "score": 0.0,
                "engine": "mysql-direct",
                "trace": {
                    "error": student_result.error,
                    "execution_time_ms": student_result.execution_time_ms,
                },
            }

                                
        student_rows = _normalize_rows(student_result.rows)
        best_overlap = 0.0
        matched_ref = None
        ref_shapes: list[dict[str, Any]] = []

        for idx, ref_sql in enumerate(reference_sqls):
            ref_sql = ref_sql.strip()
            if not ref_sql:
                continue

            ref_result = self.execute_sql(ref_sql)
            if not ref_result.success:
                ref_shapes.append({
                    "index": idx,
                    "error": ref_result.error,
                })
                continue

            ref_rows = _normalize_rows(ref_result.rows)
            overlap = _row_overlap(student_rows, ref_rows)
            ref_shapes.append({
                "index": idx,
                "row_count": ref_result.row_count,
                "column_count": len(ref_result.columns),
                "overlap": round(overlap, 4),
            })

                               
            same_cols = len(student_result.columns) == len(ref_result.columns)
            if same_cols and student_rows == ref_rows:
                return {
                    "supported": True,
                    "status": "passed",
                    "score": float(max_score),
                    "engine": "mysql-direct",
                    "trace": {
                        "matched_reference": idx,
                        "row_count": student_result.row_count,
                        "column_count": len(student_result.columns),
                        "reference_shapes": ref_shapes,
                        "execution_time_ms": student_result.execution_time_ms,
                    },
                }

            if overlap > best_overlap:
                best_overlap = overlap
                matched_ref = idx

                                        
        score = 0.0
        status = "failed"
        if best_overlap > 0:
            status = "partial"
            score = max_score * min(0.85, 0.3 + best_overlap * 0.55)

        return {
            "supported": True,
            "status": status,
            "score": round(score, 1),
            "engine": "mysql-direct",
            "trace": {
                "matched_reference": matched_ref,
                "row_count": student_result.row_count,
                "column_count": len(student_result.columns),
                "best_overlap": round(best_overlap, 4),
                "reference_shapes": ref_shapes,
                "execution_time_ms": student_result.execution_time_ms,
            },
        }


def _normalize_cell(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 4)
    if value is None:
        return None
    return str(value).strip()


def _normalize_rows(rows: list[tuple]) -> list[tuple]:
    return sorted(tuple(_normalize_cell(cell) for cell in row) for row in rows)


def _row_overlap(student_rows: list[tuple], reference_rows: list[tuple]) -> float:
    left = set(student_rows)
    right = set(reference_rows)
    if not left and not right:
        return 1.0
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def is_mysql_available() -> bool:
    """Check if MySQL is enabled and connectable."""
    s = get_settings()
    if not s.mysql_enabled:
        return False
    runner = get_mysql_runner()
    result = runner.test_connection()
    return result.get("connected", False)


def get_mysql_runner() -> MySQLRunner:
    """Get or create the singleton MySQLRunner instance."""
    global _runner_instance
    if _runner_instance is None:
        with _runner_lock:
            if _runner_instance is None:
                s = get_settings()
                _runner_instance = MySQLRunner(
                    host=s.mysql_host,
                    port=s.mysql_port,
                    user=s.mysql_user,
                    password=s.mysql_password,
                    database=s.mysql_database,
                )
    return _runner_instance

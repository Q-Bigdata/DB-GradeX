"""SQL execution API endpoints for direct MySQL verification."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from backend.app.services.sql_execution import (
    ExecutionResult,
    get_mysql_runner,
    is_mysql_available,
)

router = APIRouter(prefix="/sql", tags=["sql"])


@router.get("/databases")
def sql_databases() -> dict[str, Any]:
    """List available database configurations and connectivity status."""
    runner = get_mysql_runner()
    conn_result = runner.test_connection()
    return {
        "mysql_available": conn_result.get("connected", False),
        "databases": [
            {
                "database_id": "mygrades",
                "name": "MyGrades 教学数据库",
                "description": "高校教务管理系统，包含学生、课程、成绩等数据",
                "connected": conn_result.get("connected", False),
                "version": conn_result.get("version", ""),
                "host": conn_result.get("host", ""),
                "port": conn_result.get("port", 0),
                "error": conn_result.get("error", ""),
            }
        ],
    }


@router.post("/execute")
def sql_execute(body: dict[str, Any]) -> dict[str, Any]:
    """Execute SQL against the teaching database.

    Body: {
        "database_id": "mygrades",
        "sql_text": "SELECT * FROM students LIMIT 5",
        "reset_before_run": false
    }
    """
    if not is_mysql_available():
        raise HTTPException(
            status_code=503,
            detail="MySQL is not available. Check MYSQL_ENABLED and connection settings in .env",
        )

    sql_text = body.get("sql_text", "").strip()
    if not sql_text:
        raise HTTPException(status_code=400, detail="sql_text is required")

    reset_before_run = body.get("reset_before_run", False)
    runner = get_mysql_runner()

                                               
    if reset_before_run:
        reset_result = runner.reset_database()
        if not reset_result.get("success"):
            return {
                "success": False,
                "error": f"Database reset failed: {reset_result.get('error', 'unknown')}",
                "reset_result": reset_result,
            }

                     
    result = runner.execute_sql(sql_text)

                                        
    rows_formatted = []
    for row in result.rows[:500]:                     
        rows_formatted.append([
            None if cell is None else str(cell) if not isinstance(cell, (int, float)) else cell
            for cell in row
        ])

    return {
        "success": result.success,
        "columns": result.columns,
        "rows": rows_formatted,
        "row_count": result.row_count,
        "affected_rows": result.affected_rows,
        "execution_time_ms": result.execution_time_ms,
        "error": result.error,
        "truncated": result.row_count > 500,
    }


@router.post("/verify")
def sql_verify(body: dict[str, Any]) -> dict[str, Any]:
    """Verify student SQL correctness by comparing with reference SQL.

    Body: {
        "sql_text": "student SQL",
        "reference_sql": "reference SQL",
        "max_score": 10
    }
    """
    if not is_mysql_available():
        raise HTTPException(
            status_code=503,
            detail="MySQL is not available. Check MYSQL_ENABLED and connection settings in .env",
        )

    sql_text = body.get("sql_text", "").strip()
    reference_sql = body.get("reference_sql", "").strip()
    if not sql_text:
        raise HTTPException(status_code=400, detail="sql_text is required")
    if not reference_sql:
        raise HTTPException(status_code=400, detail="reference_sql is required")

    max_score = int(body.get("max_score", 10))
    runner = get_mysql_runner()

    return runner.execute_and_compare(
        student_sql=sql_text,
        reference_sqls=[reference_sql],
        max_score=max_score,
    )


@router.post("/reset")
def sql_reset() -> dict[str, Any]:
    """Reset the teaching database to its initial state from SQL dump."""
    if not is_mysql_available():
        raise HTTPException(
            status_code=503,
            detail="MySQL is not available.",
        )

    runner = get_mysql_runner()
    return runner.reset_database()

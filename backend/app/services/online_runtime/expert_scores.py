"""Expert scoring memory module.

When the AI grading pipeline encounters an unusual solution that it can't
confidently score, it asks a teacher for a score. This module stores that
teacher score and its SQL fingerprint so that next time a similar SQL
appears, the system can automatically reuse the teacher's score without
asking again.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _project_root() -> Path:
    return Path(__file__).resolve().parents[4]


def _expert_store_path() -> Path:
    path = _project_root() / "artifacts" / "online_runtime" / "expert_scores.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _tokenize_sql(sql: str) -> set[str]:
    """Extract meaningful tokens from SQL for fingerprinting."""
    tokens = re.findall(r"[a-zA-Z_]+|\d+", sql.lower())
    stop = {"select", "from", "where", "and", "or", "on", "as", "in", "the", "a", "is"}
    return {t for t in tokens if t not in stop and len(t) > 1}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _read_store() -> list[dict[str, Any]]:
    path = _expert_store_path()
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def _write_store(records: list[dict[str, Any]]) -> None:
    path = _expert_store_path()
    path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")


def save_expert_score(
    paper: str,
    question_id: str,
    sql_blocks: list[str],
    teacher_score: float,
    max_score: int,
    reviewer: str,
    comment: str = "",
) -> dict[str, Any]:
    """Save a teacher-provided score for an unusual SQL solution.

    The SQL fingerprint (token set) is stored so future similar solutions
    can be automatically scored.
    """
    sql_text = "\n".join(sql_blocks)
    tokens = _tokenize_sql(sql_text)

    record = {
        "paper": paper.upper(),
        "question_id": question_id,
        "sql_tokens": sorted(tokens),
        "sql_preview": sql_text[:500],
        "teacher_score": teacher_score,
        "max_score": max_score,
        "reviewer": reviewer,
        "comment": comment,
        "created_at_utc": _utc_now(),
        "match_count": 0,
    }

    store = _read_store()
    store.append(record)
    _write_store(store)
    return record


def find_similar_expert_score(
    paper: str,
    question_id: str,
    sql_blocks: list[str],
    threshold: float = 0.70,
) -> dict[str, Any] | None:
    """Find a previously-scored similar SQL solution.

    Returns the expert record if a match is found (Jaccard ≥ threshold),
    or None if no similar solution has been scored before.
    """
    sql_text = "\n".join(sql_blocks)
    query_tokens = _tokenize_sql(sql_text)
    if not query_tokens:
        return None

    store = _read_store()
    best_match = None
    best_sim = 0.0

    for record in store:
        if record.get("paper", "").upper() != paper.upper():
            continue
        if record.get("question_id", "") != question_id:
            continue
        stored_tokens = set(record.get("sql_tokens", []))
        sim = _jaccard(query_tokens, stored_tokens)
        if sim >= threshold and sim > best_sim:
            best_sim = sim
            best_match = record

    if best_match is not None:
                               
        best_match["match_count"] = best_match.get("match_count", 0) + 1
        _write_store(store)

    return best_match


def list_expert_scores(paper: str | None = None) -> list[dict[str, Any]]:
    """List all expert score records, optionally filtered by paper."""
    store = _read_store()
    if paper:
        store = [r for r in store if r.get("paper", "").upper() == paper.upper()]
    return store

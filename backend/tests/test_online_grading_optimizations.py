from __future__ import annotations

import backend.app.services.online_grading.service as svc
from scripts.stage6_grading_engine import Metrics


def _ref_question() -> dict:
    return {
        "question_id": "B01",
        "normalized_text": "List students who match the required grade condition.",
        "max_score": 10,
        "answer_pack": {
            "question_type": "query",
            "intent_explanation": "Join students and grades, then apply the required filter.",
            "primary_solution": {
                "sql": (
                    "SELECT s.StudentName "
                    "FROM grades g JOIN students s ON g.StudentID = s.StudentID "
                    "WHERE g.Score < 60 AND g.MakeupCount = 2"
                ),
                "notes": "Use grades as the fact table and join students by id.",
            },
            "equivalent_solutions": [],
            "scoring_rubric": [{"criterion": "logic", "points": 10}],
        },
    }


def _runtime() -> dict:
    return {
        "known_tables": {"grades", "students"},
        "schema_summary": "schema",
        "llm_available": True,
        "novel_judge_available": False,
        "chat_json_fn": None,
    }


def _parsed_payload(sql: str | None = None) -> dict:
    return {
        "student_id": "TEST-001",
        "student_name": "Student",
        "segments": [
            {
                "segment_id": "seg_1",
                "sql_blocks": [
                    sql
                    or (
                        "SELECT s.StudentName "
                        "FROM grades g JOIN students s ON g.StudentID = s.StudentID "
                        "GROUP BY s.StudentName HAVING COUNT(*)=2"
                    )
                ],
            }
        ],
    }


def _alignment_payload() -> dict:
    return {
        "student_id": "TEST-001",
        "student_name": "Student",
        "paper": "B",
        "question_alignment": [
            {
                "question_id": "B01",
                "matched_segments": ["seg_1"],
                "final_confidence": 0.92,
            }
        ],
        "summary": {"answered_count": 1, "missing_count": 0},
    }


def test_b_paper_uses_single_core_llm_call_without_short_comment_llm(monkeypatch) -> None:
    ref_question = _ref_question()
    runtime = _runtime()
    short_comment_calls: list[dict] = []
    runtime["chat_json_fn"] = lambda **kwargs: short_comment_calls.append(kwargs) or {"comment": "short"}

    monkeypatch.setattr(svc, "load_reference_doc", lambda paper: {"questions": [ref_question]})
    monkeypatch.setattr(
        svc,
        "expected_tables_and_keywords",
        lambda *args, **kwargs: ({"grades", "students"}, {"join", "where"}, [ref_question["answer_pack"]["primary_solution"]["sql"]]),
    )
    monkeypatch.setattr(svc, "compute_metrics", lambda **kwargs: Metrics(True, 0.8, 0.8, 0.5, 0.92))
    monkeypatch.setattr(svc, "score_from_metrics", lambda *args, **kwargs: (8.0, "partial"))
    monkeypatch.setattr(svc, "feedback_message", lambda *args, **kwargs: {"error": "", "reason": "minor mismatch", "correction": "Fix the filter."})
    monkeypatch.setattr(
        svc,
        "evaluate_answer_execution",
        lambda *args, **kwargs: {"supported": True, "status": "partial", "score": 8.0, "trace": {}},
    )

    llm_calls: list[dict] = []

    def fake_llm_grade_question(**kwargs):
        llm_calls.append(kwargs)
        return {
            "total_score": 8.0,
            "confidence": 0.8,
            "is_semantically_equivalent": False,
            "is_novel_solution": False,
            "novel_reason": "",
            "analysis_steps": {"key_differences": "COUNT filter is too strict"},
            "error_analysis": "COUNT filter mismatch",
            "correction_hint": "Use the required threshold.",
            "issue_list": [
                {
                    "offending_sql": "COUNT(*)=2",
                    "problem": "The count threshold does not match the question.",
                    "fix": "Use the threshold required by the prompt.",
                    "severity": "major",
                }
            ],
            "long_explanation": "COUNT(*)=2 is too strict for this question.",
            "rubric_scores": [{"criterion": "logic", "max_points": 10, "earned": 8.0, "reason": "minor mismatch"}],
        }

    monkeypatch.setattr(svc, "llm_grade_question", fake_llm_grade_question)
    monkeypatch.setattr(svc, "_build_analysis_steps", lambda *args, **kwargs: {"intent": "", "student_logic": "", "key_differences": "COUNT filter is too strict", "reference_logic": ""})
    monkeypatch.setattr(svc, "find_similar_expert_score", lambda **kwargs: None)

    student_result, _ = svc.grade_student(
        upload_item={"student_id": "TEST-001", "student_name": "Student"},
        parsed_payload=_parsed_payload(),
        alignment_payload=_alignment_payload(),
        runtime=runtime,
        task_log=lambda message: None,
        request_novel_review=lambda candidate: {"score": None},
    )

    question = student_result["questions"][0]
    assert len(llm_calls) == 1
    assert short_comment_calls == []
    assert "COUNT(*)=2" in question["ai_comment"]
    assert question["issue_list"][0]["offending_sql"] == "COUNT(*)=2"


def test_mysql_cached_runner_path_does_not_reprobe_availability(monkeypatch) -> None:
    from backend.app.services.online_grading import execution
    import backend.app.services.sql_execution as sql_execution

    class Runner:
        def execute_and_compare(self, **kwargs):
            return {"supported": True, "status": "passed", "score": kwargs["max_score"], "trace": {}}

    monkeypatch.setattr(sql_execution, "is_mysql_available", lambda: (_ for _ in ()).throw(AssertionError("should not reprobe")))

    result = execution._try_mysql_evaluation(
        ["SELECT 1"],
        ["SELECT 1"],
        10,
        mysql_available=True,
        mysql_runner=Runner(),
    )

    assert result["status"] == "passed"


def test_prepare_runtime_checks_mysql_once(monkeypatch) -> None:
    import backend.app.services.sql_execution as sql_execution

    class Runner:
        def __init__(self) -> None:
            self.calls = 0

        def test_connection(self) -> bool:
            self.calls += 1
            return True

    runner = Runner()
    monkeypatch.setattr(sql_execution, "get_mysql_runner", lambda: runner)
    monkeypatch.setattr(svc, "load_question_bank", lambda: {"A": [], "B": []})
    monkeypatch.setattr(svc, "load_json", lambda path: {"tables": {"students": {}}})
    monkeypatch.setattr(svc, "_load_llm_tools", lambda: None)
    monkeypatch.setattr(svc, "compress_schema_for_prompt", lambda schema: "schema")
    monkeypatch.setattr(svc, "llm_grade_question", lambda **kwargs: None)
    monkeypatch.setattr(svc, "fuse_scores", lambda *args, **kwargs: (0, "incorrect", {}))

    runtime = svc.prepare_runtime()

    assert runtime["mysql_available"] is True
    assert runtime["mysql_runner"] is runner
    assert runner.calls == 1


def test_stage3_scope_guard_retries_with_lecture_only_prompt(monkeypatch) -> None:
    import scripts.stage3_ai_reference_builder as stage3

    question = {
        "question_id": "B01",
        "question_no": 1,
        "paper": "B",
        "normalized_text": "Use JOIN to list student names with grades.",
    }
    monkeypatch.setattr(
        stage3,
        "_get_lecture_context",
        lambda question_text, top_k=4: (
            "Lecture evidence: JOIN connects related tables with ON conditions.",
            [{"index": 1, "tags": ["join"], "section": "JOIN"}],
        ),
    )

    calls: list[list[dict[str, str]]] = []

    def fake_chat_json(**kwargs):
        calls.append(kwargs["messages"])
        if len(calls) == 1:
            return {
                "question_type": "query",
                "intent_explanation": "Use an unsupported window function.",
                "knowledge_points": ["window function"],
                "primary_solution": {"sql": "SELECT ROW_NUMBER() OVER () AS rn FROM students", "notes": ""},
                "equivalent_solutions": [],
                "wrong_examples": [],
                "scoring_rubric": [{"criterion": "logic", "points": 10}],
            }
        return {
            "question_type": "query_join",
            "intent_explanation": "Use JOIN according to the lecture.",
            "knowledge_points": ["join"],
            "primary_solution": {"sql": "SELECT s.Name FROM students s JOIN grades g ON s.StudentID = g.studentid", "notes": ""},
            "equivalent_solutions": [],
            "wrong_examples": [],
            "scoring_rubric": [{"criterion": "logic", "points": 10}],
        }

    monkeypatch.setattr(stage3, "chat_json", fake_chat_json)

    result = stage3.generate_reference_for_question(question, "schema", model="test-model")

    assert result is not None
    assert len(calls) == 2
    assert "Lecture RAG Evidence" in calls[0][1]["content"]
    assert result["scope_guard"] == "passed_after_retry"
    assert result["scope_review_required"] is False
    assert result["lecture_context_refs"][0]["section"] == "JOIN"


def test_stage3_reference_cache_prefers_official_and_ignores_unverified_draft(monkeypatch) -> None:
    from pathlib import Path
    import scripts.stage3_ai_reference_builder as stage3

    official_path = Path("exam_A_reference_official.json")
    draft_path = Path("exam_A_reference.json")
    cache_path = Path("reference_cache.json")
    docs = {
        official_path: {
            "questions": [
                {
                    "paper": "A",
                    "question_id": "A01",
                    "normalized_text": "Official checked question",
                    "answer_pack": {"primary_solution": {"sql": "SELECT official"}},
                }
            ]
        },
        draft_path: {
            "questions": [
                {
                    "paper": "A",
                    "question_id": "A02",
                    "normalized_text": "Unverified draft question",
                    "answer_pack": {"primary_solution": {"sql": "SELECT draft"}},
                }
            ]
        },
    }

    monkeypatch.setattr(stage3, "REFERENCE_CACHE_PATH", cache_path)
    monkeypatch.setattr(stage3, "_safe_load_json", lambda path: docs.get(path))
    monkeypatch.setattr(
        stage3,
        "_seed_reference_paths",
        lambda paper: [("official", official_path), ("draft", draft_path)],
    )

    cache = stage3._load_reference_cache("schema", ["A"])
    official_hit = stage3._cached_reference_for_question(
        cache,
        {"paper": "A", "normalized_text": "Official checked question"},
        "schema",
    )
    draft_hit = stage3._cached_reference_for_question(
        cache,
        {"paper": "A", "normalized_text": "Unverified draft question"},
        "schema",
    )

    assert official_hit is not None
    assert official_hit["answer_pack"]["primary_solution"]["sql"] == "SELECT official"
    assert official_hit["scope_guard"] == "cache_confirmed"
    assert draft_hit is None


def test_duplicate_llm_grading_reuses_batch_cache(monkeypatch) -> None:
    ref_question = _ref_question()
    runtime = _runtime()

    monkeypatch.setattr(svc, "load_reference_doc", lambda paper: {"questions": [ref_question]})
    monkeypatch.setattr(
        svc,
        "expected_tables_and_keywords",
        lambda *args, **kwargs: (
            {"grades", "students"},
            {"join", "where"},
            [ref_question["answer_pack"]["primary_solution"]["sql"]],
        ),
    )
    monkeypatch.setattr(svc, "compute_metrics", lambda **kwargs: Metrics(True, 0.8, 0.8, 0.5, 0.92))
    monkeypatch.setattr(svc, "score_from_metrics", lambda *args, **kwargs: (8.0, "partial"))
    monkeypatch.setattr(
        svc,
        "feedback_message",
        lambda *args, **kwargs: {"error": "", "reason": "minor mismatch", "correction": "Fix the filter."},
    )
    monkeypatch.setattr(
        svc,
        "evaluate_answer_execution",
        lambda *args, **kwargs: {"supported": True, "status": "partial", "score": 8.0, "trace": {}},
    )
    monkeypatch.setattr(
        svc,
        "_build_analysis_steps",
        lambda *args, **kwargs: {"intent": "", "student_logic": "", "key_differences": "", "reference_logic": ""},
    )
    monkeypatch.setattr(svc, "find_similar_expert_score", lambda **kwargs: None)

    llm_calls: list[dict] = []

    def fake_llm_grade_question(**kwargs):
        llm_calls.append(kwargs)
        return {
            "total_score": 8.0,
            "confidence": 0.8,
            "is_semantically_equivalent": False,
            "is_novel_solution": False,
            "rubric_scores": [{"criterion": "logic", "max_points": 10, "earned": 8.0, "reason": "minor mismatch"}],
        }

    monkeypatch.setattr(svc, "llm_grade_question", fake_llm_grade_question)

    logs: list[str] = []
    for student_id in ["TEST-001", "TEST-002"]:
        svc.grade_student(
            upload_item={"student_id": student_id, "student_name": "Student"},
            parsed_payload={**_parsed_payload(), "student_id": student_id},
            alignment_payload={**_alignment_payload(), "student_id": student_id},
            runtime=runtime,
            task_log=logs.append,
            request_novel_review=lambda candidate: {"score": None},
        )

    assert len(llm_calls) == 1
    assert any("llm grading cache hit" in item for item in logs)

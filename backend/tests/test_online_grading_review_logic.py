from __future__ import annotations

import backend.app.services.online_grading.service as svc
from scripts.stage6_grading_engine import Metrics
from scripts.llm_grading import fuse_scores


def _base_ref_question() -> dict:
    return {
        "question_id": "B01",
        "normalized_text": "查询成绩低于60且补考2次的学生姓名。",
        "max_score": 10,
        "answer_pack": {
            "question_type": "query",
            "primary_solution": {
                "sql": (
                    "SELECT s.StudentName "
                    "FROM grades g JOIN students s ON g.StudentID = s.StudentID "
                    "WHERE g.Score < 60 AND g.MakeupCount = 2"
                )
            },
            "equivalent_solutions": [],
            "scoring_rubric": [
                {"criterion": "核心查询逻辑正确", "points": 10},
            ],
        },
    }


def _base_runtime() -> dict:
    return {
        "known_tables": {"grades", "students"},
        "schema_summary": "schema",
        "llm_available": True,
        "novel_judge_available": True,
        "chat_json_fn": None,
    }


def _base_parsed_payload() -> dict:
    return {
        "student_id": "TEST-001",
        "student_name": "Student",
        "segments": [
            {
                "segment_id": "seg_1",
                "sql_blocks": [
                    (
                        "WITH failed AS ("
                        "SELECT StudentID FROM grades WHERE Score < 60 AND MakeupCount = 2"
                        ") "
                        "SELECT s.StudentName FROM failed f JOIN students s ON f.StudentID = s.StudentID"
                    )
                ],
            }
        ],
    }


def _base_alignment_payload() -> dict:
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


def _patch_common(monkeypatch, *, llm_result: dict, novel_judgment: dict | None) -> None:
    ref_question = _base_ref_question()

    monkeypatch.setattr(svc, "load_reference_doc", lambda paper: {"questions": [ref_question]})
    monkeypatch.setattr(
        svc,
        "expected_tables_and_keywords",
        lambda *args, **kwargs: ({"grades", "students"}, {"join", "where"}, [ref_question["answer_pack"]["primary_solution"]["sql"]]),
    )
    monkeypatch.setattr(
        svc,
        "compute_metrics",
        lambda **kwargs: Metrics(True, 1.0, 0.9, 0.18, 0.92),
    )
    monkeypatch.setattr(svc, "score_from_metrics", lambda *args, **kwargs: (8.5, "correct"))
    monkeypatch.setattr(
        svc,
        "feedback_message",
        lambda *args, **kwargs: {"error": "", "reason": "ok", "correction": "ok"},
    )
    monkeypatch.setattr(
        svc,
        "evaluate_answer_execution",
        lambda *args, **kwargs: {"supported": True, "status": "passed", "score": 10.0, "trace": {}},
    )
    monkeypatch.setattr(svc, "llm_grade_question", lambda **kwargs: llm_result)
    monkeypatch.setattr(svc, "llm_judge_novel_solution", lambda **kwargs: novel_judgment)
    monkeypatch.setattr(svc, "_build_analysis_steps", lambda *args, **kwargs: {"intent": "", "student_logic": "", "key_differences": "", "reference_logic": ""})
    monkeypatch.setattr(svc, "find_similar_expert_score", lambda **kwargs: None)


def test_equivalent_variant_no_longer_forces_teacher_review(monkeypatch) -> None:
    _patch_common(
        monkeypatch,
        llm_result={
            "total_score": 9.0,
            "confidence": 0.82,
            "is_semantically_equivalent": True,
            "is_novel_solution": False,
            "novel_reason": "",
            "analysis_steps": {"key_differences": "CTE 重写"},
            "error_analysis": "",
            "correction_hint": "保持当前思路",
            "rubric_scores": [{"criterion": "核心查询逻辑正确", "max_points": 10, "earned": 9.0, "reason": "语义正确"}],
        },
        novel_judgment={
            "is_equivalent": True,
            "is_novel": False,
            "novelty_type": "",
            "explanation": "只是常见等价写法，不属于新解法。",
            "confidence": 0.95,
        },
    )

    review_calls: list[dict] = []

    student_result, reference_updated = svc.grade_student(
        upload_item={"student_id": "TEST-001", "student_name": "Student"},
        parsed_payload=_base_parsed_payload(),
        alignment_payload=_base_alignment_payload(),
        runtime=_base_runtime(),
        task_log=lambda message: None,
        request_novel_review=lambda candidate: review_calls.append(candidate) or {"score": None},
    )

    assert review_calls == []
    assert reference_updated is False
    assert student_result["requires_review"] is False
    assert student_result["questions"][0]["requires_review"] is False
    assert student_result["questions"][0]["novel_judgment"]["is_novel"] is False


def test_execution_pass_skips_llm_and_emits_long_comment(monkeypatch) -> None:
    ref_question = _base_ref_question()
    runtime = _base_runtime()
    runtime["novel_judge_available"] = False

    monkeypatch.setattr(svc, "load_reference_doc", lambda paper: {"questions": [ref_question]})
    monkeypatch.setattr(
        svc,
        "expected_tables_and_keywords",
        lambda *args, **kwargs: ({"grades", "students"}, {"join", "where"}, [ref_question["answer_pack"]["primary_solution"]["sql"]]),
    )
    monkeypatch.setattr(svc, "compute_metrics", lambda **kwargs: Metrics(True, 1.0, 1.0, 0.95, 0.92))
    monkeypatch.setattr(svc, "score_from_metrics", lambda *args, **kwargs: (10.0, "correct"))
    monkeypatch.setattr(svc, "feedback_message", lambda *args, **kwargs: {"error": "", "reason": "rule ok", "correction": ""})
    monkeypatch.setattr(
        svc,
        "evaluate_answer_execution",
        lambda *args, **kwargs: {"supported": True, "status": "passed", "score": 10.0, "trace": {"mysql_validated": True}},
    )

    llm_calls: list[dict] = []
    monkeypatch.setattr(svc, "llm_grade_question", lambda **kwargs: llm_calls.append(kwargs) or None)
    monkeypatch.setattr(svc, "_build_analysis_steps", lambda *args, **kwargs: {"intent": "Find matching students", "student_logic": "Correct join", "key_differences": "", "reference_logic": "Join grades to students"})
    monkeypatch.setattr(svc, "find_similar_expert_score", lambda **kwargs: None)

    student_result, reference_updated = svc.grade_student(
        upload_item={"student_id": "TEST-001", "student_name": "Student"},
        parsed_payload=_base_parsed_payload(),
        alignment_payload=_base_alignment_payload(),
        runtime=runtime,
        task_log=lambda message: None,
        request_novel_review=lambda candidate: {"score": None},
    )

    question = student_result["questions"][0]
    assert llm_calls == []
    assert reference_updated is False
    assert "结论" in question["ai_comment"]
    assert "问题定位" in question["ai_comment"]
    assert "如何修正" in question["ai_comment"]
    assert question["detailed_feedback"]["long_explanation"]
    assert question["analysis_steps_full"]["student_logic"]
    assert question["issue_list"] == []


def test_ai_confirmed_novel_solution_still_enters_teacher_review(monkeypatch) -> None:
    _patch_common(
        monkeypatch,
        llm_result={
            "total_score": 9.0,
            "confidence": 0.88,
            "is_semantically_equivalent": True,
            "is_novel_solution": True,
            "novel_reason": "使用 CTE + 反连接实现了与参考答案不同的思路。",
            "analysis_steps": {"key_differences": "CTE + 反连接"},
            "error_analysis": "",
            "correction_hint": "保持当前思路",
            "rubric_scores": [{"criterion": "核心查询逻辑正确", "max_points": 10, "earned": 9.0, "reason": "语义正确"}],
        },
        novel_judgment={
            "is_equivalent": True,
            "is_novel": True,
            "novelty_type": "CTE 重构",
            "explanation": "语义正确，但实现思路与现有解法明显不同。",
            "confidence": 0.93,
        },
    )

    review_calls: list[dict] = []

    student_result, reference_updated = svc.grade_student(
        upload_item={"student_id": "TEST-001", "student_name": "Student"},
        parsed_payload=_base_parsed_payload(),
        alignment_payload=_base_alignment_payload(),
        runtime=_base_runtime(),
        task_log=lambda message: None,
        request_novel_review=lambda candidate: review_calls.append(candidate)
        or {
            "score": 10.0,
            "comment": "确认作为新解法记入",
            "approve_as_equivalent": True,
        },
    )

    assert len(review_calls) == 1
    assert review_calls[0]["review_kind"] == "novel_solution"
    assert review_calls[0]["detected_by"] == "ai_novel_judge"
    assert student_result["questions"][0]["requires_review"] is True
    assert student_result["questions"][0]["feedback"]["teacher_comment"] == "确认作为新解法记入"
    assert reference_updated is True


def test_fuse_scores_does_not_plain_average_rule_high_vs_llm_zero() -> None:
    score, status, feedback = fuse_scores(
        rule_score=7.2,
        llm_result={
            "total_score": 0.0,
            "confidence": 0.5,
            "is_semantically_equivalent": False,
            "analysis_steps": {"key_differences": "判断冲突"},
            "error_analysis": "LLM 偏向 0 分",
            "correction_hint": "",
        },
        max_score=10,
        alpha=0.6,
    )

    assert score >= 6.4
    assert status == "partial"
    assert feedback["alpha_used"] == 0.6


def test_large_rule_llm_split_with_zero_score_triggers_teacher_review(monkeypatch) -> None:
    ref_question = _base_ref_question()
    runtime = _base_runtime()
    runtime["novel_judge_available"] = False

    monkeypatch.setattr(svc, "load_reference_doc", lambda paper: {"questions": [ref_question]})
    monkeypatch.setattr(
        svc,
        "expected_tables_and_keywords",
        lambda *args, **kwargs: ({"grades", "students"}, {"join", "where"}, [ref_question["answer_pack"]["primary_solution"]["sql"]]),
    )
    monkeypatch.setattr(
        svc,
        "compute_metrics",
        lambda **kwargs: Metrics(True, 1.0, 0.8, 0.41, 0.9),
    )
    monkeypatch.setattr(svc, "score_from_metrics", lambda *args, **kwargs: (7.2, "partial"))
    monkeypatch.setattr(
        svc,
        "feedback_message",
        lambda *args, **kwargs: {"error": "", "reason": "规则侧认为基本正确", "correction": ""},
    )
    monkeypatch.setattr(
        svc,
        "evaluate_answer_execution",
        lambda *args, **kwargs: {"supported": False, "status": "skipped", "score": 0.0, "trace": {"error": "sandbox error"}},
    )
    monkeypatch.setattr(
        svc,
        "llm_grade_question",
        lambda **kwargs: {
            "total_score": 0.0,
            "confidence": 0.5,
            "is_semantically_equivalent": False,
            "is_novel_solution": False,
            "novel_reason": "",
            "analysis_steps": {"key_differences": "LLM 与规则冲突"},
            "error_analysis": "LLM 偏向 0 分",
            "correction_hint": "",
            "rubric_scores": [{"criterion": "核心查询逻辑正确", "max_points": 10, "earned": 0.0, "reason": "未命中"}],
        },
    )
    monkeypatch.setattr(svc, "_build_analysis_steps", lambda *args, **kwargs: {"intent": "", "student_logic": "", "key_differences": "", "reference_logic": ""})
    monkeypatch.setattr(svc, "find_similar_expert_score", lambda **kwargs: None)

    review_calls: list[dict] = []

    student_result, reference_updated = svc.grade_student(
        upload_item={"student_id": "TEST-001", "student_name": "Student"},
        parsed_payload=_base_parsed_payload(),
        alignment_payload=_base_alignment_payload(),
        runtime=runtime,
        task_log=lambda message: None,
        request_novel_review=lambda candidate: review_calls.append(candidate) or {"score": 7.0, "comment": "进入复核", "approve_as_equivalent": False},
    )

    assert len(review_calls) == 1
    assert review_calls[0]["review_kind"] == "low_confidence_score"
    assert student_result["questions"][0]["feedback"]["teacher_comment"] == "进入复核"
    assert reference_updated is False

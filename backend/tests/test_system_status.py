import json

import pytest
from fastapi.testclient import TestClient

from backend.app.api import ui_data, upload
from backend.app.api.upload import _task_controls, _tasks
from backend.app.main import app
from backend.app.services import demo_reset
from backend.app.services.online_runtime import service as runtime


@pytest.fixture(autouse=True)
def demo_workspace(tmp_path, monkeypatch):
    """Keep login resets away from the teacher's files and use a synthetic roster."""
    monkeypatch.setattr(ui_data, "_root", lambda: tmp_path)
    monkeypatch.setattr(upload, "_root", lambda: tmp_path)
    monkeypatch.setattr(runtime, "_project_root", lambda: tmp_path)
    monkeypatch.setattr(demo_reset, "ROOT", tmp_path)
    snapshots = tmp_path / "artifacts" / "historical_snapshots" / "A" / "07_grading"
    snapshots.mkdir(parents=True)
    for index in range(1, 34):
        student_id = f"TEST-{index:03d}"
        record = {"student_id": student_id, "paper": "A", "total_score": 70, "questions": []}
        (snapshots / f"{student_id}_grading.json").write_text(json.dumps(record), encoding="utf-8")
    return tmp_path


def _reset_demo_state(client: TestClient) -> None:
    response = client.post(
        "/api/v1/ui/auth/login",
        params={"username": "teacher", "password": "dbgradex"},
    )
    assert response.status_code == 200


def test_system_status_endpoint() -> None:
    client = TestClient(app)
    _reset_demo_state(client)

    response = client.get("/api/v1/ui/system-status")
    assert response.status_code == 200

    payload = response.json()
    assert "headline_metrics" in payload
    assert "paper_states" in payload

    papers = {item["paper"]: item for item in payload["paper_states"]}
    assert set(papers.keys()) == {"A", "B"}
    assert papers["A"]["display_source"] == "historical"
    assert papers["B"]["display_source"] == "historical"
    assert papers["A"]["student_count"] == 33
    assert papers["A"]["historical_snapshot_ref"]["student_count"] == 33
    assert papers["B"]["student_count"] == 0


def test_b_grading_requires_confirmed_reference() -> None:
    client = TestClient(app)
    _reset_demo_state(client)

    response = client.post("/api/v1/upload/grade?paper=B")
    assert response.status_code == 400
    assert "teacher-confirmed reference" in response.json()["detail"]


def test_results_summary_excludes_unuploaded_b_history() -> None:
    client = TestClient(app)
    _reset_demo_state(client)

    response = client.get("/api/v1/ui/results/summary")
    assert response.status_code == 200

    papers = {item["paper"] for item in response.json()["students"]}
    assert "B" not in papers


def test_results_summary_includes_all_historical_a_students(demo_workspace) -> None:
    client = TestClient(app)
    _reset_demo_state(client)

    response = client.get("/api/v1/ui/results/summary")
    assert response.status_code == 200

    student_ids = {item["student_id"] for item in response.json()["students"]}
    snapshots = demo_workspace / "artifacts" / "historical_snapshots" / "A" / "07_grading"
    expected_ids = {p.name.removesuffix("_grading.json") for p in snapshots.glob("*_grading.json")}
    assert expected_ids
    assert expected_ids <= student_ids


def test_login_resets_b_demo_files_and_task_cache(demo_workspace) -> None:
    client = TestClient(app)
    root = demo_workspace

    demo_files = [
        root / "artifacts" / "03_reference_answers" / "draft" / "exam_B_reference.json",
        root / "artifacts" / "online_runtime" / "B" / "upload_index.json",
        root / "artifacts" / "online_runtime" / "B" / "latest_grading_log.json",
        root / "artifacts" / "online_runtime" / "expert_scores.json",
    ]
    for path in demo_files:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}", encoding="utf-8")

    _tasks["grade-demo-reset"] = {
        "task_id": "grade-demo-reset",
        "task_type": "grade",
        "paper": "B",
        "status": "running",
        "logs": ["demo"],
    }
    _task_controls["grade-demo-reset"] = {"pending_candidate": {"paper": "B"}}

    response = client.post(
        "/api/v1/ui/auth/login",
        params={"username": "teacher", "password": "dbgradex"},
    )
    assert response.status_code == 200

    payload = response.json()["demo_reset"]
    assert payload["paper"] == "B"
    assert payload["removed_task_count"] >= 1
    assert "grade-demo-reset" not in _tasks
    assert "grade-demo-reset" not in _task_controls
    for path in demo_files:
        assert not path.exists()

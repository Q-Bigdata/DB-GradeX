from fastapi.testclient import TestClient

from backend.app.main import app


def test_health_endpoints() -> None:
    client = TestClient(app)

    r1 = client.get("/healthz")
    assert r1.status_code == 200
    assert r1.json()["status"] == "ok"

    r2 = client.get("/api/v1/health")
    assert r2.status_code == 200
    assert r2.json()["status"] == "ok"


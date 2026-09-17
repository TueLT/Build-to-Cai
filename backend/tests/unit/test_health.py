from fastapi.testclient import TestClient

from api.main import create_app


def test_health_without_external_credentials(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with TestClient(create_app()) as client:
        response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "cai-api"}


def test_health_is_read_only():
    with TestClient(create_app()) as client:
        assert client.post("/api/health", json={}).status_code == 405

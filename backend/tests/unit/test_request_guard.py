"""Spec 112 §5–§6: chặn CSRF bằng Fetch Metadata + Origin, header bảo mật mặc định của response API."""

import pytest
from fastapi import FastAPI
from fastapi.responses import Response
from fastapi.testclient import TestClient

from api.request_guard import RequestGuardMiddleware, csrf_rejection
from runtime_config import ConfigurationError, allowed_origins

HOST = "cai.example.com"


@pytest.fixture
def calls() -> list[str]:
    return []


def _client(calls: list[str], monkeypatch, *, env: str = "test", allowed: str = "") -> TestClient:
    monkeypatch.setenv("CAI_ENV", env)
    monkeypatch.setenv("CAI_ALLOWED_ORIGINS", allowed)
    app = FastAPI()

    @app.post("/api/v1/things")
    def write() -> dict:
        calls.append("write")
        return {"ok": True}

    @app.get("/api/v1/things")
    def read() -> dict:
        calls.append("read")
        return {"ok": True}

    @app.get("/api/v1/html")
    def html() -> Response:
        return Response("<p>x</p>", media_type="text/html",
                        headers={"Content-Security-Policy": "default-src 'none'; sandbox", "Cache-Control": "private"})

    app.add_middleware(RequestGuardMiddleware)
    return TestClient(app, base_url=f"https://{HOST}")


@pytest.mark.parametrize("site", ["cross-site", "same-site"])
def test_unsafe_request_from_another_site_is_rejected_before_handler(calls, monkeypatch, site):
    response = _client(calls, monkeypatch).post("/api/v1/things", headers={"Sec-Fetch-Site": site,
                                                                          "Origin": "https://evil.example.com"})
    assert response.status_code == 403
    assert response.json()["code"] == "csrf_rejected"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert calls == []


@pytest.mark.parametrize("site", ["same-origin", "none"])
def test_same_origin_and_user_initiated_requests_pass(calls, monkeypatch, site):
    response = _client(calls, monkeypatch).post("/api/v1/things", headers={"Sec-Fetch-Site": site})
    assert response.status_code == 200 and calls == ["write"]


def test_allowed_origin_may_call_from_another_site(calls, monkeypatch):
    client = _client(calls, monkeypatch, allowed="https://app.example.com")
    assert client.post("/api/v1/things", headers={"Sec-Fetch-Site": "same-site",
                                                  "Origin": "https://app.example.com"}).status_code == 200
    assert client.post("/api/v1/things", headers={"Sec-Fetch-Site": "same-site",
                                                  "Origin": "https://other.example.com"}).status_code == 403


def test_without_fetch_metadata_origin_must_match_the_request(calls, monkeypatch):
    client = _client(calls, monkeypatch)
    assert client.post("/api/v1/things", headers={"Origin": f"https://{HOST}"}).status_code == 200
    assert client.post("/api/v1/things", headers={"Origin": "https://evil.example.com"}).status_code == 403
    assert client.post("/api/v1/things", headers={"Origin": "null"}).status_code == 403
    # Không phải trình duyệt (không có Fetch Metadata lẫn Origin): lớp header riêng + đăng nhập lo phần còn lại.
    assert client.post("/api/v1/things").status_code == 200
    assert calls == ["write", "write"]


def test_origin_compared_with_forwarded_host_behind_a_proxy():
    headers = {b"host": b"10.0.0.5:8000", b"x-forwarded-host": HOST.encode(), b"x-forwarded-proto": b"https",
               b"origin": f"https://{HOST}".encode()}
    assert csrf_rejection("POST", headers, "http") is None
    assert csrf_rejection("POST", {**headers, b"x-forwarded-proto": b"http"}, "http") == "origin:mismatch"


def test_safe_methods_are_never_blocked(calls, monkeypatch):
    response = _client(calls, monkeypatch).get("/api/v1/things", headers={"Sec-Fetch-Site": "cross-site"})
    assert response.status_code == 200 and calls == ["read"]


def test_default_security_headers_and_route_headers_win(calls, monkeypatch):
    client = _client(calls, monkeypatch)
    headers = client.get("/api/v1/things").headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
    assert headers["cache-control"] == "no-store"
    assert headers["cross-origin-resource-policy"] == "same-origin"
    assert "strict-transport-security" not in headers
    html = client.get("/api/v1/html").headers
    assert html["content-security-policy"] == "default-src 'none'; sandbox"
    assert html["cache-control"] == "private"


def test_hsts_only_in_production(calls, monkeypatch):
    headers = _client(calls, monkeypatch, env="production").get("/api/v1/things").headers
    assert headers["strict-transport-security"] == "max-age=31536000"


def test_allowed_origins_validated(monkeypatch):
    monkeypatch.setenv("CAI_ALLOWED_ORIGINS", "https://App.example.com/, http://localhost:5173")
    assert allowed_origins() == frozenset({"https://app.example.com", "http://localhost:5173"})
    monkeypatch.setenv("CAI_ALLOWED_ORIGINS", "app.example.com")
    with pytest.raises(ConfigurationError):
        allowed_origins()

from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from api import auth, dev_identity, render_preview
from api.errors import ApiError, api_error_handler
from api.render_preview import is_google_oauth_path
from scripts.render_preview import PreviewConfigurationError, configure_environment, process_commands

ROOT = Path(__file__).resolve().parents[3]


def test_configure_environment_separates_admin_and_rls_app_roles():
    env = {
        "CAI_RENDER_DATABASE_URL": "postgres://owner:owner-secret@db.internal:5432/cai",
        "CAI_DB_APP_PASSWORD": "app/+ secret=",
        "CAI_PUBLIC_APP_ORIGIN": "https://cai-preview.vercel.app/",
        "CAI_CONNECTOR_STATE_KEY": "render-generated-state",
        "CAI_GOOGLE_MCP_STORE_KEY": "render-generated-store",
    }
    configure_environment(env)
    assert make_url(env["CAI_ADMIN_DATABASE_URL"]).username == "owner"
    app = make_url(env["CAI_DATABASE_URL"])
    assert app.username == "cai_app" and app.password == "app/+ secret="
    assert env["CAI_ALLOWED_ORIGINS"] == "https://cai-preview.vercel.app"
    assert env["CAI_GOOGLE_SIGNIN_REDIRECT_URI"].endswith("/api/v1/auth/google/callback")
    assert env["CAI_GOOGLE_MCP_REDIRECT_URI"].endswith("/oauth/callback")
    assert env["CAI_CONNECTOR_VAULT_DSN"].startswith("postgresql://owner:owner-secret@")
    assert "+psycopg" not in env["CAI_CONNECTOR_VAULT_DSN"]
    assert env["CAI_CONNECTOR_LEDGER_DSN"] == env["CAI_CONNECTOR_VAULT_DSN"]
    assert len(env["CAI_CONNECTOR_STATE_KEY"]) == 44
    assert len(env["CAI_GOOGLE_MCP_STORE_KEY"]) == 44


@pytest.mark.parametrize("origin", ["http://app.example.com", "https://app.example.com/path", "app.example.com"])
def test_configure_environment_rejects_non_https_origin(origin):
    with pytest.raises(PreviewConfigurationError):
        configure_environment({"CAI_RENDER_DATABASE_URL": "postgresql://a:b@db/cai", "CAI_DB_APP_PASSWORD": "x",
                               "CAI_PUBLIC_APP_ORIGIN": origin, "CAI_CONNECTOR_STATE_KEY": "state",
                               "CAI_GOOGLE_MCP_STORE_KEY": "store"})


def test_preview_starts_connector_worker_and_public_api_port():
    commands = process_commands({"PORT": "12345"})
    assert any("mcp_google/server.py" in " ".join(command) for command in commands)
    assert any("harness.coordination.runner" in command for command in commands)
    assert any("12345" in command for command in commands)


def test_oauth_proxy_only_exposes_google_callback_paths():
    assert is_google_oauth_path("/oauth/callback")
    assert is_google_oauth_path("/oauth/google/picker")
    assert not is_google_oauth_path("/oauth/meta/callback")
    assert not is_google_oauth_path("/api/v1/auth/google/callback")


def test_preview_filters_sample_accounts_and_rejects_non_allowlisted_headers(monkeypatch):
    from api.deps import get_services

    api = FastAPI()
    api.add_exception_handler(ApiError, api_error_handler)
    api.include_router(auth.router)
    api.dependency_overrides[get_services] = lambda: SimpleNamespace(engine=object())

    @api.get("/sample-check")
    def sample_check(caller: str = Depends(dev_identity.verified_user_id)):
        return {"caller": caller}

    monkeypatch.setattr(render_preview, "create_api", lambda: api)
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setattr(dev_identity, "_bind_member_org", lambda user: None)
    monkeypatch.setattr(auth, "dev_personas", lambda engine: [
        {"org_id": "demo", "org_name": "Demo", "people": [
            {"principal_id": "demo-member", "display_name": "Demo member", "roles": []},
            {"principal_id": "demo-admin", "display_name": "Demo admin", "roles": ["Admin"]},
        ]},
        {"org_id": "private", "org_name": "Private", "people": [
            {"principal_id": "other-member", "display_name": "Other member", "roles": []},
        ]},
    ])
    client = TestClient(render_preview.create_app(allowed_dev_users=frozenset({"demo-member"})))
    personas = client.get("/api/v1/auth/dev-personas").json()["items"]
    assert [org["org_id"] for org in personas] == ["demo"]
    assert [person["principal_id"] for person in personas[0]["people"]] == ["demo-member"]
    assert client.get("/sample-check", headers={"X-Dev-User": "demo-member"}).json() == {"caller": "demo-member"}
    assert client.get("/sample-check", headers={"X-Dev-User": "demo-admin"}).status_code == 401
    assert client.get("/sample-check", headers={"X-Dev-User": "other-member"}).status_code == 401

    # Việc giới hạn người mẫu không đổi quyền của phiên Google đã xác thực.
    monkeypatch.setattr(dev_identity, "_session_principal", lambda request: "demo-admin")
    assert client.get("/sample-check").json() == {"caller": "demo-admin"}


def test_preview_access_code_is_required_even_for_requests_from_the_vercel_proxy(monkeypatch):
    api = FastAPI()

    @api.get("/api/health/ready")
    @api.get("/api/v1/auth/dev-personas")
    def ready():
        return {"ok": True}

    monkeypatch.setattr(render_preview, "create_api", lambda: api)
    origin = "https://demo.example.test"
    code = "test-preview-access-code"
    proxy_key = "test-proxy-key"
    proxy_headers = {"x-cai-preview-proxy-key": proxy_key}
    form_headers = {**proxy_headers, "Origin": origin}
    app = render_preview.create_app(proxy_key=proxy_key, access_code=code, access_origin=origin)
    with TestClient(app, base_url=origin) as client:
        assert client.get("/api/health/ready").status_code == 200
        assert client.get("/api/preview-access").status_code == 403
        config = client.get("/api/v1/auth/config", headers=proxy_headers)
        assert config.status_code == 200 and config.json()["preview_access_required"] is True
        denied = client.get("/api/v1/auth/dev-personas", headers=proxy_headers)
        assert denied.status_code == 401 and denied.json()["code"] == "preview_access_required"
        assert client.get("/oauth/callback", headers=proxy_headers).status_code == 401
        assert code not in client.get("/api/preview-access", headers=proxy_headers).text
        assert client.post("/api/preview-access", data={"code": code}, headers=proxy_headers).status_code == 403
        assert client.post("/api/preview-access", data={"code": "wrong"}, headers=form_headers).status_code == 401

        response = client.post("/api/preview-access", data={"code": code}, headers=form_headers, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == "/login"
        assert all(flag in response.headers["set-cookie"].lower() for flag in ("secure", "httponly", "samesite=lax"))
        assert client.get("/api/v1/auth/dev-personas", headers=proxy_headers).status_code == 200
        assert client.get("/api/v1/auth/dev-personas").status_code == 403
        accepted = client.post("/api/preview-access", data={"code": code},
                               headers=form_headers | {"Accept": "application/json"})
        assert accepted.status_code == 204 and render_preview.ACCESS_COOKIE in accepted.cookies

        monkeypatch.setattr(render_preview, "time", lambda: 9_999_999_999)
        assert client.get("/api/v1/auth/dev-personas", headers=proxy_headers).status_code == 401


def test_public_preview_login_starts_a_session_scoped_to_guest_personas(monkeypatch):
    from api.deps import get_services

    api = FastAPI()
    api.add_exception_handler(ApiError, api_error_handler)
    api.include_router(auth.router)
    api.dependency_overrides[get_services] = lambda: SimpleNamespace(engine=object())

    @api.get("/api/v1/sample-check")
    def sample_check(caller: str = Depends(dev_identity.verified_user_id)):
        return {"caller": caller}

    monkeypatch.setattr(render_preview, "create_api", lambda: api)
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setattr(dev_identity, "_bind_member_org", lambda user: None)
    monkeypatch.setattr(auth, "dev_personas", lambda engine: [{
        "org_id": "demo", "org_name": "Demo", "people": [
            {"principal_id": user, "display_name": user, "roles": []} for user in ("demo-guest", "demo-admin")
        ],
    }])
    origin, code = "https://demo.example.test", "test-preview-operator-code"
    proxy = {"x-cai-preview-proxy-key": "test-proxy-key"}
    app = render_preview.create_app(allowed_dev_users=frozenset({"demo-guest", "demo-admin"}),
                                    guest_users=frozenset({"demo-guest"}), proxy_key="test-proxy-key",
                                    access_origin=origin, access_code=code)
    with TestClient(app, base_url=origin) as client:
        assert client.get("/api/v1/auth/dev-personas", headers=proxy).status_code == 401
        config = client.get("/api/v1/auth/config", headers=proxy)
        assert config.json()["preview_access_required"] is False
        assert config.json()["preview_guest_enabled"] is True
        assert render_preview.GUEST_COOKIE in config.cookies and render_preview.ACCESS_COOKIE not in config.cookies
        personas = client.get("/api/v1/auth/dev-personas", headers=proxy).json()["items"][0]["people"]
        assert [person["principal_id"] for person in personas] == ["demo-guest"]
        assert client.get("/api/v1/sample-check", headers=proxy | {"X-Dev-User": "demo-guest"}).status_code == 200
        assert client.get("/api/v1/sample-check", headers=proxy | {"X-Dev-User": "demo-admin"}).status_code == 401
        assert client.get("/api/v1/sample-check", headers={"X-Dev-User": "demo-guest"}).status_code == 403
        assert client.get("/oauth/callback", headers=proxy).status_code == 401
        assert client.get("/api/v1/settings/provider-keys", headers=proxy).status_code == 403
        assert client.get("/api/v1/admin/invites", headers=proxy).status_code == 403
        assert client.get("/api/v1/org/exports/example/download", headers=proxy).status_code == 403
        assert client.post("/api/v1/org/deletion", headers=proxy).status_code == 403

        assert client.post("/api/preview-access", data={"code": code},
                           headers=proxy | {"Origin": origin, "Accept": "application/json"}).status_code == 204
        assert client.get("/api/v1/sample-check", headers=proxy | {"X-Dev-User": "demo-admin"}).status_code == 200


def test_render_blueprint_keeps_free_preview_to_one_web_service():
    blueprint = yaml.safe_load((ROOT / "render.yaml").read_text(encoding="utf-8"))
    assert [(item["name"], item["plan"]) for item in blueprint["databases"]] == [("cai-preview-db", "free")]
    assert [(item["name"], item["plan"]) for item in blueprint["services"]] == [("cai-preview-api", "free")]
    service = blueprint["services"][0]
    assert service["dockerCommand"] == "python /app/tools/fleet_db/render_preview.py"
    assert service["healthCheckPath"] == "/api/health/ready"
    env = {item["key"]: item.get("value") for item in service["envVars"]}
    assert env["CAI_ENV"] == "demo"
    assert env["CAI_DEV_IDENTITY"] == "1"
    assert env["CAI_SIGNUP_DAILY_LIMIT"] == "0"
    assert env["CAI_GOOGLE_MCP_AUTH"] == "fake"
    assert env["CAI_SANDBOX_BACKEND"] == "docker"
    assert "CAI_LOCAL_DATA_MCP_SHARED_TOKEN" in env

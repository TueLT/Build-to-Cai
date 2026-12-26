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


def test_preview_filters_sample_accounts_and_gates_demo_admin(monkeypatch):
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
    token = "private-test-link-token-with-sufficient-length"
    app = render_preview.create_app(
        allowed_dev_users=frozenset({"demo-member"}),
        gated_dev_users=frozenset({"demo-admin"}),
        demo_access_token=token,
    )
    client = TestClient(app, base_url="https://demo.example.com")
    picker = "/api/v1/auth/dev-personas"
    admin = {"X-Dev-User": "demo-admin"}
    invalid_link = client.get(picker, headers={render_preview.DEMO_ACCESS_HEADER: "wrong-link"})
    assert "set-cookie" not in invalid_link.headers
    personas = invalid_link.json()["items"]
    assert [org["org_id"] for org in personas] == ["demo"]
    assert [person["principal_id"] for person in personas[0]["people"]] == ["demo-member"]
    assert client.get("/sample-check", headers={"X-Dev-User": "demo-member"}).json() == {"caller": "demo-member"}
    assert client.get("/sample-check", headers={**admin, render_preview.DEMO_ACCESS_HEADER: token}).status_code == 401

    opened = client.get(picker, headers={render_preview.DEMO_ACCESS_HEADER: token})
    assert opened.headers["cache-control"] == "no-store"
    assert client.cookies.get(render_preview.DEMO_ACCESS_COOKIE) != token
    assert "HttpOnly" in opened.headers["set-cookie"] and "Secure" in opened.headers["set-cookie"]
    people = opened.json()["items"][0]["people"]
    assert [person["principal_id"] for person in people] == ["demo-member", "demo-admin"]
    assert client.get(picker).json()["items"][0]["people"] == people
    assert client.get("/sample-check", headers=admin).json() == {"caller": "demo-admin"}
    assert client.get("/sample-check", headers={"X-Dev-User": "other-member"}).status_code == 401
    client.cookies.clear()
    assert client.get("/sample-check", headers=admin).status_code == 401

    # Việc giới hạn người mẫu không đổi quyền của phiên Google đã xác thực.
    monkeypatch.setattr(dev_identity, "_session_principal", lambda request: "demo-admin")
    assert client.get("/sample-check").json() == {"caller": "demo-admin"}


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
    assert {"key": "CAI_GSM_DEMO_ACCESS_TOKEN", "generateValue": True} in service["envVars"]

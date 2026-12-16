from pathlib import Path

import pytest
import yaml
from sqlalchemy.engine import make_url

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
    assert env["CAI_SANDBOX_BACKEND"] == "docker"
    assert "CAI_LOCAL_DATA_MCP_SHARED_TOKEN" in env

"""Contract tĩnh của Template GSM showcase đã port lên platform hiện tại."""

import json
import importlib.util
from pathlib import Path

import yaml
import pytest
from starlette.testclient import TestClient
from sqlalchemy.engine import make_url

from template.catalog import load_entry
from template.loader import load_definition_dir
from template.model import Skill
from template.validate import DEFAULT_AGENT_SKILLS_MAX_TOKENS, estimate_tokens
from tests.fleet_support import FLEET_TEMPLATE, REPO

_RENDER_SPEC = importlib.util.spec_from_file_location(
    "gsm_render_preview", REPO / "tools/fleet_db/render_preview.py"
)
assert _RENDER_SPEC is not None and _RENDER_SPEC.loader is not None
_RENDER_PREVIEW = importlib.util.module_from_spec(_RENDER_SPEC)
_RENDER_SPEC.loader.exec_module(_RENDER_PREVIEW)


def _yaml(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_showcase_is_a_catalog_sample_and_has_current_models():
    definition = load_definition_dir(FLEET_TEMPLATE, check=False)
    assert definition.template_id == "green_sm_fleet"
    entry = load_entry(FLEET_TEMPLATE)
    assert entry is not None and entry.meta.sample is True

    agents = {item["member_id"]: item for item in definition.content["agents"]}
    assert set(agents) == {
        "gsm-admin-assistant",
        "gsm-quan-ly-doi-xe",
        "gsm-tinh-trang-xe",
        "gsm-ha-tang-sac",
        "gsm-nhu-cau-khu-vuc",
        "gsm-noti-bot",
    }
    assert agents["gsm-quan-ly-doi-xe"]["model_ref"] == "model-openrouter-coordinator"
    assert agents["gsm-admin-assistant"]["model_ref"] == "model-openrouter-admin-assistant"
    assert {agents[name]["model_ref"] for name in agents if name not in {"gsm-quan-ly-doi-xe", "gsm-admin-assistant"}} == {
        "model-openrouter-specialist"
    }


def test_showcase_agent_skills_fit_the_default_token_limit():
    definition = load_definition_dir(FLEET_TEMPLATE, check=False)
    skills = [Skill.model_validate(item) for item in definition.content["skills"]]
    skill_tokens = {skill.skill_id: estimate_tokens(skill.prompt_text) for skill in skills}
    for agent in definition.content["agents"]:
        total = sum(skill_tokens[skill_id] for skill_id in agent.get("skills", []))
        assert total <= DEFAULT_AGENT_SKILLS_MAX_TOKENS, (agent["member_id"], total)


def test_coordinator_has_clickable_showcase_questions():
    coordinator = _yaml(FLEET_TEMPLATE / "agents" / "gsm-quan-ly-doi-xe.yaml")
    starters = coordinator["starters"]
    assert len(starters) == 4
    assert all(1 <= len(question) <= 200 for question in starters)
    assert "A02–A04" in starters[0] and "Trưởng xưởng" in starters[0] and "chờ trả lời" in starters[0]
    assert "file Excel" in starters[2] and "lưu file" in starters[2]
    assert "bản nháp ticket" in starters[3] and "chờ tôi xác nhận" in starters[3]
    assert "filing-tickets" in coordinator["skills"]
    assert "scheduling-meetings" in coordinator["skills"]
    assert {"creating-docx", "creating-xlsx", "creating-pptx", "filling-document-templates"} <= set(coordinator["skills"])


def test_showcase_uses_current_drive_contract_and_domain_stays_in_template():
    definition = load_definition_dir(FLEET_TEMPLATE, check=False)
    corpora = {item["corpus_id"]: item for item in definition.content["corpora"]}
    assert set(corpora) == {
        "gsm-quy-dinh-chung", "gsm-doi-xe", "gsm-ky-thuat", "gsm-tram-sac",
        "gsm-dieu-phoi", "gsm-canh-bao", "gsm-ke-hoach",
    }
    assert corpora["gsm-doi-xe"]["strategy"] == "indexed"
    assert corpora["gsm-quy-dinh-chung"]["strategy"] == "outline"
    assert corpora["gsm-canh-bao"]["strategy"] == "full_context"
    tools = {item["tool_id"]: item for item in definition.content["tools"]}
    assert {"knowledge_search", "knowledge_read"} <= set(tools)
    assert all("google-personal" not in str(item) for item in tools.values())
    assert all("CAI_FLEET_DB_MCP_SHARED_TOKEN" not in str(item) for item in tools.values())
    assert tools["fleet_get_readiness"]["params"]["server_ref"] == "directory:fleet-db"
    assert tools["drive_search"]["params"]["server_ref"] == "directory:google-workspace"


def test_local_showcase_people_and_space_are_synthetic_and_role_complete():
    config = REPO / "configs" / "environments" / "local"
    people = _yaml(config / "people-green-sm.yaml")["people"]
    assert {item["principal_id"] for item in people} == {
        "user-fleet-director", "user-fleet-manager", "user-fleet-workshop", "user-fleet-admin"
    }
    assert next(item for item in people if item["principal_id"] == "user-fleet-admin")["role_ids"] == ["org-admin"]

    space = _yaml(config / "spaces-green-sm.yaml")
    assert space["parent"] == "org-green-sm"
    assert space["spaces"][0]["template_id"] == "green_sm_fleet"
    assigned = {role for member in space["spaces"][0]["members"] for role in member["role_ids"]}
    assert assigned == {"giam-doc-van-hanh", "quan-ly-doi-xe", "truong-xuong"}


def test_showcase_has_real_drive_slots_and_complete_offline_fallback():
    config = REPO / "configs" / "environments" / "local"
    real = _yaml(config / "slots-green-sm.yaml")
    fake = _yaml(config / "slots-green-sm.fake.yaml")
    expected = {
        "drive_root", "quy_dinh_chung", "doi_xe", "ky_thuat", "tram_sac",
        "dieu_phoi", "canh_bao", "ke_hoach", "phuong_an", "bao_cao",
    }
    assert set(real) == set(fake) == expected
    assert all(value.startswith("env:GSM_DRIVE_") for value in real.values())

    fixture = json.loads((REPO / "tools" / "mcp_google" / "fixtures" / "drive.json").read_text(encoding="utf-8"))
    ids = {item["file_id"] for item in fixture["files"]}
    assert set(fake.values()) <= ids
    for folder_id in set(fake.values()) - {fake["drive_root"]}:
        assert any(folder_id in (item.get("parents") or []) for item in fixture["files"])


def test_render_preview_bootstraps_fleet_and_gsm_showcase():
    directory = _yaml(REPO / "configs/environments/render/mcp-directory.yaml")
    connectors = {item["connector_id"] for item in directory["connectors"]}
    assert {"fleet-db", "google-workspace"} <= connectors

    env = {
        "CAI_ADMIN_DATABASE_URL": "postgresql+psycopg://owner:secret@db.internal:5432/cai",
        "CAI_PREVIEW_PROXY_KEY": "test-proxy-key",
        "CAI_PREVIEW_ACCESS_CODE": "test-preview-access-code",
        "CAI_GOOGLE_SIGNIN_CLIENT_ID": "previous-preview-client",
        "CAI_GOOGLE_SIGNIN_CLIENT_SECRET": "previous-preview-secret",
    }
    _RENDER_PREVIEW.configure_gsm_environment(env)
    assert make_url(env["CAI_FLEET_DB_ADMIN_URL"]).database == "postgres"
    assert env["CAI_FLEET_DB_CREDENTIALS_FILE"] == _RENDER_PREVIEW.FLEET_CREDENTIALS
    assert "CAI_GOOGLE_SIGNIN_CLIENT_ID" not in env
    assert "CAI_GOOGLE_SIGNIN_CLIENT_SECRET" not in env

    fleet = [" ".join(command) for command in _RENDER_PREVIEW.fleet_bootstrap_commands()]
    assert any("load_postgres.py prepare" in command and "--slice-from 2026-09-21" in command for command in fleet)
    assert any("shift_dates.py --yes" in command for command in fleet)
    gsm = [" ".join(command) for command in _RENDER_PREVIEW.gsm_seed_commands()]
    assert any("template.cli create-org" in command and "people-green-sm.yaml" in command for command in gsm)
    assert any("template.cli seed" in command and "green_sm_fleet" in command for command in gsm)
    assert any("scripts.open_spaces" in command and "spaces-green-sm.yaml" in command for command in gsm)

    commands = _RENDER_PREVIEW.process_commands({"PORT": "12345"})
    assert any("mcp_google/server.py" in " ".join(command) for command in commands)
    assert any("mcp_fleet_db/server.py" in " ".join(command) for command in commands)
    assert any("harness.coordination.runner" in command for command in commands)
    assert any("12345" in command for command in commands)


def test_render_preview_allows_all_four_gsm_personas(monkeypatch):
    from api import render_preview

    all_users = {
        "user-fleet-admin", "user-fleet-director", "user-fleet-manager", "user-fleet-workshop",
    }
    monkeypatch.setattr(render_preview, "create_app", lambda *, allowed_dev_users, guest_users, **kwargs:
                        (allowed_dev_users, guest_users))
    monkeypatch.delenv("CAI_PREVIEW_PUBLIC_DEMO", raising=False)
    assert _RENDER_PREVIEW.create_api() == (all_users, frozenset())
    monkeypatch.setenv("CAI_PREVIEW_PUBLIC_DEMO", "1")
    assert _RENDER_PREVIEW.create_api() == (all_users, all_users)


def test_real_calendar_preview_requires_google_signin_and_disables_sample_access():
    env = {
        "CAI_ADMIN_DATABASE_URL": "postgresql+psycopg://owner:secret@db.internal:5432/cai",
        "CAI_GOOGLE_MCP_AUTH": "oauth",
        "CAI_PREVIEW_PROXY_KEY": "test-proxy-key",
        "CAI_PREVIEW_ACCESS_CODE": "test-preview-access-code",
        "CAI_DEV_IDENTITY": "1",
        "CAI_GOOGLE_SIGNIN_CLIENT_ID": "signin-client",
        "CAI_GOOGLE_SIGNIN_CLIENT_SECRET": "signin-secret",
        "CAI_GOOGLE_MCP_CLIENT_ID": "calendar-client",
        "CAI_GOOGLE_MCP_CLIENT_SECRET": "calendar-secret",
    }
    with pytest.raises(_RENDER_PREVIEW.PreviewConfigurationError, match="CAI_GSM_PREVIEW_MANAGER_EMAIL"):
        _RENDER_PREVIEW.configure_gsm_environment(env)

    env["CAI_GSM_PREVIEW_MANAGER_EMAIL"] = "manager@example.test"
    _RENDER_PREVIEW.configure_gsm_environment(env)
    assert env["CAI_GOOGLE_MCP_AUTH"] == "oauth"
    assert env["CAI_DEV_IDENTITY"] == "0"
    assert env["CAI_GOOGLE_SIGNIN_CLIENT_ID"] == "signin-client"


def test_calendar_preview_rejects_an_unsupported_google_mode():
    env = {
        "CAI_ADMIN_DATABASE_URL": "postgresql+psycopg://owner:secret@db.internal:5432/cai",
        "CAI_GOOGLE_MCP_AUTH": "service_account",
    }
    with pytest.raises(_RENDER_PREVIEW.PreviewConfigurationError, match="fake hoặc oauth"):
        _RENDER_PREVIEW.configure_gsm_environment(env)


def test_render_preview_requires_origin_gate_in_sample_mode():
    env = {"CAI_ADMIN_DATABASE_URL": "postgresql://owner@db.internal/cai"}
    with pytest.raises(_RENDER_PREVIEW.PreviewConfigurationError, match="CAI_PREVIEW_PROXY_KEY"):
        _RENDER_PREVIEW.configure_gsm_environment(env)
    env["CAI_PREVIEW_PROXY_KEY"] = "test-proxy-key"
    with pytest.raises(_RENDER_PREVIEW.PreviewConfigurationError, match="CAI_PREVIEW_ACCESS_CODE"):
        _RENDER_PREVIEW.configure_gsm_environment(env)


def test_render_origin_gate_allows_health_and_forwarded_requests():
    from api.render_preview import PreviewOriginGate
    from starlette.applications import Starlette
    from starlette.responses import PlainTextResponse
    from starlette.routing import Route

    async def app(request):
        return PlainTextResponse("ok")

    with TestClient(PreviewOriginGate(Starlette(routes=[Route("/{path:path}", app)]), "test-proxy-key")) as client:
        assert client.get("/api/health/ready").status_code == 200
        assert client.get("/api/v1/auth/dev-personas").status_code == 403
        assert client.get("/api/v1/auth/dev-personas", headers={"x-cai-preview-proxy-key": "wrong"}).status_code == 403
        assert client.get("/api/v1/auth/dev-personas", headers={"x-cai-preview-proxy-key": "test-proxy-key"}).status_code == 200
        assert client.get("/oauth/callback").status_code == 403

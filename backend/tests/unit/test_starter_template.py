"""Template khởi đầu `templates/starter` (Spec 089): org mới có sẵn trợ lý quản trị, tool và skill dựng Template từ đầu.

Validate + discover qua MCP server Google chế độ fake của phiên test, với danh mục có thêm mục `google-personal` (tool
`personal_drive_*` dùng tài khoản Google của chính admin). Không cần DB.
"""

import pytest

from template.cli import ADMIN_ROLE, STARTER_DIR
from template.loader import load_definition_dir, read_yaml
from tests.fleet_support import PERSONAL_ENTRY, PERSONAL_ID
from tests.mcp_support import use_directory

ORG = "org-starter-test"
ASSISTANT = "admin-assistant"
DRIVE = ("personal_drive_search", "personal_drive_list", "personal_drive_read", "personal_drive_export_text")
# Built-in quản trị: đọc/sửa Template (luôn chờ người duyệt thẻ diff), ticket, trace, tình trạng org.
ADMIN_TOOLS = {"template_read", "template_update", "ticket_list", "ticket_read", "ticket_comment", "ticket_update_status",
               "trace_read", "admin_overview", "run_list", "approval_list", "connector_status", "audit_search"}
SKILLS = {"setting-up-org", "administering-template", "onboarding-teams", "handling-tickets", "creating-skills"}


@pytest.fixture
def definition(monkeypatch, tmp_path, google_fake_server):
    use_directory(monkeypatch, tmp_path, {"google-workspace": google_fake_server.url, PERSONAL_ID: google_fake_server.url},
                  **{PERSONAL_ID: PERSONAL_ENTRY})
    return load_definition_dir(STARTER_DIR)


@pytest.fixture
def starter(definition):
    return definition.render(ORG)


def test_definition_is_format_3_without_org_or_slots(definition):
    data, issues = read_yaml(STARTER_DIR / "template.yaml", "template.yaml")
    assert not issues
    assert data["format_version"] == 3 and "org_id" not in data
    # `org:create` không nhận `--slots`: Template khởi đầu không được khai slot.
    assert not definition.slots


def test_only_the_admin_assistant_and_admin_role(starter):
    assert [agent.member_id for agent in starter.agents] == [ASSISTANT]
    assert [role.role_id for role in starter.roles] == [ADMIN_ROLE]
    assert starter.agents[0].supervisor_role == ADMIN_ROLE


def test_admin_role_runs_the_assistant_and_manages_the_org(starter):
    granted = {(p.action, str(p.resource)) for p in starter.roles[0].permissions}
    for action in ("admin.view", "role.manage", "connector.manage", "agent.create", "ticket.manage", "space.manage"):
        assert (action, f"org:{ORG}") in granted
    for action in ("agent.execute", "agent.read", "agent.configure", "task.read"):
        assert (action, f"agent:{ASSISTANT}") in granted


def test_assistant_tools_skills_and_personal_drive(starter):
    agent = starter.agents[0]
    assert ADMIN_TOOLS <= set(agent.tools)
    assert set(DRIVE) <= set(agent.tools)
    assert set(agent.skills) == SKILLS
    bindings = {binding.tool_id: binding for binding in starter.tools}
    for tool_id in DRIVE:
        # Tài khoản Google cá nhân của người đang chat; không bao giờ fallback sang tài khoản của org.
        assert bindings[tool_id].params["account"] == "user"
        assert bindings[tool_id].params["server_ref"] == f"directory:{PERSONAL_ID}"
    # Tool org (`drive_*`) không bind sẵn: org kết nối Google ở tab Kết nối rồi admin tự thêm.
    assert not any(tool_id.startswith("drive_") for tool_id in agent.tools)
    skills = {skill.skill_id: skill for skill in starter.skills}
    for skill_id in agent.skills:
        assert set(skills[skill_id].required_tools) <= set(agent.tools), skill_id


def test_render_takes_the_org_from_the_caller(definition, starter):
    other = definition.render("org-starter-other")
    assert other.org_id == "org-starter-other" and starter.org_id == ORG
    assert ("role.manage", "org:org-starter-other") in {(p.action, str(p.resource)) for p in other.roles[0].permissions}

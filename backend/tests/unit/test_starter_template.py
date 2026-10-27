"""Template khởi đầu `templates/starter` (Spec 089): org mới có sẵn trợ lý quản trị, tool và skill dựng Template từ đầu.

Validate + discover qua MCP server Google chế độ fake của phiên test, với danh mục có thêm mục `google-personal` (tool
`personal_drive_*` dùng tài khoản Google của chính admin). Spec 163: Drive của tổ chức (`drive_*`, `google-workspace`) bind
sẵn cho trợ lý, phạm vi `unrestricted`. Không cần DB.
"""

import pytest

from template.cli import ADMIN_ROLE, STARTER_DIR
from template.loader import load_definition_dir, read_yaml
from tests.mcp_support import PERSONAL_ENTRY, PERSONAL_ID, use_directory

ORG = "org-starter-test"
ASSISTANT = "admin-assistant"
DRIVE = ("personal_drive_search", "personal_drive_list", "personal_drive_read", "personal_drive_export_text")
ORG_DRIVE_READ = ("drive_search", "drive_list", "drive_read", "drive_export_text")
# Built-in quản trị: đọc/sửa Template (luôn chờ người duyệt thẻ diff), ticket, trace, tình trạng org.
ADMIN_TOOLS = {"template_read", "template_update", "ticket_list", "ticket_read", "ticket_comment", "ticket_update_status",
               "trace_read", "admin_overview", "run_list", "approval_list", "connector_status", "audit_search"}
SKILLS = {"setting-up-org", "administering-template", "onboarding-teams", "handling-tickets", "creating-skills",
          "using-org-drive", "building-knowledge-maps"}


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
    skills = {skill.skill_id: skill for skill in starter.skills}
    for skill_id in agent.skills:
        assert set(skills[skill_id].required_tools) <= set(agent.tools), skill_id


def test_no_knowledge_base_and_a_map_skill(starter):
    """Spec 176: Template khởi đầu không còn kho tri thức (`corpora.yaml`, `knowledge_*`); trợ lý dựng bản đồ tài liệu
    bằng skill `building-knowledge-maps` (đọc thư mục bằng Drive, đề xuất qua thẻ diff), không cảnh báo nào."""
    from template.validate import template_warnings

    assert not starter.corpora
    assert not {"knowledge_search", "knowledge_read"} & {binding.tool_id for binding in starter.tools}
    skill = next(skill for skill in starter.skills if skill.skill_id == "building-knowledge-maps")
    assert set(skill.required_tools) == {*ORG_DRIVE_READ, "template_read", "template_update"}
    assert "skills/ban-do-" in skill.prompt_text and "| Thư mục hoặc tệp | Link | Chứa gì | Khi nào đọc |" in skill.prompt_text
    assert not [str(issue) for issue in template_warnings(starter) if "Spec 176" in str(issue)]


def test_assistant_reads_and_writes_the_org_drive(starter):
    """Spec 163 §1–§2: Drive của tổ chức bind sẵn trên `google-workspace` (tài khoản org, không `account: user`); tạo file
    luôn chờ người duyệt; trợ lý không giới hạn thư mục (khai rõ) nên không làm connector thành "đã khai phạm vi"."""
    from integrations.tool_scopes import effective_scope, scoped_connectors
    from template.connectors import McpParams
    from template.effects import approval_route, implicit_effect

    agent = starter.agents[0]
    bindings = {binding.tool_id: binding for binding in starter.tools}
    for tool_id in (*ORG_DRIVE_READ, "drive_create_file"):
        assert tool_id in agent.tools
        assert bindings[tool_id].params["server_ref"] == "directory:google-workspace"
        assert "account" not in bindings[tool_id].params
    assert {bindings[tool_id].params["risk_tier"] for tool_id in ORG_DRIVE_READ} == {"RX"}
    assert bindings["drive_create_file"].params["risk_tier"] == "W"
    effect = implicit_effect(starter, "drive_create_file")
    assert effect is not None and approval_route(starter, effect, recipient_ref=None, requester_id="u") == "human"
    scope = agent.connector_scopes["google-workspace"]
    assert scope.unrestricted and not scope.read and not scope.write
    assert "google-workspace" not in scoped_connectors(starter)
    params = McpParams.model_validate(bindings["drive_read"].params)
    assert effective_scope(starter, ASSISTANT, params).values is None


def test_render_takes_the_org_from_the_caller(definition, starter):
    other = definition.render("org-starter-other")
    assert other.org_id == "org-starter-other" and starter.org_id == ORG
    assert ("role.manage", "org:org-starter-other") in {(p.action, str(p.resource)) for p in other.roles[0].permissions}

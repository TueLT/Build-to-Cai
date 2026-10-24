"""Spec 039: tool khai một lần, phạm vi tài nguyên theo agent, platform tính phạm vi hiệu lực mỗi lần gọi. Spec 047:
phạm vi mặc định của Template (`default_scopes`) cho agent không tự khai. Spec 163 §2: `unrestricted` khai rõ.

Không DB, không MCP server thật: resolver thuần (`integrations.tool_scopes`), gate (`McpToolGateway`, `call_tool` bị
thay để bắt header gửi đi), validate/cảnh báo Template, danh mục connector, round-trip nội dung/export.
"""

import shutil
from pathlib import Path

import pytest
import yaml
from mcp.types import CallToolResult, TextContent

from domain.canonical import content_digest
from harness.runtime.types import ToolCallOutcome
from integrations import mcp_gateway
from integrations.mcp_client import ALLOWED_FOLDERS_HEADER, McpCallError, McpSettings
from integrations.mcp_directory import DirectoryError, DirectoryEntry, parse_directory
from integrations.mcp_gateway import McpToolGateway
from integrations.tool_scopes import ScopeDenied, effective_scope
from template.connectors import McpParams
from template.discovery import scope_issues
from template.loader import export_template_dir, template_content, template_from_content
from tests.template_fixtures import load_template_dir
from template.model import AgentMember, ConnectorScope, Effect, Template, ToolBinding, ToolManifest
from template.validate import template_warnings
from tests.mcp_support import GOOGLE_ENTRY, use_directory
from tests.template_fixtures import FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
GOOGLE = "google-workspace"
SERVER = f"directory:{GOOGLE}"
URL = "http://127.0.0.1:9/mcp"  # không có server: `call_tool` bị thay trong test gate
SETTINGS = McpSettings(timeout_seconds=5, max_response_bytes=1_000_000, max_output_chars=8000)
ENTRY = DirectoryEntry(connector_id=GOOGLE, name="Google", url=URL, **GOOGLE_ENTRY)
NO_SCOPE_ENTRY = DirectoryEntry(connector_id=GOOGLE, name="Google", url=URL,
                                **{k: v for k, v in GOOGLE_ENTRY.items() if k != "resource_scope"})
READ = McpParams(server_ref=SERVER, remote_tool="drive_read", risk_tier="RX")
WRITE = McpParams(server_ref=SERVER, remote_tool="sheets_update_cells", risk_tier="X")
PARENT, CHILD, OTHER, BARE = "agent-cha", "agent-con", "agent-khac", "agent-moi"


def member(member_id: str, scopes: dict | None = None, **extra) -> AgentMember:
    return AgentMember(member_id=member_id, display_name=member_id, position="test", supervisor_role="ops",
                       model_ref="model-specialist", instructions="test", connector_scopes=scopes or {}, **extra)


def template(*agents: AgentMember, tools=(), manifests=(), effects=(), default_scopes=None) -> Template:
    return Template(format_version=2, template_id="t039", org_id="org-t039", name="Spec 039", agents=agents,
                    tools=tools, tool_manifests=manifests, effects=effects, default_scopes=default_scopes or {})


@pytest.fixture
def folders(monkeypatch):
    for name in ("ROOT", "CHUNG", "TRAM", "BAO_CAO", "XE"):
        monkeypatch.setenv(f"T039_{name}", f"id-{name.lower()}")


def env(*names: str) -> list[str]:
    return [f"env:T039_{name}" for name in names]


SCOPED = template(
    member(PARENT, {GOOGLE: ConnectorScope(read=env("ROOT"), write=env("BAO_CAO"))}, delegates=(CHILD,)),
    member(CHILD, {GOOGLE: ConnectorScope(read=env("CHUNG", "TRAM"), write=env("TRAM", "BAO_CAO"))}),
    member(OTHER, {GOOGLE: ConnectorScope(read=env("CHUNG"))}),
    member(BARE),
)


# --- Resolver: ma trận agent đọc/ghi × binding × delegation × fail closed ---


@pytest.mark.parametrize(("agent_id", "params", "expected"), [
    (PARENT, READ, ("id-root",)),
    (PARENT, WRITE, ("id-bao_cao",)),
    (CHILD, READ, ("id-chung", "id-tram")),
    (CHILD, WRITE, ("id-tram", "id-bao_cao")),
    (OTHER, READ, ("id-chung",)),
])
def test_agent_scope_by_access_mode(folders, agent_id, params, expected):
    scope = effective_scope(SCOPED, agent_id, params, ENTRY)
    assert (scope.header, scope.values, scope.layers) == (ALLOWED_FOLDERS_HEADER, expected, ("agent",))


def test_delegation_never_widens_child_scope(folders):
    """Agent con chỉ dùng phạm vi của chính nó: agent cha đọc cả cây (ROOT) không truyền xuống con."""
    child = effective_scope(SCOPED, CHILD, READ, ENTRY).values
    assert "id-root" not in child and child == ("id-chung", "id-tram")
    # Agent cha không ghi được vào thư mục chỉ con được ghi.
    assert "id-tram" not in effective_scope(SCOPED, PARENT, WRITE, ENTRY).values


def test_declared_connector_without_write_scope_denies_writes(folders):
    with pytest.raises(ScopeDenied) as denied:
        effective_scope(SCOPED, OTHER, WRITE, ENTRY)
    assert denied.value.code == "scope_denied"


def test_unscoped_agent_is_denied_once_template_scopes_the_connector(folders):
    """Opt-in theo Template: agent mới/chưa khai không được gọi không giới hạn (fail closed)."""
    with pytest.raises(ScopeDenied) as denied:
        effective_scope(SCOPED, BARE, READ, ENTRY)
    assert denied.value.code == "scope_required"


def test_required_connector_denies_unscoped_call(folders):
    required = ENTRY.model_copy(update={"resource_scope": ENTRY.resource_scope.model_copy(update={"required": True})})
    plain = template(member(BARE))
    with pytest.raises(ScopeDenied) as denied:
        effective_scope(plain, BARE, READ, required)
    assert denied.value.code == "scope_required"
    # Không bắt buộc và không ai khai: hành vi trước Spec 039 (không gửi header).
    assert effective_scope(plain, BARE, READ, ENTRY).values is None


def test_legacy_binding_scope_still_enforced_and_intersected(folders):
    legacy = McpParams(server_ref=SERVER, remote_tool="drive_read", risk_tier="RX",
                       allowed_folders=env("CHUNG", "XE"))
    plain = template(member(BARE))
    assert effective_scope(plain, BARE, legacy, ENTRY).values == ("id-chung", "id-xe")
    assert effective_scope(plain, BARE, legacy, None).header == ALLOWED_FOLDERS_HEADER  # binding env:, không danh mục
    # Có cả hai: giao theo id.
    both = effective_scope(SCOPED, CHILD, legacy, ENTRY)
    assert (both.values, both.layers) == (("id-chung",), ("binding", "agent"))
    with pytest.raises(ScopeDenied) as denied:
        effective_scope(SCOPED, PARENT, legacy, ENTRY)  # ROOT ∩ {CHUNG, XE} = ∅ (so theo id)
    assert denied.value.code == "scope_denied"


def test_misconfiguration_fails_closed(folders, monkeypatch):
    with pytest.raises(McpCallError) as error:
        effective_scope(SCOPED, CHILD, READ, NO_SCOPE_ENTRY)  # agent khai mà danh mục không hỗ trợ phạm vi
    assert error.value.code == "config_error"
    monkeypatch.delenv("T039_TRAM")
    with pytest.raises(McpCallError) as error:
        effective_scope(SCOPED, CHILD, READ, ENTRY)
    assert error.value.code == "config_error" and "T039_TRAM" in error.value.message


# --- Spec 047: phạm vi mặc định của Template cho agent không tự khai ---


DEFAULTED = template(
    member(CHILD, {GOOGLE: ConnectorScope(read=env("CHUNG", "TRAM"), write=env("TRAM"))}),
    member(BARE),
    default_scopes={GOOGLE: ConnectorScope(read=env("ROOT"), write=env("BAO_CAO"))},
)


def test_agent_without_own_entry_uses_template_default(folders):
    read, write = effective_scope(DEFAULTED, BARE, READ, ENTRY), effective_scope(DEFAULTED, BARE, WRITE, ENTRY)
    assert (read.values, read.layers) == (("id-root",), ("default",))
    assert (write.values, write.layers) == (("id-bao_cao",), ("default",))
    # Agent không có trong Template (vừa xóa) cũng chỉ có mặc định, không bao giờ không giới hạn.
    assert effective_scope(DEFAULTED, "agent-la", READ, ENTRY).values == ("id-root",)


def test_own_entry_replaces_default_without_intersecting(folders):
    """Mục riêng thay hẳn mặc định: CHUNG/TRAM không nằm dưới ROOT theo id, giao sẽ rỗng (lỗi của Spec 039)."""
    scope = effective_scope(DEFAULTED, CHILD, READ, ENTRY)
    assert (scope.values, scope.layers) == (("id-chung", "id-tram"), ("agent",))
    assert effective_scope(DEFAULTED, CHILD, WRITE, ENTRY).values == ("id-tram",)


def test_empty_default_mode_denies_and_default_alone_opts_the_connector_in(folders):
    read_only = template(member(BARE), default_scopes={GOOGLE: ConnectorScope(read=env("CHUNG"))})
    assert effective_scope(read_only, BARE, READ, ENTRY).values == ("id-chung",)
    with pytest.raises(ScopeDenied) as denied:
        effective_scope(read_only, BARE, WRITE, ENTRY)
    assert denied.value.code == "scope_denied"
    with pytest.raises(McpCallError) as error:
        effective_scope(read_only, BARE, READ, NO_SCOPE_ENTRY)
    assert error.value.code == "config_error" and error.value.field == "default_scopes"


def test_default_is_intersected_with_legacy_binding_scope(folders):
    legacy = McpParams(server_ref=SERVER, remote_tool="drive_read", risk_tier="RX", allowed_folders=env("ROOT", "XE"))
    scope = effective_scope(DEFAULTED, BARE, legacy, ENTRY)
    assert (scope.values, scope.layers) == (("id-root",), ("binding", "default"))


def test_changing_a_default_needs_configure_on_agents_that_use_it():
    """Spec 047: màn Template đổi mặc định của connector → `agent.configure` trên agent dùng connector mà không tự khai."""
    from task_services.template_config import _default_scope_agents

    base = gateway_template(member(BARE, tools=("drive_read",)), member(OTHER), member(
        CHILD, {GOOGLE: ConnectorScope(read=["x"])}, tools=("drive_read",)))
    updated = base.model_copy(update={"default_scopes": {GOOGLE: ConnectorScope(read=["y"])}})
    assert _default_scope_agents(base, updated) == [BARE]  # OTHER không dùng Google, CHILD có phạm vi riêng
    assert _default_scope_agents(updated, updated) == []


# --- Spec 163 §2: không giới hạn thư mục, khai rõ ---


OPEN = "agent-mo"


def test_unrestricted_agent_is_not_limited_and_does_not_opt_the_connector_in(folders):
    from integrations.tool_scopes import scoped_connectors

    alone = template(member(OPEN, {GOOGLE: ConnectorScope(unrestricted=True)}), member(BARE))
    assert scoped_connectors(alone) == frozenset()
    assert effective_scope(alone, OPEN, READ, ENTRY).values is None
    assert effective_scope(alone, BARE, READ, ENTRY).values is None  # như trước: chưa ai giới hạn connector
    # Agent khác có phạm vi: agent không khai bị chặn, agent `unrestricted` vẫn không giới hạn (đọc lẫn ghi).
    mixed = template(member(OPEN, {GOOGLE: ConnectorScope(unrestricted=True)}), member(BARE),
                     member(OTHER, {GOOGLE: ConnectorScope(read=env("CHUNG"))}))
    assert effective_scope(mixed, OPEN, READ, ENTRY).values is None
    assert effective_scope(mixed, OPEN, WRITE, ENTRY).values is None
    with pytest.raises(ScopeDenied) as denied:
        effective_scope(mixed, BARE, READ, ENTRY)
    assert denied.value.code == "scope_required"


def test_unrestricted_replaces_default_but_not_required_or_binding_scope(folders):
    defaulted = template(member(OPEN, {GOOGLE: ConnectorScope(unrestricted=True)}), member(BARE),
                         default_scopes={GOOGLE: ConnectorScope(read=env("ROOT"))})
    assert effective_scope(defaulted, OPEN, READ, ENTRY).values is None
    assert effective_scope(defaulted, BARE, READ, ENTRY).values == ("id-root",)
    required = ENTRY.model_copy(update={"resource_scope": ENTRY.resource_scope.model_copy(update={"required": True})})
    with pytest.raises(ScopeDenied) as denied:
        effective_scope(defaulted, OPEN, READ, required)
    assert denied.value.code == "scope_required"
    legacy = McpParams(server_ref=SERVER, remote_tool="drive_read", risk_tier="RX", allowed_folders=env("XE"))
    scope = effective_scope(defaulted, OPEN, legacy, ENTRY)
    assert (scope.values, scope.layers) == (("id-xe",), ("binding",))


def test_unrestricted_shape_and_where_it_is_allowed(monkeypatch, tmp_path):
    with pytest.raises(ValueError):
        ConnectorScope(read=["x"], unrestricted=True)
    with pytest.raises(ValueError):
        template(member(BARE), default_scopes={GOOGLE: ConnectorScope(unrestricted=True)})
    assert ConnectorScope(unrestricted=True).model_dump() == {"read": (), "write": (), "unrestricted": True}
    assert "unrestricted" not in ConnectorScope(read=["x"]).model_dump()  # digest của Template cũ không đổi
    tpl = gateway_template(member(OPEN, {GOOGLE: ConnectorScope(unrestricted=True)}, tools=("drive_read",)))
    use_directory(monkeypatch, tmp_path, {GOOGLE: URL},
                  **{GOOGLE: {k: v for k, v in GOOGLE_ENTRY.items() if k != "resource_scope"}})
    assert scope_issues(tpl) == []  # không giới hạn thì không cần danh mục hỗ trợ phạm vi
    use_directory(monkeypatch, tmp_path, {GOOGLE: URL},
                  **{GOOGLE: dict(GOOGLE_ENTRY, resource_scope={**GOOGLE_ENTRY["resource_scope"], "required": True})})
    assert [issue.path for issue in scope_issues(tpl)] == [f"connector_scopes.{GOOGLE}.unrestricted"]


def test_editor_cannot_add_unrestricted_but_keeps_it(folders):
    """Spec 163 §2: editor (agent.configure) không bỏ giới hạn thư mục; gửi lại đúng mục hiện có thì không bị coi là sửa."""
    from api.schemas.configuration import ConnectorScopeView
    from task_services.agent_configuration import check_scope_edit, scope_options

    tpl = gateway_template(member(OPEN, {GOOGLE: ConnectorScope(unrestricted=True)}, tools=("drive_read",)),
                           member(OTHER, {GOOGLE: ConnectorScope(read=["x"])}, tools=("drive_read",)))
    members = {agent.member_id: agent for agent in tpl.agents}
    assert scope_options(tpl, members[OPEN])[0]["unrestricted"] is True
    check_scope_edit(tpl, members[OPEN], {GOOGLE: ConnectorScopeView(unrestricted=True)})
    check_scope_edit(tpl, members[OPEN], {GOOGLE: ConnectorScopeView(read=["x"])})  # thu hẹp
    with pytest.raises(ValueError, match="unrestricted"):
        check_scope_edit(tpl, members[OTHER], {GOOGLE: ConnectorScopeView(unrestricted=True)})
    # Connector chưa ai giới hạn (không có lựa chọn): gửi lại mục `unrestricted` như cũ vẫn lưu được.
    alone = gateway_template(member(OPEN, {GOOGLE: ConnectorScope(unrestricted=True)}, tools=("drive_read",)))
    assert scope_options(alone, alone.agents[0]) == []
    check_scope_edit(alone, alone.agents[0], {GOOGLE: ConnectorScopeView(unrestricted=True)})


def test_directory_declares_scope_kind_and_header():
    directory = parse_directory(yaml.safe_dump({"connectors": [
        {"connector_id": "fleet-db", "name": "fleet", "url": URL,
         "resource_scope": {"kind": "domains", "header": "X-Cai-Allowed-Domains", "required": True}}]}))
    declaration = directory.get("fleet-db").resource_scope
    assert (declaration.kind, declaration.header, declaration.required) == ("domains", "X-Cai-Allowed-Domains", True)
    for header in ("Authorization", "X-Cai-Org-Id", "X-Other"):
        with pytest.raises(DirectoryError):
            parse_directory(yaml.safe_dump({"connectors": [
                {"connector_id": "fleet-db", "name": "fleet", "url": URL,
                 "resource_scope": {"kind": "domains", "header": header}}]}))


def test_custom_header_comes_from_directory(folders):
    entry = ENTRY.model_copy(update={"resource_scope": ENTRY.resource_scope.model_copy(
        update={"kind": "domains", "header": "X-Cai-Allowed-Domains"})})
    assert effective_scope(SCOPED, OTHER, READ, entry).header == "X-Cai-Allowed-Domains"


# --- Gate: header gửi tới server, từ chối trước khi gọi, audit ---


class Audit(list):
    def __call__(self, record):
        self.append(record)


def gateway_template(*agents: AgentMember) -> Template:
    tools, manifests = [], []
    for tool_id, tier in (("drive_read", "RX"), ("sheets_update_cells", "X")):
        tools.append(ToolBinding(tool_id=tool_id, connector="mcp", params={
            "server_ref": SERVER, "remote_tool": tool_id, "risk_tier": tier,
            "auth_ref": "env:CAI_GOOGLE_MCP_SHARED_TOKEN"}))
        schema = {"type": "object", "properties": {"file_id": {"type": "string"}}}
        manifests.append(ToolManifest(tool_id=tool_id, connector="mcp", server_origin="http://127.0.0.1:9",
                                      remote_tool=tool_id, input_schema=schema,
                                      input_schema_digest=content_digest(schema)))
    effects = (Effect(effect_type="sheets_update_cells", kind="tool", tool="sheets_update_cells", requires_approval=True),)
    return template(*agents, tools=tuple(tools), manifests=tuple(manifests), effects=effects)


@pytest.fixture
def captured(monkeypatch, tmp_path, folders):
    use_directory(monkeypatch, tmp_path, {GOOGLE: URL})
    calls = []

    def fake_call(target, settings, remote_tool, args, verify=None, meta=None):
        calls.append({"headers": dict(target.headers), "tool": remote_tool, "args": args})
        return CallToolResult(content=[TextContent(type="text", text='{"ok": true}')], isError=False)

    monkeypatch.setattr(mcp_gateway, "call_tool", fake_call)
    return calls


def gate(tpl: Template) -> tuple[McpToolGateway, Audit]:
    audit = Audit()
    return McpToolGateway(tpl, permits=lambda *_: True, audit=audit, settings=SETTINGS, environment="test"), audit


AGENT_TOOLS = dict(tools=("drive_read",), effects=("sheets_update_cells",))


def test_gate_sends_effective_read_and_write_scope_in_header(captured):
    tpl = gateway_template(member(CHILD, {GOOGLE: ConnectorScope(read=env("CHUNG", "TRAM"), write=env("TRAM"))},
                                  **AGENT_TOOLS))
    gw, audit = gate(tpl)
    result = gw.call_tool(ToolCallOutcome(tool_id="drive_read", args={"file_id": "f1"}), run_id="r", agent_id=CHILD,
                          scope_ref="s", verify_manifest=False)
    assert result.status == "ok"
    assert captured[-1]["headers"][ALLOWED_FOLDERS_HEADER] == "id-chung,id-tram"
    outcome = gw.call_write_tool("sheets_update_cells", {"file_id": "f1"}, run_id="r", agent_id=CHILD,
                                 scope_ref="s", effect_key="k1")
    assert outcome.result.status == "ok" and captured[-1]["headers"][ALLOWED_FOLDERS_HEADER] == "id-tram"
    # Bản xem trước của tool ghi dùng phạm vi ghi.
    gw.preview_write_tool("sheets_update_cells", {"file_id": "f1"}, run_id="r", agent_id=CHILD, scope_ref="s")
    assert captured[-1]["tool"] == "sheets_preview_write"
    assert captured[-1]["headers"][ALLOWED_FOLDERS_HEADER] == "id-tram"
    assert [record.result for record in audit] == ["ok", "ok", "preview_ok"]


def test_gate_denies_out_of_scope_call_before_calling_and_audits(captured):
    tpl = gateway_template(member(OTHER, {GOOGLE: ConnectorScope(read=env("CHUNG"))}, **AGENT_TOOLS),
                           member(BARE, tools=("drive_read",)))
    gw, audit = gate(tpl)
    outcome = gw.call_write_tool("sheets_update_cells", {"file_id": "f1"}, run_id="r", agent_id=OTHER,
                                 scope_ref="s", effect_key="k1")
    assert outcome.result.error.code == "scope_denied" and not outcome.dispatched
    result = gw.call_tool(ToolCallOutcome(tool_id="drive_read", args={"file_id": "f1"}), run_id="r", agent_id=BARE,
                          scope_ref="s", verify_manifest=False)
    assert result.status == "error" and result.error.code == "scope_required"
    preview = gw.preview_write_tool("sheets_update_cells", {"file_id": "f1"}, run_id="r", agent_id=OTHER,
                                    scope_ref="s")
    assert preview == {"status": "unavailable", "code": "scope_denied"}
    assert captured == []
    assert [(record.agent_id, record.decision, record.result) for record in audit] == [
        (OTHER, "deny", "scope_denied"), (BARE, "deny", "scope_required"), (OTHER, "deny", "preview_scope_denied")]


def test_permission_gate_runs_before_scope(captured):
    """Requester ∩ agent ∩ task vẫn kiểm trước: không có quyền → `denied` (run chờ quyền), không xét phạm vi."""
    tpl = gateway_template(member(BARE, tools=("drive_read",)), member(OTHER, {GOOGLE: ConnectorScope(read=env("CHUNG"))}))
    gw = McpToolGateway(tpl, permits=lambda *_: False, audit=Audit(), settings=SETTINGS, environment="test")
    result = gw.call_tool(ToolCallOutcome(tool_id="drive_read", args={"file_id": "f1"}), run_id="r", agent_id=BARE,
                          scope_ref="s", verify_manifest=False)
    assert result.status == "denied" and captured == []


# --- Validate, cảnh báo, round-trip ---


def test_agent_scope_shape_is_validated():
    with pytest.raises(ValueError):
        ConnectorScope(read=["../x"])
    with pytest.raises(ValueError):
        ConnectorScope(read=["a", "a"])
    with pytest.raises(ValueError):
        ConnectorScope(read=[f"f{i}" for i in range(21)])
    with pytest.raises(ValueError):
        member(BARE, {"Google_Workspace": ConnectorScope()})
    with pytest.raises(ValueError):
        AgentMember.model_validate(member(BARE).model_dump() | {"connector_scopes": {GOOGLE: {"read": [], "delete": []}}})


def test_warnings_for_bindings_differing_only_by_scope_and_unused_scopes():
    def binding(tool_id, folders):
        return ToolBinding(tool_id=tool_id, connector="mcp", params={
            "server_ref": SERVER, "remote_tool": "drive_read", "risk_tier": "RX", "allowed_folders": folders})
    tpl = template(member(OTHER, {GOOGLE: ConnectorScope(read=["x"])}, tools=("drive_read_a1",)),
                   member(BARE, {GOOGLE: ConnectorScope(read=["x"])}),
                   tools=(binding("drive_read_a1", ["f1"]), binding("drive_read_a2", ["f2"])))
    warnings = [str(issue) for issue in template_warnings(tpl)]
    assert any("drive_read_a1, drive_read_a2" in text for text in warnings)
    assert any(text.startswith(f"agents/{BARE}.yaml: connector_scopes.{GOOGLE}") for text in warnings)
    assert not any(f"agents/{OTHER}.yaml" in text for text in warnings)


def test_scope_issues_need_directory_support(monkeypatch, tmp_path):
    tpl = gateway_template(member(OTHER, {GOOGLE: ConnectorScope(read=["x"])}, tools=("drive_read",)))
    use_directory(monkeypatch, tmp_path, {GOOGLE: URL})
    assert scope_issues(tpl) == []
    use_directory(monkeypatch, tmp_path, {GOOGLE: URL},
                  **{GOOGLE: {k: v for k, v in GOOGLE_ENTRY.items() if k != "resource_scope"}})
    assert [str(issue) for issue in scope_issues(tpl)] == [
        f"agents/{OTHER}.yaml: connector_scopes.{GOOGLE}: connector '{GOOGLE}' không khai resource_scope trong danh "
        "mục connector của deployment: không giới hạn phạm vi được"]
    # Binding cũ khai allowed_folders trên connector giới hạn loại khác (header khác) → lỗi.
    other_kind = dict(GOOGLE_ENTRY, resource_scope={"kind": "domains", "header": "X-Cai-Allowed-Domains"})
    use_directory(monkeypatch, tmp_path, {GOOGLE: URL}, **{GOOGLE: other_kind})
    legacy = tpl.model_copy(update={"agents": (member(OTHER, tools=("drive_read",)),), "tools": (
        tpl.tools[0].model_copy(update={"params": {**tpl.tools[0].params, "allowed_folders": ["f1"]}}),
        tpl.tools[1])})
    assert [issue.path for issue in scope_issues(legacy)] == ["tools[0].params.allowed_folders"]


def test_default_scopes_need_directory_support_and_a_tool_of_the_connector(monkeypatch, tmp_path):
    tpl = gateway_template(member(BARE, tools=("drive_read",))).model_copy(
        update={"default_scopes": {GOOGLE: ConnectorScope(read=["x"])}})
    use_directory(monkeypatch, tmp_path, {GOOGLE: URL})
    assert scope_issues(tpl) == []
    assert not any("default_scopes" in str(issue) for issue in template_warnings(tpl))
    use_directory(monkeypatch, tmp_path, {GOOGLE: URL},
                  **{GOOGLE: {k: v for k, v in GOOGLE_ENTRY.items() if k != "resource_scope"}})
    assert [str(issue) for issue in scope_issues(tpl)] == [
        f"template.yaml: default_scopes.{GOOGLE}: connector '{GOOGLE}' không khai resource_scope trong danh mục "
        "connector của deployment: không giới hạn phạm vi được"]
    unused = template(member(BARE), default_scopes={GOOGLE: ConnectorScope(read=["x"])})
    assert [str(issue) for issue in template_warnings(unused)] == [
        f"template.yaml: default_scopes.{GOOGLE}: Template không có tool nào của connector '{GOOGLE}'"]


def test_content_without_scopes_keeps_digest_shape_and_round_trips(tmp_path):
    sample = load_template_dir(FIXTURE_TEMPLATES / "_sample")
    assert all("connector_scopes" not in agent for agent in template_content(sample)["agents"])
    # Version cũ trong DB (không có field) đọc được, agent không có phạm vi.
    assert all(not agent.connector_scopes for agent in template_from_content(template_content(sample)).agents)

    directory = tmp_path / "src"
    shutil.copytree(FIXTURE_TEMPLATES / "_sample", directory)
    agent_path = next((directory / "agents").glob("*.yaml"))
    agent_path.write_text(agent_path.read_text(encoding="utf-8") + (
        "connector_scopes:\n  google-workspace:\n    read: [\"env:T039_CHUNG\", raw-folder-id]\n"
        "    write: [\"env:T039_BAO_CAO\"]\n"), encoding="utf-8")
    scoped = load_template_dir(directory)
    agent = next(a for a in scoped.agents if a.member_id == agent_path.stem)
    assert agent.connector_scopes[GOOGLE] == ConnectorScope(read=("env:T039_CHUNG", "raw-folder-id"),
                                                            write=("env:T039_BAO_CAO",))
    assert template_from_content(template_content(scoped)) == scoped
    export_template_dir(scoped, tmp_path / "out")
    exported = yaml.safe_load((tmp_path / "out" / "agents" / agent_path.name).read_text(encoding="utf-8"))
    assert exported["connector_scopes"] == {GOOGLE: {"read": ["env:T039_CHUNG", "raw-folder-id"],
                                                     "write": ["env:T039_BAO_CAO"]}}
    assert load_template_dir(tmp_path / "out") == scoped

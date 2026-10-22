"""Tool MCP ghi qua effect và giới hạn theo connector (Spec 022) — validator, gate, policy, graph, danh mục.

Fixture MCP server riêng của module (dữ liệu tổng hợp trong bộ nhớ) để lời gọi ghi không đổi dữ liệu của server
dùng chung cả phiên. Graph chạy với checkpointer trong bộ nhớ, catalog/effect port giả; luồng trên PostgreSQL ở
`tests/integration/test_mcp_write_effect.py`.
"""

import shutil
from pathlib import Path

import pytest
import yaml
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

import servicedesk_server
from domain.canonical import content_digest
from harness.coordination.graphs import build_agent_graph, thread_config
from harness.runtime.effects import EffectCatalogView, EffectSpec, check_effect_proposal
from harness.runtime.types import (
    DecisionInput, EffectPayload, EffectReceipt, FinalOutcome, HumanRequestOutcome, ProposalDraft, ToolCallError,
    ToolCallOutcome, ToolCallResult,
)
from integrations.mcp_client import IDEMPOTENCY_META_KEY, McpSettings, entry_limits
from integrations.mcp_directory import DirectoryError, parse_directory
from integrations.mcp_gateway import McpToolGateway
from template.errors import TemplateError
from tests.template_fixtures import load_template_dir
from template.model import Effect, Template
from template.policy import Member, build_template_policy
from template.runtime import tool_views
from tests.mcp_support import use_directory
from tests.template_fixtures import FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
SAMPLE_B = FIXTURE_TEMPLATES / "_sample_b"
WRITE_TOOL, EFFECT, AGENT = "update_desk_ticket", "update_ticket_status", "kb-researcher"
SETTINGS = McpSettings(timeout_seconds=5, max_response_bytes=1_000_000, max_output_chars=8000)
ARGS = {"ticket_id": "TCK-1002", "status": "closed"}


@pytest.fixture(scope="module")
def writer():
    """Fixture MCP server riêng: lời gọi ghi của module không đổi dữ liệu server dùng chung."""
    server = servicedesk_server.start_in_thread()
    yield server
    server.stop()


@pytest.fixture
def directory(writer, mcp_fixture_server, monkeypatch, tmp_path):
    """`servicedesk` → server riêng (cho ghi); `session-desk` giữ origin của binding `env:` đọc trong allowlist."""
    def write(**extra):
        return use_directory(monkeypatch, tmp_path, {"servicedesk": writer.url, "session-desk": mcp_fixture_server.url},
                             **extra)
    write()
    writer.state.reset()
    return write


@pytest.fixture
def sample(directory) -> Template:
    return load_template_dir(SAMPLE_B)


def variant(tmp_path: Path, edit) -> Path:
    target = tmp_path / "tpl"
    shutil.copytree(SAMPLE_B, target)
    edit(target)
    return target


def edit_yaml(path: Path, change) -> None:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def issues_of(directory: Path) -> list[str]:
    with pytest.raises(TemplateError) as caught:
        load_template_dir(directory)
    return [str(issue) for issue in caught.value.issues]


# --- Template: tier, effect kind tool, validator (acceptance 1) ---


def test_sample_b_binds_write_tool_only_through_effect(sample, writer):
    effect = next(e for e in sample.effects if e.effect_type == EFFECT)
    assert (effect.kind, effect.tool, effect.recipient_role, effect.payload_schema) == ("tool", WRITE_TOOL, None, None)
    manifest = next(m for m in sample.tool_manifests if m.tool_id == WRITE_TOOL)
    assert manifest.server_origin == writer.origin and manifest.remote_tool == "update_ticket_status"
    assert manifest.input_schema["required"] == ["ticket_id", "status"]
    agent = next(a for a in sample.agents if a.member_id == AGENT)
    assert WRITE_TOOL not in agent.tools and EFFECT in agent.effects
    views = {view["tool_id"]: view for view in tool_views(sample)}
    assert views[WRITE_TOOL]["risk_tier"] == "W"


def test_task_effect_keeps_its_serialized_shape():
    """Effect task không ghi `kind`/`tool` (nội dung/digest Template cũ không đổi); effect tool không có field task."""
    task = Effect(effect_type="notify", recipient_role="ops", requires_approval=True,
                  payload_schema={"type": "object", "required": ["title", "summary"], "properties": {
                      "title": {"type": "string"}, "summary": {"type": "string"}}})
    assert set(task.model_dump()) == {"effect_type", "recipient_role", "requires_approval", "description", "payload_schema"}
    tool = Effect(effect_type="close", kind="tool", tool="close_ticket", requires_approval=True)
    assert set(tool.model_dump()) == {"effect_type", "kind", "tool", "requires_approval", "description"}
    with pytest.raises(ValueError, match="không khai recipient_role/payload_schema"):
        Effect(effect_type="close", kind="tool", tool="close_ticket", recipient_role="ops", requires_approval=True)
    with pytest.raises(ValueError, match="cần tool"):
        Effect(effect_type="close", kind="tool", requires_approval=True)
    with pytest.raises(ValueError, match="cần recipient_role và payload_schema"):
        Effect(effect_type="close", requires_approval=True)


def _effect(change):
    def edit(target: Path):
        edit_yaml(target / "effects.yaml", lambda data: change(data["effects"][1]))
    return edit


@pytest.mark.parametrize(("edit", "expected"), [
    (_effect(lambda e: e.update(tool="ticket_lookup")),
     "effects.yaml: effects[1].tool: tool 'ticket_lookup' không phải tool ghi (tier W/X)"),
    (_effect(lambda e: e.update(tool="khong_co")),
     "effects.yaml: effects[1].tool: tool 'khong_co' chưa được binding trong tools.yaml"),
    (_effect(lambda e: e.update(requires_approval=False)),
     "effects.yaml: effects[1].requires_approval: requires_approval: false chưa được hỗ trợ"),
    # Spec 091: annotation đặt sàn tier — tool ghi không bind được như tool đọc.
    (lambda target: edit_yaml(target / "tools.yaml", lambda data: data["tools"][2]["params"].update(risk_tier="R")),
     "tools.yaml: tools[2].params.risk_tier: server khai 'update_ticket_status' là tier W"),
    (lambda target: edit_yaml(target / "tools.yaml", lambda data: data["tools"][1].update(approval="human")),
     "tools.yaml: tools[1].approval: approval chỉ dùng cho tool ghi"),
    (_effect(lambda e: e.update(effect_type=WRITE_TOOL, kind="task", recipient_role="ops-lead", tool=None,
                                payload_schema={"type": "object", "required": ["title", "summary"], "properties": {
                                    "title": {"type": "string"}, "summary": {"type": "string"}}})),
     f"effects.yaml: effects[1].effect_type: effect_type '{WRITE_TOOL}' trùng tool ghi"),
    (lambda target: edit_yaml(target / "tools.yaml",
                              lambda data: data["tools"][2]["params"].update(server_ref="env:MCP_SERVICEDESK_URL")),
     "tools.yaml: tools[2].params.risk_tier: tool tier W cần server_ref directory:<id>"),
])
def test_validator_rejects_write_tool_misuse(directory, tmp_path, edit, expected):
    issues = issues_of(variant(tmp_path, edit))
    assert any(expected in issue for issue in issues), issues


def test_connector_without_allow_write_rejects_write_binding(directory, tmp_path):
    directory(servicedesk={})  # mục danh mục không khai allow_write (mặc định false)
    issues = issues_of(variant(tmp_path, lambda target: None))
    assert any("tools.yaml: tools[2].params.risk_tier: connector 'servicedesk' không cho ghi" in issue
               for issue in issues), issues


# --- Spec 091: tier suy ra từ annotation, tool ghi trong `tools` của agent là effect ngầm, đường duyệt suy ra ---


def implicit_variant(target: Path) -> None:
    """Dạng mới: không mục `effects.yaml` cho tool ghi, không `risk_tier`, agent liệt kê tool ghi trong `tools`."""
    edit_yaml(target / "effects.yaml", lambda data: data["effects"].pop(1))
    edit_yaml(target / "tools.yaml", lambda data: data["tools"][2]["params"].pop("risk_tier"))

    def bind(data):
        data["effects"] = [e for e in data["effects"] if e != EFFECT]
        data["tools"].append(WRITE_TOOL)
    edit_yaml(target / "agents" / f"{AGENT}.yaml", bind)


@pytest.mark.parametrize(("annotations", "tier"), [
    ({"readOnlyHint": True, "openWorldHint": False}, "R"),
    ({"readOnlyHint": True}, "RX"),
    ({"readOnlyHint": False, "destructiveHint": False}, "W"),
    ({"readOnlyHint": False}, "X"),
    ({"destructiveHint": True}, "X"),
    ({}, None),
])
def test_derived_tier_follows_mcp_hints_and_defaults(annotations, tier):
    from template.connectors import default_tier, derived_tier

    assert derived_tier(annotations) == tier
    assert default_tier(annotations) == (tier or "X")  # không khai gì: coi là tool ghi rủi ro nhất
    assert default_tier({"readOnlyHint": True, "openWorldHint": False}, "RX") == "RX"  # tool đọc theo tier mục danh mục


def test_write_tool_in_agent_tools_is_implicit_effect(directory, tmp_path, writer):
    from template.effects import agent_effect_types, approval_route, effect_spec, implicit_effect, template_effect

    template = load_template_dir(variant(tmp_path, implicit_variant))
    binding = next(t for t in template.tools if t.tool_id == WRITE_TOOL)
    assert binding.params["risk_tier"] == "W"  # điền từ annotation (readOnlyHint false, destructiveHint false)
    assert all(e.kind == "task" for e in template.effects)
    agent = next(a for a in template.agents if a.member_id == AGENT)
    assert WRITE_TOOL in agent_effect_types(template, agent)
    effect = template_effect(template, WRITE_TOOL)
    assert effect == implicit_effect(template, WRITE_TOOL)
    assert (effect.kind, effect.tool, effect.description) == ("tool", WRITE_TOOL, binding.description)
    spec = effect_spec(effect, template)
    assert spec.kind == "tool" and spec.risk_tier == "W" and spec.payload_schema["required"] == ["ticket_id", "status"]
    # Trong org (openWorldHint false) → bộ duyệt tự động; vẫn không gọi trực tiếp được.
    assert approval_route(template, effect, recipient_ref="", requester_id="u") == "auto"
    gw, _, _ = gateway(template)
    assert WRITE_TOOL not in gw.bound_tools(AGENT) and gw.write_tools(AGENT) == [WRITE_TOOL]
    outcome = write(gw)
    assert outcome.result.status == "ok" and writer.state.status_of("TCK-1002") == "closed"
    # Tool đọc không thành effect.
    assert implicit_effect(template, "ticket_lookup") is None


def test_approval_override_and_outward_tools(directory, tmp_path):
    from template.effects import approval_route, implicit_effect

    def human(target):
        implicit_variant(target)
        edit_yaml(target / "tools.yaml", lambda data: data["tools"][2].update(approval="human"))
    template = load_template_dir(variant(tmp_path, human))
    assert approval_route(template, implicit_effect(template, WRITE_TOOL), recipient_ref="", requester_id="u") == "human"

    def unannotated(target):
        # `close_ticket` khai destructiveHint, không khai openWorldHint → X, ra ngoài theo mặc định MCP → luôn người.
        implicit_variant(target)
        edit_yaml(target / "tools.yaml", lambda data: data["tools"][2]["params"].update(remote_tool="close_ticket"))
    template = load_template_dir(variant(tmp_path / "b", unannotated))
    assert next(t for t in template.tools if t.tool_id == WRITE_TOOL).params["risk_tier"] == "X"
    effect = implicit_effect(template, WRITE_TOOL)
    assert approval_route(template, effect, recipient_ref="", requester_id="u") == "human"
    assert approval_route(template, effect.model_copy(update={"approval": "auto"}), recipient_ref="",
                          requester_id="u") == "auto"  # Template được nới xuống bộ duyệt (ADR 017)


def test_directory_human_approval_floor_beats_template_auto(directory, tmp_path):
    """Spec 132 §5 (plan B3): mục danh mục `human_approval: true` → tool ghi luôn chờ người, kể cả `approval: auto`."""
    from template.effects import approval_route, human_only, implicit_effect

    def auto(target):
        implicit_variant(target)
        edit_yaml(target / "tools.yaml", lambda data: data["tools"][2].update(approval="auto"))
    template = load_template_dir(variant(tmp_path, auto))
    effect = implicit_effect(template, WRITE_TOOL)
    assert approval_route(template, effect, recipient_ref="", requester_id="u") == "auto"
    directory(servicedesk={"allow_write": True, "human_approval": True})
    assert human_only(template, WRITE_TOOL) and not human_only(template, "ticket_lookup")
    for candidate in (effect, effect.model_copy(update={"approval": "auto"})):
        assert approval_route(template, candidate, recipient_ref="", requester_id="u") == "human"
    # Danh mục hỏng → fail closed về người duyệt.
    (tmp_path / "mcp-directory.yaml").write_text("connectors: [{connector_id: A}]", encoding="utf-8")
    assert approval_route(template, effect, recipient_ref="", requester_id="u") == "human"


def test_task_and_legacy_effect_routes(sample):
    from template.effects import approval_route, builtin_effect

    task = next(e for e in sample.effects if e.kind == "task")
    assert approval_route(sample, task, recipient_ref="user-a", requester_id="user-a") == "auto"  # gửi chính mình
    assert approval_route(sample, task, recipient_ref="user-b", requester_id="user-a") == "human"
    assert approval_route(sample, task.model_copy(update={"always_ask_human": True}), recipient_ref="user-a",
                          requester_id="user-a") == "human"
    # Effect `kind: tool` khai kiểu cũ: theo annotation của tool (trong org → auto).
    legacy = next(e for e in sample.effects if e.kind == "tool")
    assert approval_route(sample, legacy, recipient_ref="", requester_id="u") == "auto"
    assert builtin_effect(sample, "template_update") is None  # Template mẫu không bind built-in này


# --- Policy: quyền dùng tool ghi = agent.execute trên agent + effect bind cho agent (acceptance 7) ---


def test_policy_grants_write_tool_only_through_agent_execute(sample):
    members = [Member("user-b-desk-head", "user", ("desk-manager",)), Member("user-b-ops-lead", "user", ("ops-lead",)),
               Member(AGENT, "agent")]
    policy = build_template_policy(sample, template_digest="d", members=members)

    def has(principal, action, resource):
        return any(g.principal_id == principal and g.action.value == action and g.resource_id == resource
                   for g in policy.grants)

    assert has("user-b-desk-head", "tool.execute", WRITE_TOOL) and has(AGENT, "tool.execute", WRITE_TOOL)
    assert not has("user-b-ops-lead", "tool.execute", WRITE_TOOL)  # không có agent.execute trên kb-researcher
    # Effect tool không giao việc cho ai: không sinh task.create/notification.create.
    assert not any(g.principal_id == AGENT and g.action.value in {"task.create", "notification.create"}
                   for g in policy.grants)


# --- Gate `tool.execute` cho tool ghi (acceptance 2, 4, 5) ---


class Audit(list):
    def __call__(self, record):
        self.append(record)


def gateway(template, *, allow=True, settings=SETTINGS):
    audit, checks = Audit(), []

    def permits(scope_ref, action, resource_type, resource_id):
        checks.append((action, resource_id))
        return allow

    return McpToolGateway(template, permits=permits, audit=audit, settings=settings), audit, checks


def write(gw, args=ARGS, *, agent_id=AGENT, key="effect-key-1", tool_id=WRITE_TOOL):
    return gw.call_write_tool(tool_id, args, run_id="run-w", agent_id=agent_id, scope_ref="scope-w", effect_key=key)


def test_write_tool_is_not_a_direct_tool(sample, writer):
    gw, audit, _ = gateway(sample)
    assert WRITE_TOOL not in gw.bound_tools(AGENT) and gw.write_tools(AGENT) == [WRITE_TOOL]
    assert WRITE_TOOL not in [option.tool_id for option in gw.tool_options(AGENT)]
    direct = gw.call_tool(ToolCallOutcome(tool_id=WRITE_TOOL, args=ARGS), run_id="r", agent_id=AGENT, scope_ref="s",
                          verify_manifest=True)
    assert direct.status == "error" and direct.error.code == "tool_not_bound"
    # Agent không khai effect tool thì không gọi được tool ghi.
    other = write(gw, agent_id="triage-lead")
    assert other.result.error.code == "tool_not_bound" and not other.dispatched
    assert writer.state.write_count() == 0


def test_write_call_passes_gate_once_with_idempotency_key(sample, writer):
    gw, audit, checks = gateway(sample)
    outcome = write(gw)
    assert outcome.result.status == "ok" and outcome.dispatched and not outcome.unconfirmed
    assert "TCK-1002" in outcome.result.evidence[0].excerpt
    assert writer.state.status_of("TCK-1002") == "closed"
    assert writer.state.writes == [("TCK-1002", "closed", "effect-key-1")]  # effect_key trong `_meta`
    assert IDEMPOTENCY_META_KEY == servicedesk_server.IDEMPOTENCY_META_KEY
    assert ("tool.execute", WRITE_TOOL) in checks and ("source.read", WRITE_TOOL) in checks
    assert [(r.decision, r.result, r.tool_id) for r in audit] == [("allow", "ok", WRITE_TOOL)]
    assert audit[0].args_digest == content_digest(ARGS)


@pytest.mark.parametrize("case", ["invalid_args", "denied", "no_allow_write", "drift"])
def test_write_call_blocked_before_dispatch(sample, writer, directory, case):
    template, allow, args = sample, True, ARGS
    if case == "invalid_args":
        args = {"ticket_id": "TCK-1002", "status": "xong"}
    elif case == "denied":
        allow = False
    elif case == "no_allow_write":
        directory(servicedesk={})  # deployment hạ trần sau khi seed: gate lúc gọi fail closed
    else:
        manifest = next(m for m in sample.tool_manifests if m.tool_id == WRITE_TOOL)
        schema = {**manifest.input_schema, "required": ["ticket_id"]}
        drifted = manifest.model_copy(update={"input_schema": schema, "input_schema_digest": content_digest(schema)})
        template = sample.model_copy(update={"tool_manifests": tuple(
            drifted if m.tool_id == WRITE_TOOL else m for m in sample.tool_manifests)})
    gw, audit, _ = gateway(template, allow=allow)
    outcome = write(gw, args)
    assert not outcome.dispatched and not outcome.unconfirmed
    expected = {"invalid_args": ("error", "invalid_args"), "denied": ("denied", "denied"),
                "no_allow_write": ("error", "not_allowed"), "drift": ("error", "tool_drift")}[case]
    assert (outcome.result.status, audit[-1].result) == expected
    assert (outcome.drift is not None) == (case == "drift")
    assert writer.state.write_count() == 0  # không gửi tools/call


def test_server_error_is_structured_and_confirmed(sample, writer):
    gw, audit, _ = gateway(sample)
    outcome = write(gw, {"ticket_id": "TCK-9999", "status": "closed"})
    assert outcome.result.status == "error" and outcome.result.error.code == "tool_error"
    assert outcome.dispatched and not outcome.unconfirmed  # server đã trả lời: thất bại chắc chắn
    assert audit[-1].result == "tool_error"


def test_timeout_after_dispatch_is_unconfirmed(directory, tmp_path, writer):
    """Tool ghi chậm hơn timeout của connector: lời gọi đã gửi, không có kết quả → không rõ (Spec 017)."""
    directory(servicedesk={"allow_write": True, "timeout_seconds": 0.5})

    def slow(target: Path):
        edit_yaml(target / "tools.yaml", lambda data: data["tools"][2]["params"].update(remote_tool="slow_update_ticket"))
    template = load_template_dir(variant(tmp_path, slow))
    gw, audit, _ = gateway(template)
    outcome = write(gw, {"ticket_id": "TCK-1001", "seconds": 3})
    assert outcome.dispatched and outcome.unconfirmed and outcome.result.error.code == "timeout"
    assert writer.state.write_count("TCK-1001") == 1


@pytest.mark.parametrize(("remote", "unconfirmed"), [("outcome_unknown", True), ("write_in_progress", True),
                                                      ("provider_error", False)])
def test_remote_outcome_unknown_is_unconfirmed(sample, writer, monkeypatch, remote, unconfirmed):
    """Spec 130 §9.4: server connector kit báo lệnh ghi đã gửi mà không rõ kết quả → effect `unconfirmed`, không
    phải thất bại chắc chắn (con người đối soát, không gửi lại)."""
    import integrations.mcp_gateway as gateway_module
    from mcp.types import CallToolResult, TextContent

    def answer(*args, **kwargs):
        text = '{"error": {"code": "%s", "message": "timeout sau khi gửi"}}' % remote
        return CallToolResult(content=[TextContent(type="text", text=text)], is_error=True)

    monkeypatch.setattr(gateway_module, "call_tool", answer)
    gw, audit, _ = gateway(sample)
    outcome = write(gw)
    assert outcome.dispatched and outcome.unconfirmed is unconfirmed
    assert outcome.result.error.code == ("outcome_unknown" if unconfirmed else "tool_error")
    assert audit[-1].result == outcome.result.error.code
    # Lời gọi tool đọc (không có effect_key) với cùng mã vẫn là lỗi tool.
    direct = gw.call_tool(ToolCallOutcome(tool_id="ticket_lookup", args={"ticket_id": "TCK-1001"}), run_id="r",
                          agent_id=AGENT, scope_ref="s", verify_manifest=False)
    assert direct.error.code == "tool_error"


def test_remote_spend_cap_refusal_keeps_its_code(sample, writer, monkeypatch):
    """Spec 135: connector từ chối lệnh ghi vượt trần chi tiêu → effect thất bại với mã `spend_cap_exceeded` (thẻ duyệt
    nói rõ lý do), lời giải thích của server đi trong limitations để model giảm ngân sách."""
    import integrations.mcp_gateway as gateway_module
    from mcp.types import CallToolResult, TextContent

    def answer(*args, **kwargs):
        text = '{"error": {"code": "spend_cap_exceeded", "message": "khoản chi vượt trần 5.000.000 VND"}}'
        return CallToolResult(content=[TextContent(type="text", text=text)], is_error=True)

    monkeypatch.setattr(gateway_module, "call_tool", answer)
    gw, audit, _ = gateway(sample)
    outcome = write(gw)
    assert outcome.dispatched and not outcome.unconfirmed
    assert outcome.result.error.code == "spend_cap_exceeded" and audit[-1].result == "spend_cap_exceeded"
    assert any("5.000.000 VND" in note for note in outcome.result.limitations)


@pytest.mark.parametrize(("remote", "reason"), [("account_not_connected", "not_connected"),
                                              ("account_reauth_required", "reauth_required"),
                                              ("google_not_connected", "not_connected"),
                                              ("insufficient_scope", "missing_scopes"), ("permission_denied", None)])
def test_account_error_carries_connect_card(sample, writer, monkeypatch, remote, reason):
    """Spec 137: lỗi tài khoản của server (mã có cấu trúc) → `connection_needed` cho thẻ "Kết nối" trong hội thoại + câu
    cố định cho model; lỗi khác không có thẻ. Binding `env:` (không phải mục danh mục) không có thẻ."""
    import integrations.mcp_gateway as gateway_module
    from mcp.types import CallToolResult, TextContent

    def answer(*args, **kwargs):
        text = '{"error": {"code": "%s", "message": "x"}}' % remote
        return CallToolResult(content=[TextContent(type="text", text=text)], is_error=True)

    monkeypatch.setattr(gateway_module, "call_tool", answer)
    gw, _, _ = gateway(sample)
    result = write(gw).result
    assert result.error.code == "tool_error"
    if reason is None:
        assert result.connection_needed is None and gateway_module.CONNECT_CARD_NOTE not in result.limitations
    else:
        need = result.connection_needed
        assert (need.connector_id, need.account, need.reason) == ("servicedesk", "org", reason)
        assert need.connector_name  # tên hiển thị từ danh mục
        assert gateway_module.CONNECT_CARD_NOTE in result.limitations
    direct = gw.call_tool(ToolCallOutcome(tool_id="ticket_lookup", args={"ticket_id": "TCK-1001"}), run_id="r",
                          agent_id=AGENT, scope_ref="s", verify_manifest=False)
    assert direct.connection_needed is None


def test_connection_needed_for_personal_binding():
    from integrations.mcp_gateway import connection_needed
    from template.connectors import McpParams

    personal = McpParams(server_ref="directory:google-personal", remote_tool="drive_search", account="user")
    need = connection_needed(personal, "user_account_not_connected")
    assert (need.connector_id, need.account, need.reason, need.connector_name) == (
        "google-personal", "user", "not_connected", None)  # không có trong danh mục của test: chỉ thiếu tên
    assert connection_needed(personal, "rate_limited") is None
    assert connection_needed(McpParams(server_ref="env:X", remote_tool="t"), "account_not_connected") is None


def test_model_view_drops_connection_hint():
    """Model không thấy `connection_needed` (đã có câu cố định trong `limitations`)."""
    from harness.runtime.source_handles import HandleMap, LabelInfo, SourceView
    from harness.runtime.types import ConnectionNeeded, ToolCallResult

    result = ToolCallResult(tool_id="t", call_id="c", status="error", limitations=["note"],
                            connection_needed=ConnectionNeeded(connector_id="x", account="org", reason="not_connected"))
    view = SourceView(HandleMap(), LabelInfo()).render(result.model_dump(mode="json"))
    assert "connection_needed" not in view and view["limitations"] == ["note"]


# --- Giới hạn theo connector (acceptance 6) ---


def test_limits_per_connector_and_ceiling(writer, mcp_fixture_server, monkeypatch, tmp_path):
    use_directory(monkeypatch, tmp_path, {"servicedesk": writer.url, "desk-a": writer.url, "desk-b": writer.url,
                                          "session-desk": mcp_fixture_server.url},
                  **{"desk-a": {"max_output_chars": 20000}})

    def two_exports(target: Path):
        def change(data):
            for connector in ("desk-a", "desk-b"):
                data["tools"].append({"tool_id": f"export_{connector[-1]}", "description": "test", "connector": "mcp",
                                      "params": {"server_ref": f"directory:{connector}", "remote_tool": "bulk_export",
                                                 "risk_tier": "R"}})
        edit_yaml(target / "tools.yaml", change)
        edit_yaml(target / "agents" / f"{AGENT}.yaml", lambda data: data["tools"].extend(["export_a", "export_b"]))
    template = load_template_dir(variant(tmp_path, two_exports))
    gw, _, _ = gateway(template, settings=None)  # env chung: CAI_MCP_MAX_OUTPUT_CHARS mặc định 8000
    lengths = {}
    for tool_id in ("export_a", "export_b"):
        result = gw.call_tool(ToolCallOutcome(tool_id=tool_id, args={"size": 30000}), run_id="r", agent_id=AGENT,
                              scope_ref="s", verify_manifest=True)
        assert result.status == "ok" and result.truncated
        lengths[tool_id] = len(result.evidence[0].excerpt)
    assert lengths == {"export_a": 20000, "export_b": 8000}


def test_directory_values_above_ceiling_fail_to_load(monkeypatch):
    entry = "connectors:\n  - {connector_id: a, name: A, url: 'https://mcp.example.test/mcp', %s}\n"
    with pytest.raises(DirectoryError, match="max_output_chars: 60000 vượt trần CAI_MCP_MAX_OUTPUT_CHARS_CEILING=50000"):
        parse_directory(entry % "max_output_chars: 60000")
    with pytest.raises(DirectoryError, match="timeout_seconds: 300.0 vượt trần CAI_MCP_TIMEOUT_SECONDS_CEILING"):
        parse_directory(entry % "timeout_seconds: 300")
    with pytest.raises(DirectoryError, match="max_response_bytes"):
        parse_directory(entry % "max_response_bytes: 9000000")
    monkeypatch.setenv("CAI_MCP_MAX_OUTPUT_CHARS_CEILING", "100000")
    loaded = parse_directory(entry % "max_output_chars: 60000")
    assert entry_limits(loaded.connectors[0]) == {"max_output_chars": 60000, "max_response_bytes": 1000000,
                                                  "timeout_seconds": 20.0, "custom": ["max_output_chars"]}
    monkeypatch.setenv("CAI_MCP_MAX_OUTPUT_CHARS_CEILING", "0")
    with pytest.raises(DirectoryError, match="CAI_MCP_MAX_OUTPUT_CHARS_CEILING phải là số nguyên dương"):
        parse_directory(entry % "max_output_chars: 10")


# --- Harness: đề xuất → duyệt → gọi đúng một lần → agent làm tiếp (acceptance 2, 3, 4) ---


SPEC = EffectSpec(effect_type=EFFECT, recipient_role="", description="Đổi trạng thái ticket", kind="tool",
                  tool_id=WRITE_TOOL, risk_tier="W", payload_schema={
                      "type": "object", "required": ["ticket_id", "status"], "properties": {
                          "ticket_id": {"type": "string"}, "status": {"type": "string", "enum": ["open", "closed"]}}})


def view(denied=frozenset()):
    return EffectCatalogView(requester_id="u", known_effect_types=frozenset({EFFECT}), effects={EFFECT: SPEC},
                             denied=denied)


def draft(fields=None):
    return ProposalDraft(action=EFFECT, recipient_ref="model-guess", payload=EffectPayload(
        title="Đóng ticket TCK-1002", summary="Đóng ticket đã xử lý xong", fields=ARGS if fields is None else fields))


def test_tool_effect_proposal_check():
    ok = check_effect_proposal(draft(), view())
    assert (ok.kind, ok.recipient_ref, ok.candidates) == ("ok", f"tool:{WRITE_TOOL}", ())
    bad = check_effect_proposal(draft({"ticket_id": "TCK-1002", "status": "xong"}), view())
    assert bad.kind == "repair" and "input_schema" in bad.message
    denied = check_effect_proposal(draft(), view(frozenset({EFFECT})))
    assert denied.kind == "repair" and "không có quyền dùng tool" in denied.message


class Catalog:
    def __init__(self, denied=frozenset()):
        self.denied = denied

    def view(self, run_id, agent_id):
        return view(self.denied)


class Effects:
    """EffectPort giả: `mode` quyết định receipt; ghi lại mọi request để đếm số lần gọi."""

    def __init__(self, mode="ok"):
        self.mode, self.calls = mode, []

    def apply(self, request):
        self.calls.append(request)
        base = {"effect_key": request.effect_key, "effect_id": "effect_1"}
        result = ToolCallResult(tool_id=WRITE_TOOL, call_id="c" * 32, status="ok")
        if self.mode == "ok":
            return EffectReceipt(**base, status="succeeded", tool_result=result)
        if self.mode == "tool_error":
            return EffectReceipt(**base, status="failed", failure_code="tool_error", tool_result=result.model_copy(
                update={"status": "error", "error": ToolCallError(code="tool_error", message="server báo lỗi")}))
        if self.mode == "drift":
            return EffectReceipt(**base, status="failed", failure_code="tool_drift")
        return EffectReceipt(**base, status="unconfirmed", failure_code="effect_outcome_unconfirmed")


class Proposer:
    """Đề xuất effect tool; có kết quả tool thì trả lời cuối; bị yêu cầu sửa thì đề xuất lại với status khác."""

    def __init__(self, fields=None):
        self.fields, self.contexts = fields, []

    def decide(self, context):
        self.contexts.append(context)
        if context.tool_results:
            return FinalOutcome(summary=f"Kết quả tool: {context.tool_results[-1].status}")
        fields = {"ticket_id": "TCK-1002", "status": "open"} if context.phase == "revise" else self.fields
        return HumanRequestOutcome(wait_reason="approval", proposal=draft(fields))


def start(effects, *, model=None, catalog=None, run_id="run-g"):
    graph = build_agent_graph(model=model or Proposer(), checkpointer=InMemorySaver(), effect=effects,
                              effect_catalog=catalog or Catalog())
    config = thread_config(run_id)
    graph.invoke({"run_id": run_id, "agent_id": AGENT, "objective": "Đóng ticket TCK-1002", "scope_ref": "s",
                  "is_root": True}, config)
    return graph, config


def decide(graph, config, choice, revision=1, comment=None):
    graph.invoke(Command(resume=DecisionInput(choice=choice, proposal_revision=revision, comment=comment)
                         .model_dump(mode="json")), config)
    return graph.get_state(config)


def test_approved_tool_effect_runs_once_and_agent_continues():
    effects = Effects()
    graph, config = start(effects)
    waiting = graph.get_state(config)
    (interrupt,) = waiting.interrupts
    proposal = interrupt.value["proposal"]
    assert interrupt.value["wait_reason"] == "approval" and proposal["recipient_ref"] == f"tool:{WRITE_TOOL}"
    assert proposal["payload"]["fields"] == ARGS and effects.calls == []  # chưa duyệt: chưa gọi
    done = decide(graph, config, "approve")
    assert len(effects.calls) == 1 and effects.calls[0].payload.fields == ARGS
    values = done.values
    assert values["status"] == "succeeded" and values["result"]["summary"] == "Kết quả tool: ok"
    assert [r["status"] for r in values["tool_results"]] == ["ok"]
    assert values["receipt"]["status"] == "succeeded" and "tool_result" not in values["receipt"]


def test_rejected_tool_effect_never_calls():
    effects = Effects()
    graph, config = start(effects)
    done = decide(graph, config, "reject")
    assert effects.calls == [] and done.values["result"]["reason"] == "rejected"


def test_revised_payload_needs_new_approval():
    effects, model = Effects(), Proposer()
    graph, config = start(effects, model=model)
    revised = decide(graph, config, "revise", comment="Mở lại ticket thay vì đóng")
    (interrupt,) = revised.interrupts
    assert interrupt.value["proposal"]["revision"] == 2 and interrupt.value["proposal"]["payload"]["fields"]["status"] == "open"
    stale = decide(graph, config, "approve", revision=1)  # duyệt revision cũ: không áp dụng, chờ tiếp
    assert stale.interrupts and effects.calls == []
    decide(graph, config, "approve", revision=2)
    assert len(effects.calls) == 1 and effects.calls[0].proposal_revision == 2
    assert effects.calls[0].payload.fields == {"ticket_id": "TCK-1002", "status": "open"}


def test_server_error_reaches_agent_and_unconfirmed_or_drift_fails_run():
    graph, config = start(Effects("tool_error"))
    done = decide(graph, config, "approve")
    assert done.values["status"] == "succeeded" and done.values["result"]["summary"] == "Kết quả tool: error"
    for mode, code in (("unconfirmed", "effect_outcome_unconfirmed"), ("drift", "tool_drift")):
        effects = Effects(mode)
        graph, config = start(effects, run_id=f"run-{mode}")
        failed = decide(graph, config, "approve")
        assert failed.values["status"] == "failed" and failed.values["failure"]["code"] == code
        assert len(effects.calls) == 1 and failed.next == ()


def test_invalid_or_denied_proposal_never_reaches_approval():
    for model, catalog in ((Proposer({"ticket_id": "TCK-1002", "status": "xong"}), Catalog()),
                           (Proposer(), Catalog(frozenset({EFFECT})))):
        effects = Effects()
        graph, config = start(effects, model=model, catalog=catalog, run_id=f"run-{id(model)}")
        state = graph.get_state(config)
        # Sửa một lần vẫn sai → lượt cuối không tool (AB-14): run kết thúc mềm, không có phiếu duyệt, không gọi tool ghi.
        assert state.values["status"] == "succeeded" and state.values["partial"]["reason"] == "model_output_invalid"
        assert [ctx.phase for ctx in model.contexts][-2:] == ["repair", "finalize"]
        assert not state.values.get("proposal") and effects.calls == []

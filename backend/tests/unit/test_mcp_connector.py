"""Connector `mcp` chỉ đọc và gate `tool.execute` (Spec 012) trên fixture MCP server thật trong repo.

Seed/validate: discover manifest, lỗi có đường dẫn trường (allowlist, tool không tồn tại,
destructiveHint, URL không phải env:, http ngoài local/test). Gate: quyền, args theo schema đã pin,
drift, egress (địa chỉ nội bộ, redirect sang host khác, timeout, trần byte), credential chỉ ở header,
kết quả thành evidence không tin cậy, audit `tool_call` cho mọi lần qua gate.
"""

import json
import shutil
import socket
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver

import servicedesk_server
from domain.canonical import content_digest
from domain.sources import mcp_source_id, parse_mcp_source_id, source_resource_id
from harness.coordination.graphs import build_agent_graph, thread_config
from harness.runtime.checks import collect_source_ids
from harness.runtime.evidence_rules import returned_sources
from harness.runtime.ports import ToolDrift
from harness.runtime.scripted_model import ModelScript, ScriptedModelPort
from harness.runtime.step_approval import action_key
from harness.runtime.types import (
    OUTCOME_ADAPTER, ChildResult, FinalOutcome, ModelContext, ToolCallOutcome, ToolCallResult,
)
from integrations.mcp_client import McpCallError, McpSettings, allowed_origins, check_egress, resolve_server
from integrations.mcp_gateway import UNTRUSTED_NOTE, McpToolGateway
from template.connectors import McpParams
from template.errors import TemplateError
from template.loader import export_template_dir, template_content, template_digest
from tests.template_fixtures import load_template_dir
from template.model import Template
from template.policy import build_template_policy, Member
from template.runtime import tool_views
from tests.mcp_support import DIRECTORY_FILE_ENV, use_directory
from tests.template_fixtures import FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
SAMPLE_B = FIXTURE_TEMPLATES / "_sample_b"
TOOL = "ticket_lookup"
AGENT = "kb-researcher"
SETTINGS = McpSettings(timeout_seconds=5, max_response_bytes=1_000_000, max_output_chars=8000)
TOKEN = "fixture-token-not-a-secret-7f3a"
SAMPLE_TOOL = """  - tool_id: ticket_lookup
    description: Tra một ticket bàn dịch vụ theo mã (ví dụ TCK-1001); kết quả là dữ liệu không tin cậy
    connector: mcp
    params:
      server_ref: env:MCP_SERVICEDESK_URL
      remote_tool: lookup_ticket
      risk_tier: R
"""


@pytest.fixture(scope="module")
def sample() -> Template:
    return load_template_dir(SAMPLE_B)


def variant(tmp_path: Path, tool_yaml: str | None = None, *, agent_tools: str | None = None,
            coordinator_tools: str | None = None) -> Path:
    """Bản sao `_sample_b` với binding tool connector (và tool của agent) thay thế."""
    target = tmp_path / "tpl"
    shutil.copytree(SAMPLE_B, target)
    tools = (target / "tools.yaml").read_text(encoding="utf-8")
    assert SAMPLE_TOOL in tools
    if tool_yaml is not None:
        (target / "tools.yaml").write_text(tools.replace(SAMPLE_TOOL, tool_yaml), encoding="utf-8")
    if agent_tools is not None:
        path = target / "agents" / f"{AGENT}.yaml"
        path.write_text(path.read_text(encoding="utf-8").replace(
            "tools: [knowledge_search, ticket_lookup]", f"tools: {agent_tools}"), encoding="utf-8")
    if coordinator_tools is not None:
        path = target / "agents" / "triage-lead.yaml"
        path.write_text(path.read_text(encoding="utf-8").replace("tools: []", f"tools: {coordinator_tools}"),
                        encoding="utf-8")
    return target


def mcp_tool(tool_id: str = TOOL, *, remote: str = "lookup_ticket", tier: str = "R", extra: str = "",
             server_ref: str = "env:MCP_SERVICEDESK_URL") -> str:
    return (f"  - tool_id: {tool_id}\n    description: tool test\n    connector: mcp\n    params:\n"
            f"      server_ref: {server_ref}\n      remote_tool: {remote}\n      risk_tier: {tier}\n{extra}")


def manifest_of(template: Template, tool_id: str = TOOL):
    return next(manifest for manifest in template.tool_manifests if manifest.tool_id == tool_id)


def with_manifest(template: Template, replacement) -> tuple:
    """Manifest của Template, thay đúng manifest cùng `tool_id` (giữ manifest của tool khác, ví dụ tool ghi)."""
    return tuple(replacement if manifest.tool_id == replacement.tool_id else manifest
                 for manifest in template.tool_manifests)


def issues_of(directory: Path) -> list[str]:
    with pytest.raises(TemplateError) as caught:
        load_template_dir(directory)
    return [str(issue) for issue in caught.value.issues]


# --- Seed / validate (acceptance 1) ---


def test_sample_b_discovers_and_pins_manifest_in_template_content(sample, mcp_fixture_server, tmp_path):
    manifest = manifest_of(sample)
    assert (manifest.tool_id, manifest.connector, manifest.remote_tool) == (TOOL, "mcp", "lookup_ticket")
    assert manifest.server_origin == mcp_fixture_server.origin
    assert manifest.input_schema["required"] == ["ticket_id"]
    assert manifest.input_schema_digest == content_digest(manifest.input_schema)
    # Annotation chỉ ghi nhận (tên MCP camelCase), không cấp gì.
    assert manifest.annotations["readOnlyHint"] is True
    assert TOOL in [item["tool_id"] for item in template_content(sample)["tool_manifests"]]
    # Manifest không nằm trong file nào: export không ghi, load lại discover lại → cùng digest.
    out = tmp_path / "export"
    export_template_dir(sample, out)
    assert "input_schema" not in (out / "tools.yaml").read_text(encoding="utf-8")
    assert template_digest(load_template_dir(out)) == template_digest(sample)


def test_template_without_connector_tools_keeps_digest_shape():
    plain = load_template_dir(FIXTURE_TEMPLATES / "_sample")
    assert plain.tool_manifests == () and "tool_manifests" not in template_content(plain)


@pytest.mark.parametrize(("setup", "tool_yaml", "expected"), [
    ("no_allowlist", None, "tools.yaml: tools[1].params.server_ref: origin"),
    ("other_allowlist", None, "không nằm trong danh mục connector (CAI_MCP_DIRECTORY_FILE)"),
    (None, mcp_tool(server_ref="directory:khong-co"), "tools.yaml: tools[1].params.server_ref: connector 'khong-co' không có trong danh mục"),
    (None, mcp_tool(remote="no_such_tool"), "tools.yaml: tools[1].params.remote_tool: MCP server không có tool 'no_such_tool'"),
    # Spec 091 §1: annotation đặt sàn tier; tool tự khai phá dữ liệu là X, không bind được thấp hơn.
    (None, mcp_tool(remote="close_ticket"), "tools.yaml: tools[1].params.risk_tier: server khai 'close_ticket' là tier X"),
    (None, mcp_tool(tier="RX", remote="close_ticket"), "destructiveHint: true); không bind được tier RX thấp hơn"),
    (None, mcp_tool(server_ref="http://127.0.0.1:9/mcp"), "tools.yaml: tools[1].params.server_ref: String should match pattern"),
    ("demo_env", None, "tools.yaml: tools[1].params.server_ref: MCP server phải dùng HTTPS"),
    ("unset_url", None, "tools.yaml: tools[1].params.server_ref: chưa đặt biến môi trường MCP_SERVICEDESK_URL"),
    # Spec 022: tier ghi cần mục danh mục cho ghi; `env:` không bao giờ ghi được.
    (None, mcp_tool(tier="W"), "tools.yaml: tools[1].params.risk_tier: tool tier W cần server_ref directory:<id>"),
    (None, mcp_tool(tier="Z"), "tools.yaml: tools[1].params.risk_tier: Input should be 'R', 'RX', 'W' or 'X'"),
    (None, mcp_tool() + "    manifest: {input_schema: {}}\n", "tools.yaml: tools[1].manifest: Extra inputs are not permitted"),
    (None, mcp_tool(extra="      auth_ref: env:MCP_TEST_TOKEN_UNSET\n"), "tools.yaml: tools[1].params.auth_ref: chưa đặt biến môi trường MCP_TEST_TOKEN_UNSET"),
    (None, mcp_tool() + "  - tool_id: metrics_query\n    connector: mcp\n    params: {server_ref: env:X, remote_tool: t, risk_tier: R}\n",
     "tools.yaml: tools[2].connector: connector 'mcp' không dùng được cho metrics"),
])
def test_seed_rejects_bad_mcp_bindings_with_field_path(tmp_path, monkeypatch, setup, tool_yaml, expected):
    if setup == "no_allowlist":
        monkeypatch.delenv(DIRECTORY_FILE_ENV)
    elif setup == "other_allowlist":
        use_directory(monkeypatch, tmp_path, {"other": "https://mcp.example.test/mcp"})
    elif setup == "demo_env":
        monkeypatch.setenv("CAI_ENV", "demo")
    elif setup == "unset_url":
        monkeypatch.delenv("MCP_SERVICEDESK_URL")
    issues = issues_of(variant(tmp_path, tool_yaml))
    assert any(expected in issue for issue in issues), issues


def test_connector_tool_binds_to_agent_that_also_delegates(tmp_path):
    """ADR 011 D12 sửa theo Spec 015: tool connector bind cho agent bất kỳ, kể cả agent có delegate."""
    template = load_template_dir(variant(tmp_path, coordinator_tools="[ticket_lookup]"))
    lead = next(agent for agent in template.agents if agent.member_id == "triage-lead")
    assert lead.tools == ("ticket_lookup",) and lead.delegates == ("kb-researcher",)


def test_evidence_rule_can_reference_connector_tool(tmp_path):
    directory = variant(tmp_path)
    rules = directory / "rules.yaml"
    text = rules.read_text(encoding="utf-8")
    rules.write_text(text + "  - rule_id: ticket-cites-tool\n    claim_type: observation\n    require:\n"
                     "      - {tool: ticket_lookup, status: ok}\n    on_missing: add_limitation\n"
                     "    message: Thông tin ticket phải lấy từ ticket_lookup trong run.\n", encoding="utf-8")
    template = load_template_dir(directory)
    assert template.rules.evidence[-1].require[0].tool == TOOL
    rules.write_text(text + "  - rule_id: bad\n    claim_type: observation\n    require:\n"
                     "      - {tool: ticket_lookup, status: no_evidence}\n    on_missing: block\n    message: x\n",
                     encoding="utf-8")
    assert any("status của ticket_lookup phải thuộc ['error', 'ok']" in issue for issue in issues_of(directory))


def test_tampered_manifest_fails_validation(sample):
    from template.loader import check_template

    manifest = manifest_of(sample)
    tampered = sample.model_copy(update={"tool_manifests": with_manifest(sample, manifest.model_copy(update={
        "annotations": {"destructiveHint": True}}))})
    with pytest.raises(TemplateError, match="destructiveHint"):
        check_template(tampered)
    bad_digest = sample.model_copy(update={"tool_manifests": with_manifest(sample, manifest.model_copy(
        update={"input_schema_digest": "x"}))})
    with pytest.raises(TemplateError, match="digest inputSchema"):
        check_template(bad_digest)
    with pytest.raises(TemplateError, match="chưa có manifest"):
        check_template(sample.model_copy(update={"tool_manifests": ()}))


# --- Policy (Spec 012 §5) ---


def test_policy_grants_tool_execute_from_binding_and_roles(sample):
    members = [Member("user-b-desk-head", "user", ("desk-manager",)), Member("user-b-ops-lead", "user", ("ops-lead",)),
               *(Member(agent.member_id, "agent") for agent in sample.agents)]
    policy = build_template_policy(sample, template_digest="d", members=members)
    pairs = {(g.principal_id, g.action.value, g.resource_type.value, g.resource_id) for g in policy.grants}
    assert (AGENT, "tool.execute", "tool", TOOL) in pairs and (AGENT, "source.read", "source", TOOL) in pairs
    # Agent giao việc kế thừa để scope con còn quyền gọi tool; requester có từ agent.execute (Spec 016 §4).
    assert ("triage-lead", "tool.execute", "tool", TOOL) in pairs
    assert ("user-b-desk-head", "tool.execute", "tool", TOOL) in pairs
    assert not any(p[0] == "user-b-ops-lead" and p[1] == "tool.execute" for p in pairs)
    views = {view["tool_id"]: view for view in tool_views(sample)}
    assert views[TOOL] == {"tool_id": TOOL, "description": views[TOOL]["description"], "connector": "mcp",
                           "remote_tool": "lookup_ticket", "risk_tier": "R", "builtin": False, "connector_id": None}


def test_mcp_source_ids_map_to_tool_resource():
    call_id = "a" * 32
    source_id = mcp_source_id(TOOL, call_id)
    assert parse_mcp_source_id(source_id) == (TOOL, call_id)
    assert source_resource_id(source_id) == TOOL
    assert source_resource_id("service-handbook") == "service-handbook"
    assert source_resource_id("mcp:ticket_lookup:not-hex") == "mcp:ticket_lookup:not-hex"  # fail closed


# --- Gate (acceptance 2, 3) ---


class Audit(list):
    def __call__(self, record):
        self.append(record)


def gateway(template, *, allow=True, settings=SETTINGS, environment=None):
    audit, checks = Audit(), []

    def permits(scope_ref, action, resource_type, resource_id):
        checks.append((scope_ref, action, resource_type, resource_id))
        return allow

    return McpToolGateway(template, permits=permits, audit=audit, settings=settings, environment=environment), audit, checks


def call(gw, args=None, *, tool_id=TOOL, agent_id=AGENT, verify=True):
    return gw.call_tool(ToolCallOutcome(tool_id=tool_id, args={"ticket_id": "TCK-1001"} if args is None else args),
                        run_id="run-1", agent_id=agent_id, scope_ref="scope-1", verify_manifest=verify)


def test_gate_calls_tool_and_returns_untrusted_citable_evidence(sample, mcp_fixture_server):
    gw, audit, checks = gateway(sample)
    result = call(gw)
    assert result.status == "ok" and result.error is None
    (evidence,) = result.evidence
    ref = evidence.source_ref
    assert (ref.provider, ref.source_id, ref.access_ref) == ("mcp", mcp_source_id(TOOL, result.call_id), f"tool:{TOOL}")
    assert ref.locator == f"mcp://{TOOL}/{result.call_id}" and "TCK-1001" in evidence.excerpt
    assert UNTRUSTED_NOTE in result.limitations
    assert checks == [("scope-1", "tool.execute", "tool", TOOL), ("scope-1", "source.read", "source", TOOL)]
    (record,) = audit
    assert (record.decision, record.result, record.tool_id, record.run_id, record.agent_id) == ("allow", "ok", TOOL, "run-1", AGENT)
    assert record.server_origin == mcp_fixture_server.origin and record.connector == "mcp"
    assert record.args_digest == content_digest({"ticket_id": "TCK-1001"}) and record.duration_ms >= 0
    # Evidence cite được: đi vào tập source trả về trong run và evidence rule theo tool_id.
    child = ChildResult(assignment_id="a", delegation_key="k", child_run_id="c", agent_id=AGENT, status="succeeded",
                        tool_results=[result])
    assert ref.source_id in collect_source_ids([child])
    assert returned_sources([child])[(TOOL, "ok")] == {ref.source_id}
    assert gw.tool_options(AGENT)[0].input_schema == manifest_of(sample).input_schema
    assert gw.tool_options("triage-lead") == []


def test_requester_without_grant_is_denied_without_calling_server(sample, mcp_fixture_server):
    # Có tool.execute nhưng thiếu source.read trên nguồn tool: kết quả không được vào context → không gọi.
    only_execute = McpToolGateway(sample, permits=lambda scope, action, rtype, rid: action == "tool.execute",
                                  audit=Audit(), settings=SETTINGS)
    before = len(mcp_fixture_server.requests)
    assert call(only_execute).status == "denied" and len(mcp_fixture_server.requests) == before
    gw, audit, _ = gateway(sample, allow=False)
    before = len(mcp_fixture_server.requests)
    result = call(gw)
    assert (result.status, result.evidence) == ("denied", [])
    assert len(mcp_fixture_server.requests) == before
    assert [(r.decision, r.result) for r in audit] == [("deny", "denied")]
    assert gw.tool_options(AGENT, "scope-1") == []  # model không thấy tool bị cấm


@pytest.mark.parametrize("args", [{}, {"ticket_id": 5}, {"ticket_id": "TCK-1", "extra": "x"}])
def test_args_outside_pinned_schema_are_rejected_without_call(sample, mcp_fixture_server, args):
    if "extra" in args:
        # Schema đã pin không khai additionalProperties=false: field lạ được nhận như server khai.
        assert call(gateway(sample)[0], args).status == "ok"
        return
    gw, audit, checks = gateway(sample)
    before = len(mcp_fixture_server.requests)
    result = call(gw, args)
    assert result.status == "error" and result.error.code == "invalid_args"
    assert len(mcp_fixture_server.requests) == before and checks == []
    assert [(r.decision, r.result) for r in audit] == [("deny", "invalid_args")]


def test_tool_not_bound_to_agent_is_refused(sample):
    gw, audit, _ = gateway(sample)
    assert call(gw, agent_id="triage-lead").error.code == "tool_not_bound"
    assert call(gw, tool_id="other_tool").error.code == "tool_not_bound"


def test_schema_drift_stops_before_call(sample, mcp_fixture_server):
    manifest = manifest_of(sample)
    schema = {**manifest.input_schema, "required": []}
    drifted = sample.model_copy(update={"tool_manifests": with_manifest(sample, manifest.model_copy(update={
        "input_schema": schema, "input_schema_digest": content_digest(schema)}))})
    gw, audit, _ = gateway(drifted)
    with pytest.raises(ToolDrift, match="tool_drift"):
        call(gw)
    assert [(r.decision, r.result) for r in audit] == [("deny", "tool_drift")]
    # Không kiểm lại drift (đã kiểm trong run) thì lời gọi đi tiếp theo manifest đã pin.
    assert call(gw, verify=False).status == "ok"


def test_server_origin_change_is_drift(sample, mcp_fixture_server, monkeypatch, tmp_path):
    other = f"http://localhost:{mcp_fixture_server.port}"
    monkeypatch.setenv("MCP_SERVICEDESK_URL", f"{other}/mcp")
    use_directory(monkeypatch, tmp_path, {"servicedesk": mcp_fixture_server.url, "other": f"{other}/mcp"})
    with pytest.raises(ToolDrift, match="origin"):
        call(gateway(sample)[0])


def test_server_down_gives_structured_error(monkeypatch, tmp_path):
    server = servicedesk_server.start_in_thread()
    monkeypatch.setenv("MCP_SERVICEDESK_URL", server.url)
    use_directory(monkeypatch, tmp_path, {"servicedesk": server.url})
    template = load_template_dir(SAMPLE_B)
    server.stop()
    gw, audit, _ = gateway(template)
    result = call(gw)
    assert result.status == "error" and result.error.code == "unavailable" and result.evidence == []
    assert [(r.decision, r.result) for r in audit] == [("allow", "unavailable")]


def test_timeout_and_response_caps(tmp_path, mcp_fixture_server):
    directory = variant(tmp_path, SAMPLE_TOOL + mcp_tool("slow_check", remote="slow_lookup") + mcp_tool("bulk_check", remote="bulk_export"),
                        agent_tools="[knowledge_search, slow_check, bulk_check]")
    template = load_template_dir(directory)
    slow = gateway(template, settings=McpSettings(timeout_seconds=0.5, max_response_bytes=1_000_000, max_output_chars=8000))[0]
    result = call(slow, {"seconds": 3}, tool_id="slow_check")
    assert result.status == "error" and result.error.code == "timeout"
    small = gateway(template, settings=McpSettings(timeout_seconds=5, max_response_bytes=2_000, max_output_chars=8000))[0]
    assert call(small, {"size": 50_000}, tool_id="bulk_check").error.code == "response_too_large"
    short = gateway(template, settings=McpSettings(timeout_seconds=5, max_response_bytes=1_000_000, max_output_chars=100))[0]
    truncated = call(short, {"size": 3_000}, tool_id="bulk_check")
    assert truncated.status == "ok" and truncated.truncated and len(truncated.evidence[0].excerpt) == 100


def test_private_addresses_are_blocked_outside_local(sample, monkeypatch, tmp_path):
    monkeypatch.setenv("MCP_SERVICEDESK_URL", "https://10.0.0.5/mcp")
    use_directory(monkeypatch, tmp_path, {"private": "https://10.0.0.5/mcp"})
    manifest = manifest_of(sample)
    pinned = sample.model_copy(update={"tool_manifests": with_manifest(sample, manifest.model_copy(
        update={"server_origin": "https://10.0.0.5"}))})
    gw, audit, _ = gateway(pinned, environment="production")
    result = call(gw)
    assert result.status == "error" and result.error.code == "egress_blocked"
    assert [(r.decision, r.result) for r in audit] == [("deny", "egress_blocked")]
    params = McpParams(server_ref="env:MCP_SERVICEDESK_URL", remote_tool="lookup_ticket", risk_tier="RX")
    target = resolve_server(params, environment="production")
    for address in ("127.0.0.1", "169.254.169.254", "192.168.1.10", "::1", "fd00::1", "::ffff:10.0.0.1"):
        with pytest.raises(McpCallError) as blocked:
            check_egress(target, environment="production", resolver=lambda host, port, a=address: [a])
        assert blocked.value.code == "egress_blocked"
    check_egress(target, environment="production", resolver=lambda host, port: ["93.184.216.34"])
    check_egress(target, environment="test", resolver=lambda host, port: ["10.0.0.5"])  # local/test được phép
    monkeypatch.setenv("MCP_SERVICEDESK_URL", "http://mcp.example.test/mcp")
    use_directory(monkeypatch, tmp_path, {"plain": "http://mcp.example.test/mcp"})
    with pytest.raises(McpCallError, match="HTTPS"):
        resolve_server(params, environment="production")
    monkeypatch.setenv("MCP_SERVICEDESK_URL", "https://user:pw@mcp.example.test/mcp")
    with pytest.raises(McpCallError, match="userinfo"):
        resolve_server(params, environment="production")
    (tmp_path / "mcp-directory.yaml").write_text(
        "connectors:\n  - {connector_id: bad, name: x, url: not a url}\n", encoding="utf-8")
    with pytest.raises(McpCallError) as bad:
        allowed_origins()
    assert bad.value.code == "config_error"


def test_cross_host_redirect_is_not_followed(sample, mcp_fixture_server, monkeypatch):
    monkeypatch.setenv("MCP_SERVICEDESK_URL", f"{mcp_fixture_server.origin}{servicedesk_server.REDIRECT_PATH}")
    before = len(mcp_fixture_server.requests)
    result = call(gateway(sample)[0])
    assert result.status == "error" and result.error.code in {"protocol_error", "unavailable"}
    assert {path for _, path, _ in mcp_fixture_server.requests[before:]} == {servicedesk_server.REDIRECT_PATH}


def test_credential_only_in_http_header(tmp_path, mcp_fixture_server, monkeypatch):
    monkeypatch.setenv("MCP_TEST_TOKEN", TOKEN)
    directory = variant(tmp_path, mcp_tool(extra="      auth_ref: env:MCP_TEST_TOKEN\n"))
    template = load_template_dir(directory)
    before = len(mcp_fixture_server.requests)
    gw, audit, _ = gateway(template)
    result = call(gw)
    assert result.status == "ok"
    assert {auth for _, _, auth in mcp_fixture_server.requests[before:]} == {f"Bearer {TOKEN}"}
    for blob in (json.dumps(template_content(template), ensure_ascii=False), result.model_dump_json(),
                 repr(audit), json.dumps([o.model_dump() for o in gw.tool_options(AGENT)])):
        assert TOKEN not in blob
    monkeypatch.delenv("MCP_TEST_TOKEN")
    missing = call(gw)
    assert missing.error.code == "credential_missing" and TOKEN not in missing.model_dump_json()


# --- Harness: outcome, graph, model scripted ---


def test_tool_call_outcome_and_action_key():
    outcome = OUTCOME_ADAPTER.validate_python({"outcome_kind": "tool_call", "tool_id": TOOL, "args": {"ticket_id": "T"}})
    assert isinstance(outcome, ToolCallOutcome)
    same = {"outcome_kind": "tool_call", "tool_id": TOOL, "args": {"ticket_id": "T"}}
    assert action_key(outcome.model_dump(mode="json")) == action_key(same)
    assert action_key(same) != action_key({**same, "args": {"ticket_id": "U"}})
    step = OUTCOME_ADAPTER.validate_python({"outcome_kind": "step_approval", "description": "Tra ticket",
                                            "reason": "Ngoài giờ", "action": same})
    assert step.action.tool_id == TOOL


class FakeTools:
    def __init__(self, mode="ok"):
        self.mode, self.calls = mode, []

    def call_tool(self, request, *, run_id, agent_id, scope_ref, verify_manifest):
        self.calls.append((request.tool_id, verify_manifest))
        if self.mode == "drift":
            raise ToolDrift("tool_drift: inputSchema khác bản đã pin")
        if self.mode == "denied":
            return ToolCallResult(tool_id=request.tool_id, call_id="c" * 32, status="denied")
        return ToolCallResult(tool_id=request.tool_id, call_id=f"{len(self.calls):032x}", status="ok")


def run_specialist(tools, rules):
    model = ScriptedModelPort(ModelScript.model_validate({"rules": rules}), registry=None)
    graph = build_agent_graph(model=model, checkpointer=InMemorySaver(), tools=tools)
    config = thread_config("run-t")
    graph.invoke({"run_id": "run-t", "agent_id": AGENT, "objective": "Tra ticket TCK-1001", "scope_ref": "s"}, config)
    return graph.get_state(config)


CALL_TWICE = [
    {"agent": AGENT, "unless": ["tool_results"], "outcome": {"outcome_kind": "tool_call", "tool_id": TOOL,
                                                            "args": {"ticket_id": "TCK-1001"}}},
    {"agent": AGENT, "outcome": {"outcome_kind": "final", "summary": "Nguồn: $tool_source_ids"}},
]


def test_specialist_graph_runs_tool_call_and_verifies_drift_once_per_run():
    class TwoCalls:
        contexts = []

        def decide(self, context):
            type(self).contexts.append(context)
            if len(context.tool_results) < 2:
                return ToolCallOutcome(tool_id=TOOL, args={"ticket_id": f"TCK-100{len(context.tool_results) + 1}"})
            return FinalOutcome(summary="xong")

    tools = FakeTools()
    graph = build_agent_graph(model=TwoCalls(), checkpointer=InMemorySaver(), tools=tools)
    config = thread_config("run-two")
    graph.invoke({"run_id": "run-two", "agent_id": AGENT, "objective": "Tra ticket", "scope_ref": "s"}, config)
    state = graph.get_state(config).values
    assert state["status"] == "succeeded"
    # Drift chỉ kiểm ở lần gọi đầu của run; kết quả tool vào context lượt sau.
    assert tools.calls == [(TOOL, True), (TOOL, False)]
    assert state["tool_manifest_verified"] == [TOOL] and len(state["tool_results"]) == 2
    assert len(TwoCalls.contexts[-1].tool_results) == 2


def test_specialist_graph_denied_waits_access_and_drift_fails_run():
    denied = run_specialist(FakeTools("denied"), CALL_TWICE)
    (interrupt,) = denied.interrupts
    assert interrupt.value["wait_reason"] == "access" and not denied.values.get("tool_results")
    drift = run_specialist(FakeTools("drift"), CALL_TWICE)
    assert drift.values["status"] == "failed" and drift.values["failure"]["code"] == "tool_drift"
    # Không bind tool connector: lời gọi bị trả lại model sửa một lần, vẫn gọi → lượt cuối không tool (AB-14, AB-21).
    no_port = run_specialist(None, CALL_TWICE)
    assert no_port.values["status"] == "succeeded" and not no_port.values.get("failure")
    assert no_port.values["partial"]["reason"] == "model_output_invalid"


def test_scripted_placeholder_cites_tool_sources():
    result = ToolCallResult.model_validate({
        "tool_id": TOOL, "call_id": "b" * 32, "status": "ok", "evidence": [{
            "evidence_id": "e", "passage_locator": "tool_result", "excerpt": "x", "retrieved_at": "2026-09-26T00:00:00Z",
            "source_ref": {"source_id": mcp_source_id(TOOL, "b" * 32), "connection_ref": "mcp:t", "provider": "mcp",
                           "locator": "mcp://t/b", "source_version": "v", "content_hash": "h", "citation_ref": "c",
                           "synthetic": False, "access_ref": f"tool:{TOOL}"}}]})
    context = ModelContext(run_id="r", agent_id="triage-lead", phase="synthesize", objective="Tra ticket TCK-1001",
                           scope_ref="s", child_results={"a": ChildResult(
                               assignment_id="a", delegation_key="k", child_run_id="c", agent_id=AGENT,
                               status="succeeded", tool_results=[result])})
    model = ScriptedModelPort(ModelScript.model_validate({"rules": [{"agent": "triage-lead", "objective_contains": "Ticket",
        "outcome": {"outcome_kind": "final", "summary": "s", "report": {"observations": [
            {"statement": "Ticket đang mở", "claim_type": "observation", "source_refs": "$tool_source_ids"}]}}}]}), None)
    assert model.decide(context).outcome_kind == "failure"  # objective_contains phân biệt hoa thường
    model = ScriptedModelPort(ModelScript.model_validate({"rules": [{"agent": "triage-lead", "objective_contains": "TCK",
        "outcome": {"outcome_kind": "final", "summary": "s", "report": {"observations": [
            {"statement": "Ticket đang mở", "claim_type": "observation", "source_refs": "$tool_source_ids"}]}}}]}), None)
    outcome = model.decide(context)
    assert isinstance(outcome, FinalOutcome)
    assert outcome.report.observations[0].source_refs == [mcp_source_id(TOOL, "b" * 32)]


def test_fixture_port_is_loopback_only():
    server = servicedesk_server.start_in_thread()
    try:
        assert server.origin.startswith("http://127.0.0.1:")
        with socket.create_connection(("127.0.0.1", server.port), timeout=2):
            pass
    finally:
        server.stop()

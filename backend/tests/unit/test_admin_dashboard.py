"""Dashboard quản trị chỉ đọc (Spec 013): quyền `admin.view`, tracing, diff Template, kiểm tra connector.

Không cần database. Template mẫu và people file local là dữ liệu tổng hợp; kiểm tra connector chạy với
fixture MCP server loopback của phiên test (`tests/conftest.py`).
"""

import os
from datetime import UTC, datetime

import pytest

from domain.canonical import content_digest
from governance.auth.actions import ACTION_REGISTRY, Action, ActionKind, ResourceType
from governance.auth.context import ExecutionContext, ResourceRef
from governance.auth.decision import Authorization
from governance.auth.evaluator import PolicyEvaluator
from integrations.mcp_client import list_tools
from integrations.mcp_probe import ConnectorProbe, ProbeResult
from runtime_config import (
    ConfigurationError, apply_tracing_policy, trace_url, trace_url_template, tracing_enabled,
)
from task_services.admin import _drift, approval_kind, diff_fields, template_files
from template.connectors import McpParams
from template.loader import template_digest
from tests.template_fixtures import load_template_dir
from template.model import ToolManifest
from template.policy import DERIVATION_VERSION, Member, build_template_policy
from template.people import bind_people, load_people_file
from tests.mcp_support import use_directory
from tests.unit.test_template_loader import PEOPLE, TEMPLATES, copy_sample, edit, errors

ORG, ORG_B = "org-sample", "org-sample-b"


class _NoScopes:
    def resolve_scope(self, org_id, scope_ref):
        return None


def _evaluator(name, directory=None):
    template = load_template_dir(directory or TEMPLATES / name)
    profiles = bind_people(load_people_file(PEOPLE), template)
    members = [Member(p.principal_id, p.kind, p.role_ids, p.supervisor_principal_id) for p in profiles]
    policy = build_template_policy(template, template_digest=template_digest(template), members=members)
    return PolicyEvaluator(policy, _NoScopes())


def _admin_view(evaluator, user, org, resource_org=None):
    context = ExecutionContext(context_id="ctx", org_id=org, initiator_user_id=user)
    resource = ResourceRef(org_id=org, resource_type=ResourceType.ADMIN, resource_id=resource_org or org)
    return evaluator.authorize(context, Action.ADMIN_VIEW, resource).authorization


# --- Quyền ---


def test_admin_view_is_a_read_action_on_admin_resource():
    spec = ACTION_REGISTRY[Action.ADMIN_VIEW]
    assert (spec.resource_type, spec.kind) == (ResourceType.ADMIN, ActionKind.READ)
    # 14: org:<org_id> nhận template.propose (Spec 058); 15: người giám sát không tự có agent.configure (§12);
    # 16: tên built-in theo Spec 063; 17: org:<org_id> nhận ticket.create / ticket.manage (Spec 065);
    # 18: grant tool của con người lọc theo policy role trên connector (Spec 069); 19: `artifact_render` (Spec 084);
    # 20: `space.manage` trên org:<org_id> (Spec 087 §6).
    assert DERIVATION_VERSION == 20


# `user-sample-director` (area-director) có `admin.view` để gửi yêu cầu sửa Template (Spec 058).
@pytest.mark.parametrize(("name", "org", "admin", "others"), [
    ("_sample", ORG, "user-sample-admin", ["user-sample-manager", "user-sample-no-role"]),
    ("_sample_b", ORG_B, "user-b-admin", ["user-b-desk-head", "user-b-ops-lead", "user-b-no-role"]),
])
def test_admin_view_only_on_own_org_for_declared_roles(name, org, admin, others):
    evaluator = _evaluator(name)
    assert _admin_view(evaluator, admin, org) is Authorization.ALLOW
    for user in others:
        assert _admin_view(evaluator, user, org) is Authorization.DENY
    # Grant chỉ trên org của chính Template; resource org khác không khớp (fail closed).
    assert _admin_view(evaluator, admin, org, resource_org="org-khac") is Authorization.DENY


def _only_admin_permissions(tmp_path, name, permissions):
    """Bản sao Template mẫu, role org-admin chỉ giữ các quyền đưa vào (org-admin mẫu có toàn quyền để kiểm thử)."""
    directory = copy_sample(tmp_path, name)

    def keep(data):
        for role in data["roles"]:
            if role["role_id"] == "org-admin":
                role["permissions"] = [p for p in role["permissions"] if p["action"] in permissions]

    def drop_reader(data):
        for corpus in data["corpora"]:
            corpus["readers"] = [r for r in corpus.get("readers", []) if r != "org-admin"]
    edit(directory / "roles.yaml", keep)
    edit(directory / "corpora.yaml", drop_reader)
    return directory


def test_admin_view_does_not_grant_content_reads(tmp_path):
    evaluator = _evaluator("_sample", _only_admin_permissions(tmp_path, "_sample", {"admin.view"}))
    context = ExecutionContext(context_id="ctx", org_id=ORG, initiator_user_id="user-sample-admin")
    for action, resource_type, resource_id in (
        (Action.AGENT_READ, ResourceType.AGENT, "sample-orchestrator"),
        (Action.SOURCE_READ, ResourceType.SOURCE, "metrics_query"),
        (Action.TASK_READ, ResourceType.TASK, "user-sample-reviewer-1"),
    ):
        resource = ResourceRef(org_id=ORG, resource_type=resource_type, resource_id=resource_id)
        assert evaluator.authorize(context, action, resource).authorization is Authorization.DENY


@pytest.mark.parametrize(("resource", "expected"), [
    ("org:org-khac", "roles.yaml: roles[3].permissions[0].resource: định nghĩa không khai org cụ thể; dùng org:self"),
    ("self", "roles.yaml: roles[3].permissions[0].resource: action admin.view cần resource org:self"),
    ("agent:sample-orchestrator", "roles.yaml: roles[3].permissions[0].resource: action admin.view không áp dụng cho resource agent:"),
])
def test_admin_view_resource_is_validated(tmp_path, resource, expected):
    directory = copy_sample(tmp_path, "_sample")
    edit(directory / "roles.yaml", lambda d: d["roles"][3]["permissions"][0].update(resource=resource))
    assert expected in errors(directory)


def test_org_prefix_only_for_admin_view(tmp_path):
    directory = copy_sample(tmp_path, "_sample")
    added = []

    def append(data):
        added.append(len(data["roles"][3]["permissions"]))
        data["roles"][3]["permissions"].append({"action": "agent.read", "resource": "org:self"})
    edit(directory / "roles.yaml", append)
    assert (f"roles.yaml: roles[3].permissions[{added[0]}].resource: action agent.read không áp dụng cho resource org:"
            in errors(directory))


# --- Tracing (Spec 013 §4) ---


def test_tracing_disabled_by_default_and_true_needs_poc_env_and_key(monkeypatch):
    monkeypatch.delenv("CAI_TRACING_ENABLED", raising=False)
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    assert tracing_enabled() is False
    for value in ("false", "0", "FALSE"):
        monkeypatch.setenv("CAI_TRACING_ENABLED", value)
        assert tracing_enabled() is False
    # Spec 038: `true` nhận ở local/test/demo (cần LANGSMITH_API_KEY khi khởi động); production từ chối.
    monkeypatch.setenv("CAI_TRACING_ENABLED", "true")
    assert tracing_enabled() is True
    with pytest.raises(ConfigurationError, match="LANGSMITH_API_KEY"):
        apply_tracing_policy()
    monkeypatch.setenv("CAI_ENV", "production")
    with pytest.raises(ConfigurationError, match="production"):
        tracing_enabled()
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_TRACING_ENABLED", "co")
    with pytest.raises(ConfigurationError, match="true hoặc false"):
        tracing_enabled()


def test_trace_url_template(monkeypatch):
    monkeypatch.delenv("CAI_TRACE_URL_TEMPLATE", raising=False)
    assert trace_url_template() is None and trace_url("run_1") is None
    monkeypatch.setenv("CAI_TRACE_URL_TEMPLATE", "https://trace.example.test/o/x/r/{trace_id}")
    assert trace_url("run_1") == "https://trace.example.test/o/x/r/run_1"
    assert trace_url("run 1/x") == "https://trace.example.test/o/x/r/run%201%2Fx"
    for invalid in ("https://trace.example.test/khong-co-cho-trace", "javascript:alert({trace_id})", "{trace_id}"):
        monkeypatch.setenv("CAI_TRACE_URL_TEMPLATE", invalid)
        with pytest.raises(ConfigurationError) as exc:
            trace_url_template()
        assert "example" not in str(exc.value) and "javascript" not in str(exc.value)


def test_apply_tracing_policy_turns_off_langchain_auto_tracing(monkeypatch):
    for name in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2"):
        monkeypatch.setenv(name, "true")
    monkeypatch.delenv("CAI_TRACING_ENABLED", raising=False)
    apply_tracing_policy()
    assert os.environ["LANGSMITH_TRACING"] == "false" and os.environ["LANGCHAIN_TRACING_V2"] == "false"
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    monkeypatch.setenv("CAI_TRACING_ENABLED", "true")
    with pytest.raises(ConfigurationError):
        apply_tracing_policy()


@pytest.mark.parametrize("environment,key", [("test", None), ("production", "lsv2_pt_fixture_key_value")])
def test_create_app_refuses_unsupported_tracing(monkeypatch, environment, key):
    from api.main import create_app

    monkeypatch.setenv("CAI_ENV", environment)
    monkeypatch.setenv("CAI_TRACING_ENABLED", "true")
    if key is None:
        monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    else:
        monkeypatch.setenv("LANGSMITH_API_KEY", key)
    with pytest.raises(ConfigurationError):
        create_app()


# --- Diff Template ---


def test_diff_by_file_and_field_keyed_by_item_id_without_values():
    template = load_template_dir(TEMPLATES / "_sample")
    roles = template.roles[1:]  # bỏ role đầu: phần tử sau không bị coi là "đổi vị trí"
    agents = tuple(agent.model_copy(update={"instructions": "Chỉ dẫn mới (tổng hợp)"})
                   if agent.member_id == "stock-analyst" else agent for agent in template.agents)
    edited = template.model_copy(update={"roles": roles, "agents": agents,
                                         "files": {**template.files, "fixtures/them.json": "{}"}})
    before, after = template_files(template), template_files(edited)
    assert before.keys() - after.keys() == set() and after.keys() - before.keys() == {"fixtures/them.json"}
    role_changes = diff_fields(before["roles.yaml"], after["roles.yaml"])
    removed_role = template.roles[0].role_id
    assert role_changes and all(change["path"].startswith(f"roles[{removed_role}]") for change in role_changes)
    assert {change["change"] for change in role_changes} == {"removed"}
    assert diff_fields(before["agents/stock-analyst.yaml"], after["agents/stock-analyst.yaml"]) == [
        {"path": "instructions", "change": "changed"}]
    assert "Chỉ dẫn mới" not in repr(diff_fields(before["agents/stock-analyst.yaml"], after["agents/stock-analyst.yaml"]))


def test_approval_kind_mapping():
    assert approval_kind("step.approval") == "step"
    assert approval_kind("assignment.human_task") == "assignment"
    assert approval_kind("assign_task") == "effect"


# --- Kết nối: drift + probe ---


MANIFEST = ToolManifest(tool_id="ticket_lookup", connector="mcp", server_origin="http://127.0.0.1:1",
                        remote_tool="lookup_ticket", input_schema={"type": "object"},
                        input_schema_digest="sha256:chua-tinh", annotations={})
PARAMS = McpParams(server_ref="env:MCP_SERVICEDESK_URL", remote_tool="lookup_ticket", risk_tier="R")


def _result(origin="http://127.0.0.1:1", tools=None):
    return ProbeResult(origin=origin, reachability="reachable" if tools is not None else "unreachable",
                       error_code=None, latency_ms=1, checked_at=datetime.now(UTC), tools=tools)


def test_drift_rules_match_gate():
    schema = {"type": "object", "properties": {"ticket_id": {"type": "string"}}}
    manifest = MANIFEST.model_copy(update={"input_schema": schema, "input_schema_digest": content_digest(schema)})
    assert _drift(None, PARAMS, _result(tools={})) == ("unknown", "not_pinned")
    assert _drift(manifest, PARAMS, _result(tools=None)) == ("unknown", None)
    assert _drift(manifest, PARAMS, _result(tools={"lookup_ticket": (schema, {})})) == ("in_sync", None)
    assert _drift(manifest, PARAMS, _result(origin="http://127.0.0.1:2", tools={})) == ("drift", "origin_changed")
    assert _drift(manifest, PARAMS, _result(tools={})) == ("drift", "tool_missing")
    assert _drift(manifest, PARAMS, _result(tools={"lookup_ticket": ({"type": "object"}, {})})) == ("drift", "schema_changed")
    assert _drift(manifest, PARAMS, _result(tools={"lookup_ticket": (schema, {"destructiveHint": True})})) == (
        "drift", "destructive_hint")


def test_probe_reachable_via_fixture_and_cached(mcp_fixture_server):
    calls = []
    now = [0.0]

    def lister(target, settings):
        calls.append(settings.timeout_seconds)
        return list_tools(target, settings)

    probe = ConnectorProbe(lister=lister, clock=lambda: now[0])
    first = probe.check(ORG_B, PARAMS)
    assert (first.reachability, first.origin, first.cached) == ("reachable", mcp_fixture_server.origin, False)
    assert "lookup_ticket" in first.tools and calls == [5.0]
    now[0] = 10.0
    assert probe.check(ORG_B, PARAMS).cached is True and len(calls) == 1
    now[0] = 31.0
    assert probe.check(ORG_B, PARAMS).cached is False and len(calls) == 2


def test_probe_statuses_for_egress_guard(monkeypatch, tmp_path, mcp_fixture_server):
    use_directory(monkeypatch, tmp_path, {})
    result = ConnectorProbe().check(ORG_B, PARAMS)
    assert (result.reachability, result.error_code) == ("blocked", "not_allowed")
    monkeypatch.delenv("MCP_SERVICEDESK_URL")
    result = ConnectorProbe().check(ORG_B, PARAMS)
    assert (result.reachability, result.error_code) == ("misconfigured", "config_error")
    # Môi trường không phải local/test: http bị chặn trước khi kết nối (egress guard của Spec 012).
    monkeypatch.setenv("MCP_SERVICEDESK_URL", mcp_fixture_server.url)
    use_directory(monkeypatch, tmp_path, {"servicedesk": mcp_fixture_server.url})
    production = ConnectorProbe(environment="production", lister=lambda *_: pytest.fail("không được kết nối"))
    blocked = production.check(ORG_B, PARAMS)
    assert (blocked.reachability, blocked.error_code) == ("blocked", "not_allowed")

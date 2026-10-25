"""Spec 069 — policy của role trên từng connector: đơn vị, validate, lọc grant tool của con người, mã từ chối."""

import shutil
from pathlib import Path

import pytest
import yaml

import servicedesk_server
from governance.auth.context import ExecutionContext, ResourceRef
from governance.auth.decision import ReasonCode
from governance.auth.evaluator import PolicyEvaluator
from governance.auth.policy import ResourceType
from template.connector_units import (
    effective_level, permits, required_level, template_units, unit_label, unit_of, unit_order,
)
from template.errors import TemplateError
from tests.template_fixtures import load_template_dir
from template.model import Role, Template
from template.policy import Member, build_template_policy
from tests.mcp_support import use_directory
from tests.template_fixtures import FIXTURE_TEMPLATES

SAMPLE_B = FIXTURE_TEMPLATES / "_sample_b"
ORG = "org-sample-b"
HEAD, LEAD, AGENT = "user-b-desk-head", "user-b-ops-lead", "kb-researcher"
READ_TOOL, WRITE_TOOL = "ticket_lookup", "update_desk_ticket"
READ_UNIT, WRITE_UNIT = "env:MCP_SERVICEDESK_URL", "directory:servicedesk"


# --- Đơn vị connector (thuần) ---


@pytest.mark.parametrize(("tool_id", "params", "unit"), [
    ("calendar_create_event", {"server_ref": "directory:google-personal"}, "google:calendar"),
    ("personal_drive_read", {"server_ref": "directory:google-personal"}, "google:drive"),
    ("my_events", {"server_ref": "directory:google-personal", "remote_tool": "personal_calendar_list_events"}, "google:calendar"),
    ("docs_read", {"server_ref": "env:SOME_URL"}, "google:docs"),
    ("classroom_list", {"server_ref": "directory:google-workspace"}, "google:classroom"),
    ("fleet_get_readiness", {"server_ref": "directory:fleet-db"}, "directory:fleet-db"),
    # Google marketing (Spec 134): mỗi mục danh mục là một dịch vụ Google, kể cả mục không có chữ "google" trong id.
    ("google_ads_update_budget", {"server_ref": "directory:google-ads"}, "google:ads"),
    ("google_analytics_report", {"server_ref": "directory:google-analytics"}, "google:analytics"),
    ("youtube_upload_video", {"server_ref": "directory:youtube"}, "google:youtube"),
    ("search_console_inspect_url", {"server_ref": "directory:search-console"}, "google:searchconsole"),
])
def test_unit_of_groups_google_by_service_and_others_by_server(tool_id, params, unit):
    assert unit_of(tool_id, params) == unit


def test_unit_label_and_order():
    units = ["directory:fleet-db", "google:classroom", "google:gmail", "google:drive"]
    assert sorted(units, key=unit_order) == ["google:drive", "google:gmail", "google:classroom", "directory:fleet-db"]
    assert [unit_label(u) for u in ["google:drive", "google:classroom", "directory:fleet-db"]] == [
        "Google Drive", "Google Classroom", "fleet-db"]
    assert [unit_label(u) for u in ["google:ads", "google:youtube", "google:searchconsole"]] == [
        "Google Ads", "YouTube", "Google Search Console"]


def test_effective_level_is_union_and_unset_means_unlimited():
    assert effective_level([{"u": "none"}, {}], "u") is None  # một role chưa khai → không giới hạn
    assert effective_level([{"u": "read"}, {"u": "write"}], "u") == "write"
    assert effective_level([{"u": "none"}, {"u": "read"}], "u") == "read"
    assert effective_level([], "u") is None
    assert permits(None, "write") and permits("write", "read") and not permits("read", "write")
    assert not permits("none", "read")
    assert required_level({"risk_tier": "RX"}) == "read" and required_level({"risk_tier": "X"}) == "write"


# --- Template _sample_b (fixture MCP server) ---


@pytest.fixture(scope="module")
def writer():
    server = servicedesk_server.start_in_thread()
    yield server
    server.stop()


@pytest.fixture
def sample(writer, mcp_fixture_server, monkeypatch, tmp_path) -> Template:
    use_directory(monkeypatch, tmp_path, {"servicedesk": writer.url, "session-desk": mcp_fixture_server.url})
    return load_template_dir(SAMPLE_B)


def with_connectors(template: Template, **levels: dict[str, str]) -> Template:
    roles = tuple(role.model_copy(update={"connectors": levels.get(role.role_id.replace("-", "_"), {})})
                  for role in template.roles)
    return template.model_copy(update={"roles": roles})


MEMBERS = [Member(HEAD, "user", ("desk-manager",)), Member(LEAD, "user", ("ops-lead",)), Member(AGENT, "agent")]


def grants_of(policy, principal: str) -> set[tuple[str, str]]:
    return {(g.action.value, g.resource_id) for g in policy.grants if g.principal_id == principal}


def test_sample_b_units(sample):
    assert set(template_units(sample.tools)) == {READ_UNIT, WRITE_UNIT}


def test_no_policy_keeps_grants_unchanged(sample):
    """AC 1: Template không khai `connectors` cho ra đúng tập grant như trước; serialize không có trường mới."""
    policy = build_template_policy(sample, template_digest="d", members=MEMBERS)
    assert ("tool.execute", READ_TOOL) in grants_of(policy, HEAD)
    assert ("tool.execute", WRITE_TOOL) in grants_of(policy, HEAD)
    assert policy.withheld == frozenset()
    assert all("connectors" not in role.model_dump() for role in sample.roles)


def test_read_level_withholds_write_tool_only(sample):
    """AC 2: `read` → tool đọc vẫn dùng được, tool ghi (qua effect) bị giữ lại; grant của agent không đổi."""
    before = build_template_policy(sample, template_digest="d", members=MEMBERS)
    policy = build_template_policy(with_connectors(sample, desk_manager={WRITE_UNIT: "read"}),
                                   template_digest="d", members=MEMBERS)
    head = grants_of(policy, HEAD)
    assert ("tool.execute", READ_TOOL) in head
    assert ("tool.execute", WRITE_TOOL) not in head and ("source.read", WRITE_TOOL) not in head
    assert policy.withholds(HEAD, "tool.execute", WRITE_TOOL)
    assert grants_of(policy, AGENT) == grants_of(before, AGENT)  # AC 5


def test_none_level_blocks_read_tool(sample):
    """AC 3: `none` chặn cả tool đọc của đơn vị."""
    policy = build_template_policy(with_connectors(sample, desk_manager={READ_UNIT: "none"}),
                                   template_digest="d", members=MEMBERS)
    assert ("tool.execute", READ_TOOL) not in grants_of(policy, HEAD)
    assert ("tool.execute", WRITE_TOOL) in grants_of(policy, HEAD)


def test_multiple_roles_take_union(sample):
    """AC 4: role chặn + role chưa khai → không chặn; `read` + `write` → `write`."""
    members = [Member(HEAD, "user", ("desk-manager", "ops-lead")), Member(AGENT, "agent")]
    unset = with_connectors(sample, desk_manager={WRITE_UNIT: "none"})
    assert ("tool.execute", WRITE_TOOL) in grants_of(build_template_policy(unset, template_digest="d", members=members), HEAD)
    both = with_connectors(sample, desk_manager={WRITE_UNIT: "read"}, ops_lead={WRITE_UNIT: "write"})
    assert ("tool.execute", WRITE_TOOL) in grants_of(build_template_policy(both, template_digest="d", members=members), HEAD)


def test_withheld_grant_denies_with_role_connector_reason(sample):
    """D4: requester thiếu grant vì policy role → `role_connector_denied`; thiếu vì lý do khác giữ mã cũ."""
    policy = build_template_policy(with_connectors(sample, desk_manager={WRITE_UNIT: "read"}),
                                   template_digest="d", members=MEMBERS)
    evaluator = PolicyEvaluator(policy, scopes=None)  # đường viewer không đọc scope

    def decide(user: str) -> ReasonCode:
        context = ExecutionContext(context_id="ctx", org_id=ORG, initiator_user_id=user)
        return evaluator.authorize(context, "tool.execute", ResourceRef(
            org_id=ORG, resource_type=ResourceType.TOOL, resource_id=WRITE_TOOL)).reason_code

    assert decide(HEAD) is ReasonCode.ROLE_CONNECTOR_DENIED
    assert decide(LEAD) is ReasonCode.VIEWER_DENIED  # ops-lead không có agent.execute


# --- Validate (AC 7) ---


def variant(tmp_path: Path, change) -> Path:
    target = tmp_path / "tpl"
    shutil.copytree(SAMPLE_B, target)
    path = target / "roles.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(data["roles"][0])
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return target


def test_validator_rejects_unknown_unit_and_bad_level(sample, tmp_path):
    with pytest.raises(TemplateError) as caught:
        load_template_dir(variant(tmp_path, lambda role: role.update(connectors={"google:gmail": "read"})))
    assert any("google:gmail" in str(issue) and "không phải đơn vị connector" in str(issue) for issue in caught.value.issues)
    shutil.rmtree(tmp_path / "tpl")
    with pytest.raises(TemplateError):
        load_template_dir(variant(tmp_path, lambda role: role.update(connectors={WRITE_UNIT: "admin"})))


def test_valid_policy_loads_and_round_trips(sample, tmp_path):
    loaded = load_template_dir(variant(tmp_path, lambda role: role.update(connectors={WRITE_UNIT: "read"})))
    role = next(r for r in loaded.roles if r.role_id == "desk-manager")
    assert role.connectors == {WRITE_UNIT: "read"}
    assert Role.model_validate(role.model_dump()).connectors == {WRITE_UNIT: "read"}

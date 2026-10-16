"""Gate `tool.execute` cho binding `account: user` (Spec 032): subject = initiator do resolver cung cấp.

Binding user thiếu resolver/subject → fail closed `subject_missing` (không gọi server, không fallback org);
resolver có subject → header `X-Cai-Subject-Id` đi trong request và vào audit. Kèm validator danh mục
`user_oauth` và header của `resolve_server`.
"""

from pathlib import Path

import pytest

from harness.runtime.types import ToolCallOutcome
from integrations.mcp_client import McpSettings, resolve_server
from integrations.mcp_gateway import McpToolGateway, ToolCallAudit
from template.connectors import McpParams
from tests.template_fixtures import load_template_dir
from template.model import Template
from tests.mcp_support import GOOGLE_TOKEN_ENV, use_directory
from tests.template_fixtures import FIXTURE_TEMPLATES

TOOL = "ticket_lookup"
AGENT = "kb-researcher"
SETTINGS = McpSettings(timeout_seconds=5, max_response_bytes=1_000_000, max_output_chars=8000)
REPO = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def sample() -> Template:
    return load_template_dir(FIXTURE_TEMPLATES / "_sample_b")


class Audit:
    def __init__(self) -> None:
        self.records: list[ToolCallAudit] = []

    def __call__(self, record: ToolCallAudit) -> None:
        self.records.append(record)


def user_template(template: Template) -> Template:
    """Bản sao Template với binding tool khai `account: user` (Spec 032)."""
    tools = []
    for binding in template.tools:
        dump = binding.model_dump()
        if binding.tool_id == TOOL:
            dump["params"] = {**dump["params"], "account": "user"}
        tools.append(dump)
    return Template.model_validate(template.model_dump() | {"tools": tools})


def make_gateway(template: Template, subject_of=None, *, allow: bool = True):
    audit = Audit()
    gateway = McpToolGateway(template, permits=lambda scope, action, rtype, rid: allow, audit=audit,
                             settings=SETTINGS, environment="test", subject_of=subject_of)
    return gateway, audit


def call(gateway):
    return gateway.call_tool(ToolCallOutcome(tool_id=TOOL, args={"ticket_id": "TCK-1001"}),
                             run_id="run-1", agent_id=AGENT, scope_ref="scope-1", verify_manifest=False)


def test_binding_user_without_resolver_fails_closed(sample, mcp_fixture_server):
    gateway, audit = make_gateway(user_template(sample), subject_of=None)
    before = len(mcp_fixture_server.requests)
    result = call(gateway)
    assert result.status == "error" and result.error.code == "subject_missing"
    assert len(mcp_fixture_server.requests) == before  # không gọi server
    assert [(r.decision, r.result) for r in audit.records] == [("deny", "subject_missing")]


def test_binding_user_with_dead_resolver_fails_closed(sample, mcp_fixture_server):
    gateway, audit = make_gateway(user_template(sample), subject_of=lambda run_id: None)
    before = len(mcp_fixture_server.requests)
    result = call(gateway)
    assert result.status == "error" and result.error.code == "subject_missing"
    assert len(mcp_fixture_server.requests) == before
    assert [(r.decision, r.result) for r in audit.records] == [("deny", "subject_missing")]


def test_binding_user_with_resolver_sends_subject_and_audits(sample, mcp_fixture_server):
    gateway, audit = make_gateway(user_template(sample),
                                  subject_of=lambda run_id: "user-abc" if run_id == "run-1" else None)
    result = call(gateway)
    assert result.status == "ok"
    (record,) = audit.records
    assert record.subject_id == "user-abc"


def test_org_binding_ignores_resolver(sample, mcp_fixture_server):
    gateway, audit = make_gateway(sample, subject_of=lambda run_id: "user-abc")
    result = call(gateway)
    assert result.status == "ok"
    (record,) = audit.records
    assert record.subject_id is None  # họ org không có subject


def test_resolve_server_sets_subject_header():
    params = McpParams(server_ref="directory:google-workspace", remote_tool="drive_read", risk_tier="RX",
                       auth_ref=f"env:{GOOGLE_TOKEN_ENV}")
    target = resolve_server(params, environment="test", org_id="org-x", subject_id="user-abc")
    assert target.headers["X-Cai-Subject-Id"] == "user-abc"
    without = resolve_server(params, environment="test", org_id="org-x")
    assert "X-Cai-Subject-Id" not in without.headers


def test_directory_user_oauth_entry(tmp_path, monkeypatch):
    from integrations.mcp_directory import load_directory

    use_directory(monkeypatch, tmp_path, {
        "google-workspace": "http://127.0.0.1:8766/mcp",
        "google-personal": "http://127.0.0.1:8766/mcp",
    }, **{"google-personal": {"auth_ref": "env:CAI_GOOGLE_MCP_SHARED_TOKEN", "user_oauth": True, "allow_write": True}})
    entry = load_directory().get("google-personal")
    assert entry is not None and entry.user_oauth is True and entry.org_oauth is False

    # user_oauth không có auth_ref → danh mục bị từ chối khi đọc.
    bad = use_directory(monkeypatch, tmp_path, {"bad": "http://127.0.0.1:8766/mcp"}, bad={"user_oauth": True})
    monkeypatch.setenv("CAI_MCP_DIRECTORY_FILE", str(bad))
    with pytest.raises(ValueError):
        load_directory()

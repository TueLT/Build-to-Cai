"""Gate `tool.execute` cho binding `account: user` (Spec 032): subject = initiator do resolver cung cấp.

Binding user thiếu resolver/subject → fail closed `subject_missing` (không gọi server, không fallback org);
resolver có subject → header `X-Cai-Subject-Id` đi trong request và vào audit. Kèm validator danh mục
`user_oauth` và header của `resolve_server`.
"""

from pathlib import Path

import pytest

from harness.runtime.types import ToolCallOutcome
from integrations.mcp_client import McpCallError, McpSettings, resolve_server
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


# --- Spec 164 §2: đồng ý của người đó cho agent dùng tài khoản riêng ---


class Consents:
    """Callback `consent_of` giả: ghi lại lời hỏi, trả `answer`."""

    def __init__(self, answer: bool) -> None:
        self.answer = answer
        self.asked: list[tuple[str, str, str, str]] = []

    def __call__(self, run_id: str, agent_id: str, connector_id: str, subject_id: str) -> bool:
        self.asked.append((run_id, agent_id, connector_id, subject_id))
        return self.answer


@pytest.fixture
def directory_user(monkeypatch, tmp_path, mcp_fixture_server, sample) -> Template:
    """Binding `account: user` trỏ mục danh mục `servicedesk` (connector có id, nên gateway hỏi đồng ý)."""
    use_directory(monkeypatch, tmp_path, {"servicedesk": mcp_fixture_server.url}, servicedesk={"risk_tier": "R"})
    tools = [binding.model_dump() for binding in user_template(sample).tools]
    for dump in tools:
        if dump["tool_id"] == TOOL:
            dump["params"] = {**dump["params"], "server_ref": "directory:servicedesk"}
    return Template.model_validate(sample.model_dump() | {"tools": tools})


def consent_gateway(template: Template, consents: Consents):
    audit = Audit()
    gateway = McpToolGateway(template, permits=lambda scope, action, rtype, rid: True, audit=audit, settings=SETTINGS,
                             environment="test", subject_of=lambda run_id: "user-abc", consent_of=consents)
    return gateway, audit


def test_missing_consent_blocks_before_server_and_asks_the_person(directory_user, mcp_fixture_server):
    consents = Consents(False)
    gateway, audit = consent_gateway(directory_user, consents)
    before = len(mcp_fixture_server.requests)
    result = call(gateway)
    assert result.status == "error" and result.error.code == "user_consent_required"
    assert len(mcp_fixture_server.requests) == before  # không gọi server
    assert consents.asked == [("run-1", AGENT, "servicedesk", "user-abc")]
    needed = result.connection_needed
    assert needed is not None and needed.reason == "consent" and needed.account == "user"
    assert needed.connector_id == "servicedesk" and needed.agent_id == AGENT and needed.agent_name
    assert result.limitations and [(r.decision, r.result) for r in audit.records] == [("deny", "user_consent_required")]


def test_consent_given_lets_the_call_through(directory_user):
    consents = Consents(True)
    gateway, audit = consent_gateway(directory_user, consents)
    result = call(gateway)
    assert result.error is None or result.error.code != "user_consent_required"
    assert consents.asked == [("run-1", AGENT, "servicedesk", "user-abc")]
    assert all(record.result != "user_consent_required" for record in audit.records)


def test_consent_is_not_asked_without_a_catalog_connector_or_for_org_bindings(sample):
    for template in (user_template(sample), sample):  # `env:` server (không có connector id), rồi binding của org
        consents = Consents(False)
        gateway, _ = consent_gateway(template, consents)
        result = call(gateway)
        assert result.status == "ok" and consents.asked == []


# --- Spec 175 §3: chế độ tài khoản của connector (Của từng người / Dùng chung) ---

WRITE_TOOL = "update_desk_ticket"


@pytest.fixture
def two_modes(monkeypatch, tmp_path, mcp_fixture_server, sample) -> Template:
    """Mục `servicedesk` có cả hai loại tài khoản (mặc định Cá nhân); binding tên thường, không `account: user`."""
    monkeypatch.setenv("SERVICEDESK_TOKEN", "t" * 32)
    use_directory(monkeypatch, tmp_path, {"servicedesk": mcp_fixture_server.url}, servicedesk={
        "risk_tier": "R", "auth_ref": "env:SERVICEDESK_TOKEN", "org_oauth": True, "user_oauth": True,
        "default_account_mode": "personal", "allow_write": True})
    tools = [binding.model_dump() for binding in sample.tools]
    for dump in tools:
        if dump["tool_id"] == TOOL:
            dump["params"] = {**dump["params"], "server_ref": "directory:servicedesk"}
    return Template.model_validate(sample.model_dump() | {"tools": tools})


@pytest.fixture
def sent_modes(monkeypatch):
    """`account_mode` gateway truyền cho `resolve_server` (thành header `X-Cai-Account-Mode`)."""
    from integrations import mcp_gateway

    seen: list[str | None] = []
    real = mcp_gateway.resolve_server

    def spy(*args, **kwargs):
        seen.append(kwargs.get("account_mode"))
        return real(*args, **kwargs)

    monkeypatch.setattr(mcp_gateway, "resolve_server", spy)
    return seen


def mode_gateway(template: Template, *, mode=None, subject="user-abc", consent=True):
    audit = Audit()
    gateway = McpToolGateway(template, permits=lambda scope, action, rtype, rid: True, audit=audit, settings=SETTINGS,
                             environment="test", subject_of=lambda run_id: subject, consent_of=Consents(consent),
                             mode_of=lambda connector_id: mode if connector_id == "servicedesk" else None)
    return gateway, audit


def test_resolve_server_sets_the_account_mode_header():
    params = McpParams(server_ref="directory:google-workspace", remote_tool="drive_read", risk_tier="RX",
                       auth_ref=f"env:{GOOGLE_TOKEN_ENV}")
    assert resolve_server(params, environment="test", account_mode="shared").headers["X-Cai-Account-Mode"] == "shared"
    assert "X-Cai-Account-Mode" not in resolve_server(params, environment="test").headers
    with pytest.raises(McpCallError):
        resolve_server(params, environment="test", account_mode="both")


def test_default_personal_mode_needs_the_initiator(two_modes, mcp_fixture_server, sent_modes):
    """Không có dòng chế độ → mặc định của danh mục (Cá nhân): như binding `account: user`, thiếu subject thì không gọi."""
    gateway, audit = mode_gateway(two_modes, mode=None, subject=None)
    before = len(mcp_fixture_server.requests)
    result = call(gateway)
    assert result.status == "error" and result.error.code == "subject_missing"
    assert len(mcp_fixture_server.requests) == before and sent_modes == []
    assert [(r.result, r.account_mode) for r in audit.records] == [("subject_missing", "personal")]


def test_personal_mode_sends_subject_and_mode(two_modes, sent_modes):
    gateway, audit = mode_gateway(two_modes, mode="personal")
    assert call(gateway).status == "ok"
    (record,) = audit.records
    assert (record.subject_id, record.account_mode) == ("user-abc", "personal") and sent_modes == ["personal"]


def test_personal_mode_asks_for_consent(two_modes, mcp_fixture_server):
    gateway, audit = mode_gateway(two_modes, mode="personal", consent=False)
    before = len(mcp_fixture_server.requests)
    result = call(gateway)
    assert result.error.code == "user_consent_required" and len(mcp_fixture_server.requests) == before
    assert result.connection_needed.account == "user"


def test_shared_mode_uses_the_org_account(two_modes, sent_modes):
    """Dùng chung: không subject, không hỏi đồng ý (như tool của org trước Spec 175)."""
    gateway, audit = mode_gateway(two_modes, mode="shared", subject=None, consent=False)
    assert call(gateway).status == "ok"
    (record,) = audit.records
    assert (record.subject_id, record.account_mode) == (None, "shared") and sent_modes == ["shared"]


def test_legacy_user_binding_stays_personal_whatever_the_org_chose(two_modes, sent_modes):
    tools = [binding.model_dump() for binding in user_template(two_modes).tools]
    gateway, audit = mode_gateway(Template.model_validate(two_modes.model_dump() | {"tools": tools}), mode="shared")
    assert call(gateway).status == "ok"
    assert [(r.subject_id, r.account_mode) for r in audit.records] == [("user-abc", "personal")]
    assert sent_modes == ["personal"]


def test_entry_without_accounts_has_no_mode(sample, sent_modes):
    gateway, audit = mode_gateway(sample, mode="shared")
    assert call(gateway).status == "ok"
    assert [r.account_mode for r in audit.records] == [None] and sent_modes == [None]
    assert gateway.tool_account_mode(TOOL) is None


def test_effect_proposed_in_another_mode_is_not_sent(two_modes, mcp_fixture_server):
    """Spec 175 §3.5: effect `kind: tool` ghi chế độ lúc đề xuất; admin đổi chế độ trước khi chạy → không gửi server."""
    gateway, audit = mode_gateway(two_modes, mode="personal")
    assert gateway.tool_account_mode(WRITE_TOOL) == "personal"
    before = len(mcp_fixture_server.requests)
    outcome = gateway.call_write_tool(WRITE_TOOL, {"ticket_id": "TCK-1002", "status": "closed"}, run_id="run-1",
                                      agent_id=AGENT, scope_ref="scope-1", effect_key="k-1", account_mode="shared")
    assert outcome.result.error.code == "account_mode_changed" and not outcome.dispatched
    assert len(mcp_fixture_server.requests) == before
    assert [(r.result, r.account_mode) for r in audit.records] == [("account_mode_changed", "personal")]

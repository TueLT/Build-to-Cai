"""Tool MCP qua gate `tool.execute` trên PostgreSQL + HTTP + runner thật (Spec 012 acceptance 2–4).

`_sample_b`: requester chat với triage-lead → cổng điều tra → giao kb-researcher → kb-researcher gọi
`ticket_lookup` (fixture MCP server thật trong repo) → triage-lead trả report cite evidence MCP.
Kiểm: audit `tool_call` bắt buộc (không nội dung, không credential), message mang citation MCP,
source viewer trả đúng đoạn kết quả đã lưu, requester mất `agent.execute` giữa run (quyền dùng tool sinh
từ đó, Spec 016 §4) thì run chờ quyền và server không bị gọi. Model scripted; dữ liệu tổng hợp.
"""

import uuid

import pytest
from sqlalchemy import select

from domain.canonical import content_digest
from domain.sources import parse_mcp_source_id
from harness.coordination import runner
from harness.runtime.types import (
    DelegateOutcome, DelegationRequest, FinalOutcome, Observation, Report, ToolCallOutcome,
)
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import audit_events, runs
from tests.template_fixtures import load_template_dir
from template.model import Template
from template.people import bind_people, load_people_file
from template.store import TemplateStore
from tests.template_fixtures import FIXTURE_TEMPLATES
from test_effect_routing import (  # noqa: F401  (fixture `api`)
    DESK_HEAD, KB_RESEARCHER, OPS_LEAD, ORG_B, PEOPLE, REPO, TRIAGE, answer_investigate_gate, api, seed_template,
    worker_for,
)
from tests.db_support import org_plan_first

TOOL = "ticket_lookup"
ARGS = {"ticket_id": "TCK-1001"}


@pytest.fixture(autouse=True)
def _legacy_plan_first(engine):
    """Test của luồng trước Spec 054 (cổng "có điều tra không?", kế hoạch chờ duyệt): org chạy `plan_first`."""
    with org_plan_first(engine, ORG_B):
        yield


class TicketModel:
    """triage-lead giao kb-researcher tra ticket; kb-researcher gọi tool MCP; triage-lead cite kết quả."""

    contexts: list = []

    def __init__(self, client, registry, **settings):
        pass

    def decide(self, c):
        type(self).contexts.append(c)
        if c.agent_id == TRIAGE and c.phase == "act":
            return DelegateOutcome(assignments=[DelegationRequest(
                delegation_key="ticket", target_agent_id=KB_RESEARCHER, allowed_scope_ref="ignored",
                objective="Tra ticket TCK-1001 (tổng hợp)")])
        if c.agent_id == KB_RESEARCHER:
            if not c.tool_results:
                return ToolCallOutcome(tool_id=TOOL, args=ARGS)
            return FinalOutcome(summary="Đã tra ticket qua MCP (tổng hợp).")
        sources = sorted(item.source_ref.source_id for child in c.child_results.values()
                         for result in child.tool_results if result.status == "ok" for item in result.evidence)
        return FinalOutcome(summary="Ticket TCK-1001 đang mở.", report=Report(observations=[Observation(
            statement="Ticket TCK-1001 đang mở, ưu tiên cao", claim_type="observation", source_refs=sources)],
            source_refs=sources))


def start(client, headers, text="Tra giúp ticket TCK-1001."):
    conversation = client.post("/api/v1/conversations", json={"target_agent_id": TRIAGE}, headers=headers(DESK_HEAD))
    assert conversation.status_code == 201, conversation.text
    conversation_id = conversation.json()["conversation_id"]
    posted = client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(DESK_HEAD),
                         json={"target_agent_id": TRIAGE, "text": text})
    assert posted.status_code == 202, posted.text
    return conversation_id


def tool_audit(engine, run_id=None):
    statement = select(audit_events).where(audit_events.c.event == "tool_call", audit_events.c.org_id == ORG_B)
    if run_id is not None:
        statement = statement.where(audit_events.c.run_id == run_id)
    with engine.connect() as conn:
        return conn.execute(statement.order_by(audit_events.c.created_at)).mappings().all()


def seed_without_requester_execute(engine):
    """Version mới của `_sample_b`: desk-manager mất `agent.execute` trên triage-lead và kb-researcher.

    Spec 016 §4: quyền dùng tool của requester sinh từ `agent.execute` trên agent bind tool (và agent giao
    việc cho nó); mất quyền đó giữa run thì gate `tool.execute` chặn (quyền đổi có hiệu lực ngay).
    """
    content = load_template_dir(FIXTURE_TEMPLATES / "_sample_b").model_dump(mode="json")
    role = next(role for role in content["roles"] if role["role_id"] == "desk-manager")
    role["permissions"] = [p for p in role["permissions"] if not (
        p["action"] == "agent.execute" and p["resource"] in {f"agent:{TRIAGE}", f"agent:{KB_RESEARCHER}"})]
    template = Template.model_validate(content)
    profiles = bind_people(load_people_file(PEOPLE), template)
    TemplateStore(engine).seed(template, profiles, created_by="test", force_new_version=True)


@pytest.fixture
def flow(api, engine, database_url, monkeypatch):
    client, headers = api
    seed_template(engine, "_sample_b", ORG_B)
    TicketModel.contexts = []
    monkeypatch.setattr(runner, "OpenAIModelPort", TicketModel)
    with postgres_checkpointer(database_url) as cp:
        yield client, headers, worker_for(engine, cp, ORG_B)
    seed_template(engine, "_sample_b", ORG_B)


def run_to_end(client, headers, worker):
    processed = worker.poll_once()
    assert processed.status == "waiting_human", processed
    return processed.run_id, answer_investigate_gate(client, headers, worker, DESK_HEAD, processed.run_id, "Có")


def test_mcp_tool_call_is_gated_audited_cited_and_viewable(flow, engine, mcp_fixture_server):
    client, headers, worker = flow
    conversation_id = start(client, headers)
    root_id, resumed = run_to_end(client, headers, worker)
    assert resumed.status == "succeeded", resumed

    act = next(c for c in TicketModel.contexts if c.agent_id == KB_RESEARCHER and not c.tool_results)
    # Tool definition cho model: manifest đã pin (inputSchema), chỉ tool được phép.
    assert [(t.tool_id, t.risk_tier, t.input_schema["required"]) for t in act.tools] == [(TOOL, "R", ["ticket_id"])]
    (child_id,) = client.get(f"/api/v1/runs/{root_id}", headers=headers(DESK_HEAD)).json()["child_refs"]

    (row,) = tool_audit(engine, child_id)
    assert (row["actor_id"], row["agent_id"], row["resource_type"], row["resource_id"]) == (DESK_HEAD, KB_RESEARCHER, "tool", TOOL)
    assert (row["decision"], row["reason_code"], row["connector"]) == ("allow", "ok", "mcp")
    assert row["target_origin"] == mcp_fixture_server.origin and row["duration_ms"] >= 0 and row["call_id"]
    assert row["payload_digest"] == content_digest(ARGS)
    assert "TCK-1001" not in str(dict(row))  # không ghi args/nội dung trả về
    with engine.connect() as conn:
        authorizations = conn.execute(select(audit_events.c.decision).where(
            audit_events.c.run_id == child_id, audit_events.c.event == "authorization:tool.execute")).scalars().all()
    assert "allow" in authorizations

    messages = client.get(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(DESK_HEAD)).json()["items"]
    cited = {message["run_id"]: [s for s in message["source_refs"] if s["provider"] == "mcp"] for message in messages}
    # Citation trên report của triage-lead mang evidence MCP (lineage từ kết quả con đã lưu).
    assert len(cited[root_id]) == 1
    source = cited[root_id][0]
    assert parse_mcp_source_id(source["source_id"]) == (TOOL, row["call_id"])
    viewer = client.get(f"/api/v1/sources/{source['source_id']}", params={"expected_hash": source["content_hash"]},
                        headers=headers(DESK_HEAD))
    assert viewer.status_code == 200, viewer.text
    view = viewer.json()
    # Message mang thêm phần hiển thị (sửa đổi Spec 050); SourceRef của viewer khớp phần nguồn.
    from domain.sources import evidence_refs
    assert view["kind"] == "tool" and "TCK-1001" in view["body"]
    assert evidence_refs([view["source_ref"]]) == evidence_refs([source]) and source["source_kind"] == "data"
    changed = client.get(f"/api/v1/sources/{source['source_id']}", params={"expected_hash": "0" * 64},
                         headers=headers(DESK_HEAD))
    assert changed.status_code == 409
    # Không có source.read trên nguồn tool → không xem được kết quả.
    assert client.get(f"/api/v1/sources/{source['source_id']}", params={"expected_hash": source["content_hash"]},
                      headers=headers(OPS_LEAD)).status_code == 403
    missing = f"mcp:{TOOL}:{uuid.uuid4().hex}"
    assert client.get(f"/api/v1/sources/{missing}", params={"expected_hash": "x"},
                      headers=headers(DESK_HEAD)).status_code == 404


def test_requester_without_agent_execute_cannot_use_tool(flow, engine, mcp_fixture_server):
    """Spec 016 §4 (acceptance 4): không còn grant tool theo role; quyền dùng tool đi theo `agent.execute`.

    desk-head vẫn dùng được `ticket_lookup` qua triage-lead (test trên) dù `roles.yaml` không khai grant tool.
    Khi desk-manager mất `agent.execute` trên triage-lead và kb-researcher: không mở được hội thoại với các agent
    đó, và không còn quyền đọc kết quả của tool (quyền sinh từ agent.execute), server không bị gọi.
    """
    client, headers, _ = flow
    assert not any(p.action.value == "tool.execute" for role in load_template_dir(FIXTURE_TEMPLATES / "_sample_b").roles
                   for p in role.permissions)
    seed_without_requester_execute(engine)
    before = len(mcp_fixture_server.requests)
    for agent in (TRIAGE, KB_RESEARCHER):
        denied = client.post("/api/v1/conversations", json={"target_agent_id": agent}, headers=headers(DESK_HEAD))
        assert denied.status_code == 403, denied.text
    # desk-orchestrator vẫn chạy được và giao triage-lead → kb-researcher: quyền dùng tool theo chuỗi delegate.
    assert client.post("/api/v1/conversations", json={"target_agent_id": "desk-orchestrator"},
                       headers=headers(DESK_HEAD)).status_code == 201
    source = f"mcp:{TOOL}:{uuid.uuid4().hex}"
    assert client.get(f"/api/v1/sources/{source}", params={"expected_hash": "x"},
                      headers=headers(OPS_LEAD)).status_code in {403, 404}
    assert len(mcp_fixture_server.requests) == before

"""Tool MCP qua gate `tool.execute` trên PostgreSQL + HTTP + runner thật (Spec 012 acceptance 2–4).

`_sample_b`: requester chat với triage-lead → cổng điều tra → giao kb-researcher → kb-researcher gọi
`ticket_lookup` (fixture MCP server thật trong repo) → triage-lead trả report cite evidence MCP.
Kiểm: audit `tool_call` bắt buộc (không nội dung, không credential), message mang citation MCP,
source viewer trả đúng đoạn kết quả đã lưu, requester thiếu grant thì run chờ quyền và server
không bị gọi. Model scripted; dữ liệu tổng hợp.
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
from template.loader import load_template_dir
from template.model import Template
from template.people import bind_people, load_people_file
from template.store import TemplateStore
from test_effect_routing import (  # noqa: F401  (fixture `api`)
    DESK_HEAD, KB_RESEARCHER, OPS_LEAD, ORG_B, PEOPLE, REPO, TRIAGE, answer_investigate_gate, api, seed_template,
    worker_for,
)

TOOL = "ticket_lookup"
ARGS = {"ticket_id": "TCK-1001"}


class TicketModel:
    """triage-lead giao kb-researcher tra ticket; kb-researcher gọi tool MCP; triage-lead cite kết quả."""

    contexts: list = []

    def __init__(self, client, registry, **settings):
        pass

    def decide(self, c):
        type(self).contexts.append(c)
        if c.agent_id == TRIAGE and c.phase == "plan":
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


def seed_without_requester_grant(engine):
    """Version mới của `_sample_b` bỏ grant `tool.execute` của desk-manager (agent vẫn có từ binding)."""
    content = load_template_dir(REPO / "templates" / "_sample_b").model_dump(mode="json")
    role = next(role for role in content["roles"] if role["role_id"] == "desk-manager")
    role["permissions"] = [p for p in role["permissions"] if p["action"] != "tool.execute"]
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
    assert view["kind"] == "tool" and "TCK-1001" in view["body"] and view["source_ref"] == source
    changed = client.get(f"/api/v1/sources/{source['source_id']}", params={"expected_hash": "0" * 64},
                         headers=headers(DESK_HEAD))
    assert changed.status_code == 409
    # Không có source.read trên nguồn tool → không xem được kết quả.
    assert client.get(f"/api/v1/sources/{source['source_id']}", params={"expected_hash": source["content_hash"]},
                      headers=headers(OPS_LEAD)).status_code == 403
    missing = f"mcp:{TOOL}:{uuid.uuid4().hex}"
    assert client.get(f"/api/v1/sources/{missing}", params={"expected_hash": "x"},
                      headers=headers(DESK_HEAD)).status_code == 404


def test_requester_without_tool_grant_waits_for_access_without_calling_server(flow, engine, mcp_fixture_server):
    client, headers, worker = flow
    seed_without_requester_grant(engine)
    start(client, headers)
    before = len(mcp_fixture_server.requests)
    root_id, resumed = run_to_end(client, headers, worker)
    assert resumed.status == "waiting_children", resumed
    (child_id,) = client.get(f"/api/v1/runs/{root_id}", headers=headers(DESK_HEAD)).json()["child_refs"]
    child = client.get(f"/api/v1/runs/{child_id}", headers=headers(DESK_HEAD)).json()
    assert (child["status"], child["wait_reason"]) == ("waiting_human", "access")
    act = next(c for c in TicketModel.contexts if c.agent_id == KB_RESEARCHER)
    assert act.tools == []  # model không thấy tool requester không được gọi
    assert [(r["decision"], r["reason_code"]) for r in tool_audit(engine, child_id)] == [("deny", "denied")]
    assert len(mcp_fixture_server.requests) == before
    with engine.connect() as conn:
        assert conn.execute(select(runs.c.status).where(runs.c.run_id == child_id)).scalar_one() == "waiting_human"

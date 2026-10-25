"""Tool MCP ghi qua effect trên PostgreSQL + HTTP + runner thật + fixture MCP server (Spec 022 acceptance 2–5, 7).

`_sample_b`: requester chat với kb-researcher → agent đề xuất effect `update_ticket_status` (tool ghi tier W) →
người duyệt thấy connector/tool/tier/đối số → platform gọi tool đúng một lần (idempotency key = effect_key trong
`_meta`) → receipt + audit `tool_call` + `effect.intent`/`effect.result` → agent nhận kết quả và trả lời. Từ chối /
hết hạn / drift / mất quyền → không gọi. Lỗi server → effect thất bại có cấu trúc, agent được báo. Timeout sau khi
gửi hoặc crash giữa lúc gọi → `effect_outcome_unconfirmed`, không gọi lại. Model scripted; dữ liệu tổng hợp.
"""

import os

import pytest
from sqlalchemy import func, select, update

import servicedesk_server
from harness.coordination import runner
from harness.coordination.graphs import effect_key_for
from harness.runtime.types import (
    EffectPayload, EffectRequest, FinalOutcome, HumanRequestOutcome, Proposal, ProposalDraft,
)
from integrations import mcp_gateway
from integrations.mcp_client import McpCallError
from persistence.checkpoint import postgres_checkpointer
from persistence.effect import PgEffectPort
from persistence.effect_gates import PolicyEffectGates
from persistence.schema import audit_events, effects, proposals, receipts, runs, turn_requests
from tests.template_fixtures import load_template_dir
from template.model import Template
from template.people import bind_people, load_people_file
from template.repository import policy_repository
from template.store import TemplateStore
from tests.template_fixtures import FIXTURE_TEMPLATES
from test_effect_routing import (  # noqa: F401  (fixture `api`)
    DESK_HEAD, KB_RESEARCHER, OPS_LEAD, ORG_B, PEOPLE, REPO, api, approve, seed_template, start_chat, worker_for,
)
from tests.mcp_support import DIRECTORY_FILE_ENV, use_directory

EFFECT, TOOL = "update_ticket_status", "update_desk_ticket"


class WriteModel:
    """kb-researcher đề xuất đổi trạng thái ticket (ticket lấy từ objective); có kết quả tool thì trả lời."""

    contexts: list = []

    def __init__(self, client, registry, **settings):
        pass

    def decide(self, c):
        type(self).contexts.append(c)
        if c.tool_results:
            result = c.tool_results[-1]
            detail = result.error.code if result.error else "ok"
            return FinalOutcome(summary=f"Kết quả đổi trạng thái ticket: {result.status} ({detail}).")
        ticket = "TCK-9999" if "TCK-9999" in c.objective else "TCK-1002"
        return HumanRequestOutcome(wait_reason="approval", proposal=ProposalDraft(
            action=EFFECT, recipient_ref=f"tool:{TOOL}", payload=EffectPayload(
                title=f"Đóng ticket {ticket}", summary="Ticket đã xử lý xong (tổng hợp).",
                fields={"ticket_id": ticket, "status": "closed"})))


@pytest.fixture
def flow(api, engine, database_url, monkeypatch, mcp_fixture_server):
    client, headers = api
    seed_template(engine, "_sample_b", ORG_B)
    WriteModel.contexts = []
    mcp_fixture_server.state.reset()
    monkeypatch.setattr(runner, "OpenAIModelPort", WriteModel)
    with engine.connect() as conn:
        before = conn.execute(select(func.coalesce(func.max(turn_requests.c.created_seq), 0))).scalar_one()
    with postgres_checkpointer(database_url) as cp:
        yield client, headers, worker_for(engine, cp, ORG_B)
    # Request `failed` của các test này (run unconfirmed/drift/hết hạn) chặn downgrade 0017 trong test_migrations
    # chạy sau cùng DB: đóng lại thành `cancelled` (chỉ request tạo trong test này).
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.created_seq > before,
                                                 turn_requests.c.status == "failed").values(status="cancelled"))
    mcp_fixture_server.state.reset()
    seed_template(engine, "_sample_b", ORG_B)


def to_approval(client, headers, worker, text="Đóng giúp ticket TCK-1002."):
    start_chat(client, headers, DESK_HEAD, KB_RESEARCHER, text)
    processed = worker.poll_once()
    assert processed.status == "waiting_human", processed
    run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(DESK_HEAD)).json()
    assert run["wait_reason"] == "approval", run
    return run


def effect_row(engine, run_id):
    with engine.connect() as conn:
        return conn.execute(select(effects).where(effects.c.run_id == run_id)).mappings().one_or_none()


def audits(engine, event, run_id):
    with engine.connect() as conn:
        return conn.execute(select(audit_events).where(audit_events.c.event == event, audit_events.c.run_id == run_id)
                            .order_by(audit_events.c.created_seq)).mappings().all()


def approval_decision(client, headers, engine, run_id):
    """Quyết định trên tin chờ duyệt của run (Spec 054 §6) như web đọc, kèm `effect_status` (Spec 081)."""
    with engine.connect() as conn:
        conversation_id = conn.execute(select(runs.c.conversation_id).where(runs.c.run_id == run_id)).scalar_one()
    items = client.get(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(DESK_HEAD)).json()["items"]
    (message,) = [item for item in items if item["kind"] == "approval" and item["run_id"] == run_id]
    return message["decision"]


def decide(client, headers, proposal_id, choice, comment=None):
    view = client.get(f"/api/v1/approvals/{proposal_id}", headers=headers(DESK_HEAD)).json()
    decided = client.post(f"/api/v1/approvals/{proposal_id}/decisions", headers=headers(DESK_HEAD), json={
        "proposal_revision": view["revision"], "expected_version": view["version"], "choice": choice,
        "comment": comment})
    assert decided.status_code == 202, decided.text
    return view


def test_approved_write_runs_once_with_receipt_audit_and_agent_result(flow, engine, mcp_fixture_server):
    client, headers, worker = flow
    run = to_approval(client, headers, worker)
    state = mcp_fixture_server.state
    # Model thấy effect tool (không phải tool gọi trực tiếp); chưa duyệt thì chưa gọi gì.
    first = WriteModel.contexts[0]
    assert TOOL not in [t.tool_id for t in first.tools]
    (option,) = [e for e in first.effects if e.effect_type == EFFECT]
    assert (option.kind, option.tool_id, option.risk_tier) == ("tool", TOOL, "W")
    assert option.payload_schema["required"] == ["ticket_id", "status"] and option.candidates == []
    assert state.write_count() == 0

    view = client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers(DESK_HEAD)).json()
    assert (view["kind"], view["action"], view["recipient_ref"], view["candidates"]) == (
        "effect", EFFECT, f"tool:{TOOL}", [])
    assert view["canonical_payload"]["fields"] == {"ticket_id": "TCK-1002", "status": "closed"}
    tool = view["tool_effect"]
    assert (tool["tool_id"], tool["connector"], tool["connector_id"], tool["remote_tool"], tool["risk_tier"]) == (
        TOOL, "mcp", "servicedesk", "update_ticket_status", "W")
    # Người duyệt không thấy địa chỉ máy chủ connector (chỉ trang quản trị thấy).
    assert "server_origin" not in tool and mcp_fixture_server.origin not in str(view)
    # Người khác (không phải người duyệt/requester) không đọc được phiếu.
    assert client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers(OPS_LEAD)).status_code in {403, 404}

    approve(client, headers, DESK_HEAD, run["proposal_id"])
    # Đã duyệt mà chưa tới bước áp: tin chờ duyệt có quyết định, chưa có trạng thái effect.
    pending = approval_decision(client, headers, engine, run["run_id"])
    assert (pending["choice"], pending["effect_status"]) == ("approve", None)
    (done,) = worker.resume_decided_runs()
    assert done.status == "succeeded", done
    row = effect_row(engine, run["run_id"])
    assert row["status"] == "succeeded" and row["effect_type"] == EFFECT
    assert approval_decision(client, headers, engine, run["run_id"])["effect_status"] == "succeeded"
    # Gọi đúng một lần, `_meta` mang effect_key làm idempotency key.
    assert state.writes == [("TCK-1002", "closed", row["effect_key"])] and state.status_of("TCK-1002") == "closed"

    receipt = client.get(f"/api/v1/approvals/{run['proposal_id']}/effect", params={"revision": 1},
                         headers=headers(DESK_HEAD)).json()
    assert (receipt["status"], receipt["tool_ref"], receipt["result_status"], receipt["task_ref"]) == (
        "succeeded", TOOL, "ok", None)
    assert receipt["call_id"] and len(receipt["result_digest"]) == 64 and receipt["committed_at"]
    (call,) = audits(engine, "tool_call", run["run_id"])
    assert (call["decision"], call["reason_code"], call["resource_id"], call["call_id"]) == (
        "allow", "ok", TOOL, receipt["call_id"])
    assert "TCK-1002" not in str(dict(call))  # không args thô / nội dung trả về
    assert [a["decision"] for a in audits(engine, "effect.intent", run["run_id"])] == ["allow"]
    (result,) = audits(engine, "effect.result", run["run_id"])
    assert (result["decision"], result["reason_code"], result["call_id"]) == ("allow", "succeeded", receipt["call_id"])
    # Agent nhận kết quả tool và trả lời requester.
    last = WriteModel.contexts[-1]
    assert [r.status for r in last.tool_results] == ["ok"] and "TCK-1002" in last.tool_results[0].evidence[0].excerpt
    output = client.get(f"/api/v1/runs/{run['run_id']}", headers=headers(DESK_HEAD)).json()
    assert output["status"] == "succeeded"
    # Worker/decision lặp lại không gọi lần hai.
    assert worker.resume_decided_runs() == [] and state.write_count() == 1


def test_reject_and_expiry_never_call_the_tool(flow, engine, mcp_fixture_server):
    client, headers, worker = flow
    run = to_approval(client, headers, worker)
    decide(client, headers, run["proposal_id"], "reject")
    (done,) = worker.resume_decided_runs()
    assert done.status == "succeeded" and effect_row(engine, run["run_id"]) is None

    expired = to_approval(client, headers, worker)
    with engine.begin() as conn:
        conn.execute(update(proposals).where(proposals.c.proposal_id == expired["proposal_id"])
                     .values(expires_at=proposals.c.created_at))
    (closed,) = worker.expire_approvals()
    assert closed.status == "failed" and effect_row(engine, expired["run_id"]) is None
    assert mcp_fixture_server.state.write_count() == 0


def test_revised_payload_is_a_new_revision_that_needs_approval(flow, engine, mcp_fixture_server):
    client, headers, worker = flow
    run = to_approval(client, headers, worker)
    decide(client, headers, run["proposal_id"], "revise", comment="Kiểm tra lại trước khi đóng")
    (revised,) = worker.resume_decided_runs()
    assert revised.status == "waiting_human"
    view = client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers(DESK_HEAD)).json()
    assert view["revision"] == 2 and view["status"] == "pending" and mcp_fixture_server.state.write_count() == 0
    approve(client, headers, DESK_HEAD, run["proposal_id"])
    (done,) = worker.resume_decided_runs()
    assert done.status == "succeeded" and effect_row(engine, run["run_id"])["proposal_revision"] == 2
    assert mcp_fixture_server.state.write_count() == 1


def test_server_error_fails_effect_and_agent_is_told(flow, engine, mcp_fixture_server):
    client, headers, worker = flow
    run = to_approval(client, headers, worker, "Đóng giúp ticket TCK-9999.")
    approve(client, headers, DESK_HEAD, run["proposal_id"])
    (done,) = worker.resume_decided_runs()
    assert done.status == "succeeded", done  # run không chết: agent được báo lỗi
    row = effect_row(engine, run["run_id"])
    assert (row["status"], row["failure_code"]) == ("failed", "tool_error")
    # Spec 081: run xong nhưng effect lỗi → tin chờ duyệt mang `failed`, web không báo "Đã thực hiện".
    assert approval_decision(client, headers, engine, run["run_id"])["effect_status"] == "failed"
    with engine.connect() as conn:
        assert conn.execute(select(receipts).where(receipts.c.effect_key == row["effect_key"])).first() is None
    last = WriteModel.contexts[-1]
    assert last.tool_results[-1].status == "error" and last.tool_results[-1].error.code == "tool_error"
    assert mcp_fixture_server.state.write_count("TCK-9999") == 1


def test_timeout_after_send_is_unconfirmed_and_not_retried(flow, engine, mcp_fixture_server, monkeypatch):
    client, headers, worker = flow
    run = to_approval(client, headers, worker)
    real_call = mcp_gateway.call_tool

    def sent_then_timeout(*args, **kwargs):
        real_call(*args, **kwargs)  # server nhận và áp dụng lời gọi
        error = McpCallError("timeout", "MCP server không phản hồi trong thời gian cho phép")
        error.dispatched = True
        raise error

    monkeypatch.setattr(mcp_gateway, "call_tool", sent_then_timeout)
    approve(client, headers, DESK_HEAD, run["proposal_id"])
    (done,) = worker.resume_decided_runs()
    assert done.status == "failed", done
    with engine.connect() as conn:
        failure = conn.execute(select(runs.c.failure).where(runs.c.run_id == run["run_id"])).scalar_one()
    assert failure["code"] == "effect_outcome_unconfirmed"
    row = effect_row(engine, run["run_id"])
    assert (row["status"], row["failure_code"]) == ("unconfirmed", "effect_outcome_unconfirmed")
    effect = client.get(f"/api/v1/approvals/{run['proposal_id']}/effect", params={"revision": 1},
                        headers=headers(DESK_HEAD)).json()
    assert effect["status"] == "unconfirmed" and effect["receipt_ref"] is None
    assert worker.resume_decided_runs() == [] and mcp_fixture_server.state.write_count() == 1


class Crash(BaseException):
    """Tiến trình chết giữa lúc gọi tool (sau khi đã gửi, trước khi ghi kết quả)."""


def test_crash_mid_call_leaves_executing_then_unconfirmed_without_second_call(flow, engine, mcp_fixture_server):
    client, headers, worker = flow
    run = to_approval(client, headers, worker)
    approve(client, headers, DESK_HEAD, run["proposal_id"])
    with engine.connect() as conn:
        stored = conn.execute(select(runs.c.proposal).where(runs.c.run_id == run["run_id"])).scalar_one()
    proposal = Proposal.model_validate(stored)
    request = EffectRequest(effect_key=effect_key_for(proposal), effect_type=proposal.action,
                            proposal_id=proposal.proposal_id, proposal_revision=proposal.revision, run_id=run["run_id"],
                            source_task_id=None, recipient_ref=proposal.recipient_ref, payload=proposal.payload)
    gates = PolicyEffectGates(engine, policies=policy_repository(engine))
    guard = runner.CurrentToolAccess(runner.PlatformServices(engine, policies=policy_repository(engine)))
    real = runner.tool_effect_caller(engine, guard)

    def crash_after_send(call):
        real(call)
        raise Crash()

    with pytest.raises(Crash):
        PgEffectPort(engine, gates=gates, tool_calls=crash_after_send).apply(request)
    assert effect_row(engine, run["run_id"])["status"] == "executing"
    assert mcp_fixture_server.state.write_count() == 1

    calls = []
    again = PgEffectPort(engine, gates=gates, tool_calls=lambda call: calls.append(call)).apply(request)
    assert (again.status, again.failure_code) == ("unconfirmed", "effect_outcome_unconfirmed") and calls == []
    # Worker resume run: apply_effect đọc effect đã `unconfirmed`, run failed, không gọi lại.
    (done,) = worker.resume_decided_runs()
    assert done.status == "failed"
    assert effect_row(engine, run["run_id"])["status"] == "unconfirmed" and mcp_fixture_server.state.write_count() == 1
    assert [a["reason_code"] for a in audits(engine, "effect.result", run["run_id"])] == ["effect_outcome_unconfirmed"]


def test_drift_fails_closed_without_calling(flow, engine, mcp_fixture_server, monkeypatch, tmp_path):
    client, headers, worker = flow
    run = to_approval(client, headers, worker)
    session_directory = os.environ[DIRECTORY_FILE_ENV]
    other = servicedesk_server.start_in_thread()
    try:
        # Mục danh mục trỏ sang server khác: origin lệch manifest đã pin của run → drift, không gọi.
        use_directory(monkeypatch, tmp_path, {"servicedesk": other.url, "session": mcp_fixture_server.url})
        approve(client, headers, DESK_HEAD, run["proposal_id"])
        (done,) = worker.resume_decided_runs()
        assert done.status == "failed"
        row = effect_row(engine, run["run_id"])
        assert (row["status"], row["failure_code"]) == ("failed", "tool_drift")
        assert other.state.write_count() == 0 and mcp_fixture_server.state.write_count() == 0
        assert [a["reason_code"] for a in audits(engine, "tool_call", run["run_id"])] == ["tool_drift"]
    finally:
        monkeypatch.setenv(DIRECTORY_FILE_ENV, session_directory)  # teardown seed lại `_sample_b` cần server phiên
        other.stop()


def seed_without_kb_execute(engine):
    """Version mới: desk-manager mất `agent.execute` trên kb-researcher và mọi agent giao việc (bắc cầu) tới nó —
    quyền dùng tool ghi sinh từ đó (Spec 016 §4)."""
    content = load_template_dir(FIXTURE_TEMPLATES / "_sample_b").model_dump(mode="json")
    role = next(role for role in content["roles"] if role["role_id"] == "desk-manager")
    role["permissions"] = [p for p in role["permissions"] if p["action"] != "agent.execute"]
    template = Template.model_validate(content)
    TemplateStore(engine).seed(template, bind_people(load_people_file(PEOPLE), template), created_by="test",
                               force_new_version=True)


def test_requester_without_agent_execute_cannot_propose_or_execute(flow, engine, mcp_fixture_server):
    client, headers, worker = flow
    # Không có agent.execute trên kb-researcher: không mở được hội thoại với agent (không đề xuất được).
    denied = client.post("/api/v1/conversations", json={"target_agent_id": KB_RESEARCHER}, headers=headers(OPS_LEAD))
    assert denied.status_code in {403, 404}, denied.text
    # Mất quyền sau khi duyệt: approval không cấp quyền; gate `tool.execute` chặn, run chờ quyền, không gọi.
    run = to_approval(client, headers, worker)
    approve(client, headers, DESK_HEAD, run["proposal_id"])
    seed_without_kb_execute(engine)
    (waiting,) = worker.resume_decided_runs()
    assert waiting.status == "waiting_human"
    after = client.get(f"/api/v1/runs/{run['run_id']}", headers=headers(DESK_HEAD))
    assert after.status_code in {200, 403}
    with engine.connect() as conn:
        assert conn.execute(select(runs.c.wait_reason).where(runs.c.run_id == run["run_id"])).scalar_one() == "access"
    row = effect_row(engine, run["run_id"])
    assert (row["status"], row["failure_code"]) == ("waiting_access", "tool_access_missing")
    assert mcp_fixture_server.state.write_count() == 0
    assert [a["decision"] for a in audits(engine, "tool_call", run["run_id"])] == ["deny"]

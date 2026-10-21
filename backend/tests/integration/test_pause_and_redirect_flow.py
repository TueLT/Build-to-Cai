"""Tạm dừng và đổi hướng (Spec 045) trên PostgreSQL + HTTP + runner thật.

Template `_sample`: run gốc giao việc cho `stock-analyst`; người bấm tạm dừng trong lượt model đầu của run con (lúc đó
model đã chọn gọi `metrics_query`). Model scripted, dữ liệu tổng hợp của Template; không gọi model/network thật.
"""

import uuid
from dataclasses import replace
from datetime import datetime, timedelta

from sqlalchemy import select

from harness.coordination import runner
from harness.runtime.types import (
    DelegateOutcome, DelegationRequest, FinalOutcome, HumanRequestOutcome, MetricQuery, Observation, Report,
    ToolRequestOutcome,
)
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import audit_events, messages, runs, turn_requests
from test_template_platform import ANALYST, CONFIG, MANAGER, NO_ROLE, ORCH, ORG, sample, seed  # noqa: F401

GUIDANCE = "Chỉ xét kho-b (dữ liệu tổng hợp)"


def metric_ids(results):
    return sorted({ref.source_id for result in results if result.status == "ok" for ref in result.source_refs})


class PauseFlowModel:
    """ORCH giao cho ANALYST; ANALYST gọi `metrics_query` rồi kết thúc. `on_analyst_first_call` chạy trong lượt model đầu
    của ANALYST (người bấm dừng khi model đang chạy)."""

    contexts: list = []
    on_analyst_first_call = None
    ask_input = False

    def __init__(self, client, registry, **settings):
        self.registry = registry

    def decide(self, c):
        cls = type(self)
        cls.contexts.append(c)
        if c.agent_id == ORCH:
            if cls.ask_input and not c.history:
                return HumanRequestOutcome(wait_reason="input", question="Kho nào? (tổng hợp)")
            if not c.child_results:
                return DelegateOutcome(assignments=[DelegationRequest(
                    delegation_key="metrics", target_agent_id=ANALYST, objective="Đọc số liệu đơn xuất trễ",
                    allowed_scope_ref="ignored")])
            (branch,) = c.child_results.values()
            return FinalOutcome(summary="Đã tổng hợp", report=Report(observations=[Observation(
                statement="Đơn xuất trễ theo số liệu tổng hợp.", claim_type="metric", metric_id="don-xuat-tre",
                source_refs=branch.citations)], source_refs=branch.citations))
        if c.agent_id == ANALYST:
            if cls.on_analyst_first_call is not None:
                hook, cls.on_analyst_first_call = cls.on_analyst_first_call, None
                hook()
            if not c.metrics_results:
                return ToolRequestOutcome(tool="metrics_query", metric_query=MetricQuery(
                    metric_id="don-xuat-tre", window_start="2026-09-08", window_end="2026-09-10",
                    dimensions={"kho": ["kho-a"]}))
            sources = metric_ids(c.metrics_results)
            return FinalOutcome(summary="Số liệu kho", report=Report(observations=[Observation(
                statement="Số liệu kho", claim_type="metric", metric_id="don-xuat-tre", source_refs=sources)],
                source_refs=sources))
        return FinalOutcome(summary="Không dùng")


def settings_for():
    return replace(runner.RunnerSettings(CONFIG, ORG, .1, 10, 1000, timedelta(hours=1), 100))


def start(client, headers, text="Phân tích đơn xuất trễ (tổng hợp)."):
    conversation = client.post("/api/v1/conversations", json={"target_agent_id": ORCH}, headers=headers())
    assert conversation.status_code == 201, conversation.text
    conversation_id = conversation.json()["conversation_id"]
    posted = client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(),
                         json={"target_agent_id": ORCH, "text": text})
    assert posted.status_code == 202, posted.text
    return conversation_id, posted.json()["request_id"]


def request_view(client, headers, conversation_id, request_id):
    items = client.get(f"/api/v1/conversations/{conversation_id}/requests", headers=headers()).json()["items"]
    return next(item for item in items if item["request_id"] == request_id)


def pause(client, headers, request_id, version, user=MANAGER):
    return client.post(f"/api/v1/requests/{request_id}/pause", headers=headers(user),
                       json={"expected_version": version})


def resume(client, headers, request_id, version, text=None, user=MANAGER, key=None):
    head = headers(user)
    if key is not None:
        head["Idempotency-Key"] = key
    return client.post(f"/api/v1/requests/{request_id}/resume", headers=head,
                       json={"expected_version": version, **({"text": text} if text is not None else {})})


def tree(engine, root_id):
    with engine.connect() as conn:
        rows = conn.execute(select(runs).where(runs.c.org_id == ORG)).all()
    return {row.agent_id: row for row in rows if row.run_id == root_id or row.parent_run_id == root_id}


def prepare(engine, monkeypatch):
    seed(engine)
    PauseFlowModel.contexts = []
    PauseFlowModel.on_analyst_first_call = None
    PauseFlowModel.ask_input = False
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setattr(runner, "OpenAIModelPort", PauseFlowModel)


def pause_during_analyst(client, headers, engine, request_id, responses):
    def hook():
        with engine.connect() as conn:
            version = conn.execute(select(turn_requests.c.version).where(
                turn_requests.c.request_id == request_id)).scalar_one()
        responses.append(pause(client, headers, request_id, version, user=NO_ROLE))  # không có quyền: 403
        responses.append(pause(client, headers, request_id, version))
        responses.append(pause(client, headers, request_id, version))  # lặp lại: idempotent
    PauseFlowModel.on_analyst_first_call = hook


def test_pause_stops_child_before_tool_then_guidance_redirects_same_runs(sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    prepare(engine, monkeypatch)
    conversation_id, request_id = start(client, headers)
    responses = []
    pause_during_analyst(client, headers, engine, request_id, responses)

    def listed():
        items = client.get("/api/v1/conversations", headers=headers()).json()["items"]
        return next(item for item in items if item["conversation_id"] == conversation_id)

    # Spec 140 §6 (AC-3): request đang xếp hàng = hội thoại "đang chạy" ở thanh bên.
    assert listed()["working"] is True
    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings_for())
        processed = worker.poll_once()
        assert processed.status == "waiting_children", processed
        assert [r.status_code for r in responses] == [403, 200, 200], [r.text for r in responses]
        assert responses[1].json()["pause_state"] == "pausing"

        runs_now = tree(engine, processed.run_id)
        analyst = runs_now[ANALYST]
        assert (analyst.status, analyst.wait_reason, analyst.wait_id) == (
            "waiting_human", "paused", f"{analyst.run_id}:paused:1")
        assert runs_now[ORCH].status == "waiting_children"
        view = request_view(client, headers, conversation_id, request_id)
        assert (view["status"], view["pause_state"]) == ("active", "paused")
        assert responses[1].json()["paused_at"] is None  # lúc còn `pausing` chưa có mốc dừng
        with engine.connect() as conn:
            row = conn.execute(select(turn_requests).where(turn_requests.c.request_id == request_id)).one()
            analyst_paused_at = conn.execute(select(runs.c.updated_at).where(
                runs.c.run_id == analyst.run_id)).scalar_one()
        assert row.lease_expires_at is None and row.pause_requested_at is not None
        # Quyết định 02/10/2026: tạm dừng không hết hạn; mốc "đã tạm dừng từ" = lúc run cuối của cây dừng, có ở request
        # và ở hội thoại trong danh sách (sidebar/Workspace).
        assert datetime.fromisoformat(view["paused_at"]) == analyst_paused_at
        assert listed()["paused_at"] == view["paused_at"] and listed()["working"] is False
        # Model đã chọn gọi tool trước khi dừng nhưng tool chưa chạy.
        assert [c.phase for c in PauseFlowModel.contexts if c.agent_id == ANALYST] == ["act"]
        run_view = client.get(f"/api/v1/runs/{analyst.run_id}", headers=headers()).json()
        assert run_view["wait_reason"] == "paused"
        # Chưa tiếp tục: worker không đụng tới run đang dừng; reply thường không mở được wait tạm dừng.
        assert worker.resume_paused_runs() == [] and worker.resume_replied_runs() == []
        replied = client.post(f"/api/v1/runs/{analyst.run_id}/replies", headers=headers(), json={
            "wait_id": analyst.wait_id, "wait_revision": 1, "text": "Kho A"})
        assert replied.status_code == 409

        version = view["version"]
        assert resume(client, headers, request_id, version, GUIDANCE, user=NO_ROLE).status_code == 403
        assert resume(client, headers, request_id, version + 1, GUIDANCE).status_code == 409
        key = uuid.uuid4().hex
        resumed = resume(client, headers, request_id, version, GUIDANCE, key=key)
        assert resumed.status_code == 200, resumed.text
        assert resumed.json()["pause_state"] is None and resumed.json()["version"] == version
        assert resumed.json()["paused_at"] is None
        assert listed()["paused_at"] is None and listed()["working"] is True
        # Cùng key + payload: không ghi trùng; khác payload: 409; tiếp tục lần nữa (không còn dừng): 409.
        assert resume(client, headers, request_id, version, GUIDANCE, key=key).status_code == 200
        assert resume(client, headers, request_id, version, "khác", key=key).status_code == 409
        assert resume(client, headers, request_id, version).status_code == 409

        results = worker.resume_paused_runs()
        assert [(item.run_id, item.status) for item in results] == [(analyst.run_id, "succeeded")]

    assert listed()["working"] is False
    runs_after = tree(engine, processed.run_id)
    assert runs_after[ORCH].run_id == processed.run_id and runs_after[ORCH].status == "succeeded"
    assert runs_after[ANALYST].run_id == analyst.run_id and runs_after[ANALYST].status == "succeeded"
    analyst_calls = [c for c in PauseFlowModel.contexts if c.agent_id == ANALYST]
    # Có chỉ dẫn: lời gọi tool đã chọn bị bỏ, lượt model mới thấy chỉ dẫn rồi gọi tool một lần.
    assert [c.phase for c in analyst_calls] == ["act", "act", "act"]
    assert GUIDANCE in analyst_calls[1].history[-1].text and not analyst_calls[1].metrics_results
    assert len(analyst_calls[2].metrics_results) == 1
    with engine.connect() as conn:
        request = conn.execute(select(turn_requests).where(turn_requests.c.request_id == request_id)).one()
        guidance = conn.execute(select(messages).where(messages.c.message_id == request.resume_message_id)).one()
        audits = conn.execute(select(audit_events.c.event).where(
            audit_events.c.org_id == ORG, audit_events.c.resource_id == request_id,
            audit_events.c.event.in_(["request.pause_requested", "request.resumed"]))).scalars().all()
    assert request.status == "finished" and request.pause_requested_at is None
    assert (guidance.text, guidance.author_ref, guidance.run_id) == (GUIDANCE, MANAGER, processed.run_id)
    assert sorted(audits) == ["request.pause_requested", "request.resumed"]
    history = client.get(f"/api/v1/conversations/{conversation_id}/messages", headers=headers()).json()["items"]
    assert any(item["message_id"] == guidance.message_id for item in history)
    # Request đã xong: tạm dừng → 409.
    assert pause(client, headers, request_id, request.version).status_code == 409


def test_paused_request_can_be_cancelled_and_waiting_or_queued_request_cannot_be_paused(
        sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    prepare(engine, monkeypatch)
    PauseFlowModel.ask_input = True
    conversation_id, request_id = start(client, headers)
    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings_for())
        # Request đang xếp hàng (chưa claim): không có gì chạy để dừng.
        queued = request_view(client, headers, conversation_id, request_id)
        assert pause(client, headers, request_id, queued["version"]).status_code == 409
        processed = worker.poll_once()
        assert processed.status == "waiting_human"  # run gốc hỏi requester (input)
        view = request_view(client, headers, conversation_id, request_id)
        assert pause(client, headers, request_id, view["version"]).status_code == 409

        # Trả lời → run gốc giao việc; người bấm dừng trong lượt model đầu của run con; rồi hủy request đã dừng.
        responses = []
        pause_during_analyst(client, headers, engine, request_id, responses)
        root = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers()).json()
        replied = client.post(f"/api/v1/runs/{processed.run_id}/replies", headers=headers(), json={
            "wait_id": root["wait_id"], "wait_revision": root["wait_revision"], "text": "Kho A"})
        assert replied.status_code == 202, replied.text
        worker.resume_replied_runs()
        assert [r.status_code for r in responses] == [403, 200, 200]
        view = request_view(client, headers, conversation_id, request_id)
        assert view["pause_state"] == "paused"
        cancelled = client.post(f"/api/v1/requests/{request_id}/cancel-waiting", headers=headers(),
                                json={"expected_version": view["version"]})
        assert cancelled.status_code == 200, cancelled.text
        assert worker.resume_paused_runs() == []
    statuses = {agent: row.status for agent, row in tree(engine, processed.run_id).items()}
    assert statuses == {ORCH: "cancelled", ANALYST: "cancelled"}
    assert request_view(client, headers, conversation_id, request_id)["pause_state"] is None

"""Gõ khi agent đang chạy = chỉnh hướng (Spec 049) trên PostgreSQL + HTTP + runner thật.

Web gửi chữ gõ lúc việc của viewer đang chạy làm chỉ dẫn cho run gốc (`POST /runs/{run}/guidance`, Spec 055 §4). Run gốc
đọc chỉ dẫn ở lượt model kế tiếp; chỉ dẫn tới **sau** lượt model cuối (agent đang viết câu trả lời) không bị bỏ: khi
request xong, tin chỉ dẫn chưa thấy thành một request mới (cùng agent, số việc mới) mở bằng chính tin đó.

Template `_sample`: `sample-orchestrator` giao việc cho `stock-analyst` rồi tổng hợp. Model scripted, dữ liệu tổng hợp;
không gọi model/network thật.
"""

from typing import ClassVar

from sqlalchemy import select
from test_run_steering_flow import (
    SteerFlowModel,
    guide,
    prepare,
    request_version,
    settings_for,
    start,
)
from test_template_platform import MANAGER, ORCH, ORG, sample, seed  # noqa: F401

from harness.coordination import runner
from harness.runtime.types import FinalOutcome, KeepWaitingOutcome
from persistence.checkpoint import postgres_checkpointer
from persistence.queue import TurnQueue
from persistence.schema import audit_events, messages, runs, turn_requests

LATE = "Thêm một dòng tóm tắt cho kho-b (tổng hợp)"
EARLY = "Ưu tiên kho-a trước (tổng hợp)"


class RedirectModel(SteerFlowModel):
    """Như `SteerFlowModel`; `on_orchestrator_call[n]` chạy trong lượt model thứ n (đếm từ 1) của run gốc, lúc model
    đang chạy. Lượt có chỉ dẫn mới ở cuối history (không phải lượt đầu) → câu trả lời ngắn nhắc chỉ dẫn."""

    on_orchestrator_call: ClassVar[dict] = {}
    orchestrator_calls = 0

    def decide(self, c):
        cls = type(self)
        if c.agent_id == ORCH:
            cls.orchestrator_calls += 1
            hook = cls.on_orchestrator_call.pop(cls.orchestrator_calls, None)
            if hook is not None:
                hook()
            if c.phase == "guidance_waiting":  # Spec 066 §3: chỉ dẫn tới khi đang chờ con — chờ tiếp
                cls.contexts.append(c)
                return KeepWaitingOutcome()
            if c.objective == LATE:
                cls.contexts.append(c)
                return FinalOutcome(summary="Đã thêm dòng tóm tắt kho-b (tổng hợp).")
        return super().decide(c)


def prepare_redirect(engine, monkeypatch):
    prepare(engine, monkeypatch)
    RedirectModel.on_orchestrator_call = {}
    RedirectModel.orchestrator_calls = 0
    monkeypatch.setattr(runner, "OpenAIModelPort", RedirectModel)


def root_of(engine, request_id):
    with engine.connect() as conn:
        return conn.execute(select(runs).join(turn_requests, turn_requests.c.run_id == runs.c.run_id)
                            .where(turn_requests.c.request_id == request_id)).one()


def test_guidance_during_final_turn_becomes_the_next_task(sample, engine, database_url, monkeypatch):  # noqa: F811
    client, _, headers = sample
    prepare_redirect(engine, monkeypatch)
    conversation_id, request_id = start(client, headers)
    responses = []

    def late():
        root = root_of(engine, request_id)
        responses.append(guide(client, headers, root.run_id, request_version(engine, request_id), text=LATE))
    # Lượt 1 giao việc, lượt 2 tổng hợp kết quả con = lượt cuối: người gõ đúng lúc đó.
    RedirectModel.on_orchestrator_call = {2: late}

    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings_for())
        processed = worker.poll_once()
        assert processed.status == "succeeded", processed
        assert [r.status_code for r in responses] == [202], [r.text for r in responses]
        message_id = responses[0].json()["message_id"]
        root = root_of(engine, request_id)
        assert (root.guidance_revision, root.guidance_seen_revision) == (1, 0)
        with engine.connect() as conn:
            original = conn.execute(select(turn_requests).where(turn_requests.c.request_id == request_id)).one()
            follow_up = conn.execute(select(turn_requests).where(
                turn_requests.c.conversation_id == conversation_id, turn_requests.c.message_id == message_id)).one()
            message = conn.execute(select(messages).where(messages.c.message_id == message_id)).one()
            audits = conn.execute(select(audit_events.c.event, audit_events.c.reason_code).where(
                audit_events.c.org_id == ORG, audit_events.c.resource_id == follow_up.request_id)).all()
        # Việc mới: cùng requester và agent, đang xếp hàng, số việc kế tiếp; tin chỉ dẫn là tin mở việc mới.
        assert original.status == "finished"
        assert (follow_up.status, follow_up.requester_id, follow_up.target_agent_id, follow_up.task_number) == (
            "queued", MANAGER, ORCH, original.task_number + 1)
        assert follow_up.enqueue_sequence > original.enqueue_sequence
        assert (message.request_id, message.author_ref, message.text) == (follow_up.request_id, MANAGER, LATE)
        assert ("run.guidance_follow_up", "guidance_after_final_turn") in audits

        # Worker chạy việc mới: objective là chỉ dẫn, history có câu trả lời của việc trước.
        again = worker.poll_once()
    assert again.status == "succeeded" and again.request_id == follow_up.request_id, again
    (context,) = [c for c in RedirectModel.contexts if c.agent_id == ORCH and c.objective == LATE]
    assert any("Đã tổng hợp" in item.text for item in context.history)
    assert all(item.text != LATE for item in context.history)
    # Không có việc tiếp nối lặp lại.
    with engine.connect() as conn:
        queued = conn.execute(select(turn_requests.c.request_id).where(
            turn_requests.c.conversation_id == conversation_id, turn_requests.c.status == "queued")).all()
    assert queued == []


def test_guidance_before_final_turn_is_read_by_the_run_and_creates_no_follow_up(
        sample, engine, database_url, monkeypatch):  # noqa: F811
    client, _, headers = sample
    prepare_redirect(engine, monkeypatch)
    conversation_id, request_id = start(client, headers)
    responses = []

    def early():
        root = root_of(engine, request_id)
        responses.append(guide(client, headers, root.run_id, request_version(engine, request_id), text=EARLY))
    # Lượt 1 (đang giao việc): chỉ dẫn vào history ở lượt kế tiếp của run gốc.
    RedirectModel.on_orchestrator_call = {1: early}

    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings_for())
        processed = worker.poll_once()
    assert processed.status == "succeeded", processed
    assert [r.status_code for r in responses] == [202], [r.text for r in responses]
    synthesize = [c for c in RedirectModel.contexts if c.agent_id == ORCH][-1]
    assert any(EARLY in item.text for item in synthesize.history)
    root = root_of(engine, request_id)
    assert root.guidance_revision == root.guidance_seen_revision == 1
    with engine.connect() as conn:
        requests = conn.execute(select(turn_requests.c.status).where(
            turn_requests.c.conversation_id == conversation_id)).scalars().all()
    assert requests == ["finished"]
    # Gọi lại (request đã xong): không tạo gì.
    with engine.begin() as conn:
        assert TurnQueue.follow_up_late_guidance(conn, ORG, request_id) == []

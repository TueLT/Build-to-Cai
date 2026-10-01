"""Lượt bị gián đoạn resume cùng run từ checkpoint (C-1, audit harness 01/10/2026) trên PostgreSQL + HTTP + runner thật.

`_sample_b`: requester chat với kb-researcher; model scripted (dữ liệu tổng hợp). Crash tiến trình được mô phỏng bằng
`Crash` (BaseException: không bị `except Exception` của worker bắt, lease của lượt không được nhả) rồi cho lease hết hạn;
lỗi trong tiến trình là `RuntimeError`. Effect tool ghi qua fixture MCP server có bộ đếm lời gọi ghi.

- Approve effect, tiến trình chết giữa lời gọi tool ghi → cùng run resume, effect `unconfirmed`, tool ghi đúng một lần,
  agent không đề xuất lại.
- Lượt lỗi trước mọi side effect → cùng run resume và chạy tiếp.
- Lỗi lặp lại → dead letter sau `max_attempts`, vẫn một run.
- Reply đã nhận trước crash không mất, câu hỏi không bị hỏi lại.
"""

from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from harness.coordination import runner
from harness.runtime.types import FinalOutcome, HumanRequestOutcome
from integrations import mcp_gateway
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import audit_events, effects, runs, turn_requests
from test_effect_routing import (  # noqa: F401  (fixture `api`)
    DESK_HEAD, KB_RESEARCHER, ORG_B, api, approve, seed_template, start_chat, worker_for,
)
from test_mcp_write_effect import WriteModel

QUESTION = "Ticket nào cần đóng? (tổng hợp)"
REPLY = "TCK-1002 (tổng hợp)"


class Crash(BaseException):
    """Tiến trình chết giữa lượt: không đi qua đường xử lý lỗi trong tiến trình của worker."""


class FlakyModel(WriteModel):
    """WriteModel (đề xuất effect ghi) có thể lỗi theo kịch bản; `ask_first`: hỏi requester trước khi trả lời."""

    contexts: list = []
    failures: list = []  # mỗi phần tử: exception raise ở lượt model kế tiếp (None = chạy bình thường)
    always_fail = False
    ask_first = False

    def decide(self, c):
        cls = type(self)
        if cls.always_fail:
            raise RuntimeError("lỗi model tổng hợp")
        if cls.failures:
            failure = cls.failures.pop(0)
            if failure is not None:
                raise failure
        if cls.ask_first:
            cls.contexts.append(c)
            if any(item.text == REPLY for item in c.history):
                return FinalOutcome(summary=f"Đã nhận: {REPLY}")
            return HumanRequestOutcome(wait_reason="input", question=QUESTION)
        return super().decide(c)


@pytest.fixture
def flow(api, engine, database_url, monkeypatch, mcp_fixture_server):  # noqa: F811
    client, headers = api
    seed_template(engine, "_sample_b", ORG_B)
    FlakyModel.contexts, FlakyModel.failures, FlakyModel.always_fail, FlakyModel.ask_first = [], [], False, False
    mcp_fixture_server.state.reset()
    monkeypatch.setattr(runner, "OpenAIModelPort", FlakyModel)
    with engine.begin() as conn:
        # Request của test khác trong org này không được worker của test này nhận trước.
        conn.execute(update(turn_requests).where(turn_requests.c.org_id == ORG_B, turn_requests.c.status == "queued")
                     .values(status="cancelled"))
        before = conn.execute(select(func.coalesce(func.max(turn_requests.c.created_seq), 0))).scalar_one()
    with postgres_checkpointer(database_url) as cp:
        yield client, headers, worker_for(engine, cp, ORG_B)
    # Request `failed` chặn downgrade 0017 trong test_migrations chạy sau cùng DB (như test_mcp_write_effect).
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.created_seq > before,
                                                 turn_requests.c.status.in_(["failed", "active"]))
                     .values(status="cancelled"))
    mcp_fixture_server.state.reset()


def request_of(engine, run_id):
    with engine.connect() as conn:
        request_id = conn.execute(select(runs.c.request_id).where(runs.c.run_id == run_id)).scalar_one()
        return conn.execute(select(turn_requests).where(turn_requests.c.request_id == request_id)).one()


def runs_of_request(engine, request_id):
    with engine.connect() as conn:
        return conn.execute(select(runs).where(runs.c.request_id == request_id)).all()


def expire_lease(engine, request_id):
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.request_id == request_id)
                     .values(lease_expires_at=func.now() - timedelta(seconds=5)))


def due_now(engine, request_id):
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.request_id == request_id)
                     .values(next_attempt_at=func.now() - timedelta(seconds=1)))


def run_row(engine, run_id):
    with engine.connect() as conn:
        return conn.execute(select(runs).where(runs.c.run_id == run_id)).one()


def test_crash_mid_approved_write_resumes_same_run_and_writes_once(flow, engine, mcp_fixture_server, monkeypatch):
    client, headers, worker = flow
    start_chat(client, headers, DESK_HEAD, KB_RESEARCHER, "Đóng giúp ticket TCK-1002.")
    waiting = worker.poll_once()
    assert waiting.status == "waiting_human", waiting
    run = client.get(f"/api/v1/runs/{waiting.run_id}", headers=headers(DESK_HEAD)).json()
    approve(client, headers, DESK_HEAD, run["proposal_id"])
    model_calls = len(FlakyModel.contexts)

    real_call = mcp_gateway.call_tool

    def write_then_die(*args, **kwargs):
        real_call(*args, **kwargs)  # server nhận và áp dụng lời gọi ghi
        raise Crash()

    monkeypatch.setattr(mcp_gateway, "call_tool", write_then_die)
    with pytest.raises(Crash):
        worker.resume_decided_runs()
    monkeypatch.setattr(mcp_gateway, "call_tool", real_call)  # nếu harness gọi lại, lời gọi sẽ tới server thật
    with engine.connect() as conn:
        effect = conn.execute(select(effects).where(effects.c.run_id == waiting.run_id)).mappings().one()
    assert effect["status"] == "executing" and mcp_fixture_server.state.write_count() == 1
    assert run_row(engine, waiting.run_id).status == "running"

    # Lease mất (worker chết): reclaim không đóng cây mà hẹn resume cùng run.
    request = request_of(engine, waiting.run_id)
    assert worker.reclaim_expired() == []  # lease còn hạn
    expire_lease(engine, request.request_id)
    (reclaimed,) = worker.reclaim_expired()
    assert (reclaimed.run_id, reclaimed.status, reclaimed.reason) == (
        waiting.run_id, "retrying", "resume_from_checkpoint")
    due_now(engine, request.request_id)
    (resumed,) = worker.resume_interrupted_runs()

    assert (resumed.run_id, resumed.status) == (waiting.run_id, "failed")
    assert run_row(engine, waiting.run_id).failure["code"] == "effect_outcome_unconfirmed"
    with engine.connect() as conn:
        effect = conn.execute(select(effects).where(effects.c.run_id == waiting.run_id)).mappings().one()
        results = conn.execute(select(audit_events.c.reason_code).where(
            audit_events.c.event == "effect.result", audit_events.c.run_id == waiting.run_id)).scalars().all()
    assert (effect["status"], effect["failure_code"]) == ("unconfirmed", "effect_outcome_unconfirmed")
    assert results == ["effect_outcome_unconfirmed"]
    # Ghi ra ngoài đúng một lần; agent không được gọi lại để đề xuất lại thao tác ghi.
    assert mcp_fixture_server.state.write_count() == 1
    assert len(FlakyModel.contexts) == model_calls
    assert [row.run_id for row in runs_of_request(engine, request.request_id)] == [waiting.run_id]
    # Người duyệt thấy effect cần đối soát như mọi effect `unconfirmed`.
    view = client.get(f"/api/v1/approvals/{run['proposal_id']}/effect", params={"revision": 1},
                      headers=headers(DESK_HEAD)).json()
    assert view["status"] == "unconfirmed"
    assert request_of(engine, waiting.run_id).status == "finished"
    assert worker.resume_interrupted_runs() == [] and worker.resume_decided_runs() == []
    assert mcp_fixture_server.state.write_count() == 1


def test_pass_failing_before_any_side_effect_resumes_the_same_run(flow, engine, mcp_fixture_server):
    client, headers, worker = flow
    FlakyModel.failures = [RuntimeError("model tạm thời lỗi (tổng hợp)")]
    start_chat(client, headers, DESK_HEAD, KB_RESEARCHER, "Đóng giúp ticket TCK-1002.")

    failed = worker.poll_once()
    assert (failed.status, failed.reason) == ("retrying", "resume_from_checkpoint")
    run_id = failed.run_id
    request = request_of(engine, run_id)
    assert (request.status, request.attempts, request.run_id) == ("active", 1, run_id)
    assert worker.resume_interrupted_runs() == []  # backoff
    due_now(engine, request.request_id)

    (resumed,) = worker.resume_interrupted_runs()
    assert (resumed.run_id, resumed.status) == (run_id, "waiting_human")
    assert request_of(engine, run_id).attempts == 0  # lượt tới điểm ổn định: attempts đặt lại
    run = client.get(f"/api/v1/runs/{run_id}", headers=headers(DESK_HEAD)).json()
    approve(client, headers, DESK_HEAD, run["proposal_id"])
    (done,) = worker.resume_decided_runs()
    assert (done.run_id, done.status) == (run_id, "succeeded")
    assert mcp_fixture_server.state.write_count() == 1
    assert [row.run_id for row in runs_of_request(engine, request.request_id)] == [run_id]


def test_repeated_failure_dead_letters_after_max_attempts_on_one_run(flow, engine, mcp_fixture_server):
    client, headers, worker = flow
    FlakyModel.always_fail = True
    start_chat(client, headers, DESK_HEAD, KB_RESEARCHER, "Đóng giúp ticket TCK-1002.")

    outcomes = [worker.poll_once()]
    request = request_of(engine, outcomes[0].run_id)
    for _ in range(2):
        due_now(engine, request.request_id)
        outcomes.extend(worker.resume_interrupted_runs())

    assert [item.status for item in outcomes] == ["retrying", "retrying", "failed"]
    assert outcomes[-1].reason == "attempts_exhausted"
    row = request_of(engine, outcomes[0].run_id)
    assert (row.status, row.failure_code, row.attempts) == ("failed", "attempts_exhausted", 3)
    (only,) = runs_of_request(engine, request.request_id)
    assert (only.run_id, only.status, only.failure["code"]) == (outcomes[0].run_id, "failed", "attempts_exhausted")
    assert mcp_fixture_server.state.write_count() == 0


def test_reply_received_before_crash_is_kept_by_the_resumed_run(flow, engine):
    client, headers, worker = flow
    FlakyModel.ask_first = True
    start_chat(client, headers, DESK_HEAD, KB_RESEARCHER, "Đóng giúp một ticket.")
    waiting = worker.poll_once()
    assert waiting.status == "waiting_human", waiting
    run = client.get(f"/api/v1/runs/{waiting.run_id}", headers=headers(DESK_HEAD)).json()
    assert run["wait_reason"] == "input"
    replied = client.post(f"/api/v1/runs/{waiting.run_id}/replies", headers=headers(DESK_HEAD), json={
        "wait_id": run["wait_id"], "wait_revision": run["wait_revision"], "text": REPLY})
    assert replied.status_code == 202, replied.text

    FlakyModel.failures = [Crash()]  # tiến trình chết ở lượt model ngay sau khi nhận reply
    with pytest.raises(Crash):
        worker.resume_replied_runs()
    assert run_row(engine, waiting.run_id).status == "running"
    request = request_of(engine, waiting.run_id)
    expire_lease(engine, request.request_id)
    (reclaimed,) = worker.reclaim_expired()
    assert reclaimed.status == "retrying"
    due_now(engine, request.request_id)

    (resumed,) = worker.resume_interrupted_runs()
    assert (resumed.run_id, resumed.status) == (waiting.run_id, "succeeded")
    last = FlakyModel.contexts[-1]
    assert [item.text for item in last.history][-2:] == [QUESTION, REPLY]
    # Câu hỏi chỉ được hỏi một lần; reply cũ không bị tiêu thụ lại; không có run mới.
    asked = [ctx for ctx in FlakyModel.contexts if not any(item.text == REPLY for item in ctx.history)]
    assert len(asked) == 1
    assert worker.resume_replied_runs() == []
    assert [row.run_id for row in runs_of_request(engine, request.request_id)] == [waiting.run_id]
    output = client.get(f"/api/v1/runs/{waiting.run_id}", headers=headers(DESK_HEAD)).json()
    assert output["status"] == "succeeded"
    messages = client.get(f"/api/v1/conversations/{request.conversation_id}/messages",
                          headers=headers(DESK_HEAD)).json()["items"]
    assert sum(1 for item in messages if item["text"] == QUESTION) == 1

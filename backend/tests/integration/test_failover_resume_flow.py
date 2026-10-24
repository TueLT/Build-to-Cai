"""Run đã chuyển sang model dự phòng rồi worker chết giữa lượt (Spec 125 §5) trên PostgreSQL + HTTP + runner thật.

Port model thật trên router thật: OpenAI giả luôn hết thời gian chờ (`APITimeoutError`), Claude là SDK `anthropic` thật
trên mock transport với SSE dựng theo wire format (`tests.provider_support`). `_sample_b`: requester chat với
kb-researcher, agent đề xuất đổi trạng thái ticket (effect ghi qua fixture MCP server), con người duyệt, effect chạy,
rồi tiến trình chết đúng lúc lượt model kế tiếp đang gọi Claude. Sau khi lease hết hạn, cùng run resume từ checkpoint:

- lượt chạy lại trên Claude ngay (run đã ở model dự phòng; không thử lại OpenAI), cùng request với lượt bị gián đoạn,
  input chỉ nối thêm so với lượt trước (prompt cache, chữ ký thinking);
- tool ghi chạy đúng một lần; run kết thúc `succeeded`, request vẫn một run.

Dữ liệu tổng hợp; không gọi model/network thật.
"""

import json
import re
from datetime import timedelta

import httpx
import openai
import pytest
from sqlalchemy import func, select, update

from harness.coordination import runner
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import effects, runs, turn_requests
from tests.provider_support import Reply, Script
from tests.sandbox_support import FakeOpenAI
from test_effect_routing import (  # noqa: F401  (fixture `api`)
    DESK_HEAD, KB_RESEARCHER, ORG_B, api, approve, seed_template, start_chat, worker_for,
)

EFFECT, TOOL = "update_ticket_status", "update_desk_ticket"
BUDGET_LINE = re.compile(r"Ngân sách còn lại \(platform tính\): [^\"\\]*")


class Crash(BaseException):
    """Tiến trình chết giữa lượt: không đi qua đường xử lý lỗi trong tiến trình của worker."""


def tool_use(call_id: str, name: str, args: dict) -> Reply:
    """Response streaming của Messages API: một lời gọi tool rồi `stop_reason: tool_use`."""
    events = [
        {"type": "message_start", "message": {
            "id": f"msg_{call_id}", "type": "message", "role": "assistant", "model": "claude-sonnet-5-5", "content": [],
            "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 400, "output_tokens": 1}}},
        {"type": "content_block_start", "index": 0,
         "content_block": {"type": "tool_use", "id": call_id, "name": name, "input": {}}},
        {"type": "content_block_delta", "index": 0,
         "delta": {"type": "input_json_delta", "partial_json": json.dumps(args, ensure_ascii=False)}},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": "tool_use", "stop_sequence": None},
         "usage": {"output_tokens": 60}},
        {"type": "message_stop"},
    ]
    body = "".join(f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n" for event in events)
    return Reply(200, body.encode(), {"content-type": "text/event-stream"})


PROPOSE = tool_use("toolu_propose", "propose_effect", {"report": None, "proposal": {
    "action": EFFECT, "recipient_ref": f"tool:{TOOL}", "payload": {
        "title": "Đóng ticket TCK-1002", "summary": "Ticket đã xử lý xong (tổng hợp).", "observations": [],
        "hypotheses": [], "limitations": [], "requested_followup": "Không", "source_refs": [],
        "fields": [{"name": "ticket_id", "value": "TCK-1002"}, {"name": "status", "value": "closed"}]}}})
FINAL = tool_use("toolu_final", "final_answer", {"summary": "Đã đóng ticket TCK-1002 (tổng hợp).", "report": None})


def die(_sent):
    raise Crash()


def silent(_request):
    raise openai.APITimeoutError(request=httpx.Request("POST", "https://api.openai.fixture.test/v1/responses"))


@pytest.fixture
def flow(api, engine, database_url, monkeypatch, mcp_fixture_server):  # noqa: F811
    client, headers = api
    seed_template(engine, "_sample_b", ORG_B)
    mcp_fixture_server.state.reset()
    primary = FakeOpenAI()
    primary.responses.handler = silent
    claude = Script(PROPOSE, die, FINAL)
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-only-not-sent")
    monkeypatch.setattr(runner, "OpenAI", lambda **kwargs: primary)
    monkeypatch.setattr(runner, "anthropic_client", lambda _key: claude.anthropic())
    with engine.begin() as conn:
        # Request của test khác trong org này không được worker của test này nhận trước.
        conn.execute(update(turn_requests).where(turn_requests.c.org_id == ORG_B, turn_requests.c.status == "queued")
                     .values(status="cancelled"))
        before = conn.execute(select(func.coalesce(func.max(turn_requests.c.created_seq), 0))).scalar_one()
    with postgres_checkpointer(database_url) as cp:
        yield client, headers, worker_for(engine, cp, ORG_B, protocol="native"), primary, claude
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.created_seq > before,
                                                 turn_requests.c.status.in_(["failed", "active"]))
                     .values(status="cancelled"))
    mcp_fixture_server.state.reset()


def request_of(engine, run_id):
    with engine.connect() as conn:
        request_id = conn.execute(select(runs.c.request_id).where(runs.c.run_id == run_id)).scalar_one()
        return conn.execute(select(turn_requests).where(turn_requests.c.request_id == request_id)).one()


def test_run_on_the_fallback_resumes_there_after_a_crash_and_writes_once(flow, engine, mcp_fixture_server):
    client, headers, worker, primary, claude = flow
    start_chat(client, headers, DESK_HEAD, KB_RESEARCHER, "Đóng giúp ticket TCK-1002.")
    waiting = worker.poll_once()
    assert waiting.status == "waiting_human", waiting
    # §4: OpenAI im lặng quá timeout → chuyển sang Claude ngay trong lượt (một lần gọi OpenAI, không chờ thêm).
    assert len(primary.responses.calls) == 1
    run = client.get(f"/api/v1/runs/{waiting.run_id}", headers=headers(DESK_HEAD)).json()
    approve(client, headers, DESK_HEAD, run["proposal_id"])

    with pytest.raises(Crash):  # effect chạy, rồi tiến trình chết khi lượt kế tiếp đang gọi Claude
        worker.resume_decided_runs()
    assert mcp_fixture_server.state.write_count() == 1
    request = request_of(engine, waiting.run_id)
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.request_id == request.request_id)
                     .values(lease_expires_at=func.now() - timedelta(seconds=5)))
    (reclaimed,) = worker.reclaim_expired()
    assert (reclaimed.run_id, reclaimed.status, reclaimed.reason) == (
        waiting.run_id, "retrying", "resume_from_checkpoint")
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.request_id == request.request_id)
                     .values(next_attempt_at=func.now() - timedelta(seconds=1)))
    (resumed,) = worker.resume_interrupted_runs()

    assert (resumed.run_id, resumed.status) == (waiting.run_id, "succeeded")
    assert len(primary.responses.calls) == 1  # run ở lại model dự phòng sau resume
    first, interrupted, retried = claude.sent
    # Lượt chạy lại dựng đúng request bị gián đoạn từ checkpoint; chỉ dòng ngân sách của cả yêu cầu khác: budget cây
    # (PostgreSQL) đã tính lời gọi bị gián đoạn (provider có thể đã tính tiền), checkpoint của run thì chưa.
    before, after = (json.dumps(sent.body, ensure_ascii=False) for sent in (interrupted, retried))
    assert "cả yêu cầu còn 46/48 lượt" in before and "cả yêu cầu còn 45/48 lượt" in after
    assert BUDGET_LINE.sub("", after) == BUDGET_LINE.sub("", before)  # giây còn lại cũng có thể đổi giữa hai lần
    assert retried.body["messages"][: len(first.body["messages"])] == first.body["messages"]
    added = retried.body["messages"][len(first.body["messages"]):]
    assert [block["type"] for block in added[0]["content"]] == ["tool_use"]
    assert added[0]["content"][0]["id"] == "toolu_propose"
    assert mcp_fixture_server.state.write_count() == 1
    with engine.connect() as conn:
        effect = conn.execute(select(effects).where(effects.c.run_id == waiting.run_id)).mappings().one()
        assert conn.execute(select(func.count()).select_from(runs).where(
            runs.c.request_id == request.request_id)).scalar_one() == 1
    assert effect["status"] == "succeeded"
    assert request_of(engine, waiting.run_id).status == "finished"

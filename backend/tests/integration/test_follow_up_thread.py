"""Hỏi tiếp trong việc đã xong của agent (thread của web) trên PostgreSQL + HTTP + runner thật, Template `_sample` K1.

`POST /conversations/{id}/messages` với `follow_up_assignment_id` = việc đã xong của `stock-analyst` và `target_agent_id`
= agent đó → request mới giao thẳng agent (dưới quyền người gửi), history của run gốc mở đầu bằng brief + kết quả của việc
cũ, mọi tin của request mang `follow_up_assignment_id` để web xếp vào cùng thread. Kiểm các lỗi: việc không thuộc hội thoại
(404 `follow_up_not_found`), sai agent (422 `follow_up_agent_mismatch`), việc chưa xong (409 `follow_up_not_finished`),
kết quả "xem riêng" của người khác (403 `follow_up_not_readable`). Model giả, dữ liệu tổng hợp; không gọi model thật.
"""

import uuid

from sqlalchemy import select, update

from harness.coordination import runner
from harness.runtime.types import FinalOutcome
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import assignments, messages, runs, turn_requests
from test_agent_threads import ROOT_TEXT, ThreadFlowModel, _conversation_of, _room, _worker
from test_effect_routing import start_chat
from test_template_platform import ANALYST, DIRECTOR, MANAGER, ORCH, READER, sample, seed  # noqa: F401
from test_unified_graph_flow import analyst_delegates_template, tree

FOLLOW_UP = "Tách số liệu đó theo từng ngày giúp mình (FIXTURE)."


class FollowUpModel(ThreadFlowModel):
    """K1; lượt hỏi tiếp (run gốc của `stock-analyst`, objective = câu hỏi tiếp) trả lời ngay để đọc history."""

    follow_ups: list = []

    def decide(self, c):
        if c.agent_id == ANALYST and c.objective == FOLLOW_UP:
            type(self).follow_ups.append(c)
            return FinalOutcome(summary="Đã tách theo ngày (FIXTURE)")
        return super().decide(c)


def _post(client, conversation_id, *, user=MANAGER, agent=ANALYST, follow_up=None, text=FOLLOW_UP):
    body = {"text": text, "target_agent_id": agent}
    if follow_up is not None:
        body["follow_up_assignment_id"] = follow_up
    return client.post(f"/api/v1/conversations/{conversation_id}/messages", json=body,
                       headers={"X-Dev-User": user, "Idempotency-Key": uuid.uuid4().hex})


def test_follow_up_in_finished_thread_starts_linked_task_for_that_agent(sample, engine, database_url, monkeypatch):
    client, _, headers = sample
    seed(engine, analyst_delegates_template())
    FollowUpModel.contexts, FollowUpModel.follow_ups = [], []
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setattr(runner, "OpenAIModelPort", FollowUpModel)
    start_chat(client, lambda user: headers(user), MANAGER, ORCH, ROOT_TEXT)
    with postgres_checkpointer(database_url) as cp:
        root = _worker(engine, cp).poll_once()
    assert root.status == "succeeded", root
    conversation_id = _conversation_of(engine, root.run_id)
    children = tree(engine, root.run_id)
    with engine.connect() as conn:
        work = conn.execute(select(assignments).where(
            assignments.c.child_run_id == children[ANALYST].run_id)).one()
    assert work.status == "completed"

    # Sai agent, việc lạ, việc của hội thoại khác.
    mismatch = _post(client, conversation_id, agent=READER, follow_up=work.assignment_id)
    assert (mismatch.status_code, mismatch.json()["code"]) == (422, "follow_up_agent_mismatch")
    unknown = _post(client, conversation_id, follow_up="asg_khong_co")
    assert (unknown.status_code, unknown.json()["code"]) == (404, "follow_up_not_found")
    other = client.post("/api/v1/conversations", json={"target_agent_id": ORCH}, headers=headers(MANAGER)).json()
    elsewhere = _post(client, other["conversation_id"], follow_up=work.assignment_id)
    assert (elsewhere.status_code, elsewhere.json()["code"]) == (404, "follow_up_not_found")

    # Việc chưa xong (đang chạy) → dùng Điều hướng, không hỏi tiếp.
    with engine.begin() as conn:
        conn.execute(update(assignments).where(assignments.c.assignment_id == work.assignment_id)
                     .values(status="dispatched"))
        conn.execute(update(runs).where(runs.c.run_id == work.child_run_id).values(status="running"))
    try:
        running = _post(client, conversation_id, follow_up=work.assignment_id)
        assert (running.status_code, running.json()["code"]) == (409, "follow_up_not_finished")
    finally:
        with engine.begin() as conn:
            conn.execute(update(assignments).where(assignments.c.assignment_id == work.assignment_id)
                         .values(status="completed"))
            conn.execute(update(runs).where(runs.c.run_id == work.child_run_id).values(status="succeeded"))

    # Kết quả "xem riêng" của người khác (Spec 055 §6) → không hỏi tiếp được.
    final_id = f"msg:{work.child_run_id}:final"
    with engine.connect() as conn:
        final = conn.execute(select(messages.c.visibility, messages.c.request_id).where(
            messages.c.message_id == final_id)).one()
    with engine.begin() as conn:
        conn.execute(update(messages).where(messages.c.message_id == final_id).values(visibility="private"))
        conn.execute(update(turn_requests).where(turn_requests.c.request_id == final.request_id)
                     .values(requester_id=DIRECTOR))
    try:
        private = _post(client, conversation_id, follow_up=work.assignment_id)
        assert (private.status_code, private.json()["code"]) == (403, "follow_up_not_readable")
    finally:
        with engine.begin() as conn:
            conn.execute(update(messages).where(messages.c.message_id == final_id)
                         .values(visibility=final.visibility))
            conn.execute(update(turn_requests).where(turn_requests.c.request_id == final.request_id)
                         .values(requester_id=MANAGER))

    # Hỏi tiếp hợp lệ: request mới cho stock-analyst, mang việc gốc.
    accepted = _post(client, conversation_id, follow_up=work.assignment_id)
    assert accepted.status_code == 202, accepted.text
    request_id = accepted.json()["request_id"]
    requests = client.get(f"/api/v1/conversations/{conversation_id}/requests", headers=headers(MANAGER)).json()
    view = next(item for item in requests["items"] if item["request_id"] == request_id)
    assert view["target_agent_id"] == ANALYST and view["follow_up_assignment_id"] == work.assignment_id
    with postgres_checkpointer(database_url) as cp:
        processed = _worker(engine, cp).poll_once()
    assert processed.status == "succeeded", processed

    # Agent thấy brief + kết quả của việc cũ trước khi trả lời câu hỏi tiếp (history của run gốc).
    (context,) = FollowUpModel.follow_ups
    texts = [message.text for message in context.history]
    assert any(work.objective in text for text in texts), texts
    assert any(text.startswith("Số liệu + quy định") for text in texts), texts
    # Trao đổi của việc khác (policy-reader) không vào; tin của request hỏi tiếp mang việc gốc để web xếp vào thread.
    assert not any("Đã đối chiếu quy định kho" in text for text in texts)
    items = [item for item in _room(client, headers, conversation_id) if item["request_id"] == request_id]
    assert [item["kind"] for item in items] == ["message", "result"]
    assert all(item["follow_up_assignment_id"] == work.assignment_id and item["thread_id"] is None for item in items)
    assert items[1]["author_ref"] == ANALYST
    assert all(item["follow_up_assignment_id"] is None for item in _room(client, headers, conversation_id)
               if item["request_id"] != request_id)

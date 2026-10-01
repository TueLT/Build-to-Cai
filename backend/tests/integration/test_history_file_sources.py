"""Nguồn `file:` trong history của lượt sau (B-1, audit harness 01/10/2026) trên PostgreSQL + HTTP + runner thật.

File đã đính kèm trong hội thoại được đọc ở mức hội thoại khi nằm trong history: chủ hội thoại + `conversation.read`
(có audit), file chưa xóa, file thuộc chính hội thoại của run. Không đòi file được đưa cho cây run mới. Message history có
nguồn không còn đọc được bị thay bằng ghi chú, run không rơi vào wait access. Template test `_sample_files`, model
OpenAI giả trong bộ nhớ (`tests.sandbox_support`), file tổng hợp.
"""

import pytest
from sqlalchemy import select

from harness.coordination import runner
from harness.runtime.messages import platform_message
from harness.runtime.types import DelegationRequest
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import audit_events, messages
from task_services.platform import Denied
from tests.sandbox_support import FakeOpenAI, FakeResponse, request_context
from test_effect_routing import worker_for
from test_file_upload_flow import (  # noqa: F401  (fixture `files_api`, `api`)
    CSV, LEAD, ORG, OWNER, SUMMARIZER, api, decision, files_api, new_conversation, post, report, upload,
)

ANSWER = "Bảng tồn kho có 3 dòng (tổng hợp)."
FOLLOW_UP = "Còn gì nữa không?"


def run_turn(engine, database_url):
    with postgres_checkpointer(database_url) as cp:
        worker = worker_for(engine, cp, ORG)
        processed = worker.poll_once()
        if processed is not None and processed.status == "waiting_children":
            processed = worker.resume_completed_assignments()[0]
        return processed


@pytest.fixture
def chat(files_api, engine, monkeypatch):  # noqa: F811
    client, headers = files_api
    fake = FakeOpenAI()
    monkeypatch.setattr(runner, "OpenAI", lambda **kwargs: fake)

    def handler(request):
        """Điều phối giao file cho agent tóm tắt (con cite `file:`; lineage đi vào message cuối của lượt)."""
        context = request_context(request)
        files = [item["file_id"] for item in context.get("attachments", [])]
        if context["agent_id"] == SUMMARIZER:
            return FakeResponse(output_parsed=decision(summary="Bảng có 3 dòng.", report=report(
                "Bảng tồn kho có 3 dòng dữ liệu", [f"file:{files[0]}"])))
        if files and not context.get("child_results"):
            return FakeResponse(output_parsed=decision(outcome_kind="delegate", summary=None, delegations=[
                DelegationRequest(delegation_key="mo-ta", target_agent_id=SUMMARIZER, allowed_scope_ref="x",
                                  objective="Mô tả bảng tồn kho (tổng hợp)", input_refs=[f"file:{files[0]}"])]))
        if context.get("child_results"):
            return FakeResponse(output_parsed=decision(summary=ANSWER))
        if context["objective"] == FOLLOW_UP and not any(item["text"] == "Tháng này" for item in context["history"]):
            return FakeResponse(output_parsed=decision(outcome_kind="human_request", wait_reason="input",
                                                       summary="Bạn muốn xem kỳ nào?"))
        return FakeResponse(output_parsed=decision(summary="Đã xem lại (tổng hợp)."))

    fake.responses.handler = handler
    return client, headers, fake


def audit_rows(engine, run_id, event):
    with engine.connect() as conn:
        return conn.execute(select(audit_events).where(audit_events.c.run_id == run_id,
                                                       audit_events.c.event == event)).mappings().all()


def conversation_reads(engine):
    with engine.connect() as conn:
        return conn.execute(select(audit_events).where(
            audit_events.c.org_id == ORG, audit_events.c.event == "authorization:conversation.read",
            audit_events.c.actor_id == OWNER).order_by(audit_events.c.created_seq)).mappings().all()


def test_file_cited_last_turn_does_not_block_the_next_turn(chat, engine, database_url):
    client, headers, fake = chat
    conversation_id = new_conversation(client, headers, agent=LEAD)
    file_id = upload(client, headers, conversation_id, "ton-kho.csv", CSV, "text/csv").json()["file_id"]
    assert post(client, headers, conversation_id, "Mô tả bảng", [file_id], agent=LEAD).status_code == 202
    first = run_turn(engine, database_url)
    assert first.status == "succeeded", first
    with engine.connect() as conn:
        cited = conn.execute(select(messages.c.source_refs).where(messages.c.run_id == first.run_id)).scalars().all()
    assert f"file:{file_id}" in [ref["source_id"] for refs in cited for ref in refs]

    # Lượt 2 cùng hội thoại, cùng agent, không đính kèm lại: history mang nguồn `file:` của lượt 1.
    reads_before = len(conversation_reads(engine))
    assert post(client, headers, conversation_id, "Nhắc lại giúp tôi", [], agent=LEAD).status_code == 202
    second = run_turn(engine, database_url)
    assert second.status == "succeeded", second  # trước sửa: waiting_human (access) không thoát được
    history = [item["text"] for item in request_context(fake.responses.calls[-1])["history"]]
    assert ANSWER in history
    # Kiểm ở mức hội thoại (`conversation.read`, có audit); không có deny `file_not_offered`.
    assert not [row for row in audit_rows(engine, second.run_id, "authorization:source.read")
                if row["decision"] == "deny"]
    reads = conversation_reads(engine)[reads_before:]
    assert reads and all(row["decision"] == "allow" for row in reads)

    # File bị xóa khi run đã nạp history (đang chờ requester trả lời): ở lượt model sau, message history có nguồn đó
    # được thay bằng ghi chú, run vẫn chạy tiếp (không rơi vào wait access).
    assert post(client, headers, conversation_id, FOLLOW_UP, [], agent=LEAD).status_code == 202
    third = run_turn(engine, database_url)
    assert third.status == "waiting_human", third
    assert ANSWER in [item["text"] for item in request_context(fake.responses.calls[-1])["history"]]
    assert client.delete(f"/api/v1/files/{file_id}", headers=headers(OWNER)).status_code == 200
    run = client.get(f"/api/v1/runs/{third.run_id}", headers=headers(OWNER)).json()
    replied = client.post(f"/api/v1/runs/{third.run_id}/replies", headers=headers(OWNER), json={
        "wait_id": run["wait_id"], "wait_revision": run["wait_revision"], "text": "Tháng này"})
    assert replied.status_code == 202, replied.text
    with postgres_checkpointer(database_url) as cp:
        (done,) = worker_for(engine, cp, ORG).resume_replied_runs()
    assert (done.run_id, done.status) == (third.run_id, "succeeded")
    history = [item["text"] for item in request_context(fake.responses.calls[-1])["history"]]
    assert ANSWER not in history and platform_message("history.source_unavailable") in history
    assert "Tháng này" in history
    denied = [row for row in audit_rows(engine, third.run_id, "authorization:source.read")
              if row["decision"] == "deny"]
    assert {(row["resource_id"], row["reason_code"]) for row in denied} == {(f"file:{file_id}", "file_unavailable")}

    # Lượt mới sau khi file bị xóa: message đó đã bị lọc từ lúc dựng history (bộ lọc viewer sẵn có).
    assert post(client, headers, conversation_id, "Tóm tắt lại", [], agent=LEAD).status_code == 202
    assert run_turn(engine, database_url).status == "succeeded"
    assert ANSWER not in [item["text"] for item in request_context(fake.responses.calls[-1])["history"]]


def test_history_file_source_is_denied_for_another_conversation_or_user(chat, engine, database_url):
    client, headers, _ = chat
    services = client.app.state.services
    first_conversation = new_conversation(client, headers, agent=LEAD)
    file_id = upload(client, headers, first_conversation, "ton-kho.csv", CSV, "text/csv").json()["file_id"]
    other_conversation = new_conversation(client, headers, agent=LEAD)
    assert post(client, headers, other_conversation, "Xin chào", [], agent=LEAD).status_code == 202
    other_run = run_turn(engine, database_url)
    assert other_run.status == "succeeded", other_run
    execution = services.resolver.resolve_run_context(ORG, other_run.run_id)

    # File của hội thoại khác (cùng chủ): không đọc được qua history của run này.
    with pytest.raises(Denied) as raised:
        services.authorize_history_source(execution, f"file:{file_id}", conversation_id=other_conversation)
    assert str(raised.value) == "file_not_in_conversation"
    # Đúng hội thoại của file: cho phép (mức hội thoại, không đòi file được đưa cho run).
    services.authorize_history_source(execution, f"file:{file_id}", conversation_id=first_conversation)
    # Người dùng khác (không phải chủ hội thoại chứa file): bị từ chối.
    stranger = execution.model_copy(update={"initiator_user_id": "user-files-other"})
    with pytest.raises(Denied) as raised:
        services.authorize_history_source(stranger, f"file:{file_id}", conversation_id=first_conversation)
    assert str(raised.value) == "conversation_not_member"
    reasons = {row["reason_code"] for row in audit_rows(engine, other_run.run_id, "authorization:source.read")
               if row["decision"] == "deny"}
    assert {"file_not_in_conversation", "conversation_not_member"} <= reasons

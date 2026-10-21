"""Spec 054 slice 1 trên PostgreSQL + HTTP + runner thật (Template `_sample`), model giả (không gọi OpenAI), dữ liệu
tổng hợp.

- Tin chờ duyệt effect = câu trả lời của agent (summary) + report cấu trúc ("Chi tiết & nguồn"), không còn câu "đang
  chờ" cố định; sau quyết định, tin mang quyết định của đúng phiếu (người quyết định, lựa chọn) — §4, §6.
- Phiếu effect task nói rõ "Duyệt" sẽ giao việc gì cho role nào (`task_effect`) — §5.
- Câu tiến độ: lượt giao việc của agent gốc có đúng một câu (chữ model, hoặc câu platform dựng bằng tên hiển thị); câu
  tiến độ không vào history của request sau, tin kết quả vào history kèm report nối dòng — §3b, §3c.
- Spec 055 §2 (Q16): run con cũng có câu tiến độ — tin giữa agent (`thread_id` = việc, `addressed_to` = agent cha), chữ
  model thắng; câu của run con cũng không vào history.
"""

import pytest

from harness.coordination import runner
from harness.runtime.progress import publish_model_text
from persistence.checkpoint import postgres_checkpointer
from test_effect_routing import approve, worker_for
from test_template_platform import (  # noqa: F401
    ANALYST, MANAGER, ORCH, ORG, READER, REVIEWER, TemplateFlowModel, sample,
)
from test_template_platform import seed
from test_unified_graph_flow import UnifiedFlowModel, analyst_delegates_template, settings_for

AGENT_IDS = ("sample-orchestrator", "stock-analyst", "policy-reader")
NOTE = "FIXTURE: cần số liệu kho-a trước, đang giao chuyên viên phân tích."


def start(client, headers, text: str, conversation_id: str | None = None) -> tuple[str, str]:
    if conversation_id is None:
        created = client.post("/api/v1/conversations", json={"target_agent_id": ORCH}, headers=headers(MANAGER))
        assert created.status_code == 201, created.text
        conversation_id = created.json()["conversation_id"]
    posted = client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(MANAGER),
                         json={"target_agent_id": ORCH, "text": text})
    assert posted.status_code == 202, posted.text
    return conversation_id, posted.json()["request_id"]


def room(client, headers, conversation_id: str) -> list[dict]:
    """Mọi tin của hội thoại (Spec 055: cả tin giữa agent, có `thread_id`)."""
    response = client.get(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(MANAGER))
    assert response.status_code == 200, response.text
    return response.json()["items"]


def messages(client, headers, conversation_id: str) -> list[dict]:
    """Tin của luồng người ↔ agent gốc (không thuộc việc của agent con)."""
    return [item for item in room(client, headers, conversation_id) if not item["thread_id"]]


@pytest.fixture(autouse=True)
def fake_key(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")


def test_effect_wait_is_the_answer_with_report_then_shows_decision(sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    TemplateFlowModel.contexts, TemplateFlowModel.instructions = [], []
    monkeypatch.setattr(runner, "OpenAIModelPort", TemplateFlowModel)
    conversation_id, _ = start(client, headers, "Phân tích đơn xuất trễ ở kho-a (Spec 054).")
    with postgres_checkpointer(database_url) as cp:
        worker = worker_for(engine, cp, ORG)
        processed = worker.poll_once()
        assert processed.status == "waiting_human", processed

        items = messages(client, headers, conversation_id)
        # Spec 062 (D19): run gốc không có câu tiến độ platform dựng (model giả không viết chữ) — vết của lượt thay.
        assert [(item["kind"], item["author_ref"]) for item in items] == [("message", MANAGER), ("approval", ORCH)]
        answer = items[1]
        # Tin chờ duyệt = summary của đề xuất; observation/giới hạn ở report, không nối vào chữ.
        assert answer["text"] == "Kiểm tra đơn xuất trễ"
        assert answer["report"]["observations"][0]["statement"] == "Đơn xuất trễ ở kho-a tăng trong dữ liệu tổng hợp."
        assert answer["report"]["limitations"] == ["Dữ liệu tổng hợp."]
        assert "Đơn xuất trễ ở kho-a tăng" not in answer["text"] and answer["decision"] is None
        assert all(agent not in item["text"] for item in items[1:] for agent in AGENT_IDS)
        # Spec 055 §2: mỗi việc giao là một tin của agent gốc gửi @con (chữ = objective), ngay sau câu tiến độ.
        dialogue = [item for item in room(client, headers, conversation_id) if item["thread_id"]]
        delegations = [item for item in dialogue if item["kind"] == "delegation"]
        assert [item["author_ref"] for item in delegations] == [ORCH, ORCH]
        assert sorted(ref for item in delegations for ref in item["addressed_to"]) == [
            f"agent:{READER}", f"agent:{ANALYST}"]
        assert all(item["message_id"] == f"msg:{processed.run_id}:delegation:{item['thread_id']}"
                   for item in delegations)

        run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(MANAGER)).json()
        approval = client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers(MANAGER)).json()
        assert approval["task_effect"] == {
            "effect_type": "assign_task", "description": "Giao việc kiểm tra thực tế cho chuyên viên rà soát",
            "recipient_role": "reviewer", "recipient_role_title": "Chuyên viên rà soát tồn kho"}
        assert approval["recipient_ref"] == REVIEWER
        approve(client, headers, MANAGER, run["proposal_id"])

        # Quyết định hiện ngay trên đúng tin chờ duyệt (không phụ thuộc run đã chạy tiếp hay chưa).
        decided = next(item for item in messages(client, headers, conversation_id) if item["kind"] == "approval")
        assert decided["decision"]["choice"] == "approve" and decided["decision"]["actor_ref"] == MANAGER
        assert (decided["decision"]["proposal_id"], decided["decision"]["proposal_revision"]) == (
            run["proposal_id"], approval["revision"])

        done = worker.resume_decided_runs()[0]
        assert done.status == "succeeded", done
    # Review UX 04/10 (#12): phiếu duyệt của run đã hiện quyết định → không thêm câu "Đã chuyển việc…" lặp lại.
    final = messages(client, headers, conversation_id)
    assert [item["kind"] for item in final] == ["message", "approval"]
    assert final[-1]["decision"]["choice"] == "approve"
    assert final[-1]["decision"]["effect_status"] == "succeeded"  # Spec 081: effect task đã giao việc
    assert not any("Đã chuyển việc" in (item["text"] or "") for item in final)


CHILD_NOTE = "FIXTURE: stock-analyst đang đọc số liệu kho-a."


class NarratingModel(UnifiedFlowModel):
    """Như `UnifiedFlowModel`; lượt giao việc của điều phối có chữ (câu tiến độ), run con cũng viết chữ (Spec 055: câu
    tiến độ của con gửi cha)."""

    def decide(self, c):
        if c.agent_id == ORCH and not c.child_results:
            publish_model_text(NOTE)
        elif c.agent_id == ANALYST:
            publish_model_text(CHILD_NOTE)
        return super().decide(c)


def test_model_text_is_the_progress_note_and_never_reaches_history(sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    seed(engine, analyst_delegates_template())
    UnifiedFlowModel.contexts = []
    monkeypatch.setattr(runner, "OpenAIModelPort", NarratingModel)
    conversation_id, _ = start(client, headers, "Phân tích đơn xuất trễ ở kho-a.")
    with postgres_checkpointer(database_url) as cp:
        processed = runner.build_worker(engine, cp, settings_for()).poll_once()
    assert processed.status == "succeeded", processed

    items = messages(client, headers, conversation_id)
    assert [item["kind"] for item in items] == ["message", "progress", "result"]
    assert items[1]["text"] == NOTE and items[1]["run_id"] == processed.run_id
    # Spec 055 §2: câu tiến độ của run con (lượt gọi tool, lượt giao tiếp) là chữ model viết, gửi agent cha, thuộc việc
    # của nó; gắn request gốc.
    child_notes = [item for item in room(client, headers, conversation_id)
                   if item["kind"] == "progress" and item["thread_id"]]
    assert [(item["author_ref"], item["text"], item["addressed_to"]) for item in child_notes] == [
        (ANALYST, CHILD_NOTE, [f"agent:{ORCH}"]), (ANALYST, CHILD_NOTE, [f"agent:{ORCH}"])]
    assert {item["request_id"] for item in child_notes} == {items[0]["request_id"]}
    result = items[2]
    assert result["text"] == "Đã tổng hợp"
    assert [item["statement"] for item in result["report"]["observations"]] == [
        "Đơn xuất trễ ở kho-a theo số liệu tổng hợp."]

    # Request sau: history có câu trả lời kèm report nối dòng (model không mất số liệu), không có câu tiến độ.
    _, second = start(client, headers, "Còn kho-b thì sao?", conversation_id)
    history = services.history_for_request(MANAGER, request_id=second)
    texts = [item["text"] for item in history]
    assert texts == ["Phân tích đơn xuất trễ ở kho-a.", "Đã tổng hợp\nĐơn xuất trễ ở kho-a theo số liệu tổng hợp."]
    assert all(NOTE not in text and CHILD_NOTE not in text for text in texts)
    # DB test dùng chung: không để request sau xếp hàng trong `org-sample` (worker ở test sau nhận request cũ nhất của org).
    assert services.cancel_request(MANAGER, request_id=second, expected_version=0)

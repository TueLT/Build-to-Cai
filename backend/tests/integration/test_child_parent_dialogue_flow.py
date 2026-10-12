"""Trao đổi con ↔ cha và trí nhớ của con (Spec 055 §5, acceptance 11–13) trên PostgreSQL + HTTP + runner thật, Template
`_sample`, protocol native qua port OpenAI thật với client giả (`tests.sandbox_support`): không gọi OpenAI.

Model scripted, dữ liệu tổng hợp: chứng minh luồng platform (wait, message, history, budget, API), không chứng minh chất
lượng suy luận của model thật (phần model thật của acceptance 13 kiểm tay).
"""

import re
from dataclasses import replace
from datetime import timedelta

from sqlalchemy import select

from harness.coordination import runner
from harness.runtime.messages import platform_message
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import assignments, messages, run_tree_budgets, runs
from tests.sandbox_support import FakeOpenAI, function_call, native_context, native_response
from test_template_platform import ANALYST, CONFIG, MANAGER, ORCH, ORG, sample, seed  # noqa: F401

METRIC = {"metric_id": "don-xuat-tre", "window_start": "2026-09-08", "window_end": "2026-09-10",
          "dimensions": [{"name": "kho", "values": ["kho-a"]}], "baseline_ref": None}
QUESTION = "FIXTURE xét kho nào và cửa sổ ngày nào?"
ANSWER = "FIXTURE chỉ kho-a, 08–10/09."


class Script:
    """Model giả đọc đúng input native mà model thật nhận (context + phase + lời gọi trước của run)."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str, dict, dict]] = []
        self.calls = 0
        self.ask_requester = False  # lượt trả lời của ORCH hỏi requester thay vì tự trả lời
        self.continue_previous = False  # Spec 066 §2: ORCH tiếp nối việc đầu trong handed_tasks

    def __call__(self, request: dict):
        context = native_context(request)
        self.requests.append((context["agent_id"], context.get("phase"), request, context))
        name, args = self.plan(context)
        self.calls += 1
        return native_response(function_call(name, args, f"call_{self.calls}"))

    def plan(self, context: dict) -> tuple[str, dict]:
        agent, phase = context["agent_id"], context.get("phase")
        if agent == ORCH and phase == "answer_child":
            if self.ask_requester:
                return "ask_requester", {"question": "FIXTURE cần xét kho nào?"}
            assignment = re.search(r"assignment_id=(\S+?)\)", context["feedback"]).group(1)
            return "answer_child", {"assignment_id": assignment, "answer": ANSWER}
        if agent == ORCH and phase == "act":
            handed = context.get("handed_tasks") or []
            previous = handed[0].split(" · ")[0] if handed and self.continue_previous else None
            return "delegate", {"assignments": [
                {"delegation_key": "metrics", "target_agent_id": ANALYST, "objective": "FIXTURE phân tích đơn trễ",
                 "input_refs": [], "plan_step_id": None, "continue_task": previous}]}
        if agent == ORCH:
            return "final_answer", {"summary": "FIXTURE tổng hợp", "report": None}
        if "ask_parent" not in [name for name, _ in context.get("_native_calls", [])]:
            return "ask_parent", {"question": QUESTION}
        if not context.get("metrics_results"):
            return "metrics_query", METRIC
        refs = sorted({ref for result in context["metrics_results"] for ref in result["source_refs"]})
        return "final_answer", {"summary": "FIXTURE đơn trễ kho-a", "report": {
            "observations": [{"statement": "FIXTURE đơn xuất trễ kho-a", "claim_type": "metric", "source_refs": refs,
                              "metric_id": "don-xuat-tre", "formula_ref": None}],
            "hypotheses": [], "limitations": [], "recommended_action": None, "source_refs": refs}}

    def of(self, agent: str, after: int = 0) -> list[tuple[str, dict, dict]]:
        return [(phase, request, context) for who, phase, request, context in self.requests[after:] if who == agent]


def post(client, headers, conversation_id: str | None, text: str) -> str:
    if conversation_id is None:
        created = client.post("/api/v1/conversations", json={"target_agent_id": ORCH}, headers=headers(MANAGER))
        assert created.status_code == 201, created.text
        conversation_id = created.json()["conversation_id"]
    posted = client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(MANAGER),
                         json={"target_agent_id": ORCH, "text": text})
    assert posted.status_code == 202, posted.text
    return conversation_id


def tree(engine, root_run_id: str):
    with engine.connect() as conn:
        (assignment,) = conn.execute(select(assignments).where(assignments.c.parent_run_id == root_run_id)).all()
        steps = conn.execute(select(run_tree_budgets.c.model_steps).where(
            run_tree_budgets.c.root_run_id == root_run_id)).scalar_one()
        rows = conn.execute(select(messages).where(messages.c.thread_id == assignment.assignment_id)
                            .order_by(messages.c.sequence)).all()
    return assignment, steps, {row.message_id: row for row in rows}


def test_child_asks_parent_parent_or_requester_answers_and_redelegation_remembers(sample, engine, database_url,
                                                                                  monkeypatch):
    client, _, headers = sample
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    fake, script = FakeOpenAI(), Script()
    fake.responses.handler = script
    monkeypatch.setattr(runner, "OpenAI", lambda **kwargs: fake)
    settings = replace(runner.RunnerSettings(CONFIG, ORG, .1, 10, 1000, timedelta(hours=1), 100),
                       model_protocol="native")

    # --- Lượt 1: con hỏi, cha trả lời (acceptance 11, 12) ---
    conversation_id = post(client, headers, None, "FIXTURE phân tích đơn xuất trễ ở kho-a")
    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings)
        first = worker.poll_once()
    assert first.status == "succeeded", first
    asg1, steps, thread = tree(engine, first.run_id)
    ask_id = f"msg:{asg1.child_run_id}:ask_parent:1"
    answer_id = f"msg:{first.run_id}:answer_child:{asg1.assignment_id}:1"
    assert (thread[ask_id].author_ref, thread[ask_id].text, thread[ask_id].addressed_to) == (
        ANALYST, QUESTION, [f"agent:{ORCH}"])
    assert (thread[answer_id].author_ref, thread[answer_id].text, thread[answer_id].addressed_to) == (
        ORCH, ANSWER, [f"agent:{ANALYST}"])
    assert thread[answer_id].run_id == first.run_id and asg1.reference_assignment_ids == []

    orch = script.of(ORCH)
    assert [phase for phase, _, _ in orch] == ["act", "answer_child", "synthesize"]
    _, act_request, _ = orch[0]
    _, turn_request, turn_context = orch[1]
    assert QUESTION in turn_context["feedback"] and asg1.assignment_id in turn_context["feedback"]
    # Lượt trả lời: chỉ answer_child / ask_requester (không giao việc mới); danh sách tool không đổi (prompt cache).
    assert turn_request["tool_choice"] == {"type": "allowed_tools", "mode": "required", "tools": [
        {"type": "function", "name": "ask_requester"}, {"type": "function", "name": "answer_child"}]}
    assert turn_request["tools"] == act_request["tools"]
    assert "ask_parent" not in [tool["name"] for tool in act_request["tools"]]
    analyst = script.of(ANALYST)
    assert "ask_parent" in [tool["name"] for tool in analyst[0][1]["tools"]]
    assert [item["text"] for item in analyst[1][2]["history"]] == [QUESTION, ANSWER]
    # Acceptance 12: lượt trả lời tính vào ngân sách cây (ORCH 3 lượt + ANALYST 3 lượt).
    assert steps == len(script.requests) == 6

    view = client.get(f"/api/v1/conversations/{conversation_id}/threads/{asg1.assignment_id}",
                      headers=headers(MANAGER)).json()
    kinds = [(item["kind"], item["author_ref"]) for item in view["items"]]
    assert ("ask_parent", ANALYST) in kinds and ("answer_child", ORCH) in kinds
    assert view["reference_assignment_ids"] == [] and view["status"] == "done"
    main = client.get(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(MANAGER)).json()["items"]
    # Spec 055 §2: tin của việc có trong danh sách tin của hội thoại (web tự xếp), gắn `thread_id` của việc.
    dialogue = {item["message_id"]: item for item in main if item["message_id"] in {ask_id, answer_id}}
    assert {item["thread_id"] for item in dialogue.values()} == {asg1.assignment_id} and len(dialogue) == 2

    # --- Lượt 2: giao lại cùng agent, tiếp nối việc 1 (`continue_task`, Spec 066 §2 — thay liên kết tự động của Q19) →
    # trí nhớ của chuỗi + liên kết việc (acceptance 13); cha hỏi requester (acceptance 11) ---
    script.ask_requester = True
    script.continue_previous = True
    before = len(script.requests)
    post(client, headers, conversation_id, "FIXTURE kiểm tra lại đơn xuất trễ")
    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings)
        second = worker.poll_once()
        assert second.status == "waiting_human", second
        asg2, _, _ = tree(engine, second.run_id)
        assert asg2.reference_assignment_ids == [asg1.assignment_id] and asg2.thread_root_id == asg1.assignment_id
        (_, _, act_context), *_ = script.of(ORCH, before)
        assert act_context["handed_tasks"][0].startswith(f"{asg1.assignment_id} · ")
        child = client.get(f"/api/v1/runs/{asg2.child_run_id}", headers=headers(MANAGER)).json()
        assert child["status"] == "waiting_parent" and child["wait_reason"] is None
        threads = client.get(f"/api/v1/conversations/{conversation_id}/threads", headers=headers(MANAGER)).json()
        summary = next(item for item in threads["items"] if item["thread_id"] == asg2.assignment_id)
        assert (summary["status"], summary["with_state"], summary["with_ref"]) == ("waiting_parent", "parent_answer",
                                                                                  ORCH)
        assert summary["reference_assignment_ids"] == [asg1.assignment_id]
        assert summary["thread_root_id"] == asg1.assignment_id

        # Con nhớ việc trước của chính nó (câu hỏi, câu trả lời, kết quả) — không phải history của cha.
        (_, _, remembered), *_ = script.of(ANALYST, before)
        texts = [item["text"] for item in remembered["history"]]
        # Spec 055 §2: tin giao việc (cha → @con, chữ = objective) cũng là tin của việc cũ gửi con.
        assert texts[0] == asg1.objective and texts[1:3] == [QUESTION, ANSWER]
        assert any("FIXTURE đơn trễ kho-a" in text for text in texts)
        (_, _, root_context), *_ = script.of(ORCH, before)
        assert not any(item["text"] in {QUESTION, ANSWER} for item in root_context.get("history", []))

        root = client.get(f"/api/v1/runs/{second.run_id}", headers=headers(MANAGER)).json()
        assert root["status"] == "waiting_human" and root["wait_reason"] == "input"
        replied = client.post(f"/api/v1/runs/{second.run_id}/replies", headers=headers(MANAGER), json={
            "wait_id": root["wait_id"], "wait_revision": root["wait_revision"], "text": "FIXTURE kho-b"})
        assert replied.status_code == 202, replied.text
        resumed = worker.resume_replied_runs()
    assert [item.status for item in resumed] == ["succeeded"]
    _, steps, thread = tree(engine, second.run_id)
    answer = thread[f"msg:{second.run_id}:answer_child:{asg2.assignment_id}:1"]
    assert (answer.author_ref, answer.text) == (ORCH, "FIXTURE kho-b")
    after_answer = script.of(ANALYST, before)[1][2]["history"][-1]
    assert after_answer == {"author_ref": MANAGER,
                            "text": platform_message("ask_parent.requester_answer", text="FIXTURE kho-b"),
                            **({"source_refs": after_answer["source_refs"]} if "source_refs" in after_answer else {})}
    assert steps == len(script.requests) - before == 6
    with engine.connect() as conn:
        statuses = dict(conn.execute(select(runs.c.run_id, runs.c.status).where(
            runs.c.run_id.in_([second.run_id, asg2.child_run_id]))).all())
    assert set(statuses.values()) == {"succeeded"}

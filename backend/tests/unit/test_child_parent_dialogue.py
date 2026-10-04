"""Trao đổi con ↔ cha (Spec 055 §5) trên harness in-memory của `test_harness_topology` (port giả, dữ liệu FIXTURE).

Con hỏi cha (`ask_parent`) → run con `waiting_parent`, cha một lượt trả lời (`answer_child`) hoặc hỏi requester và câu
trả lời của người tới con; lượt trả lời tính vào ngân sách cây, không giao việc mới; nhiều con hỏi cùng lúc thì câu sau
chờ câu trước. Integration trên PostgreSQL + protocol native: `tests/integration/test_child_parent_dialogue_flow.py`.
"""

import re

import test_harness_topology as topo
from harness.coordination.graphs import MAX_PARENT_QUESTIONS, thread_config
from harness.runtime.messages import platform_message
from harness.runtime.types import (
    AnswerChildOutcome, AskParentOutcome, DelegateOutcome, DelegationRequest, HumanRequestOutcome, ModelContext,
)
from test_unified_graph import MemoryTreeBudget


def assignment_of(ctx: ModelContext) -> str:
    return re.search(r"assignment_id=(\S+?)\)", ctx.feedback or "").group(1)


def ask_first(then):
    """Lượt đầu của run con hỏi cha; có câu trả lời trong history thì làm như cũ."""
    return lambda ctx: AskParentOutcome(question=f"FIXTURE {ctx.agent_id} hỏi phạm vi") if not ctx.history else then(ctx)


def answer(ctx: ModelContext):
    return AnswerChildOutcome(assignment_id=assignment_of(ctx), answer="FIXTURE chỉ xét kho-a")


def run_of(h, agent_id: str):
    return next(run for run in h.runs.rows.values() if run.agent_id == agent_id)


def history_of(h, run_id: str) -> list[dict]:
    return h.graphs[h.runs.get(run_id).agent_id].get_state(thread_config(run_id)).values.get("history", [])


def test_child_asks_parent_parent_answers_and_child_continues_within_tree_budget():
    journal: list[str] = []
    runs = topo.FakeRunStore(journal)
    budget = MemoryTreeBudget(runs, limit=50)
    h = topo.make_harness({(topo.KB, "act"): ask_first(topo.kb_act), (topo.COORDINATOR, "answer_child"): answer},
                          runs=runs, tree_budget=budget)
    root = topo.run_to_approval(h)

    assert root.status == "waiting_human" and root.wait_reason == "approval"
    assert h.model.phases(topo.COORDINATOR) == ["act", "answer_child", "synthesize"]
    turn = next(ctx for ctx in h.model.calls if ctx.phase == "answer_child")
    assert "FIXTURE FIXTURE_kb_specialist hỏi phạm vi" in turn.feedback and not turn.can_ask_parent
    kb = run_of(h, topo.KB)
    assert kb.status == "succeeded" and kb.wait_id is None
    assert history_of(h, kb.run_id) == [
        {"author_ref": topo.KB, "text": "FIXTURE FIXTURE_kb_specialist hỏi phạm vi"},
        {"author_ref": topo.COORDINATOR, "text": "FIXTURE chỉ xét kho-a"}]
    assert [ctx.can_ask_parent for ctx in h.model.calls if ctx.agent_id == topo.KB] == [True, True, True]
    # Acceptance 12: lượt trả lời là một lượt model của cây (act, trả lời, tổng hợp + 2 lượt SP + 3 lượt KB).
    assert budget.used == {root.run_id: 8}
    state = h.coordinator_graph.get_state(thread_config(root.run_id)).values
    assert state["child_question"] is None and state["waiting_delegations"] is None
    assert len(state["child_results"]) == 2


def test_parent_asks_requester_and_human_answer_reaches_child():
    ask_human = lambda ctx: HumanRequestOutcome(wait_reason="input", question="FIXTURE kho nào cần xét?")
    h = topo.make_harness({(topo.KB, "act"): ask_first(topo.kb_act), (topo.COORDINATOR, "answer_child"): ask_human})
    root = topo.run_to_approval(h)

    kb = run_of(h, topo.KB)
    assert root.status == "waiting_human" and root.wait_reason == "input"
    assert root.output["question"] == "FIXTURE kho nào cần xét?"
    assert kb.status == "waiting_parent" and kb.wait_reason == "parent" and kb.wait_id == f"{kb.run_id}:ask_parent:1"
    assert kb.output == {"question": "FIXTURE FIXTURE_kb_specialist hỏi phạm vi", "publish_to_conversation": True}

    root = h.coordinator.reply(root.run_id, wait_id=root.wait_id, wait_revision=root.wait_revision,
                               actor_id=topo.FIXTURE_INITIATOR, text="FIXTURE kho-b")
    assert root.status == "waiting_human" and root.wait_reason == "approval"
    assert run_of(h, topo.KB).status == "succeeded"
    assert history_of(h, kb.run_id)[-1] == {
        "author_ref": topo.FIXTURE_INITIATOR,
        "text": platform_message("ask_parent.requester_answer", text="FIXTURE kho-b")}
    assert h.model.phases(topo.COORDINATOR) == ["act", "answer_child", "synthesize"]


def test_second_child_question_waits_until_parent_is_free():
    ask_human_once = lambda ctx: (HumanRequestOutcome(wait_reason="input", question="FIXTURE hỏi người")
                                  if "sharepoint" in ctx.feedback else answer(ctx))
    h = topo.make_harness({(topo.SHAREPOINT, "act"): ask_first(topo.sharepoint_act),
                           (topo.KB, "act"): ask_first(topo.kb_act),
                           (topo.COORDINATOR, "answer_child"): ask_human_once})
    root = topo.run_to_approval(h)

    # SP hỏi trước, cha hỏi requester; KB hỏi khi cha đang chờ người → câu của KB chờ, không đánh thức cha lần hai.
    assert root.status == "waiting_human" and root.wait_reason == "input"
    assert run_of(h, topo.SHAREPOINT).status == "waiting_parent" and run_of(h, topo.KB).status == "waiting_parent"
    assert h.model.phases(topo.COORDINATOR) == ["act", "answer_child"]

    root = h.coordinator.reply(root.run_id, wait_id=root.wait_id, wait_revision=root.wait_revision,
                               actor_id=topo.FIXTURE_INITIATOR, text="FIXTURE trả lời")
    assert h.model.phases(topo.COORDINATOR) == ["act", "answer_child", "answer_child", "synthesize"]
    assert run_of(h, topo.SHAREPOINT).status == "succeeded" and run_of(h, topo.KB).status == "succeeded"
    assert history_of(h, run_of(h, topo.KB).run_id)[-1] == {"author_ref": topo.COORDINATOR,
                                                             "text": "FIXTURE chỉ xét kho-a"}
    assert root.status == "waiting_human" and root.wait_reason == "approval"


def test_answer_turn_cannot_delegate_and_child_gets_platform_answer():
    delegate = lambda ctx: DelegateOutcome(assignments=[DelegationRequest(
        delegation_key="more", target_agent_id=topo.SHAREPOINT, objective="FIXTURE việc mới",
        allowed_scope_ref="FIXTURE_scope")])
    h = topo.make_harness({(topo.KB, "act"): ask_first(topo.kb_act), (topo.COORDINATOR, "answer_child"): delegate})
    root = topo.run_to_approval(h)

    turns = [ctx for ctx in h.model.calls if ctx.phase == "answer_child"]
    assert len(turns) == 2  # sửa một lần rồi platform trả lời thay
    assert "Không giao việc mới" in turns[1].feedback
    kb = run_of(h, topo.KB)
    assert history_of(h, kb.run_id)[-1]["text"] == platform_message("ask_parent.no_answer")
    assert [item.delegation_key for item in h.assignments.list_for_parent(root.run_id)] == ["metrics", "knowledge"]
    assert root.status == "waiting_human" and root.wait_reason == "approval"


def test_root_cannot_ask_parent_and_child_question_count_is_capped():
    h = topo.make_harness({(topo.COORDINATOR, "act"): lambda ctx: AskParentOutcome(question="FIXTURE?")})
    root = topo.start(h)
    assert root.status == "succeeded" and root.output["partial"]["reason"] == "model_output_invalid"
    assert platform_message("ask_parent.root_only") in h.model.calls[1].feedback

    always = lambda ctx: AskParentOutcome(question=f"FIXTURE câu {len(ctx.history) // 2 + 1}")
    h = topo.make_harness({(topo.KB, "act"): always, (topo.COORDINATOR, "answer_child"): answer})
    topo.run_to_approval(h)
    kb = run_of(h, topo.KB)
    assert h.model.phases(topo.COORDINATOR).count("answer_child") == MAX_PARENT_QUESTIONS
    assert kb.status == "succeeded" and kb.output["partial"]["reason"] == "model_output_invalid"
    assert len(history_of(h, kb.run_id)) == 2 * MAX_PARENT_QUESTIONS

"""Tranh luận có điều phối (Spec 019) trên graph hợp nhất với port giả (dữ liệu FIXTURE tổng hợp).

Moderator (khai `interaction.mode: debate`) mở tranh luận giữa hai participant; platform chạy các vòng
tất định bằng child run song song, moderator đánh giá đồng thuận/tổng hợp, requester phân xử. Integration
trên PostgreSQL + Template `_sample_debate`: `tests/integration/test_debate_flow.py`.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

import pytest
from langgraph.checkpoint.memory import InMemorySaver

import test_harness_topology as topo
from harness.coordination.graphs import build_agent_graph, thread_config
from harness.coordination.orchestrator import Coordinator
from harness.runtime.debate import is_debate_judgment_wait, parse_judgment, round_key
from harness.runtime.types import (
    ChildResult, DebateAssessmentOutcome, DebateConfig, DebatePosition, DebateState, DebateSummaryOutcome, DelegateOutcome,
    DelegationRequest, DisputedPoint, Evidence, EffectPayload, FinalOutcome, HumanRequestOutcome, KnowledgeQuery,
    KnowledgeResult, ModelContext, Observation, OpenDebateOutcome, ProposalDraft, Report, SourceRef,
    ToolRequestOutcome,
)
from test_unified_graph import MemoryTreeBudget

MODERATOR, PRO, CON = "FIXTURE_moderator", "FIXTURE_pro", "FIXTURE_con"
QUESTION = "FIXTURE nên chọn phương án nào?"
MODERATOR_SECRET = "FIXTURE_lich_su_rieng_cua_moderator"


def _source(source_id: str, label: str) -> SourceRef:
    return SourceRef(source_id=source_id, connection_ref="FIXTURE_conn", provider="fixture", locator=source_id,
                     source_version="v1", content_hash="sha256:FIXTURE", citation_ref=label, synthetic=True,
                     access_ref="FIXTURE_access")


PRO_SOURCE = _source("FIXTURE_pro_doc", "Tài liệu A §1")
CON_SOURCE = _source("FIXTURE_con_doc", "Tài liệu B §2")
PRO_EXCERPT = "FIXTURE nội dung chỉ bên A đọc được"
CON_EXCERPT = "FIXTURE nội dung chỉ bên B đọc được"


class SourcePort:
    """KnowledgePort giả trả đúng một nguồn cho participant."""

    def __init__(self, source: SourceRef, excerpt: str):
        self.source, self.excerpt = source, excerpt

    def retrieve_evidence(self, query: KnowledgeQuery, *, scope_ref: str, approved_corpora=frozenset()):
        return KnowledgeResult(corpus_refs=["FIXTURE_corpus"], status="ok", query_id="FIXTURE_q", evidence=[Evidence(
            evidence_id=f"ev-{self.source.source_id}", source_ref=self.source, passage_locator="§1",
            excerpt=self.excerpt, retrieved_at=datetime(2000, 1, 1, tzinfo=timezone.utc))])


def round_of(ctx: ModelContext) -> int:
    return next(n for n in range(1, 10) if f"vòng {n}/" in ctx.objective)


def participant(source: SourceRef, *, ghost: bool = False):
    """Vòng nào cũng truy xuất nguồn của mình rồi trả lập luận cite nguồn đó (summary = lập luận)."""
    def act(ctx: ModelContext):
        if not ctx.knowledge_results:
            return ToolRequestOutcome(tool="retrieve_evidence", knowledge_query=KnowledgeQuery(query="FIXTURE"))
        cited = "FIXTURE_nguon_khong_co" if ghost else source.source_id
        return FinalOutcome(summary=f"{ctx.agent_id} lập luận vòng {round_of(ctx)}", report=Report(
            observations=[Observation(statement="FIXTURE quan sát", claim_type="observation", source_refs=[cited])],
            source_refs=[cited]))
    return act


def summary_outcome(ctx: ModelContext):
    return DebateSummaryOutcome(
        agreed_points=["FIXTURE điểm chung"],
        disputed_points=[DisputedPoint(point="FIXTURE chi phí", positions=[
            DebatePosition(participant_id=PRO, position="A rẻ hơn", source_refs=[PRO_SOURCE.source_id, "FIXTURE_ghost"]),
            DebatePosition(participant_id=CON, position="B bền hơn", source_refs=[CON_SOURCE.source_id])])],
        recommendation="FIXTURE khuyến nghị", conclusion="FIXTURE moderator chọn B")


def moderator_act(ctx: ModelContext):
    if ctx.debate is None:
        assert ctx.debate_option is not None
        return OpenDebateOutcome(question=QUESTION)
    return FinalOutcome(summary=f"FIXTURE kết luận sau phân xử: {[j.choice for j in ctx.debate.judgments]}")


class Access:
    """DebateSourceAccessPort giả: PRO đọc được nguồn của CON; CON không đọc được nguồn của PRO."""

    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    def readable(self, run_id: str, agent_id: str, source_id: str) -> bool:
        self.calls.append((agent_id, source_id))
        return agent_id == PRO and source_id == CON_SOURCE.source_id


@dataclass
class DebateHarness:
    coordinator: Coordinator
    model: topo.FakeModel
    runs: topo.FakeRunStore
    assignments: topo.FakeAssignmentStore
    graphs: dict[str, Any]
    journal: list[str]
    saved: list[dict[str, Any]]


class Recorder:
    def __init__(self, saved):
        self.saved = saved

    def save(self, run, debate):
        self.saved.append(debate)


def make(script: dict[tuple[str, str], Callable], *, config: DebateConfig, tree_budget=None, access=None,
         pro=None, con=None, effect_catalog=topo.FIXTURE_CATALOG):
    journal: list[str] = []
    base = {(MODERATOR, "act"): moderator_act, (MODERATOR, "debate_summarize"): summary_outcome,
            (MODERATOR, "debate_assess"): lambda ctx: DebateAssessmentOutcome(consensus=False),
            (PRO, "act"): pro or participant(PRO_SOURCE), (CON, "act"): con or participant(CON_SOURCE)}
    model = topo.FakeModel(journal, base | script)
    saver = InMemorySaver()
    runs = topo.FakeRunStore(journal) if tree_budget is None else tree_budget.runs
    common = dict(model=model, checkpointer=saver, effect=topo.FakeEffectPort(), effect_catalog=effect_catalog,
                  tree_budget=tree_budget)
    graphs = {
        MODERATOR: build_agent_graph(**common, debate=config, debate_access=access),
        PRO: build_agent_graph(**common, knowledge=SourcePort(PRO_SOURCE, PRO_EXCERPT)),
        CON: build_agent_graph(**common, knowledge=SourcePort(CON_SOURCE, CON_EXCERPT)),
    }
    assignments = topo.FakeAssignmentStore(journal)
    counter = iter(range(1, 10_000))
    saved: list[dict[str, Any]] = []
    coordinator = Coordinator(coordinator_agent_id=MODERATOR, graphs=graphs, runs=runs, assignments=assignments,
                              new_id=lambda prefix: f"{prefix}_{next(counter)}",
                              delegates={MODERATOR: (PRO, CON)}, debates=Recorder(saved))
    return DebateHarness(coordinator, model, runs, assignments, graphs, journal, saved)


def start(h: DebateHarness, *, drive: bool = True):
    run = h.coordinator.start_run(org_id=topo.ORG, initiator_id=topo.FIXTURE_INITIATOR, objective="FIXTURE hỏi",
                                  scope_ref="FIXTURE_scope",
                                  history=[{"author_ref": topo.FIXTURE_INITIATOR, "text": MODERATOR_SECRET}])
    if drive:
        h.coordinator.dispatch_pending(run.run_id)
    return h.runs.get(run.run_id)


def debate_of(h: DebateHarness, run_id: str) -> DebateState:
    return DebateState.model_validate(h.graphs[MODERATOR].get_state(thread_config(run_id)).values["debate"])


def calls(h: DebateHarness, agent_id: str, round_number: int | None = None) -> list[ModelContext]:
    return [c for c in h.model.calls if c.agent_id == agent_id
            and (round_number is None or f"vòng {round_number}/" in c.objective)]


def objective(h: DebateHarness, agent_id: str, round_number: int) -> str:
    return calls(h, agent_id, round_number)[0].objective


def reply(h: DebateHarness, run, text: str, judgment: dict | None = None):
    resumed = h.coordinator.reply(run.run_id, wait_id=run.wait_id, wait_revision=run.wait_revision,
                                  actor_id=topo.FIXTURE_INITIATOR, text=text, judgment=judgment)
    h.coordinator.dispatch_pending(run.run_id)
    return h.runs.get(resumed.run_id)


MAX_ROUNDS = DebateConfig(participants=(PRO, CON), max_rounds=3, stop="max_rounds", judge="moderator")
CONSENSUS = DebateConfig(participants=(PRO, CON), max_rounds=3, stop="consensus_or_max_rounds", judge="requester")


# --- Acceptance 2: 2 bên × 3 vòng ---


def test_two_participants_three_rounds_parallel_inputs_and_no_moderator_history():
    h = make({}, config=MAX_ROUNDS)
    run = start(h, drive=False)

    # Vòng 1: mọi participant được ghi assignment trước khi child nào chạy (dispatch song song).
    assert run.status == "waiting_children" and run.output == {"debate_round": 1}
    first = h.assignments.list_for_parent(run.run_id)
    assert {a.delegation_key for a in first} == {round_key(1, PRO), round_key(1, CON)}
    assert all(a.status == "pending_dispatch" for a in first) and calls(h, PRO) == calls(h, CON) == []
    h.coordinator.dispatch_pending(run.run_id)
    run = h.runs.get(run.run_id)

    assert run.status == "succeeded"
    debate = debate_of(h, run.run_id)
    assert [r.round for r in debate.rounds] == [1, 2, 3] and debate.end_reason == "max_rounds"
    assert {a.participant_id for r in debate.rounds for a in r.arguments} == {PRO, CON}
    # stop: max_rounds → không đánh giá đồng thuận, luôn chạy đủ vòng.
    assert h.model.phases(MODERATOR) == ["act", "debate_summarize", "act"]

    # Vòng 1 chỉ có câu hỏi; vòng n nhận đúng lập luận + citation của bên kia ở vòng n−1.
    assert QUESTION in objective(h, PRO, 1) and "lập luận vòng" not in objective(h, PRO, 1)
    for n in (2, 3):
        pro, con = objective(h, PRO, n), objective(h, CON, n)
        assert f"{CON} lập luận vòng {n - 1}" in pro and f"{PRO} lập luận vòng {n - 1}" in pro  # của mình + bên kia
        assert f"{CON} lập luận vòng {n - 2}" not in pro or n == 2
        assert f"[{CON_SOURCE.citation_ref}] ({CON_SOURCE.source_id})" in pro
        assert f"[{PRO_SOURCE.citation_ref}] ({PRO_SOURCE.source_id})" in con
    assert f"{CON} lập luận vòng 1" not in objective(h, PRO, 3)
    # Không bao giờ nhận history hay objective của moderator.
    for agent_id in (PRO, CON):
        for ctx in calls(h, agent_id):
            assert ctx.history == [] and MODERATOR_SECRET not in ctx.objective and "FIXTURE hỏi" not in ctx.objective
    children = [r for r in h.runs.rows.values() if r.parent_run_id == run.run_id]
    assert len(children) == 6 and all(r.status == "succeeded" for r in children)
    # Trạng thái được lưu bền sau mỗi lượt (vòng, tổng hợp).
    assert h.saved and DebateState.model_validate(h.saved[-1]).rounds_completed == 3


def test_participant_objective_carries_other_side_citation_content_only_when_readable():
    access = Access()
    h = make({}, config=MAX_ROUNDS.model_copy(update={"max_rounds": 2}), access=access)
    start(h)

    pro_round2, con_round2 = objective(h, PRO, 2), objective(h, CON, 2)
    assert CON_EXCERPT in pro_round2  # PRO có quyền đọc nguồn của CON
    assert f"[{PRO_SOURCE.citation_ref}] ({PRO_SOURCE.source_id})" in con_round2
    assert PRO_EXCERPT not in con_round2 and "không có quyền đọc nguồn này" in con_round2
    assert (CON, PRO_SOURCE.source_id) in access.calls and (PRO, CON_SOURCE.source_id) in access.calls


def test_without_access_port_only_citation_labels_are_shown():
    h = make({}, config=MAX_ROUNDS.model_copy(update={"max_rounds": 2}))
    start(h)
    assert CON_EXCERPT not in objective(h, PRO, 2) and PRO_EXCERPT not in objective(h, CON, 2)


# --- Acceptance 3: đồng thuận dừng sớm ---


def test_consensus_at_round_two_stops_early():
    assess = lambda ctx: DebateAssessmentOutcome(consensus=ctx.debate.rounds_completed == 2,
                                                  agreed_points=["FIXTURE đồng ý"], open_points=[])
    h = make({(MODERATOR, "debate_assess"): assess}, config=CONSENSUS.model_copy(update={"judge": "moderator"}))
    run = start(h)

    debate = debate_of(h, run.run_id)
    assert run.status == "succeeded"
    assert debate.rounds_completed == 2 and debate.end_reason == "consensus"
    assert [(a.round, a.consensus) for a in debate.assessments] == [(1, False), (2, True)]
    assert h.model.phases(MODERATOR) == ["act", "debate_assess", "debate_assess", "debate_summarize", "act"]
    assert calls(h, PRO, 3) == []


def test_stop_max_rounds_runs_all_rounds_even_if_model_would_agree():
    h = make({(MODERATOR, "debate_assess"): lambda ctx: DebateAssessmentOutcome(consensus=True)}, config=MAX_ROUNDS)
    run = start(h)
    assert debate_of(h, run.run_id).rounds_completed == 3 and "debate_assess" not in h.model.phases(MODERATOR)


def test_invalid_assessment_counts_as_no_consensus():
    h = make({(MODERATOR, "debate_assess"): lambda ctx: FinalOutcome(summary="FIXTURE sai loại")},
             config=CONSENSUS.model_copy(update={"judge": "moderator", "max_rounds": 2}))
    run = start(h)
    debate = debate_of(h, run.run_id)
    assert debate.rounds_completed == 2 and debate.assessments[0].consensus is False and debate.assessments[0].note


# --- Acceptance 5: phân xử ---


def waiting_for_judgment(h: DebateHarness, config=CONSENSUS):
    run = start(h)
    assert (run.status, run.wait_reason) == ("waiting_human", "input")
    assert is_debate_judgment_wait(run.wait_id) and run.wait_revision == 1
    assert QUESTION in run.output["question"] and "phân xử" in run.output["question"]
    return run


def test_judge_requester_waits_and_side_choice_is_data_for_moderator():
    h = make({}, config=CONSENSUS)
    run = waiting_for_judgment(h)
    debate = debate_of(h, run.run_id)
    assert debate.status == "awaiting_judgment" and debate.rounds_completed == 3 and debate.summary.recommendation
    # Moderator không tự kết luận khi requester phân xử.
    assert debate.summary.conclusion is None
    # Citation moderator nêu mà không có trong cây bị bỏ.
    assert debate.summary.disputed_points[0].positions[0].source_refs == [PRO_SOURCE.source_id]

    done = reply(h, run, "Chọn A", {"choice": "side", "participant_id": PRO})
    assert done.status == "succeeded"
    final = calls(h, MODERATOR)[-1]
    assert final.phase == "act" and final.debate.judgments[-1].choice == "side"
    assert final.debate.judgments[-1].participant_id == PRO
    assert (final.history[-1].author_ref, final.history[-1].text) == (topo.FIXTURE_INITIATOR, "Chọn A")
    assert debate_of(h, run.run_id).status == "concluded"


def test_other_conclusion_by_free_text_reply():
    h = make({}, config=CONSENSUS)
    run = waiting_for_judgment(h)
    done = reply(h, run, "FIXTURE kết luận khác của requester")
    judgment = debate_of(h, run.run_id).judgments[-1]
    assert done.status == "succeeded" and judgment.choice == "conclusion"
    assert judgment.text == "FIXTURE kết luận khác của requester"


def test_more_round_allowed_then_refused_at_max_rounds():
    config = CONSENSUS.model_copy(update={"max_rounds": 2})
    h = make({(MODERATOR, "debate_assess"): lambda ctx: DebateAssessmentOutcome(consensus=True)}, config=config)
    run = waiting_for_judgment(h)
    assert debate_of(h, run.run_id).rounds_completed == 1  # đồng thuận ngay vòng 1

    run = reply(h, run, "Thêm một vòng", {"choice": "more_round"})
    debate = debate_of(h, run.run_id)
    assert debate.rounds_completed == 2 and debate.end_reason == "max_rounds"
    assert (run.status, run.wait_revision) == ("waiting_human", 2) and is_debate_judgment_wait(run.wait_id)
    assert len(calls(h, PRO, 2)) >= 1

    refused = reply(h, run, "Thêm nữa", {"choice": "more_round"})
    assert (refused.status, refused.wait_revision) == ("waiting_human", 3)
    assert "không thêm vòng được" in refused.output["question"]
    assert debate_of(h, run.run_id).rounds_completed == 2 and calls(h, PRO, 3) == []

    done = reply(h, refused, "Chọn B", {"choice": "side", "participant_id": CON})
    assert done.status == "succeeded"
    assert [j.choice for j in debate_of(h, run.run_id).judgments] == ["more_round", "side"]


def test_invalid_side_is_asked_again():
    h = make({}, config=CONSENSUS)
    run = waiting_for_judgment(h)
    again = reply(h, run, "Chọn người lạ", {"choice": "side", "participant_id": "FIXTURE_unknown"})
    assert (again.status, again.wait_revision) == ("waiting_human", 2)
    assert "không hợp lệ" in again.output["question"]


def test_judge_moderator_does_not_wait():
    h = make({}, config=CONSENSUS.model_copy(update={"judge": "moderator"}))
    run = start(h)
    debate = debate_of(h, run.run_id)
    assert run.status == "succeeded" and debate.status == "concluded" and debate.judgments == []
    assert debate.summary.conclusion == "FIXTURE moderator chọn B"
    assert not any(r.status == "waiting_human" for r in h.runs.rows.values())


# --- Acceptance 6: hết budget cây giữa tranh luận ---


def budget_harness(limit: int, config=CONSENSUS):
    runs = topo.FakeRunStore([])
    budget = MemoryTreeBudget(runs, limit=limit)
    no_tool = lambda ctx: FinalOutcome(summary=f"{ctx.agent_id} lập luận vòng {round_of(ctx)}")
    return make({}, config=config, tree_budget=budget, pro=no_tool, con=no_tool), budget


def round_partials(h: DebateHarness, run_id: str, round_number: int) -> dict[str, Any]:
    """Lý do dừng sớm (Spec 036) của từng bên trong một vòng, theo kết quả con đã giao cho moderator."""
    results = [ChildResult.model_validate(item.result) for item in h.assignments.list_for_parent(run_id)
               if item.delegation_key.startswith(f"debate:r{round_number}:")]
    return {item.agent_id: item.partial.model_dump() if item.partial else None for item in results}


@pytest.mark.parametrize("limit, stopped_in", [(5, "participant"), (3, "assessment")])
def test_tree_budget_mid_debate_ends_with_summary_and_limitation(limit, stopped_in):
    # Lượt: moderator mở (1), vòng 1: PRO (2), CON (3), đánh giá (4), vòng 2: PRO (5) là lượt cuối của cây, CON hết
    # budget. Spec 036: bên hết budget trả kết quả một phần (không failed); tranh luận vẫn dừng với phần đã có.
    h, budget = budget_harness(limit)
    run = start(h)

    assert run.status == "succeeded", run.failure
    debate = debate_of(h, run.run_id)
    assert debate.end_reason == "tree_budget" and debate.status == "concluded"
    assert debate.summary.platform_generated and "CAI_RUN_TREE_MAX_MODEL_STEPS" in debate.summary.limitations[0]
    assert "CAI_RUN_TREE_MAX_MODEL_STEPS" in run.output["summary"]
    assert run.output["partial"]["reason"] == "budget_exhausted"
    assert all(r.status == "succeeded" for r in h.runs.rows.values())  # không treo, không failed
    assert budget.used[run.run_id] == limit
    if stopped_in == "participant":
        partials = round_partials(h, run.run_id, 2)
        assert partials[PRO] == {"reason": "budget_exhausted", "budget": "tree_steps", "finished_by": "model"}
        assert partials[CON] == {"reason": "budget_exhausted", "budget": "tree_steps", "finished_by": "platform"}
    else:
        # CON dùng lượt cuối của cây ở vòng 1: không còn lượt cho đánh giá; tranh luận dừng sau vòng 1.
        assert debate.rounds_completed == 1
        assert round_partials(h, run.run_id, 1)[CON]["finished_by"] == "model"


def test_tree_budget_last_step_of_participant_answers_instead_of_asking():
    """Lượt cuối của cây rơi vào participant định hỏi requester: lượt cuối không hỏi thêm, trả phần đã có; bên kia
    không còn lượt (platform tự lập kết quả một phần); moderator vẫn kết thúc, không run nào treo."""
    runs = topo.FakeRunStore([])
    budget = MemoryTreeBudget(runs, limit=2)
    asks = lambda ctx: HumanRequestOutcome(wait_reason="input", question="FIXTURE cần thêm?")
    h = make({}, config=CONSENSUS, tree_budget=budget, pro=asks,
             con=lambda ctx: FinalOutcome(summary="FIXTURE CON"))
    run = start(h)

    assert run.status == "succeeded"
    debate = debate_of(h, run.run_id)
    assert debate.end_reason == "tree_budget"
    assert {a.participant_id: a.status for a in debate.rounds[0].arguments} == {PRO: "succeeded", CON: "succeeded"}
    partials = round_partials(h, run.run_id, 1)
    assert partials[PRO]["finished_by"] == "model" and partials[CON]["finished_by"] == "platform"
    assert not any(r.status == "waiting_human" for r in h.runs.rows.values())


# --- Acceptance 7: evidence rule cho lập luận participant; effect sau tranh luận cần duyệt ---


def test_evidence_rule_applies_to_participant_argument():
    h = make({(PRO, "repair"): participant(PRO_SOURCE, ghost=True)},
             config=MAX_ROUNDS.model_copy(update={"max_rounds": 1}), pro=participant(PRO_SOURCE, ghost=True))
    run = start(h)

    assert run.status == "succeeded"
    pro_run = next(r for r in h.runs.rows.values() if r.agent_id == PRO)
    # AB-14: còn vi phạm sau lượt sửa → lượt cuối không tool; lập luận cite nguồn không có không vào tranh luận.
    assert pro_run.status == "succeeded" and pro_run.output["partial"]["reason"] == "model_output_invalid"
    assert h.model.phases(PRO)[-2:] == ["repair", "finalize"]
    argument = next(a for a in debate_of(h, run.run_id).rounds[0].arguments if a.participant_id == PRO)
    assert argument.status == "succeeded" and argument.citations == []


def test_effect_after_debate_still_needs_human_approval():
    proposal = ProposalDraft(action=topo.FIXTURE_EFFECT, recipient_ref=topo.FIXTURE_RECIPIENT, payload=EffectPayload(
        title="FIXTURE ghi nhận", summary="FIXTURE theo phân xử",
        observations=[Observation(statement="FIXTURE theo A", claim_type="observation",
                                  source_refs=[PRO_SOURCE.source_id])], source_refs=[PRO_SOURCE.source_id]))

    def after_judgment(ctx: ModelContext):
        if ctx.debate is None:
            return OpenDebateOutcome(question=QUESTION)
        return HumanRequestOutcome(wait_reason="approval", proposal=proposal)

    h = make({(MODERATOR, "act"): after_judgment}, config=CONSENSUS)
    run = waiting_for_judgment(h)
    waiting = reply(h, run, "Chọn A", {"choice": "side", "participant_id": PRO})

    assert (waiting.status, waiting.wait_reason) == ("waiting_human", "approval")
    assert waiting.proposal["action"] == topo.FIXTURE_EFFECT
    assert h.graphs[MODERATOR].get_state(thread_config(run.run_id)).values.get("receipt") is None


# --- Acceptance 8: crash giữa hai vòng ---


def test_lost_wakeup_between_rounds_is_resumed_once(monkeypatch):
    h = make({}, config=MAX_ROUNDS)
    run = start(h, drive=False)
    first, second = h.assignments.list_for_parent(run.run_id)
    h.coordinator.dispatch(first.assignment_id)
    with monkeypatch.context() as patch:
        patch.setattr(h.coordinator, "_resume_if_complete", lambda _parent_run_id: None)
        h.coordinator.dispatch(second.assignment_id)
    assert h.runs.get(run.run_id).status == "waiting_children"
    assert debate_of(h, run.run_id).rounds_completed == 0

    resumed = h.coordinator.resume_completed_assignments(run.run_id)
    # Quét đánh thức moderator đúng một lần; các vòng sau chạy tiếp bình thường tới hết.
    assert resumed is not None and resumed.status == "succeeded"
    assert h.coordinator.resume_completed_assignments(run.run_id) is None  # lượt quét sau không resume lại
    keys = sorted(a.delegation_key for a in h.assignments.list_for_parent(run.run_id))
    assert keys == sorted(round_key(n, agent) for n in (1, 2, 3) for agent in (PRO, CON))
    assert debate_of(h, run.run_id).rounds_completed == 3
    assert h.model.phases(MODERATOR) == ["act", "debate_summarize", "act"]


# --- Hành động mở tranh luận chỉ ở agent khai interaction ---


def test_open_debate_without_interaction_fails_clearly():
    h = make({}, config=MAX_ROUNDS)
    solo = Coordinator(coordinator_agent_id=PRO, graphs=h.graphs, runs=h.runs, assignments=h.assignments)
    h.model.script[(PRO, "act")] = lambda ctx: OpenDebateOutcome(question=QUESTION)
    run = solo.start_run(org_id=topo.ORG, initiator_id=topo.FIXTURE_INITIATOR, objective="FIXTURE", scope_ref="s")
    assert run.status == "failed" and run.failure["code"] == "debate_not_enabled"


def test_only_one_debate_per_run():
    def twice(ctx: ModelContext):
        return OpenDebateOutcome(question=QUESTION)

    h = make({(MODERATOR, "act"): twice}, config=MAX_ROUNDS.model_copy(update={"max_rounds": 1}))
    run = start(h)
    assert run.status == "failed" and run.failure["code"] == "debate_already_opened"


def test_debate_option_only_before_debate_and_reserved_delegation_prefix():
    h = make({}, config=MAX_ROUNDS.model_copy(update={"max_rounds": 1}))
    start(h)
    moderator_calls = calls(h, MODERATOR)
    assert moderator_calls[0].debate_option.participants == [PRO, CON] and moderator_calls[0].debate is None
    assert moderator_calls[-1].debate_option is None and moderator_calls[-1].debate is not None
    participant_calls = calls(h, PRO)
    assert all(c.debate_option is None and c.debate is None for c in participant_calls)
    with pytest.raises(ValueError):
        DelegateOutcome(assignments=[DelegationRequest(delegation_key="debate:r1:x", target_agent_id=PRO,
                                                       objective="x", allowed_scope_ref="x")])


def test_parse_judgment_rules():
    state = DebateState(question="q", config=CONSENSUS, rounds=[])
    assert parse_judgment(state, {"actor_id": "u", "text": "x", "judgment": {"choice": "more_round"}})[0].choice == "more_round"
    full = state.model_copy(update={"rounds": [{"round": n} for n in (1, 2, 3)]})
    judgment, notice = parse_judgment(full, {"actor_id": "u", "text": "x", "judgment": {"choice": "more_round"}})
    assert judgment is None and "3 vòng" in notice
    assert parse_judgment(full, {"actor_id": "u", "text": " ", "judgment": {"choice": "conclusion"}})[0] is None
    side, _ = parse_judgment(full, {"actor_id": "u", "text": "", "judgment": {"choice": "side", "participant_id": CON}})
    assert side.participant_id == CON and side.after_round == 3

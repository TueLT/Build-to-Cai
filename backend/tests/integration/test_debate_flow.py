"""Tranh luận có điều phối (Spec 019) trên PostgreSQL + HTTP + runner thật, Template test `_sample_debate`.

Model giả lập (không gọi model/network thật), dữ liệu tổng hợp của Template: mỗi bên chỉ được bind bản
tóm tắt phương án của mình (corpus `full_context`), nên bên kia chỉ thấy nhãn citation (D2). Không coi
model giả lập là bằng chứng chất lượng tranh luận.
"""

from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from harness.coordination import runner
from harness.coordination.orchestrator import Coordinator
from harness.runtime.types import (
    DebateAssessmentOutcome, DebatePosition, DebateSummaryOutcome, DisputedPoint, EffectPayload, FinalOutcome,
    HumanRequestOutcome, ModelContext, Observation, OpenDebateOutcome, ProposalDraft, Report,
)
from persistence.checkpoint import postgres_checkpointer
from persistence.harness_stores import PgRunStore
from persistence.schema import assignments, audit_events, run_debate_arguments, tasks, turn_requests
from test_effect_routing import CONFIG, api, approve, seed_template, start_chat  # noqa: F401

# Spec 176: dùng corpus làm nguồn; chạy trên đường kho tri thức legacy.
pytestmark = pytest.mark.usefixtures("legacy_knowledge")

ORG = "org-sample-debate"
OWNER, FOLLOW_UP = "user-debate-owner", "user-debate-follow-up"
MODERATOR, A, B = "debate-moderator", "option-a-advocate", "option-b-advocate"
QUESTION = "Nên chọn phương án A hay B cho giai đoạn tới?"
A_CONTENT = "Triển khai nhanh"  # chỉ có trong corpus option-a-brief


def round_of(ctx: ModelContext) -> int:
    return next(n for n in range(1, 10) if f"vòng {n}/" in ctx.objective)


def own_sources(ctx: ModelContext) -> list[str]:
    return sorted({item.source_ref.source_id for result in ctx.knowledge_results for item in result.evidence})


class DebateFlowModel:
    contexts: list[ModelContext] = []
    consensus_at: int | None = None

    def __init__(self, client, registry, **settings):
        self.registry = registry

    def decide(self, c: ModelContext):
        type(self).contexts.append(c)
        if c.agent_id == MODERATOR:
            if c.phase == "debate_assess":
                return DebateAssessmentOutcome(consensus=c.debate.rounds_completed == type(self).consensus_at,
                                               open_points=["Chi phí dài hạn"])
            if c.phase == "debate_summarize":
                last = c.debate.rounds[-1].arguments
                return DebateSummaryOutcome(
                    agreed_points=["Cả hai phương án đều khả thi"],
                    disputed_points=[DisputedPoint(point="Chi phí và tốc độ", positions=[
                        DebatePosition(participant_id=item.participant_id, position=item.argument,
                                       source_refs=[citation.source_id for citation in item.citations])
                        for item in last])],
                    recommendation="Cân nhắc khối lượng dự kiến trước khi chọn")
            if c.debate is None:
                return OpenDebateOutcome(question=QUESTION)
            judgment = c.debate.judgments[-1]
            candidate = c.effects[0].candidates[0].principal_id
            return HumanRequestOutcome(wait_reason="approval", proposal=ProposalDraft(
                action="record_decision", recipient_ref=candidate, payload=EffectPayload(
                    title="Ghi nhận quyết định sau tranh luận",
                    summary=f"Requester chọn {judgment.participant_id or judgment.text}")))
        sources = own_sources(c)
        return FinalOutcome(summary=f"{c.agent_id} lập luận vòng {round_of(c)}", report=Report(
            observations=[Observation(statement=f"Theo bản tóm tắt của {c.agent_id}", claim_type="observation",
                                      source_refs=sources)], source_refs=sources))


@pytest.fixture
def debate_api(api, engine, monkeypatch):  # noqa: F811
    seed_template(engine, "_sample_debate", ORG)
    DebateFlowModel.contexts = []
    DebateFlowModel.consensus_at = None
    monkeypatch.setattr(runner, "OpenAIModelPort", DebateFlowModel)
    return api


def settings_for(**changes):
    return replace(runner.RunnerSettings(CONFIG, ORG, .1, 10, 1000, timedelta(hours=1), 100), **changes)


def start_debate(client, headers, engine, database_url, settings=None):
    start_chat(client, headers, OWNER, MODERATOR, "Giúp tôi cân nhắc phương án A và B.")
    cp_context = postgres_checkpointer(database_url)
    cp = cp_context.__enter__()
    worker = runner.build_worker(engine, cp, settings or settings_for())
    return worker, worker.poll_once(), cp_context


def contexts(agent_id: str, round_number: int | None = None) -> list[ModelContext]:
    return [c for c in DebateFlowModel.contexts if c.agent_id == agent_id
            and (round_number is None or f"vòng {round_number}/" in c.objective)]


def reply(client, headers, run_id, body):
    return client.post(f"/api/v1/runs/{run_id}/replies", headers=headers(OWNER), json=body)


def test_debate_three_rounds_requester_judges_then_effect_needs_approval(debate_api, engine, database_url):
    client, headers = debate_api
    worker, processed, cp_context = start_debate(client, headers, engine, database_url)
    try:
        run_id = processed.run_id
        run = client.get(f"/api/v1/runs/{run_id}", headers=headers(OWNER)).json()
        assert (run["status"], run["wait_reason"], run["has_debate"]) == ("waiting_human", "input", True)
        assert ":debate-judgment:" in run["wait_id"]

        debate = client.get(f"/api/v1/runs/{run_id}/debate", headers=headers(OWNER)).json()
        assert debate["question"] == QUESTION and debate["participants"] == [A, B]
        assert (debate["status"], debate["end_reason"], debate["rounds_completed"]) == ("awaiting_judgment", "max_rounds", 3)
        assert [r["round"] for r in debate["rounds"]] == [1, 2, 3]
        for item in debate["rounds"]:
            assert [a["participant_id"] for a in item["arguments"]] == [A, B]
            assert all(a["citations"] and a["citations"][0]["label"] for a in item["arguments"])
        # Vòng cuối (chạm max_rounds) không cần đánh giá đồng thuận.
        assert [r["assessment"] and r["assessment"]["consensus"] for r in debate["rounds"]] == [False, False, None]
        assert debate["summary"]["recommendation"] and debate["pending_judgment"] == {
            "wait_id": run["wait_id"], "wait_revision": run["wait_revision"], "more_round_allowed": False,
            "can_judge": True}

        # D2 thật qua policy: B không được bind corpus của A nên chỉ thấy nhãn citation, không thấy nội dung.
        b_round2 = contexts(B, 2)[0].objective
        assert f"{A} lập luận vòng 1" in b_round2
        assert A_CONTENT not in b_round2 and "không có quyền đọc nguồn này" in b_round2
        assert all(c.history == [] for c in contexts(A) + contexts(B))

        with engine.connect() as conn:
            stored = conn.execute(select(func.count()).select_from(run_debate_arguments).where(
                run_debate_arguments.c.run_id == run_id)).scalar_one()
            audited = conn.execute(select(func.count()).select_from(audit_events).where(
                audit_events.c.run_id == run_id, audit_events.c.event == "debate.round_recorded")).scalar_one()
            keys = sorted(conn.execute(select(assignments.c.delegation_key).where(
                assignments.c.parent_run_id == run_id)).scalars())
        assert stored == 6 and audited == 3
        assert keys == sorted(f"debate:r{n}:{agent}" for n in (1, 2, 3) for agent in (A, B))

        wait = {"wait_id": run["wait_id"], "wait_revision": run["wait_revision"]}
        more = reply(client, headers, run_id, {**wait, "text": "Thêm một vòng", "judgment": {"choice": "more_round"}})
        assert (more.status_code, more.json()["code"]) == (409, "debate_max_rounds_reached")
        stranger = reply(client, headers, run_id, {**wait, "text": "Chọn X",
                                                   "judgment": {"choice": "side", "participant_id": MODERATOR}})
        assert (stranger.status_code, stranger.json()["code"]) == (422, "invalid_judgment")
        malformed = reply(client, headers, run_id, {**wait, "text": "Chọn", "judgment": {"choice": "side"}})
        assert malformed.status_code == 422

        chosen = reply(client, headers, run_id, {**wait, "text": "Chọn phương án B",
                                                 "judgment": {"choice": "side", "participant_id": B}})
        assert chosen.status_code == 202, chosen.text
        worker.resume_replied_runs()

        # Sau phân xử: moderator đề xuất effect → vẫn phải chờ con người duyệt.
        waiting = client.get(f"/api/v1/runs/{run_id}", headers=headers(OWNER)).json()
        assert (waiting["status"], waiting["wait_reason"]) == ("waiting_human", "approval")
        after = contexts(MODERATOR)[-1]
        assert after.phase == "act" and after.debate.judgments[-1].participant_id == B
        judged = client.get(f"/api/v1/runs/{run_id}/debate", headers=headers(OWNER)).json()
        assert judged["status"] == "concluded" and judged["pending_judgment"] is None
        assert judged["judgments"] == [{"choice": "side", "participant_id": B, "text": "Chọn phương án B",
                                        "actor_id": OWNER, "after_round": 3}]

        approve(client, headers, OWNER, waiting["proposal_id"])
        worker.resume_decided_runs()
        assert PgRunStore(engine).get(run_id).status == "succeeded"
        with engine.connect() as conn:
            assigned = conn.execute(select(tasks.c.assignee_ref).where(tasks.c.org_id == ORG,
                                                                         tasks.c.source_run_id == run_id)).scalars().all()
        assert assigned == [FOLLOW_UP]
    finally:
        cp_context.__exit__(None, None, None)


def test_consensus_stops_early_and_more_round_is_allowed(debate_api, engine, database_url):
    client, headers = debate_api
    DebateFlowModel.consensus_at = 1
    worker, processed, cp_context = start_debate(client, headers, engine, database_url)
    try:
        run_id = processed.run_id
        debate = client.get(f"/api/v1/runs/{run_id}/debate", headers=headers(OWNER)).json()
        assert (debate["rounds_completed"], debate["end_reason"]) == (1, "consensus")
        pending = debate["pending_judgment"]
        assert pending["more_round_allowed"] is True
        wait = {"wait_id": pending["wait_id"], "wait_revision": pending["wait_revision"]}
        more = reply(client, headers, run_id, {**wait, "text": "Thêm một vòng", "judgment": {"choice": "more_round"}})
        assert more.status_code == 202, more.text
        DebateFlowModel.consensus_at = 2
        worker.resume_replied_runs()
        again = client.get(f"/api/v1/runs/{run_id}/debate", headers=headers(OWNER)).json()
        assert again["rounds_completed"] == 2 and again["status"] == "awaiting_judgment"
        assert again["pending_judgment"]["wait_revision"] == 2
        assert [j["choice"] for j in again["judgments"]] == ["more_round"]
    finally:
        cp_context.__exit__(None, None, None)


def test_judgment_is_rejected_for_a_normal_input_wait(debate_api, engine, database_url, monkeypatch):
    client, headers = debate_api
    original = DebateFlowModel.decide

    def ask_first(self, c):
        if c.agent_id == MODERATOR and c.debate is None and not c.history:
            type(self).contexts.append(c)
            return HumanRequestOutcome(wait_reason="input", question="Bạn cần cân nhắc tiêu chí nào?")
        return original(self, c)

    monkeypatch.setattr(DebateFlowModel, "decide", ask_first)
    worker, processed, cp_context = start_debate(client, headers, engine, database_url)
    try:
        run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(OWNER)).json()
        assert run["wait_reason"] == "input" and ":debate-judgment:" not in run["wait_id"]
        denied = reply(client, headers, processed.run_id, {"wait_id": run["wait_id"], "wait_revision": run["wait_revision"],
                                                           "text": "Chi phí", "judgment": {"choice": "more_round"}})
        assert denied.status_code == 409
        assert client.get(f"/api/v1/runs/{processed.run_id}/debate", headers=headers(OWNER)).status_code == 404
    finally:
        cp_context.__exit__(None, None, None)


def test_tree_budget_mid_debate_ends_with_limitation_and_frees_request(debate_api, engine, database_url):
    client, headers = debate_api
    # Lượt: moderator mở (1), vòng 1: A và B (2, 3), đánh giá (4), vòng 2: bên được claim trước dùng lượt cuối của cây (5),
    # bên kia hết budget cây. Hai bên của một vòng xếp hàng cùng lúc nên bên nào trước tùy thời điểm. Không dự trữ cho
    # run gốc để giữ đúng số lượt này (Spec 036 §2).
    worker, processed, cp_context = start_debate(client, headers, engine, database_url,
                                                 settings_for(tree_max_model_steps=5, tree_reserve_steps=0))
    try:
        root = PgRunStore(engine).get(processed.run_id)
        assert root.status == "succeeded", root.failure
        assert "CAI_RUN_TREE_MAX_MODEL_STEPS" in root.output["summary"]
        debate = client.get(f"/api/v1/runs/{processed.run_id}/debate", headers=headers(OWNER)).json()
        assert debate["end_reason"] == "tree_budget" and debate["status"] == "concluded"
        assert debate["summary"]["platform_generated"] is True and debate["pending_judgment"] is None
        # Spec 036: bên hết budget trả kết quả một phần (không failed); bên đó không còn lượt nên platform tự lập.
        last = {a["participant_id"]: a for a in debate["rounds"][-1]["arguments"]}
        assert {a["status"] for a in last.values()} == {"succeeded"} and set(last) == {A, B}
        partial = [pid for pid, item in last.items() if "kết quả một phần" in item["argument"]]
        assert len(partial) == 1, last
        assert root.output["partial"]["reason"] == "budget_exhausted"
        with engine.connect() as conn:
            status = conn.execute(select(turn_requests.c.status).where(
                turn_requests.c.request_id == processed.request_id)).scalar_one()
        assert status == "finished"  # không treo, slot conversation được giải phóng
    finally:
        cp_context.__exit__(None, None, None)


def test_worker_crash_between_rounds_resumes_next_round_exactly_once(debate_api, engine, database_url, monkeypatch):
    """Spec 017 mục 1 áp cho từng vòng: kết quả vòng 1 đã commit, moderator chưa được đánh thức."""
    client, headers = debate_api
    original = Coordinator._resume_if_complete
    crashed: list[str] = []

    def crash_after_round_one(self, parent_run_id):
        siblings = self._assignments.list_for_parent(parent_run_id)
        if siblings and all(item.delegation_key.startswith("debate:r1:") for item in siblings):
            # Vòng 1 không bao giờ gọi code thật: nhánh thấy thiếu kết quả lúc kiểm có thể thấy đủ khi code thật đọc lại
            # (participant kia vừa giao) rồi đánh thức moderator. Nhánh thấy đủ kết quả là lượt chết sau khi ghi kết quả
            # con cuối, trước khi đánh thức moderator.
            if all(item.result is not None for item in siblings):
                crashed.append(parent_run_id)
            return None
        return original(self, parent_run_id)

    # Chỉ lượt đầu "chết" (kể cả khi hai participant giao kết quả gần như cùng lúc); worker sau chạy code thật.
    with monkeypatch.context() as patch:
        patch.setattr(Coordinator, "_resume_if_complete", crash_after_round_one)
        worker, processed, cp_context = start_debate(client, headers, engine, database_url)
    try:
        run_id = processed.run_id
        assert set(crashed) == {run_id} and PgRunStore(engine).get(run_id).status == "waiting_children"
        assert contexts(A, 2) == []

        swept = [item for item in worker.resume_completed_assignments() if item.run_id == run_id]
        assert [item.status for item in swept] == ["waiting_human"]  # chạy tiếp tới lúc chờ phân xử
        assert [item for item in worker.resume_completed_assignments() if item.run_id == run_id] == []
        with engine.connect() as conn:
            keys = list(conn.execute(select(assignments.c.delegation_key).where(
                assignments.c.parent_run_id == run_id)).scalars())
        assert sorted(keys) == sorted(f"debate:r{n}:{agent}" for n in (1, 2, 3) for agent in (A, B))
        assert len(contexts(A, 2)) == 1 and len(contexts(B, 2)) == 1
        assert [c.phase for c in contexts(MODERATOR)].count("debate_summarize") == 1
    finally:
        cp_context.__exit__(None, None, None)

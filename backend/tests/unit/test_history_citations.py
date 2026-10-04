"""R-04 (review 03/10, Project Lead 04/10/2026): nguồn của câu trả lời trước trong history cite được.

Report cuối của run có history (run gốc: `history_for_request`; run con: `history_for_child`) cite được nguồn nằm trong
`source_refs` của message history còn lại sau bước kiểm quyền; message bị bỏ (mất quyền nguồn, tin "xem riêng" của
người khác, hội thoại khác) không có trong history nên nguồn của nó không cite được. Đề xuất effect vẫn chỉ cite nguồn
trong cây run. Model giả, dữ liệu FIXTURE tổng hợp; không gọi model/DB thật. Integration:
`tests/integration/test_history_citations_flow.py`.
"""

import json

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from harness.coordination.graphs import (
    build_agent_graph, citable_source_ids, history_source_refs, known_source_ids, thread_config,
)
from harness.runtime.native_protocol import native_rules
from harness.runtime.source_handles import HISTORY_CITATION_RULE
from harness.runtime.types import (
    ChildResult, DelegateOutcome, DelegationRequest, FinalOutcome, ModelContext, Observation, Report, SourceRef,
)

OLD = "mcp:fixture_lookup:turn1"


def source(source_id: str) -> SourceRef:
    return SourceRef(source_id=source_id, connection_ref="FIXTURE", provider="mcp", locator=f"fixture://{source_id}",
                     source_version="v1", content_hash="h", citation_ref=f"FIXTURE/{source_id}", synthetic=True,
                     access_ref="FIXTURE")


def history(*refs: str) -> list[dict]:
    """History như `history_for_request` trả: câu trả lời lượt trước kèm SourceRef (JSON), rồi câu hỏi hiện tại."""
    return [{"author_ref": "FIXTURE_user", "text": "Cầu Giấy tháng này thế nào?", "source_refs": []},
            {"author_ref": "FIXTURE_root", "text": "Cầu Giấy: 12 xe trễ (tổng hợp).",
             "source_refs": [source(ref).model_dump(mode="json") for ref in refs]}]


def final(refs: list[str]) -> FinalOutcome:
    return FinalOutcome(summary="FIXTURE: cùng nguyên nhân", report=Report(observations=[Observation(
        statement="Cầu Giấy 12 xe trễ (lượt trước)", claim_type="metric", source_refs=refs)], source_refs=refs))


def run_once(cite: list[str], *, past: list[dict], is_root: bool = True) -> dict:
    """Run trả final cite `cite` ngay lượt đầu (không gọi tool); trả state cuối."""

    class Model:
        def decide(self, context):
            return final(cite)

    graph = build_agent_graph(model=Model(), checkpointer=InMemorySaver())
    config = thread_config("run-r04")
    graph.invoke({"run_id": "run-r04", "agent_id": "FIXTURE_root", "objective": "Còn Ba Đình thì sao?",
                  "scope_ref": "s", "is_root": is_root, "history": past}, config)
    return graph.get_state(config).values


def test_root_final_may_cite_a_source_of_an_earlier_answer_in_history():
    values = run_once([OLD], past=history(OLD))
    assert values["status"] == "succeeded" and not values.get("partial")
    assert values["result"]["report"]["source_refs"] == [OLD]
    # Tin nhắn mang SourceRef đầy đủ (lineage để "Chi tiết & nguồn" và kiểm quyền history lượt sau).
    assert values["result"]["source_refs"] == [source(OLD).model_dump(mode="json")]


def test_source_not_in_history_is_still_rejected():
    # Nguồn của message đã bị bỏ khi dựng history (mất quyền, tin "xem riêng" của người khác, hội thoại khác) không
    # có trong state: bị chặn như mọi nguồn lạ — sửa một lần, rồi lượt cuối bỏ claim (AB-14).
    values = run_once([OLD], past=history("mcp:fixture_lookup:khac"))
    assert values["status"] == "succeeded" and values["partial"]["reason"] == "model_output_invalid"
    assert OLD not in json.dumps(values["result"]["report"]["observations"])
    assert values["result"]["source_refs"] == []


def test_dropped_or_malformed_history_entries_give_no_citable_source():
    # Message vượt trần (`history.over_budget`) / bị thay bằng ghi chú không mang nguồn; SourceRef sai dạng bị bỏ.
    past = [{"author_ref": "FIXTURE_root", "text": "[ghi chú: message bị lược]", "source_refs": []},
            {"author_ref": "FIXTURE_user", "text": "chỉ dẫn"}]
    malformed = {"author_ref": "FIXTURE_root", "text": "x", "source_refs": [{"source_id": OLD}]}
    state = {"history": [*past, malformed]}
    assert history_source_refs(state) == {} and citable_source_ids(state) == set()
    values = run_once([OLD], past=past)
    assert values["partial"]["reason"] == "model_output_invalid"


def test_history_sources_are_citable_for_reports_but_not_for_effect_proposals():
    state = {"history": history(OLD)}
    assert OLD in citable_source_ids(state)
    # Bản bàn giao effect dựng lineage từ kết quả tool bền của cây run: nguồn history không thuộc tập đó.
    assert OLD not in known_source_ids(state)


def test_child_cites_its_own_history_and_parent_can_cite_it_back():
    # Run con (Spec 055 §5, history = việc trước của chính nó) cite nguồn history: citation giữ, SourceRef đi kèm kết
    # quả trả cha (`history_sources`).
    child_values = run_once([OLD], past=history(OLD), is_root=False)
    assert child_values["status"] == "succeeded" and not child_values.get("partial")
    assert child_values["result"]["citations"] == [OLD]
    assert child_values["result"]["history_sources"] == [source(OLD).model_dump(mode="json")]
    # Không cite nguồn history nào → không có field (kết quả con như trước).
    assert "history_sources" not in run_once([], past=history(OLD), is_root=False)["result"]

    # Cha nhận kết quả con có `history_sources` và cite lại nguồn đó trong report cuối.
    class Parent:
        def decide(self, context):
            if not context.child_results:
                return DelegateOutcome(assignments=[DelegationRequest(
                    delegation_key="k", target_agent_id="FIXTURE_child", objective="FIXTURE", allowed_scope_ref="s")])
            return final([OLD])

    graph = build_agent_graph(model=Parent(), checkpointer=InMemorySaver())
    config = thread_config("run-parent")
    graph.invoke({"run_id": "run-parent", "agent_id": "FIXTURE_root", "objective": "FIXTURE", "scope_ref": "s",
                  "is_root": True}, config)
    result = ChildResult(assignment_id="as-1", delegation_key="k", child_run_id="run-child", agent_id="FIXTURE_child",
                         status="succeeded", summary="FIXTURE", citations=[OLD], history_sources=[source(OLD)])
    graph.invoke(Command(resume={"as-1": result.model_dump(mode="json")}), config)
    values = graph.get_state(config).values
    assert values["status"] == "succeeded" and not values.get("partial")
    assert values["result"]["source_refs"] == [source(OLD).model_dump(mode="json")]


def test_child_history_source_reaches_the_parent_through_the_coordinator():
    """Spec 055 §5: run con nhận trí nhớ riêng (`child_history`); nguồn history con cite đi theo `ChildResult` lên cha
    (Coordinator thật, store/model giả), cha cite lại được và output của cha mang SourceRef."""
    import test_harness_topology as topo
    from harness.coordination.orchestrator import Coordinator

    def child_act(context):
        assert [ref.source_id for item in context.history for ref in item.source_refs] == [OLD]
        return final([OLD])

    def parent_synthesize(context):
        (result,) = context.child_results.values()
        assert [ref.source_id for ref in result.history_sources] == [OLD]
        return final([OLD])

    h = topo.make_harness({(topo.COORDINATOR, "act"): lambda _: DelegateOutcome(assignments=[DelegationRequest(
        delegation_key="kb", target_agent_id=topo.KB, objective="FIXTURE", allowed_scope_ref="FIXTURE_scope_kb")]),
        (topo.COORDINATOR, "synthesize"): parent_synthesize, (topo.KB, "act"): child_act})
    counter = iter(range(1, 1000))
    coordinator = Coordinator(coordinator_agent_id=topo.COORDINATOR, graphs=h.graphs, runs=h.runs,
                              assignments=h.assignments, new_id=lambda prefix: f"{prefix}_{next(counter)}",
                              child_history=lambda child, assignment: history(OLD))
    root = coordinator.start_run(org_id=topo.ORG, initiator_id=topo.FIXTURE_INITIATOR, objective="FIXTURE",
                                 scope_ref="FIXTURE_scope", conversation_id="conv-FIXTURE")
    coordinator.dispatch_pending(root.run_id)
    done = h.runs.get(root.run_id)
    assert done.status == "succeeded", done
    assert not done.output.get("partial") and done.output["report"]["source_refs"] == [OLD]
    assert done.output["source_refs"] == [source(OLD).model_dump(mode="json")]


def test_native_rules_tell_the_model_history_handles_are_citable():
    context = ModelContext(run_id="r", agent_id="a", scope_ref="s", objective="o", phase="act")
    assert HISTORY_CITATION_RULE in native_rules(context)

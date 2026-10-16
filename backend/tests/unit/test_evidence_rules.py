"""Evidence rule engine của org Template (ADR 010 §6, Spec 009 §7) thay luật T10 hardcode.

Rule lấy từ `rules.yaml` của `_sample` (số liệu phải từ metrics_query) và `_sample_b` (giả thuyết
phải cite corpus). Graph coordinator chạy với model/port giả trong bộ nhớ; dữ liệu tổng hợp.
"""

from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from harness.coordination.graphs import build_agent_graph, thread_config
from harness.runtime.effects import Candidate, EffectCatalogView
from harness.runtime.evidence_rules import EvidenceRuleSpec, Requirement, evaluate_rules, returned_sources
from harness.runtime.types import (
    ChildResult, DelegateOutcome, DelegationRequest, EffectPayload, Evidence, FinalOutcome, HumanRequestOutcome, Hypothesis,
    KnowledgeResult, MetricsResult, MetricWindow, Observation, ProposalDraft, Report, SourceRef,
)
from template.effects import effect_spec, evidence_rules_for
from tests.template_fixtures import load_template_dir
from tests.template_fixtures import FIXTURE_TEMPLATES

TEMPLATES = FIXTURE_TEMPLATES
SAMPLE = load_template_dir(TEMPLATES / "_sample")
SAMPLE_B = load_template_dir(TEMPLATES / "_sample_b")
NOW = datetime(2026, 9, 24, tzinfo=timezone.utc)


def ref(source_id: str) -> SourceRef:
    return SourceRef(source_id=source_id, connection_ref="fixture_file", provider="fixture",
                     locator=f"fixture://{source_id}", source_version="v1", content_hash="h",
                     citation_ref=source_id, synthetic=True, access_ref=source_id)


def metrics(status="ok", source_id="metrics_query") -> MetricsResult:
    ok = status == "ok"
    return MetricsResult(status=status, metric_id="don-xuat-tre", window=MetricWindow(start=date(2026, 9, 8), end=date(2026, 9, 10)),
                         dimensions={"kho": ["kho-a"]}, value=24.0 if ok else None, unit="đơn", formula_ref="sum(value)",
                         source_refs=[ref(source_id)], row_refs=["r018"] if ok else [])


def knowledge(corpus_id: str, strategy="indexed", status="ok") -> KnowledgeResult:
    evidence = [Evidence(evidence_id=f"{corpus_id}/doc#1", source_ref=ref(corpus_id), passage_locator="Doc > 1",
                         excerpt="đoạn trích tổng hợp", retrieved_at=NOW)] if status == "ok" else []
    return KnowledgeResult(status=status, query_id="q", strategy=strategy, corpus_refs=[corpus_id], evidence=evidence)


def child(agent: str, key: str, *, metrics_results=(), knowledge_results=()) -> ChildResult:
    return ChildResult(assignment_id=f"asg-{key}", delegation_key=key, child_run_id=f"run-{key}", agent_id=agent,
                       status="succeeded", summary="xong", metrics_results=list(metrics_results),
                       knowledge_results=list(knowledge_results))


# --- Engine thuần ---

def test_returned_sources_are_keyed_by_tool_and_status_and_include_own_context():
    returned = returned_sources(
        [child("a", "m", metrics_results=[metrics(), metrics("no_data", "khac")]),
         child("b", "k", knowledge_results=[knowledge("service-handbook")])],
        own_knowledge=[knowledge("service-glossary", strategy="full_context")])
    assert returned[("metrics_query", "ok")] == {"metrics_query"}
    assert returned[("metrics_query", "no_data")] == {"khac"}
    assert returned[("knowledge_search", "ok")] == {"service-handbook", "service-glossary"}


def test_rule_claim_types_block_and_add_limitation():
    rules = (
        EvidenceRuleSpec("metric-rule", "metric", (Requirement("metrics_query", "ok"),), "block", "Số liệu cần tool."),
        EvidenceRuleSpec("hypo-rule", "hypothesis", (Requirement("knowledge_search", "ok"),), "add_limitation", "Giả thuyết chưa cite."),
    )
    returned = {("metrics_query", "ok"): {"metrics_query"}, ("knowledge_search", "ok"): {"kb"}}
    plain = Observation(statement="Nhận xét chung", source_refs=["kb"])  # không phải claim số liệu
    good = Observation(statement="24 đơn", source_refs=["metrics_query"], metric_id="don-xuat-tre")
    bad = Observation(statement="30 đơn", source_refs=["kb"], metric_id="don-xuat-tre")
    hypo_ok = Hypothesis(statement="h", basis="b", needs_verification="n", source_refs=["kb"])
    hypo_bad = Hypothesis(statement="h2", basis="b", needs_verification="n")
    assert evaluate_rules(rules, observations=[plain, good], hypotheses=[hypo_ok], returned=returned).blocked == []
    outcome = evaluate_rules(rules, observations=[good, bad], hypotheses=[hypo_ok, hypo_bad], returned=returned)
    assert outcome.blocked == ["Số liệu cần tool. (rule metric-rule: observations[1])"]
    assert outcome.limitations == ["Giả thuyết chưa cite."]


def test_claim_type_and_numeric_text_decide_metric_claims():
    """Phase E: claim_type khai tường minh; câu có số mà không cite nguồn số liệu là claim metric."""
    rules = (EvidenceRuleSpec("metric-rule", "metric", (Requirement("metrics_query", "ok"),), "block", "Số liệu cần tool."),)
    returned = {("metrics_query", "ok"): {"metrics_query"}, ("knowledge_search", "ok"): {"kb"}}
    disguised = Observation(statement="Tồn kho giảm 20% so với tuần trước", source_refs=["kb"], claim_type="observation")
    declared = Observation(statement="Tồn kho giảm mạnh", source_refs=["kb"], claim_type="metric")
    cited = Observation(statement="Kho-a có 24 đơn xuất trễ", source_refs=["metrics_query"], claim_type="observation")
    wording = Observation(statement="Quy định yêu cầu rà soát khi tồn kho thấp", source_refs=["kb"], claim_type="observation")
    outcome = evaluate_rules(rules, observations=[disguised, declared, cited, wording], hypotheses=[], returned=returned)
    assert outcome.blocked == ["Số liệu cần tool. (rule metric-rule: observations[0], observations[1])"]
    # Số cite nguồn số liệu của run: không bị coi là claim metric thiếu evidence.
    assert evaluate_rules(rules, observations=[cited], hypotheses=[], returned=returned).blocked == []


def test_observation_declared_as_hypothesis_is_checked_by_hypothesis_rule():
    rules = (EvidenceRuleSpec("hypo", "hypothesis", (Requirement("knowledge_search", "ok"),), "block", "Cần cite."),)
    returned = {("knowledge_search", "ok"): {"kb"}}
    guess = Observation(statement="Có thể do cấu hình mạng", source_refs=["khac"], claim_type="hypothesis")
    outcome = evaluate_rules(rules, observations=[guess], hypotheses=[], returned=returned)
    assert outcome.blocked == ["Cần cite. (rule hypo: observations[0])"]


def test_block_rule_degrades_to_limitation_when_nothing_to_block():
    rules = (EvidenceRuleSpec("hypo", "hypothesis", (Requirement("knowledge_search", "ok"),), "block", "Cần cite."),)
    outcome = evaluate_rules(rules, observations=[], hypotheses=[Hypothesis(statement="h", basis="b", needs_verification="n")],
                             returned={}, degrade_block=True)
    assert outcome.blocked == [] and outcome.limitations == ["Cần cite."]


def test_openai_schema_requires_claim_type():
    from harness.runtime.openai_model import _Decision

    schema = _Decision.model_json_schema()
    observation = schema["$defs"]["_ObservationDecision"]
    assert "claim_type" in observation["required"]
    assert observation["properties"]["claim_type"]["enum"] == ["metric", "observation", "hypothesis"]


# --- Graph coordinator với rule của Template mẫu ---

class ScriptedModel:
    def __init__(self, drafts, keys):
        self.drafts = list(drafts)
        self.keys = keys
        self.phases = []

    def decide(self, context):
        self.phases.append(context.phase)
        if context.phase == "act":
            return DelegateOutcome(assignments=[DelegationRequest(
                delegation_key=key, target_agent_id=agent, objective="o", allowed_scope_ref="s")
                for key, agent in self.keys])
        draft = self.drafts.pop(0) if len(self.drafts) > 1 else self.drafts[0]
        return draft(context) if callable(draft) else draft


class Catalog:
    def __init__(self, template):
        self.effect = template.effects[0]

    def view(self, run_id, agent_id):
        spec = effect_spec(self.effect)
        return EffectCatalogView(requester_id="user-1", known_effect_types=frozenset({spec.effect_type}),
                                 effects={spec.effect_type: spec},
                                 candidates={spec.effect_type: (Candidate("user-recipient", "Người nhận"),)})


class NoEffect:
    def apply(self, request):
        raise AssertionError("không được áp dụng effect trong test này")


class OwnContext:
    def __init__(self, results):
        self.results = results

    def load(self, agent_id, scope_ref):
        return self.results


def proposal(template, *, observations=(), hypotheses=(), source_refs=()):
    effect = template.effects[0]
    fields = {"due_date": "2026-09-30"} if effect.effect_type == "assign_task" else {"priority": "cao"}
    payload = EffectPayload(title="Việc kiểm tra", summary="Tóm tắt", observations=list(observations),
                            hypotheses=list(hypotheses), requested_followup="Kiểm tra", source_refs=list(source_refs),
                            fields=fields)
    return HumanRequestOutcome(wait_reason="approval", report=Report(observations=list(observations),
                               hypotheses=list(hypotheses), source_refs=list(source_refs)),
                               proposal=ProposalDraft(action=effect.effect_type, recipient_ref="user-recipient", payload=payload))


def run_graph(template, drafts, children, own_context=None):
    model = ScriptedModel(drafts, [(item.delegation_key, item.agent_id) for item in children])
    graph = build_agent_graph(model=model, effect=NoEffect(), checkpointer=InMemorySaver(),
                                    effect_catalog=Catalog(template), evidence_rules=evidence_rules_for(template),
                                    context_loader=OwnContext(own_context) if own_context is not None else None)
    config = thread_config("run-1")
    # Run gốc: report cuối bị kiểm evidence (Spec 015 Q15.11).
    graph.invoke({"run_id": "run-1", "agent_id": "orchestrator", "objective": "o", "scope_ref": "s", "history": [],
                  "is_root": True}, config)
    results = {item.assignment_id: item.model_dump(mode="json") for item in children}
    graph.invoke(Command(resume=results), config)
    return graph.get_state(config), model


METRIC_OK = Observation(statement="Kho-a có 24 đơn xuất trễ", source_refs=["metrics_query"], metric_id="don-xuat-tre")


def test_sample_metric_claim_from_read_metrics_ok_reaches_approval():
    state, model = run_graph(SAMPLE, [proposal(SAMPLE, observations=[METRIC_OK], source_refs=["metrics_query"])],
                             [child("stock-analyst", "m", metrics_results=[metrics()])])
    assert state.next == ("await_decision",) and state.values["proposal"]["candidates"] == ["user-recipient"]
    assert model.phases == ["act", "synthesize"]


def test_sample_metric_claim_without_ok_metrics_is_blocked_before_approval():
    state, model = run_graph(SAMPLE, [proposal(SAMPLE, observations=[METRIC_OK], source_refs=["metrics_query"])],
                             [child("stock-analyst", "m", metrics_results=[metrics("no_data")])])
    rule = SAMPLE.rules.evidence[0]
    assert not state.next and state.values["proposal"] is None
    assert model.phases == ["act", "synthesize", "repair"]  # model được sửa đúng một lần
    result = state.values["result"]
    assert (result["effect"], result["reason"]) == ("not_applied", "evidence_missing")
    assert rule.message in result["summary"] and any(rule.message in item for item in result["report"]["limitations"])


def test_sample_block_is_repaired_when_model_removes_the_unsupported_metric_claim():
    plain = Observation(statement="Quy định kho có ngưỡng cảnh báo tồn kho tối thiểu", source_refs=["stock-policy"],
                        claim_type="observation")
    drafts = [proposal(SAMPLE, observations=[METRIC_OK], source_refs=["metrics_query"]),
              proposal(SAMPLE, observations=[plain], source_refs=["stock-policy"])]
    state, model = run_graph(SAMPLE, drafts, [
        child("stock-analyst", "m", metrics_results=[metrics("error")]),
        child("policy-reader", "p", knowledge_results=[knowledge("stock-policy", strategy="full_context")])])
    assert state.next == ("await_decision",) and model.phases == ["act", "synthesize", "repair"]


def test_template_org_without_metrics_is_not_closed_by_legacy_t10():
    plain = Observation(statement="Quy định kho có ngưỡng cảnh báo tồn kho tối thiểu", source_refs=["stock-policy"],
                        claim_type="observation")
    state, _ = run_graph(SAMPLE, [proposal(SAMPLE, observations=[plain], source_refs=["stock-policy"])],
                         [child("policy-reader", "p", knowledge_results=[knowledge("stock-policy", strategy="full_context")])])
    assert state.next == ("await_decision",)
    # Không có limitation T10 "Thiếu evidence từ KB" của legacy.
    assert state.values["proposal"]["payload"]["limitations"] == []


def test_cited_source_must_be_returned_in_the_same_run():
    # Metric claim cite source có thật trong run nhưng do tool khác trả → rule chặn.
    wrong_tool = Observation(statement="24 đơn", source_refs=["stock-policy"], metric_id="don-xuat-tre")
    state, _ = run_graph(SAMPLE, [proposal(SAMPLE, observations=[wrong_tool], source_refs=["stock-policy"])],
                         [child("policy-reader", "p", knowledge_results=[knowledge("stock-policy", strategy="full_context")])])
    assert state.values["result"]["reason"] == "evidence_missing"
    # Source không được trả về trong run → bất biến platform (unsupported_claim), không tới rule: sửa một lần rồi lượt
    # cuối không tool (AB-14), không có proposal.
    ghost = Observation(statement="24 đơn", source_refs=["metrics_query"], metric_id="don-xuat-tre")
    state, model = run_graph(SAMPLE, [proposal(SAMPLE, observations=[ghost], source_refs=["metrics_query"])],
                             [child("policy-reader", "p", knowledge_results=[knowledge("stock-policy", strategy="full_context")])])
    assert model.phases[-2:] == ["repair", "finalize"] and not state.values.get("proposal")
    assert state.values["status"] == "succeeded" and state.values["partial"]["reason"] == "model_output_invalid"


HYPOTHESIS = Hypothesis(statement="Máy in đổi IP sau khi khởi động lại bộ định tuyến", basis="Sổ tay ghi nhận",
                        needs_verification="Kiểm tra cấu hình")


def test_sample_b_hypothesis_must_cite_corpus():
    uncited = run_graph(SAMPLE_B, [proposal(SAMPLE_B, hypotheses=[HYPOTHESIS])],
                        [child("triage-lead", "t", knowledge_results=[knowledge("service-handbook")])])[0]
    assert uncited.values["result"]["reason"] == "evidence_missing"
    assert SAMPLE_B.rules.evidence[0].message in uncited.values["result"]["summary"]

    cited = HYPOTHESIS.model_copy(update={"source_refs": ["service-handbook"]})
    ok = run_graph(SAMPLE_B, [proposal(SAMPLE_B, hypotheses=[cited], source_refs=["service-handbook"])],
                   [child("triage-lead", "t", knowledge_results=[knowledge("service-handbook")])])[0]
    assert ok.next == ("await_decision",)


def test_sample_b_hypothesis_may_cite_full_context_loaded_by_the_coordinator_itself():
    cited = HYPOTHESIS.model_copy(update={"source_refs": ["service-glossary"]})
    state, _ = run_graph(SAMPLE_B, [proposal(SAMPLE_B, hypotheses=[cited], source_refs=["service-glossary"])],
                         [child("triage-lead", "t")],
                         own_context=[knowledge("service-glossary", strategy="full_context")])
    assert state.next == ("await_decision",)
    assert state.values["knowledge_results"][0]["strategy"] == "full_context"


def test_add_limitation_rule_marks_payload_and_report_for_reviewer():
    rules = SAMPLE_B.rules.model_copy(update={"evidence": tuple(
        rule.model_copy(update={"on_missing": "add_limitation"}) for rule in SAMPLE_B.rules.evidence)})
    template = SAMPLE_B.model_copy(update={"rules": rules})
    state, _ = run_graph(template, [proposal(template, hypotheses=[HYPOTHESIS])], [child("triage-lead", "t")])
    assert state.next == ("await_decision",)
    message = template.rules.evidence[0].message
    assert message in state.values["proposal"]["payload"]["limitations"]
    assert message in state.values["report"]["limitations"]


@pytest.mark.parametrize("template", [SAMPLE, SAMPLE_B], ids=["_sample", "_sample_b"])
def test_rules_come_only_from_rules_yaml(template):
    specs = evidence_rules_for(template)
    assert [(s.rule_id, s.claim_type, s.on_missing) for s in specs] == [
        (r.rule_id, r.claim_type, r.on_missing) for r in template.rules.evidence]


# --- Evidence rule áp cho report cuối (không có bước duyệt để chặn) ---

def final_report(hypotheses):
    return FinalOutcome(summary="Tổng hợp", report=Report(hypotheses=list(hypotheses)))


def test_final_report_block_rule_repairs_once_then_degrades_to_limitation():
    state, model = run_graph(SAMPLE_B, [final_report([HYPOTHESIS])],
                             [child("triage-lead", "t", knowledge_results=[knowledge("service-handbook")])])
    message = SAMPLE_B.rules.evidence[0].message
    assert model.phases == ["act", "synthesize", "repair"]  # một lượt sửa như proposal
    assert state.values["status"] == "succeeded"
    assert message in state.values["result"]["report"]["limitations"]


def test_final_report_that_satisfies_rules_is_unchanged():
    cited = HYPOTHESIS.model_copy(update={"source_refs": ["service-handbook"]})
    state, model = run_graph(SAMPLE_B, [final_report([cited])],
                             [child("triage-lead", "t", knowledge_results=[knowledge("service-handbook")])])
    assert model.phases == ["act", "synthesize"]
    assert state.values["result"]["report"]["limitations"] == []

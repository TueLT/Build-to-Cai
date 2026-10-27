"""Graph hợp nhất (Spec 015) trên PostgreSQL + HTTP + runner thật, với Template test mới.

Template test = `_sample` nhưng `stock-analyst` vừa có tool `metrics_query` vừa được giao việc cho
`policy-reader` (acceptance 2). Budget cây (acceptance 8) nay kết thúc mềm với kết quả một phần: xem
`test_run_budgets_flow.py` (Spec 036). Model scripted,
dữ liệu tổng hợp của Template; không gọi model/network thật.
"""

from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import select

from harness.coordination import runner
from harness.runtime.types import (
    DelegateOutcome, DelegationRequest, FinalOutcome, MetricQuery, Observation, Report, ToolRequestOutcome,
)
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import assignments, runs
from tests.template_fixtures import load_template_dir
from test_effect_routing import start_chat
from test_template_platform import ANALYST, CONFIG, MANAGER, ORCH, ORG, READER, REPO, sample, seed  # noqa: F401
from tests.template_fixtures import FIXTURE_TEMPLATES

# Spec 176: dùng corpus làm nguồn; chạy trên đường kho tri thức legacy.
pytestmark = pytest.mark.usefixtures("legacy_knowledge")


def analyst_delegates_template():
    """Template test mới: agent có tool đồng thời giao việc (không còn vai specialist/coordinator)."""
    base = load_template_dir(FIXTURE_TEMPLATES / "_sample")
    agents = [agent.model_copy(update={"delegates": (READER,)}) if agent.member_id == ANALYST else agent
              for agent in base.agents]
    return base.model_copy(update={"agents": tuple(agents)})


def delegate(agent_id, key):
    return DelegateOutcome(assignments=[DelegationRequest(delegation_key=key, target_agent_id=agent_id,
                                                          objective=f"Việc test cho {agent_id}",
                                                          allowed_scope_ref="ignored")])


def metric_ids(results):
    return sorted({ref.source_id for result in results if result.status == "ok" for ref in result.source_refs})


class UnifiedFlowModel:
    contexts: list = []

    def __init__(self, client, registry, **settings):
        self.registry = registry

    def decide(self, c):
        type(self).contexts.append(c)
        if c.agent_id == ORCH:
            if not c.child_results:
                return delegate(ANALYST, "metrics")
            (branch,) = c.child_results.values()
            observation = Observation(statement="Đơn xuất trễ ở kho-a theo số liệu tổng hợp.", claim_type="metric",
                                      metric_id="don-xuat-tre", source_refs=branch.citations)
            return FinalOutcome(summary="Đã tổng hợp", report=Report(observations=[observation],
                                                                     source_refs=branch.citations))
        if c.agent_id == ANALYST:
            if not c.metrics_results:
                return ToolRequestOutcome(tool="metrics_query", metric_query=MetricQuery(
                    metric_id="don-xuat-tre", window_start="2026-09-08", window_end="2026-09-10",
                    dimensions={"kho": ["kho-a"]}))
            if not c.child_results:
                return delegate(READER, "policy")  # cùng run: đã gọi tool, giờ giao việc tiếp
            sources = metric_ids(c.metrics_results)
            return FinalOutcome(summary="Số liệu + quy định", report=Report(
                observations=[Observation(statement="Số liệu kho-a", claim_type="metric", metric_id="don-xuat-tre",
                                          source_refs=sources)],
                source_refs=[*sources, "nguon-khong-co-trong-cay"]))
        return FinalOutcome(summary="Đã đối chiếu quy định kho trong context")


def run_flow(client, headers, engine, database_url, monkeypatch, settings):
    seed(engine, analyst_delegates_template())
    UnifiedFlowModel.contexts = []
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setattr(runner, "OpenAIModelPort", UnifiedFlowModel)
    start_chat(client, lambda user: headers(user), MANAGER, ORCH, "Phân tích đơn xuất trễ ở kho-a.")
    with postgres_checkpointer(database_url) as cp:
        return runner.build_worker(engine, cp, settings).poll_once()


def settings_for(**changes):
    return replace(runner.RunnerSettings(CONFIG, ORG, .1, 10, 1000, timedelta(hours=1), 100), **changes)


def tree(engine, root_id):
    with engine.connect() as conn:
        rows = conn.execute(select(runs.c.run_id, runs.c.agent_id, runs.c.parent_run_id, runs.c.status,
                                   runs.c.execution_scope_ref).where(runs.c.org_id == ORG)).all()
    by_agent = {}
    frontier = {root_id}
    while frontier:
        level = [row for row in rows if row.parent_run_id in frontier]
        by_agent.update({row.agent_id: row for row in level})
        frontier = {row.run_id for row in level}
    return by_agent


def test_agent_calls_tool_and_delegates_in_same_run_with_narrowed_scope(sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    processed = run_flow(client, headers, engine, database_url, monkeypatch, settings_for())

    assert processed.status == "succeeded", processed
    children = tree(engine, processed.run_id)
    analyst, reader = children[ANALYST], children[READER]
    assert analyst.parent_run_id == processed.run_id and reader.parent_run_id == analyst.run_id
    assert analyst.status == reader.status == "succeeded"

    analyst_calls = [c for c in UnifiedFlowModel.contexts if c.agent_id == ANALYST]
    assert [c.phase for c in analyst_calls] == ["act", "act", "synthesize"]
    # Danh sách delegate lúc chạy: delegates của agent ∩ quyền, kèm mô tả từ responsibilities.
    assert [(d.agent_id, d.description) for d in analyst_calls[1].delegates] == [
        (READER, "Đối chiếu tình huống với quy định kho và ngưỡng cảnh báo")]
    orch_first = next(c for c in UnifiedFlowModel.contexts if c.agent_id == ORCH)
    assert [d.agent_id for d in orch_first.delegates] == [ANALYST, READER]

    # Kết quả con cho cha: citation đã lọc về ID có trong cây; context của cha cô đọng (Spec 041): corpus full_context
    # của READER (cháu) không được cite nên không vào context ORCH, còn kết quả lưu bền (lineage, kiểm nguồn) giữ đủ.
    synth = [c for c in UnifiedFlowModel.contexts if c.agent_id == ORCH and c.phase == "synthesize"][0]
    (branch,) = synth.child_results.values()
    metric_sources = metric_ids(branch.metrics_results)
    assert metric_sources and branch.citations == metric_sources
    assert branch.knowledge_results == [] and "nguon-khong-co-trong-cay" not in branch.report.source_refs
    with engine.connect() as conn:
        stored = conn.execute(select(assignments.c.result).where(
            assignments.c.parent_run_id == processed.run_id)).scalar_one()
    assert [r["strategy"] for r in stored["knowledge_results"]] == ["full_context"]  # corpus của READER (cháu)

    # Quyền con = requester ∩ agent ∩ task: scope chỉ hẹp dần theo cây.
    scope = lambda row: {(e.action.value if hasattr(e.action, "value") else e.action, e.resource_id)
                         for e in services.resolver.resolve_scope(ORG, row.execution_scope_ref).entries}
    analyst_scope, reader_scope = scope(analyst), scope(reader)
    assert reader_scope <= analyst_scope
    assert ("source.read", "metrics_query") in analyst_scope and ("source.read", "metrics_query") not in reader_scope


def test_tree_budget_setting_is_validated(monkeypatch):
    from runtime_config import ConfigurationError
    monkeypatch.delenv("CAI_RUN_TREE_MAX_MODEL_STEPS", raising=False)
    monkeypatch.delenv("CAI_RUN_MAX_MODEL_STEPS", raising=False)
    assert runner.run_budgets_from_env() == (16, 48)
    monkeypatch.setenv("CAI_RUN_TREE_MAX_MODEL_STEPS", "10")
    with pytest.raises(ConfigurationError):
        runner.run_budgets_from_env()  # nhỏ hơn budget một run
    for bad in ("0", "-1", "abc"):
        monkeypatch.setenv("CAI_RUN_TREE_MAX_MODEL_STEPS", bad)
        with pytest.raises(ConfigurationError):
            runner.run_budgets_from_env()

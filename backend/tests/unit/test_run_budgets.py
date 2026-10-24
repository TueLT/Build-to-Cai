"""Ngân sách run (Spec 036): dòng ngân sách cho model, lượt cuối không tool, kết quả một phần, dự trữ cho run gốc,
thời gian không tính lúc chờ người, loop guard, giá trị hiệu lực, Template `budget`, báo cáo usage.

Dùng port giả và harness in-memory của `test_harness_topology` (dữ liệu FIXTURE tổng hợp); không gọi model/DB thật.
Integration trên PostgreSQL + model scripted: `tests/integration/test_run_budgets_flow.py`.
"""

import json

from tests.sandbox_support import request_context, request_text
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver

import test_harness_topology as topo
from agents.registry import AgentBudget, AgentConfig
from harness.coordination.graphs import build_agent_graph, recursion_limit_for, thread_config
from harness.coordination.orchestrator import Coordinator
from agents.run_limits import agent_run_limits, default_run_limits, uses_computer, widened_tree
from harness.runtime.budget import (
    InMemoryTreeBudget, RunLimits, RunUsage, TreeLimits, TreeUsage, budget_line, plan_run, plan_tree, report_usage,
    tool_error_key, usage_capture,
)
from harness.runtime.openai_model import OpenAIModelPort, _Decision, _FinalDecision
from harness.runtime.types import (
    ChildResult, FinalOutcome, HumanRequestOutcome, ModelContext, ToolCallError, ToolCallOutcome, ToolCallResult,
)
from persistence.model_settings import EnvDefaults, OrgModelSettings
from runtime_config import AgentLimitCeilings, ConfigurationError, agent_limit_ceilings_from_env
from task_services.usage_report import UsageRow, aggregate, percentile, render, suggest
from tests.template_fixtures import load_template_dir
from template.model import AgentBudget as TemplateAgentBudget
from template.runtime import agent_config
from template.validate import validate_template
from test_unified_graph import MemoryTreeBudget
from tests.template_fixtures import FIXTURE_TEMPLATES
from tests.stream_support import StreamViaCall

REPO = Path(__file__).resolve().parents[3]
AGENT = "FIXTURE_agent"
TOOL = "fixture_lookup"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Scripted:
    """Model giả: `act(context, n)` cho lượt thường, `finalize(context)` cho lượt cuối; báo usage token mỗi lượt."""

    def __init__(self, act, finalize=None, *, tokens: int = 0, clock: Clock | None = None, seconds: float = 0):
        self.act, self.finalize = act, finalize
        self.tokens, self.clock, self.seconds = tokens, clock, seconds
        self.contexts: list[ModelContext] = []

    def decide(self, context: ModelContext):
        self.contexts.append(context)
        if self.tokens:
            report_usage(input_tokens=self.tokens - 10, output_tokens=10)
        if self.clock is not None:
            self.clock.now += self.seconds
        if context.phase == "finalize":
            return (self.finalize or (lambda ctx: FinalOutcome(summary="FIXTURE phần đã có")))(context)
        return self.act(context, len(self.contexts))

    @property
    def phases(self) -> list[str]:
        return [context.phase for context in self.contexts]


class FailingTools:
    """Tool connector giả luôn trả lỗi có cấu trúc (cùng lỗi mỗi lần)."""

    def __init__(self) -> None:
        self.calls = 0

    def bound_tools(self, agent_id):
        return [TOOL]

    def call_tool(self, request, *, run_id, agent_id, scope_ref, verify_manifest):
        self.calls += 1
        return ToolCallResult(tool_id=request.tool_id, call_id=f"call-{self.calls}", status="error",
                              error=ToolCallError(code="tool_error", message="FIXTURE lỗi"))


def call_tool(args=None):
    return lambda ctx, n: ToolCallOutcome(tool_id=TOOL, args=args or {"q": "FIXTURE"})


def run_graph(model, *, steps=None, tokens=None, tree=None, tools=None, root=True):
    graph = build_agent_graph(model=model, checkpointer=InMemorySaver(), max_model_steps=steps, max_tokens=tokens,
                              tree_budget=tree, tools=tools)
    config = thread_config("run-1", recursion_limit_for(steps or 20))
    graph.invoke({"run_id": "run-1", "agent_id": AGENT, "objective": "FIXTURE", "scope_ref": "s", "is_root": root},
                 config)
    return graph.get_state(config).values


def tree_budget(**limits) -> InMemoryTreeBudget:
    return InMemoryTreeBudget(TreeLimits(**limits), root_of=lambda run_id: run_id)


# --- Dòng ngân sách trong context ---


def test_each_model_step_sees_a_platform_budget_line():
    model = Scripted(call_tool(), tokens=100)
    values = run_graph(model, steps=5, tokens=10_000, tree=tree_budget(steps=10, tokens=50_000, seconds=600),
                       tools=FailingTools())
    first, second = model.contexts[:2]
    assert "run này còn 4/5 lượt model sau lượt này" in first.budget
    assert "cả yêu cầu còn 9/10 lượt" in first.budget
    assert "~10000/10000 token" in first.budget and "~50000/50000 token" in first.budget
    assert "giây chạy" in first.budget
    assert "run này còn 3/5" in second.budget and "~9900/10000 token" in second.budget
    assert values["status"] == "succeeded"


def test_budget_line_warns_when_low_and_marks_final_step():
    line = budget_line(RunLimits(steps=10), RunUsage(steps=7), None, None, root=True)
    assert "còn 2/10" in line and "Sắp hết ngân sách" in line
    final = budget_line(RunLimits(steps=10), RunUsage(steps=9), None, None, root=True, final_reason="hết lượt")
    assert "ĐÂY LÀ LƯỢT CUỐI (hết lượt)" in final
    assert budget_line(RunLimits(), RunUsage(), None, None, root=True) is None


def test_no_budget_configured_means_no_line():
    model = Scripted(lambda ctx, n: FinalOutcome(summary="FIXTURE xong"))
    run_graph(model)
    assert model.contexts[0].budget is None


# --- Lượt cuối không tool cho từng loại ngân sách ---


@pytest.mark.parametrize("kind, kwargs", [
    ("run_steps", {"steps": 3}),
    ("run_tokens", {"tokens": 1000}),
    ("tree_steps", {"tree": {"steps": 3}}),
    ("tree_tokens", {"tree": {"steps": 50, "tokens": 1000}}),
])
def test_last_allowed_step_is_a_final_step_without_tools(kind, kwargs):
    # 400 token mỗi lượt: lượt 3 dự báo vượt 1000 token → lượt cuối. 3 lượt model → lượt 3 là lượt cuối.
    model = Scripted(call_tool(), tokens=400)
    tree = tree_budget(**kwargs.pop("tree")) if "tree" in kwargs else None
    values = run_graph(model, tree=tree, tools=FailingTools(), **kwargs)
    assert model.phases == ["act", "act", "finalize"]
    assert "ĐÂY LÀ LƯỢT CUỐI" in model.contexts[-1].budget
    assert values["status"] == "succeeded" and values.get("failure") is None
    assert values["result"]["summary"] == "FIXTURE phần đã có"
    assert values["result"]["partial"] == {"reason": "budget_exhausted", "budget": kind, "finished_by": "model"}
    assert any("kết quả một phần" in item for item in values["result"]["report"]["limitations"])


def test_tree_time_budget_triggers_final_step():
    clock = Clock()
    runs = topo.FakeRunStore([])
    budget = MemoryTreeBudget(runs, limit=50, seconds=100, clock=clock)
    model = Scripted(lambda ctx, n: ToolCallOutcome(tool_id=TOOL, args={"n": n}), clock=clock, seconds=30)
    coordinator = single_agent(model, budget, runs, tools=FailingTools())
    run = coordinator.start_run(org_id=topo.ORG, initiator_id=topo.FIXTURE_INITIATOR, objective="FIXTURE",
                                scope_ref="s")
    # 30 giây mỗi lượt: lượt 1–4 thường (0, 30, 60, 90 giây đã chạy), lượt 5 thấy 120 ≥ 100 → lượt cuối.
    assert model.phases == ["act", "act", "act", "act", "finalize"]
    assert run.status == "succeeded" and run.output["partial"]["budget"] == "tree_time"


def test_final_step_that_still_asks_for_tools_is_finished_by_platform_with_evidence_kept():
    model = Scripted(call_tool(), finalize=lambda ctx: ToolCallOutcome(tool_id=TOOL, args={}))
    values = run_graph(model, steps=2, tools=FailingTools())
    assert model.phases == ["act", "finalize"]
    assert values["result"]["partial"] == {"reason": "budget_exhausted", "budget": "run_steps",
                                           "finished_by": "platform"}
    assert "1 kết quả tool" in values["result"]["summary"]
    assert len(values["tool_results"]) == 1  # evidence thô vẫn nằm trong state, đi theo kết quả về run cha


def test_tree_refusing_the_step_finishes_without_calling_the_model():
    tree = tree_budget(steps=1)
    tree.consume("run-1", agent_id=AGENT, limit=1)  # nhánh khác đã dùng hết lượt của cây
    model = Scripted(call_tool())
    values = run_graph(model, tree=tree)
    assert model.contexts == []
    assert values["result"]["partial"] == {"reason": "budget_exhausted", "budget": "tree_steps",
                                           "finished_by": "platform"}


def test_final_step_does_not_repair_evidence_but_drops_unverified_claims():
    from harness.runtime.types import Observation, Report
    ghost = FinalOutcome(summary="FIXTURE", report=Report(observations=[
        Observation(statement="FIXTURE claim", claim_type="observation", source_refs=["FIXTURE_ghost"])]))
    model = Scripted(call_tool(), finalize=lambda ctx: ghost)
    values = run_graph(model, steps=2, tools=FailingTools())
    report = values["result"]["report"]
    assert values["status"] == "succeeded" and report["observations"] == []
    assert any("FIXTURE_ghost" in item for item in report["limitations"])
    assert model.phases == ["act", "finalize"]  # không có lượt repair


# --- Kết quả một phần của run con đi về run cha; dự trữ cho run gốc ---


def invalid_twice_then(final):
    """Run con: truy xuất được evidence, rồi output sai hai lần liên tiếp (như sự cố thật: tool_call thiếu tool_id)."""
    def act(ctx: ModelContext):
        if not ctx.knowledge_results:
            return topo.kb_act(ctx)
        return {"outcome_kind": "tool_call", "tool_id": None, "args": {}}
    return {(topo.KB, "act"): act, (topo.KB, "finalize"): final}


@pytest.mark.parametrize("finished_by", ["model", "platform"])
def test_child_with_invalid_output_returns_partial_result_and_parent_continues(finished_by):
    final = ((lambda ctx: FinalOutcome(summary="FIXTURE KB phần đã có")) if finished_by == "model"
             else (lambda ctx: {"outcome_kind": "tool_call", "tool_id": None, "args": {}}))
    h = topo.make_harness(invalid_twice_then(final))
    root = topo.run_to_approval(h)

    kb_run = next(r for r in h.runs.rows.values() if r.agent_id == topo.KB)
    assert kb_run.status == "succeeded" and kb_run.failure is None
    assert kb_run.output["partial"] == {"reason": "model_output_invalid", "budget": None, "finished_by": finished_by}
    assert h.model.phases(topo.KB) == ["act", "act", "act", "finalize"]
    # Cha nhận kết quả như kết quả thường (kèm lý do + evidence thô đã truy xuất) và làm tiếp tới đề xuất.
    synthesize = next(c for c in h.model.calls if c.agent_id == topo.COORDINATOR and c.phase == "synthesize")
    kb_result = next(r for r in synthesize.child_results.values() if r.agent_id == topo.KB)
    assert kb_result.status == "succeeded" and kb_result.partial.reason == "model_output_invalid"
    assert kb_result.knowledge_results  # dữ liệu đã có không bị mất
    assert root.status == "waiting_human" and root.wait_reason == "approval"


def test_root_reserve_lets_coordinator_synthesize_after_children_spend_the_tree():
    runs = topo.FakeRunStore([])
    budget = MemoryTreeBudget(runs, limit=5, reserve_steps=2)
    h = topo.make_harness({(topo.COORDINATOR, "synthesize"): lambda ctx: FinalOutcome(summary="FIXTURE tổng hợp")},
                          runs=runs, tree_budget=budget)
    root = topo.run_to_approval(h)

    # Run con chỉ dùng tới 3 lượt (5 − 2 dự trữ): SHAREPOINT gọi tool (2) rồi lượt cuối (3); KB không còn lượt.
    children = {r.agent_id: r for r in h.runs.rows.values() if r.parent_run_id}
    assert children[topo.SHAREPOINT].output["partial"]["finished_by"] == "model"
    assert children[topo.KB].output["partial"]["finished_by"] == "platform"
    # Run gốc dùng phần dự trữ: lượt tổng hợp thường (không phải lượt cuối ép buộc), kết quả đầy đủ.
    assert h.model.phases(topo.COORDINATOR) == ["act", "synthesize"]
    assert root.status == "succeeded" and "partial" not in root.output
    assert budget.used[root.run_id] == 4


def test_reserve_never_exceeds_half_of_a_lowered_tree_budget():
    limits = TreeLimits(steps=3, tokens=100, reserve_steps=2, reserve_tokens=80)
    assert limits.step_limit(root=False) == 2 and limits.step_limit(root=True) == 3
    assert limits.token_limit(root=False) == 50 and limits.token_limit(root=True) == 100


# --- Thời gian chạy không tính lúc chờ người ---


def single_agent(model, budget, runs, *, tools=None):
    graph = build_agent_graph(model=model, checkpointer=InMemorySaver(), tree_budget=budget, tools=tools)
    return Coordinator(coordinator_agent_id=AGENT, graphs={AGENT: graph}, runs=runs,
                       assignments=topo.FakeAssignmentStore([]), budget=budget,
                       new_id=lambda prefix, counter=iter(range(1, 1000)): f"{prefix}_{next(counter)}")


def test_wall_clock_excludes_time_waiting_for_a_human():
    clock = Clock()
    runs = topo.FakeRunStore([])
    budget = MemoryTreeBudget(runs, limit=50, seconds=100, clock=clock)
    model = Scripted(lambda ctx, n: HumanRequestOutcome(wait_reason="input", question="FIXTURE?") if n == 1
                     else FinalOutcome(summary="FIXTURE xong"), clock=clock, seconds=10)
    coordinator = single_agent(model, budget, runs)
    run = coordinator.start_run(org_id=topo.ORG, initiator_id=topo.FIXTURE_INITIATOR, objective="FIXTURE",
                                scope_ref="s")
    assert run.wait_reason == "input"
    clock.now += 3600  # requester trả lời sau một giờ
    done = coordinator.reply(run.run_id, wait_id=run.wait_id, wait_revision=run.wait_revision,
                             actor_id=topo.FIXTURE_INITIATOR, text="FIXTURE trả lời")
    assert budget.usage(run.run_id).active_seconds == pytest.approx(20)
    assert model.phases == ["act", "act"]  # một giờ chờ không làm lượt sau thành lượt cuối
    assert done.status == "succeeded" and "partial" not in done.output


def test_overlapping_segments_count_once():
    clock = Clock()
    budget = tree_budget(steps=5, seconds=100)
    budget._clock = clock
    with budget.segment("run-1", agent_id=AGENT):
        clock.now += 5
        with budget.segment("run-1", agent_id=AGENT):  # nhánh song song cùng cây
            clock.now += 5
        clock.now += 5
    clock.now += 50  # không có khoảng nào mở: không tính
    assert budget.usage("run-1").active_seconds == pytest.approx(15)


# --- Loop guard ---


def test_repeated_failing_tool_call_gets_notice_then_final_step():
    tools = FailingTools()
    model = Scripted(call_tool())
    values = run_graph(model, steps=20, tools=tools)
    assert model.phases == ["act", "act", "act", "finalize"]
    first, second, third = values["tool_results"]
    assert not any("lặp lại" in item for item in first["limitations"])
    assert any("lặp lại đúng lời gọi tool lỗi" in item for item in second["limitations"])
    assert values["result"]["partial"] == {"reason": "repeated_tool_error", "budget": None, "finished_by": "model"}
    assert tools.calls == 3


def test_changing_the_arguments_resets_the_loop_guard():
    model = Scripted(lambda ctx, n: ToolCallOutcome(tool_id=TOOL, args={"n": n}) if n < 5
                     else FinalOutcome(summary="FIXTURE xong"))
    values = run_graph(model, steps=20, tools=FailingTools())
    assert "finalize" not in model.phases and "partial" not in values["result"]


def test_tool_error_key_ignores_call_id_but_not_error():
    call = {"outcome_kind": "tool_call", "tool_id": TOOL, "args": {"q": 1}}
    error = {"status": "error", "call_id": "a", "error": {"code": "tool_error", "message": "x"}}
    assert tool_error_key(call, error) == tool_error_key(call, {**error, "call_id": "b"})
    assert tool_error_key(call, error) != tool_error_key(call, {**error, "error": {"code": "timeout", "message": "x"}})
    assert tool_error_key(call, {"status": "ok"}) is None


# --- Kế hoạch thuần ---


def test_plan_run_and_tree():
    assert plan_run(RunLimits(steps=3), RunUsage(steps=1)).final is None
    assert plan_run(RunLimits(steps=3), RunUsage(steps=2)).final == "run_steps"
    assert plan_run(RunLimits(steps=3), RunUsage(steps=3)).stop == "run_steps"
    assert plan_run(RunLimits(tokens=1000), RunUsage(tokens=700, last_step_tokens=400)).final == "run_tokens"
    assert plan_run(RunLimits(tokens=1000), RunUsage(tokens=500, last_step_tokens=400)).final is None
    limits = TreeLimits(steps=10, tokens=1000, seconds=60, reserve_steps=2)
    assert plan_tree(limits, None, root=False, usage=RunUsage()).stop == "tree_steps"
    assert plan_tree(limits, TreeUsage(steps=8), root=False, usage=RunUsage()).final == "tree_steps"
    assert plan_tree(limits, TreeUsage(steps=8), root=True, usage=RunUsage()).final is None
    assert plan_tree(limits, TreeUsage(steps=1, active_seconds=61), root=True, usage=RunUsage()).final == "tree_time"


def test_usage_capture_sums_every_provider_call_in_the_step():
    with usage_capture() as usage:
        report_usage(input_tokens=100, output_tokens=20)
        report_usage(input_tokens=50, output_tokens=None)
    assert (usage.input_tokens, usage.output_tokens, usage.total) == (150, 20, 170)
    report_usage(input_tokens=1, output_tokens=1)  # ngoài lượt model: bỏ qua, không lỗi


# --- Giá trị hiệu lực: min(env, org, Template) ---


def test_effective_budget_is_min_of_env_org_and_template():
    env = EnvDefaults(max_output_tokens=4000, max_model_steps=16, tree_max_model_steps=48, reasoning_summary="auto",
                      max_tokens=400_000, tree_max_tokens=1_200_000, tree_max_seconds=900)
    assert OrgModelSettings().effective(env).max_tokens == 400_000
    effective = OrgModelSettings(max_tokens=900_000, tree_max_tokens=300_000, tree_max_seconds=600).effective(env)
    # Org không nâng được trần; token một run bị hạ theo cây.
    assert (effective.max_tokens, effective.tree_max_tokens, effective.tree_max_seconds) == (300_000, 300_000, 600)
    config = AgentConfig(agent_id="a", display_name="A", role="r", model_ref="m", instructions="x",
                         budget=AgentBudget(max_model_steps=6))
    ceilings = AgentLimitCeilings()
    assert agent_run_limits(config, 16, 400_000, ceilings) == (6, 400_000)
    plain = config.model_copy(update={"budget": None})
    assert agent_run_limits(plain, 16, 1000, ceilings) == (16, 1000)


# --- Trần theo agent (Spec 170 §13): agent máy tính, Template nâng trần tới trần platform ---


def agent(tools=(), budget=None) -> AgentConfig:
    return AgentConfig(agent_id="a", display_name="A", role="r", model_ref="m", instructions="x", tool_ids=tuple(tools),
                       budget=budget)


def test_template_budget_raises_or_lowers_up_to_platform_ceiling():
    ceilings = AgentLimitCeilings(steps=120, tokens=3_000_000)
    raised = agent(budget=AgentBudget(max_model_steps=60, max_tokens=1_000_000))
    assert agent_run_limits(raised, 16, 400_000, ceilings) == (60, 1_000_000)
    too_high = agent(budget=AgentBudget(max_model_steps=500, max_tokens=9_000_000))
    assert agent_run_limits(too_high, 16, 400_000, ceilings) == (120, 3_000_000)
    lowered = agent(tools=["browser"], budget=AgentBudget(max_model_steps=10))
    assert agent_run_limits(lowered, 16, 400_000, ceilings) == (10, 2_000_000)  # token: mặc định máy tính


def test_computer_agents_default_to_computer_limits():
    ceilings = AgentLimitCeilings()
    for tools in (["browser"], ["computer"], ["fixture_lookup", "browser"]):
        assert uses_computer(agent(tools))
        assert default_run_limits(agent(tools), 16, 400_000, ceilings) == (80, 2_000_000)
    assert not uses_computer(agent(["fixture_lookup"]))
    assert default_run_limits(agent(["fixture_lookup"]), 16, 400_000, ceilings) == (16, 400_000)
    # Trần chung đã cao hơn mặc định máy tính thì giữ trần chung.
    assert default_run_limits(agent(["browser"]), 100, 2_500_000, ceilings) == (100, 2_500_000)


def test_tree_widens_for_the_widest_agent_only_when_needed():
    ceilings = AgentLimitCeilings()
    common = dict(steps=48, tokens=1_200_000, seconds=900, run_steps=16, run_tokens=400_000, reserve_steps=2,
                  reserve_tokens=50_000, ceilings=ceilings)
    assert widened_tree([agent(["fixture_lookup"])], **common) == (48, 1_200_000, 900)
    assert widened_tree([], **common) == (48, 1_200_000, 900)
    # Run gốc 16 lượt giao cho agent máy tính 80 lượt + dự trữ; thời gian theo tỉ lệ lượt, tối đa trần platform.
    assert widened_tree([agent(), agent(["browser"])], **common) == (16 + 80 + 2, 400_000 + 2_000_000 + 50_000, 3600)
    small = agent(budget=AgentBudget(max_model_steps=24))
    assert widened_tree([small], **common) == (48, 1_200_000, 1350)  # 48 ≥ 16 + 24 + 2; 900 × 24/16


def test_recursion_limit_follows_the_widest_agent():
    ceilings = AgentLimitCeilings()
    widest = max(agent_run_limits(item, 16, 400_000, ceilings)[0] for item in (agent(), agent(["computer"])))
    assert widest == 80 and recursion_limit_for(widest) > recursion_limit_for(16)


CEILING_ENV = ("CAI_AGENT_MAX_MODEL_STEPS_CEILING", "CAI_AGENT_MAX_TOKENS_CEILING", "CAI_AGENT_MAX_SECONDS_CEILING",
               "CAI_COMPUTER_RUN_MAX_MODEL_STEPS", "CAI_COMPUTER_RUN_MAX_TOKENS", "CAI_RUN_MAX_MODEL_STEPS",
               "CAI_RUN_MAX_TOKENS", "CAI_RUN_TREE_MAX_SECONDS")


@pytest.mark.parametrize("env", [
    {"CAI_COMPUTER_RUN_MAX_MODEL_STEPS": "130"},  # mặc định máy tính vượt trần platform
    {"CAI_COMPUTER_RUN_MAX_TOKENS": "3000001"},
    {"CAI_AGENT_MAX_MODEL_STEPS_CEILING": "8"},  # trần platform thấp hơn trần chung một run
    {"CAI_AGENT_MAX_TOKENS_CEILING": "100"},
    {"CAI_AGENT_MAX_SECONDS_CEILING": "60"},  # thấp hơn thời gian cây
    {"CAI_COMPUTER_RUN_MAX_TOKENS": "abc"},
])
def test_agent_limit_ceilings_from_env_are_checked(monkeypatch, env):
    for name in CEILING_ENV:
        monkeypatch.delenv(name, raising=False)
    assert agent_limit_ceilings_from_env() == AgentLimitCeilings()
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(ConfigurationError):
        agent_limit_ceilings_from_env()


def test_agent_limit_ceilings_from_env_reads_overrides(monkeypatch):
    for name in CEILING_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CAI_AGENT_MAX_MODEL_STEPS_CEILING", "200")
    monkeypatch.setenv("CAI_COMPUTER_RUN_MAX_MODEL_STEPS", "150")
    limits = agent_limit_ceilings_from_env()
    assert (limits.steps, limits.computer_steps, limits.tokens) == (200, 150, 3_000_000)


def test_agent_budget_is_left_out_of_snapshot_when_not_declared():
    config = AgentConfig(agent_id="a", display_name="A", role="r", model_ref="m", instructions="x")
    assert "budget" not in config.model_dump(mode="json")
    declared = config.model_copy(update={"budget": AgentBudget(max_tokens=5000)})
    assert declared.model_dump(mode="json")["budget"] == {"max_tokens": 5000}
    assert declared.config_version != config.config_version


# --- Template `budget` ---


def debate_template_with(budget: dict):
    template = load_template_dir(FIXTURE_TEMPLATES / "_sample_debate")
    agent = template.agents[0]
    edited = type(agent).model_validate({**agent.model_dump(), "budget": budget})
    return template.model_copy(update={"agents": (edited, *template.agents[1:])}), edited


def test_template_budget_maps_to_agent_config_and_is_validated_against_platform_ceiling():
    template, agent = debate_template_with({"max_model_steps": 8, "max_tokens": 200_000})
    assert agent_config(agent, revision=0).budget == AgentBudget(max_model_steps=8, max_tokens=200_000)
    refs = {"model-coordinator", "model-specialist"}
    assert not [i for i in validate_template(template, model_refs=refs, full_context_max=50_000,
                                             run_budget_ceilings=(120, 3_000_000)) if "budget" in i.path]
    issues = [f"{i.path}: {i.message}" for i in validate_template(template, model_refs=refs, full_context_max=50_000,
                                                                   run_budget_ceilings=(4, 100_000))]
    assert any(item.startswith("budget.max_model_steps") and "CAI_AGENT_MAX_MODEL_STEPS_CEILING=4" in item
               for item in issues)
    assert any(item.startswith("budget.max_tokens") and "CAI_AGENT_MAX_TOKENS_CEILING=100000" in item
               for item in issues)


def test_template_budget_shape_is_checked():
    with pytest.raises(ValueError):
        TemplateAgentBudget()
    with pytest.raises(ValueError):
        TemplateAgentBudget(max_model_steps=0)
    agent = load_template_dir(FIXTURE_TEMPLATES / "_sample_debate").agents[0]
    assert "budget" not in agent.model_dump()  # không khai: nội dung/digest Template cũ giữ nguyên


# --- OpenAI port: lượt cuối dùng schema chỉ có `final`, usage vào ngân sách ---


def test_openai_final_step_uses_final_only_schema_and_reports_usage():
    from test_model_port import FakeClient, REPO as _repo  # noqa: F401
    from agents.snapshot import TemplatePin
    from template.loader import template_digest
    from template.runtime import TemplateAgentRegistry

    template = load_template_dir(FIXTURE_TEMPLATES / "_sample")
    registry = TemplateAgentRegistry(template, TemplatePin(org_id=template.org_id, version=1,
                                                           digest=template_digest(template)),
                                     REPO / "configs" / "models.json", revisions={},
                                     active_agent_ids={agent.member_id for agent in template.agents})

    class Responses(StreamViaCall):
        def __init__(self):
            self.calls = []

        def parse(self, **kwargs):
            self.calls.append(kwargs)

            class Usage:
                input_tokens, output_tokens = 1200, 80

            class Response:
                output_parsed = _FinalDecision(outcome_kind="final", summary="FIXTURE phần đã có", report=None)
                usage = Usage()

            return Response()

    responses = Responses()
    model = OpenAIModelPort(FakeClient(responses), registry, max_output_tokens=1000, request_timeout_seconds=30)
    context = ModelContext(run_id="run-1", agent_id="sample-orchestrator", phase="finalize", objective="FIXTURE",
                           scope_ref="s", budget="Ngân sách còn lại (platform tính): FIXTURE.")
    with usage_capture() as usage:
        outcome = model.decide(context)
    call = responses.calls[0]
    assert outcome.outcome_kind == "final" and usage.total == 1280
    assert call["text_format"] is _FinalDecision and "tools" not in call
    assert "Lượt cuối" in request_text(call)
    assert request_context(call)["budget"].startswith("Ngân sách còn lại")
    normal = context.model_copy(update={"phase": "act", "budget": None})
    model.decide(normal)
    assert responses.calls[1]["text_format"] is _Decision and "budget" not in request_context(responses.calls[1])


# --- Báo cáo usage ---


def test_percentile_and_suggested_cap():
    assert percentile([], 0.95) == 0
    assert percentile([1, 2, 3, 4], 0.5) == 2 and percentile(list(range(1, 21)), 0.95) == 19
    # 1,5 × p95 nhưng không bao giờ thấp hơn max của run thành công.
    assert suggest([2, 3, 4, 10], successful=[2, 3, 4]) == 15
    assert suggest([2, 2, 2, 2], successful=[2, 2, 2, 30]) == 30


def test_report_aggregates_per_agent_and_tree_and_counts_budget_exhausted():
    exhausted = {"reason": "budget_exhausted", "budget": "run_steps", "finished_by": "model"}
    runs = [
        ("analyst", UsageRow("r1", steps=4, tokens=40_000, seconds=12.0, status="succeeded", template_version=3)),
        ("analyst", UsageRow("r2", steps=6, tokens=60_000, seconds=20.0, status="succeeded", template_version=3)),
        ("analyst", UsageRow("r3", steps=16, tokens=150_000, seconds=80.0, status="succeeded", partial=exhausted)),
        ("coordinator", UsageRow("r4", steps=3, tokens=20_000, seconds=5.0, status="succeeded")),
        ("coordinator", UsageRow("r5", steps=2, tokens=9_000, seconds=3.0, status="failed")),
    ]
    trees = [UsageRow("r4", steps=13, tokens=120_000, seconds=40.0, status="succeeded"),
             UsageRow("r5", steps=18, tokens=159_000, seconds=83.0, status="failed")]
    report = aggregate(runs, trees)
    analyst = next(item for item in report["agents"] if item["name"] == "analyst")
    assert analyst["runs"] == 3 and analyst["budget_exhausted"] == 1 and analyst["partial"] == 1
    assert analyst["steps"] == {"p50": 6, "p95": 16, "max": 16, "suggested": 24}
    assert analyst["partial_reasons"] == {"run_steps": 1} and analyst["template_versions"] == [3]
    assert report["trees"]["runs"] == 2 and report["trees"]["failed"] == 1
    assert report["suggested_env"]["CAI_RUN_TREE_MAX_MODEL_STEPS"] == 27
    assert report["suggested_env"]["CAI_RUN_TREE_MAX_SECONDS"] == 125
    text = render(report, org_id="org-x", since=__import__("datetime").date(2026, 1, 1))
    assert "analyst" in text and "CAI_RUN_MAX_MODEL_STEPS=24" in text and "hết NS" in text


def test_child_result_partial_round_trips():
    result = ChildResult(assignment_id="a", delegation_key="k", child_run_id="c", agent_id="x", status="succeeded",
                         partial={"reason": "budget_exhausted", "budget": "tree_tokens"})
    assert ChildResult.model_validate(result.model_dump(mode="json")).partial.finished_by == "model"
    # Kết quả con ghi trước Spec 036 (không có field) vẫn đọc được.
    legacy = {key: value for key, value in result.model_dump(mode="json").items() if key != "partial"}
    assert ChildResult.model_validate(legacy).partial is None


# --- Env (ADR 007): mặc định, validate ---


def test_token_time_and_reserve_settings_are_validated(monkeypatch):
    from runtime_config import ConfigurationError, token_time_budgets_from_env, tree_reserve_from_env

    for name in ("CAI_RUN_MAX_TOKENS", "CAI_RUN_TREE_MAX_TOKENS", "CAI_RUN_TREE_MAX_SECONDS", "CAI_RUN_MAX_MODEL_STEPS",
                 "CAI_RUN_TREE_MAX_MODEL_STEPS", "CAI_RUN_TREE_RESERVE_STEPS", "CAI_RUN_TREE_RESERVE_TOKENS"):
        monkeypatch.delenv(name, raising=False)
    assert token_time_budgets_from_env() == (400_000, 1_200_000, 900)
    assert tree_reserve_from_env() == (2, 50_000)
    monkeypatch.setenv("CAI_RUN_TREE_RESERVE_STEPS", "0")
    assert tree_reserve_from_env() == (0, 50_000)
    for name, bad in (("CAI_RUN_TREE_MAX_TOKENS", "1000"), ("CAI_RUN_TREE_MAX_SECONDS", "0"),
                      ("CAI_RUN_MAX_TOKENS", "abc")):
        monkeypatch.setenv(name, bad)
        with pytest.raises(ConfigurationError):
            token_time_budgets_from_env()
        monkeypatch.delenv(name)
    for name, bad in (("CAI_RUN_TREE_RESERVE_STEPS", "48"), ("CAI_RUN_TREE_RESERVE_STEPS", "-1"),
                      ("CAI_RUN_TREE_RESERVE_TOKENS", "1200000")):
        monkeypatch.setenv(name, bad)
        with pytest.raises(ConfigurationError):
            tree_reserve_from_env()
        monkeypatch.delenv(name)

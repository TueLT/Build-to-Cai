"""Ngân sách run (Spec 036) trên PostgreSQL + HTTP + runner thật, Template test của Spec 015 (`stock-analyst` vừa đọc số
liệu vừa giao việc cho `policy-reader`).

- Cây hết ngân sách lượt model: run con trả kết quả một phần, run gốc vẫn có câu trả lời cuối (dùng phần dự trữ, hoặc
  platform tự tổng hợp khi hết hẳn); không run nào `failed`, slot hội thoại được giải phóng.
- Usage bền (`run_usage`, `run_tree_budgets`) đủ cho `npm run usage:report`.

Model scripted (dữ liệu tổng hợp của Template), báo usage token giả; không gọi model/network thật.
"""

from sqlalchemy import select, text

from harness.coordination import runner
from harness.runtime.budget import report_usage
from harness.runtime.types import FinalOutcome, MetricQuery, Observation, Report, ToolRequestOutcome
from persistence.checkpoint import postgres_checkpointer
from persistence.harness_stores import PgRunStore
from persistence.schema import messages, run_steps, run_tree_budgets, run_usage, turn_requests
from task_services.usage_report import load as load_report, render
from test_effect_routing import start_chat
from test_template_platform import ANALYST, MANAGER, ORCH, ORG, READER, sample  # noqa: F401
from test_unified_graph_flow import analyst_delegates_template, delegate, metric_ids, settings_for, tree
from test_template_platform import seed

TOKENS_IN, TOKENS_OUT = 1_000, 100


def metric_report(results, summary):
    sources = metric_ids(results)
    return FinalOutcome(summary=summary, report=Report(
        observations=[Observation(statement="Đơn xuất trễ ở kho-a theo số liệu tổng hợp.", claim_type="metric",
                                  metric_id="don-xuat-tre", source_refs=sources)], source_refs=sources))


class BudgetFlowModel:
    """ORCH giao ANALYST; ANALYST đọc số liệu rồi định giao READER. Lượt cuối (`finalize`) trả phần đã có."""

    contexts: list = []
    cached = 0  # Spec 041: phần token vào báo là đọc từ prompt cache

    def __init__(self, client, registry, **settings):
        pass

    def decide(self, c):
        type(self).contexts.append(c)
        report_usage(input_tokens=TOKENS_IN, output_tokens=TOKENS_OUT, cached_input_tokens=type(self).cached)
        if c.agent_id == ORCH:
            if not c.child_results:
                return delegate(ANALYST, "metrics")
            (branch,) = c.child_results.values()
            return metric_report(branch.metrics_results, f"Tổng hợp từ nhánh phân tích: {branch.summary}")
        if c.agent_id == ANALYST:
            if c.phase == "finalize":
                return metric_report(c.metrics_results, "Phần đã có: số liệu kho-a; chưa đối chiếu quy định.")
            if not c.metrics_results:
                return ToolRequestOutcome(tool="metrics_query", metric_query=MetricQuery(
                    metric_id="don-xuat-tre", window_start="2026-09-08", window_end="2026-09-10",
                    dimensions={"kho": ["kho-a"]}))
            return delegate(READER, "policy")
        return FinalOutcome(summary="Đã đối chiếu quy định kho")


def run_budget_flow(client, headers, engine, database_url, monkeypatch, settings):
    seed(engine, analyst_delegates_template())
    BudgetFlowModel.contexts = []
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setattr(runner, "OpenAIModelPort", BudgetFlowModel)
    start_chat(client, lambda user: headers(user), MANAGER, ORCH, "Phân tích đơn xuất trễ ở kho-a.")
    with postgres_checkpointer(database_url) as cp:
        return runner.build_worker(engine, cp, settings).poll_once()


def db_now(engine):
    with engine.connect() as conn:
        return conn.execute(text("SELECT clock_timestamp()")).scalar_one()


def test_tree_budget_child_returns_partial_and_root_answers_from_reserve(sample, engine, database_url, monkeypatch):
    client, _, headers = sample
    since = db_now(engine)
    # Trần cây 5, dự trữ 2 cho run gốc → run con dùng tới lượt 3. Lượt 1: ORCH giao việc; 2: ANALYST đọc số liệu;
    # 3: lượt cuối không tool của ANALYST (không giao READER được nữa); 4: ORCH tổng hợp bằng phần dự trữ.
    processed = run_budget_flow(client, headers, engine, database_url, monkeypatch,
                                settings_for(tree_max_model_steps=5, tree_reserve_steps=2))

    assert processed.status == "succeeded", processed
    root = PgRunStore(engine).get(processed.run_id)
    assert "partial" not in root.output and root.failure is None
    children = tree(engine, processed.run_id)
    assert set(children) == {ANALYST}  # READER không được giao: lượt cuối không có tool/giao việc
    analyst = PgRunStore(engine).get(children[ANALYST].run_id)
    assert analyst.status == "succeeded"
    assert analyst.output["partial"] == {"reason": "budget_exhausted", "budget": "tree_steps", "finished_by": "model"}
    phases = [(c.agent_id, c.phase) for c in BudgetFlowModel.contexts]
    assert phases == [(ORCH, "act"), (ANALYST, "act"), (ANALYST, "finalize"), (ORCH, "synthesize")]
    # Run gốc thấy kết quả con kèm lý do dừng sớm + evidence thô, và dòng ngân sách của từng lượt.
    synth = BudgetFlowModel.contexts[-1]
    (branch,) = synth.child_results.values()
    assert branch.partial.budget == "tree_steps" and metric_ids(branch.metrics_results)
    assert "cả yêu cầu còn 1/5 lượt" in synth.budget
    assert "cả yêu cầu còn 0/3 lượt" in BudgetFlowModel.contexts[2].budget

    with engine.connect() as conn:
        usage = {row.agent_id: row for row in conn.execute(select(run_usage).where(
            run_usage.c.root_run_id == processed.run_id))}
        budget = conn.execute(select(run_tree_budgets).where(
            run_tree_budgets.c.root_run_id == processed.run_id)).one()
        step = conn.execute(select(run_steps.c.detail).where(
            run_steps.c.step_id == f"{processed.run_id}:step:2")).scalar_one()
    assert (usage[ORCH].model_steps, usage[ANALYST].model_steps) == (2, 2)
    assert usage[ANALYST].input_tokens == 2 * TOKENS_IN and usage[ANALYST].output_tokens == 2 * TOKENS_OUT
    assert usage[ORCH].active_ms > 0 and usage[ANALYST].active_ms > 0
    assert (budget.model_steps, budget.input_tokens + budget.output_tokens) == (4, 4 * (TOKENS_IN + TOKENS_OUT))
    assert budget.active_count == 0 and budget.active_since is None and budget.active_ms > 0
    # Dòng hoạt động: token cả cây lúc bắt đầu bước tổng hợp (3 lượt trước) / trần token cây.
    assert (step["tree_tokens_used"], step["tree_token_budget"]) == (3 * (TOKENS_IN + TOKENS_OUT), 1_200_000)

    # Báo cáo usage: số liệu bền đủ để gợi ý trần.
    with engine.connect() as conn:
        report = load_report(conn, ORG, since)
    agents = {item["name"]: item for item in report["agents"]}
    assert agents[ANALYST]["budget_exhausted"] == 1 and agents[ANALYST]["partial_reasons"] == {"tree_steps": 1}
    assert agents[ORCH]["steps"]["max"] == 2 and report["trees"]["runs"] == 1
    assert report["trees"]["steps"]["max"] == 4 and report["suggested_env"]["CAI_RUN_TREE_MAX_MODEL_STEPS"] == 6
    assert "CAI_RUN_TREE_MAX_MODEL_STEPS=6" in render(report, org_id=ORG, since=since.date())


def test_tree_budget_fully_spent_root_ends_with_platform_partial_answer(sample, engine, database_url, monkeypatch):
    client, _, headers = sample
    # Trần cây 3, không dự trữ: ANALYST dùng lượt cuối của cây; ORCH không còn lượt → platform tổng hợp phần đã có.
    processed = run_budget_flow(client, headers, engine, database_url, monkeypatch,
                                settings_for(tree_max_model_steps=3, tree_reserve_steps=0))

    assert processed.status == "succeeded", processed
    root = PgRunStore(engine).get(processed.run_id)
    assert root.output["partial"] == {"reason": "budget_exhausted", "budget": "tree_steps", "finished_by": "platform"}
    assert "Phần đã có: số liệu kho-a" in root.output["summary"]
    assert [(c.agent_id, c.phase) for c in BudgetFlowModel.contexts] == [
        (ORCH, "act"), (ANALYST, "act"), (ANALYST, "finalize")]
    assert {row.status for row in tree(engine, processed.run_id).values()} == {"succeeded"}
    with engine.connect() as conn:
        status = conn.execute(select(turn_requests.c.status).where(
            turn_requests.c.request_id == processed.request_id)).scalar_one()
        published = conn.execute(select(messages.c.text).where(messages.c.run_id == processed.run_id)).scalars().all()
    assert status == "finished"  # slot conversation được giải phóng
    # Câu trả lời cuối tới người dùng kèm giới hạn "kết quả một phần".
    assert any("kết quả một phần" in body for body in published)
    view = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(MANAGER))
    assert view.status_code == 200 and view.json()["partial"]["finished_by"] == "platform"


def test_cached_input_tokens_are_stored_and_weighted_in_budgets_and_report(sample, engine, database_url, monkeypatch):
    """Spec 041 §4: token vào đọc từ prompt cache lưu riêng (`run_usage`, `run_tree_budgets`), tính ngân sách với trọng
    số `CAI_BUDGET_CACHED_INPUT_WEIGHT` (dòng hoạt động, báo cáo); `input_tokens` vẫn là token vào đủ."""
    client, _, headers = sample
    since = db_now(engine)
    monkeypatch.setattr(BudgetFlowModel, "cached", 800)
    processed = run_budget_flow(client, headers, engine, database_url, monkeypatch,
                                settings_for(tree_max_model_steps=5, tree_reserve_steps=2, cached_input_weight=0.1))
    assert processed.status == "succeeded"
    weighted = TOKENS_IN - 800 + 80 + TOKENS_OUT  # 380 mỗi lượt
    with engine.connect() as conn:
        usage = {row.agent_id: row for row in conn.execute(select(run_usage).where(
            run_usage.c.root_run_id == processed.run_id))}
        budget = conn.execute(select(run_tree_budgets).where(
            run_tree_budgets.c.root_run_id == processed.run_id)).one()
        step = conn.execute(select(run_steps.c.detail).where(
            run_steps.c.step_id == f"{processed.run_id}:step:2")).scalar_one()
        report = load_report(conn, ORG, since, cached_weight=0.1)
    assert (usage[ANALYST].input_tokens, usage[ANALYST].cached_input_tokens) == (2 * TOKENS_IN, 2 * 800)
    assert (budget.input_tokens, budget.cached_input_tokens) == (4 * TOKENS_IN, 4 * 800)
    assert step["tree_tokens_used"] == 3 * weighted  # dòng hoạt động dùng token tính ngân sách
    assert report["trees"]["tokens"]["max"] == 4 * weighted and report["trees"]["cache_ratio"] == 0.8
    assert "80%" in render(report, org_id=ORG, since=since.date())

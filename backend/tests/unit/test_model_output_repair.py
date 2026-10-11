"""Output model sai contract outcome (`model_output_invalid`): model được sửa đúng một lần, tính vào budget.

Model giả trả dict outcome thô giống output thật đã làm run con fail (tool_request metrics_query kèm
knowledge_query thừa). Mọi ID/nội dung là FIXTURE; không gọi model/DB thật.
"""

import logging

from langgraph.checkpoint.memory import InMemorySaver

from harness.coordination.graphs import build_agent_graph, recursion_limit_for, thread_config
from harness.runtime.types import FinalOutcome, MetricsResult, MetricWindow

INVALID = {
    "outcome_kind": "tool_request",
    "tool": "metrics_query",
    "metric_query": {"metric_id": "FIXTURE_metric", "window_start": "2026-09-01", "window_end": "2026-09-07"},
    "knowledge_query": {"query": "", "corpus_refs": [], "filter_refs": []},
}


class Metrics:
    def read_metrics(self, query, *, scope_ref):
        return MetricsResult(status="no_data", metric_id=query.metric_id, unit="u", formula_ref="f",
                             window=MetricWindow(start=query.window_start, end=query.window_end))


class Scripted:
    """Trả lần lượt các outcome trong kịch bản; ghi lại context mỗi lượt."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.contexts = []

    def decide(self, context):
        self.contexts.append(context)
        return self.outcomes.pop(0)


def _run(model, max_steps: int | None = 10):
    graph = build_agent_graph(model=model, checkpointer=InMemorySaver(), metrics=Metrics(), max_model_steps=max_steps)
    config = thread_config("run-invalid", recursion_limit_for(max_steps or 10))
    graph.invoke({"run_id": "run-invalid", "agent_id": "FIXTURE_analyst", "objective": "o", "scope_ref": "s"}, config)
    return graph.get_state(config).values


def test_invalid_output_gets_one_repair_with_validation_error(caplog):
    model = Scripted(INVALID, FinalOutcome(summary="FIXTURE xong"))
    with caplog.at_level(logging.WARNING, logger="cai.worker"):
        values = _run(model)
    assert values["status"] == "succeeded"
    assert values["model_steps"] == 2  # lượt sửa tính vào budget
    first, repair = model.contexts
    assert first.feedback is None
    assert "metrics_query cần đúng metric_query" in repair.feedback and repair.phase == first.phase
    # Worker log có đủ lỗi validate (field + lý do), không chỉ tiêu đề tagged-union.
    assert any("tool_request: Value error, metrics_query cần đúng metric_query" in r.getMessage() for r in caplog.records)


STILL_INVALID = {"outcome_kind": "human_request", "wait_reason": "input", "question": " "}


def test_still_invalid_after_repair_gets_final_no_tool_step(caplog):
    # Spec 036: vẫn sai sau lần sửa → lượt cuối không tool; agent trả phần đã có, run không failed.
    model = Scripted(INVALID, STILL_INVALID, FinalOutcome(summary="FIXTURE phần đã có"))
    with caplog.at_level(logging.WARNING, logger="cai.worker"):
        values = _run(model)
    assert [context.phase for context in model.contexts] == ["act", "act", "finalize"]
    assert values["status"] == "succeeded" and values["model_steps"] == 3
    assert values["result"]["summary"] == "FIXTURE phần đã có"
    assert values["result"]["partial"] == {"reason": "model_output_invalid", "budget": None, "finished_by": "model"}
    # Lỗi validate vẫn đọc được trong worker log: phần hữu ích (nhánh + lý do) nằm đầu message.
    messages = [record.getMessage() for record in caplog.records]
    assert any("1 lỗi validate outcome: human_request: " in item and "wait_reason=input cần câu hỏi" in item
               and "tagged-union" not in item for item in messages)


def test_final_step_also_invalid_ends_with_platform_partial_result():
    model = Scripted(INVALID, STILL_INVALID, STILL_INVALID)
    values = _run(model)
    assert values["status"] == "succeeded" and values.get("failure") is None
    assert values["result"]["partial"] == {"reason": "model_output_invalid", "budget": None,
                                           "finished_by": "platform"}
    assert "output model không hợp lệ" in values["result"]["summary"]


def test_repair_is_skipped_when_step_budget_is_used_up():
    # Một lượt duy nhất là lượt cuối (finalize); output sai → platform tự lập kết quả một phần, không sửa thêm.
    model = Scripted(INVALID, FinalOutcome(summary="không được gọi"))
    values = _run(model, max_steps=1)
    assert len(model.contexts) == 1 and model.contexts[0].phase == "finalize"
    assert values["status"] == "succeeded"
    assert values["result"]["partial"] == {"reason": "budget_exhausted", "budget": "run_steps",
                                           "finished_by": "platform"}

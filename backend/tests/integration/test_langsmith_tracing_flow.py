"""Tracing (Spec 038) trên PostgreSQL + runner thật (`build_worker(tracer=…)`), cây K1 của Template `_sample`.

Exporter là bộ thu trong bộ nhớ (không gọi LangSmith); vị trí span đọc từ `runs`/`assignments` qua `PgTraceLineage`.
Kiểm: một trace cho cả cây, run con nằm dưới span giao việc của cha, `dotted_order` tính lại ở tracer mới (process
khác) trùng bản đã gửi, span tool `metrics_query` có args + kết quả, metadata Template/hội thoại, `context:build` mỗi
lượt model, `graph:build` khi dựng lại graph cho run có sẵn, `queue_wait_ms`/`graph_build_ms` của run gốc. Dữ liệu tổng
hợp.
"""

import uuid

from harness.coordination import runner
from observability.ids import delegation_span_id, run_span_id, trace_id_for
from observability.tracing import Tracer
from persistence.checkpoint import postgres_checkpointer
from persistence.trace_lineage import PgTraceLineage
from test_effect_routing import start_chat
from test_template_platform import ANALYST, MANAGER, ORCH, READER, sample, seed  # noqa: F401
from test_unified_graph_flow import UnifiedFlowModel, analyst_delegates_template, settings_for, tree


class Collecting:
    def __init__(self):
        self.posts, self.patches = [], []

    def export(self, posts, patches):
        self.posts.extend(posts)
        self.patches.extend(patches)

    def close(self):
        pass


def test_k1_tree_is_one_nested_trace_from_postgres_lineage(sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    seed(engine, analyst_delegates_template())
    UnifiedFlowModel.contexts = []
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setattr(runner, "OpenAIModelPort", UnifiedFlowModel)
    exporter = Collecting()
    tracer = Tracer(exporter=exporter, lineage=PgTraceLineage(engine), environment="test", background=False)
    start_chat(client, lambda user: headers(user), MANAGER, ORCH, "Phân tích đơn xuất trễ ở kho-a (Spec 038).")
    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings_for(), tracer=tracer)
        processed = worker.poll_once()
        # Lượt tiếp tục một run có sẵn (resume) dựng lại graph: span `graph:build` dưới span của run.
        worker._coordinator_for_run(processed.run_id)
    assert processed.status == "succeeded", processed
    tracer.export_pending()

    spans = [*exporter.posts, *exporter.patches]
    trace_id = uuid.UUID(trace_id_for(processed.run_id))
    assert spans and {span.trace_id for span in spans} == {trace_id}
    root = next(span for span in exporter.posts if span.id == trace_id)
    assert root.parent_id is None and root.name == ORCH
    assert root.metadata["template_version"] >= 1 and root.metadata["template_id"]
    assert root.metadata["thread_id"] == root.metadata["conversation_id"]
    assert root.metadata["request_id"] == processed.request_id
    # Độ trễ trước run gốc: chờ trong hàng (claim − tạo request) và dựng graph của lượt worker.
    assert isinstance(root.metadata["queue_wait_ms"], int) and root.metadata["graph_build_ms"] >= 0
    assert next(span for span in exporter.patches if span.id == trace_id).outputs["status"] == "succeeded"

    # Mỗi lượt model có span `context:build` dưới span lượt của run (phạm vi kiểm quyền một lượt: policy ≤ 1 lần).
    builds = [span for span in exporter.posts if span.name == "context:build"]
    segments = {span.id: span for span in exporter.posts}
    assert builds and all(segments[span.parent_id].parent_id is not None for span in builds)
    assert all(span.outputs["reached_model"] and span.outputs["policy_loads"] <= 1 for span in builds)
    assert {span.inputs["run_id"] for span in builds} >= {processed.run_id}
    [graph_build] = [span for span in exporter.posts if span.name == "graph:build"]
    assert graph_build.parent_id == trace_id and graph_build.outputs["duration_ms"] >= 0
    assert graph_build.inputs["agents"] >= 3

    children = tree(engine, processed.run_id)
    lineage = PgTraceLineage(engine)
    for agent in (ANALYST, READER):
        run = children[agent]
        chain = lineage.chain(run.run_id)
        assert chain[0].run_id == processed.run_id and chain[-1].run_id == run.run_id
        delegation = delegation_span_id(chain[-1].assignment_id)
        posted = [span for span in exporter.posts if span.id == run_span_id(run.run_id)]
        assert len(posted) == 1 and posted[0].parent_id == delegation
        parent = next(span for span in exporter.posts if span.id == delegation)
        assert parent.parent_id == run_span_id(run.parent_run_id)
        # Tracer mới (process khác, cache trống) tính ra đúng vị trí đã gửi.
        fresh = Tracer(exporter=Collecting(), lineage=lineage, environment="test", background=False)
        assert fresh.position(run.run_id).run.dotted_order == posted[0].dotted_order

    metrics = next(span for span in spans if span.name == "tool:metrics_query")
    assert metrics.inputs["metric_query"]["metric_id"] == "don-xuat-tre"
    assert metrics.outputs["result"]["metric_id"] == "don-xuat-tre"
    segment = next(span for span in spans if span.id == metrics.parent_id)
    assert segment.parent_id == run_span_id(children[ANALYST].run_id)

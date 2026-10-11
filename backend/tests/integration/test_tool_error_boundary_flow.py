"""R-02 (review 03/10/2026) trên PostgreSQL + HTTP + runner thật: exception của tool/run con không làm sập cả cây run.

Template `_sample`: run gốc giao song song cho `stock-analyst` (`metrics_query`) và `policy-reader`. Model giả theo kịch
bản (dữ liệu tổng hợp, không gọi model/network thật); lỗi tool/graph con/lượt dispatch được giả lập bằng monkeypatch.

- Nguồn số liệu raise → `stock-analyst` thấy kết quả lỗi và kết thúc; graph của `policy-reader` raise → run con `failed`
  (`child_crashed`); run gốc tổng hợp với hai kết quả trong cùng một lượt worker, request `finished`, không retry.
- Lượt dispatch lỗi lặp lại (ngoài graph con) tới dead letter khi `stock-analyst` đã xong → run gốc `succeeded` với kết
  quả một phần do platform lập (tin trong hội thoại), request `finished`.
"""

from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from harness.coordination import runner
from harness.coordination.orchestrator import Coordinator
from harness.runtime.types import DelegateOutcome, DelegationRequest, FinalOutcome, MetricQuery, ToolRequestOutcome
from integrations.file_source import TemplateFileMetricsPort
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import assignments, audit_events, messages, notifications, runs, turn_requests
from test_template_platform import ANALYST, CONFIG, ORCH, ORG, READER, sample, seed  # noqa: F401
from test_transient_model_errors_flow import settings_for, start, tree

SECRET = "FIXTURE-secret-https://internal.example/token"


class BoundaryModel:
    """ORCH giao cho ANALYST và READER rồi tổng hợp trạng thái các nhánh; ANALYST gọi `metrics_query` một lần rồi kết
    thúc theo kết quả đã thấy; READER raise khi `reader_crashes`."""

    contexts: list = []
    reader_crashes = False

    def __init__(self, client, registry, **settings):
        self.registry = registry

    def decide(self, c):
        cls = type(self)
        cls.contexts.append(c)
        if c.phase == "finalize":
            return FinalOutcome(summary=f"Phần đã có ({c.agent_id})")
        if c.agent_id == ORCH:
            if not c.child_results:
                return DelegateOutcome(assignments=[
                    DelegationRequest(delegation_key="metrics", target_agent_id=ANALYST,
                                      objective="Đọc số liệu đơn xuất trễ", allowed_scope_ref="ignored"),
                    DelegationRequest(delegation_key="policy", target_agent_id=READER,
                                      objective="Đối chiếu quy định kho", allowed_scope_ref="ignored")])
            states = sorted(f"{item.agent_id}={item.status}" for item in c.child_results.values())
            return FinalOutcome(summary="Đã tổng hợp: " + ", ".join(states))
        if c.agent_id == ANALYST:
            if not c.metrics_results:
                return ToolRequestOutcome(tool="metrics_query", metric_query=MetricQuery(
                    metric_id="don-xuat-tre", window_start="2026-09-08", window_end="2026-09-10",
                    dimensions={"kho": ["kho-a"]}))
            return FinalOutcome(summary=f"Số liệu kho: {c.metrics_results[-1].status}")
        if c.agent_id == READER:
            if cls.reader_crashes:
                raise RuntimeError(f"lỗi tổng hợp trong graph con {SECRET}")
            return FinalOutcome(summary="Quy định kho (tổng hợp)")
        return FinalOutcome(summary="Không dùng")


@pytest.fixture
def flow(sample, engine, monkeypatch):  # noqa: F811
    client, services, headers = sample
    seed(engine)
    BoundaryModel.contexts, BoundaryModel.reader_crashes = [], False
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setattr(runner, "OpenAIModelPort", BoundaryModel)
    with engine.connect() as conn:
        before = conn.execute(select(func.coalesce(func.max(turn_requests.c.created_seq), 0))).scalar_one()
    yield client, headers
    # Request dở của test lỗi giữa chừng không được worker của test khác trong org nhận.
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.created_seq > before,
                                                 turn_requests.c.status.in_(["queued", "active", "failed"]))
                     .values(status="cancelled"))


def request_row(engine, request_id):
    with engine.connect() as conn:
        return conn.execute(select(turn_requests).where(turn_requests.c.request_id == request_id)).one()


def due_now(engine, request_id):
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.request_id == request_id)
                     .values(next_attempt_at=func.now() - timedelta(seconds=1)))


def test_tool_exception_and_crashed_child_do_not_crash_the_request(flow, engine, database_url, monkeypatch):
    client, headers = flow
    BoundaryModel.reader_crashes = True

    def broken_metrics(self, query, *, scope_ref):
        raise RuntimeError(f"nguồn số liệu lỗi {SECRET}")

    monkeypatch.setattr(TemplateFileMetricsPort, "read_metrics", broken_metrics)
    conversation_id, request_id = start(client, headers)

    with postgres_checkpointer(database_url) as cp:
        processed = runner.build_worker(engine, cp, settings_for()).poll_once()
    assert processed.status == "succeeded", processed  # một lượt worker, không retry

    runs_now = tree(engine, processed.run_id)
    analyst, reader, root = runs_now[ANALYST], runs_now[READER], runs_now[ORCH]
    # Tool raise → kết quả lỗi model thấy; nhánh kết thúc bình thường.
    analyst_calls = [c for c in BoundaryModel.contexts if c.agent_id == ANALYST]
    (error,) = analyst_calls[-1].metrics_results
    assert error.status == "error" and "RuntimeError" in error.limitations[0]
    assert analyst.status == "succeeded" and analyst.output["summary"] == "Số liệu kho: error"
    # Graph con raise → run con failed `child_crashed`, cha làm tiếp với cả hai kết quả.
    assert reader.status == "failed" and reader.failure["code"] == "child_crashed"
    assert root.status == "succeeded"
    assert root.output["summary"] == f"Đã tổng hợp: {READER}=failed, {ANALYST}=succeeded"
    request = request_row(engine, request_id)
    assert request.status == "finished" and request.failure_code is None
    with engine.connect() as conn:
        stored = conn.execute(select(runs.c.output, runs.c.failure).where(runs.c.org_id == ORG)).all()
        texts = conn.execute(select(messages.c.text).where(messages.c.conversation_id == conversation_id)).scalars()
        assert SECRET not in str(stored) and SECRET not in " ".join(texts)


def test_dead_letter_with_a_finished_child_ends_with_a_partial_answer(flow, engine, database_url, monkeypatch):
    client, headers = flow
    real_start_child = Coordinator._start_child

    def start_child(self, assignment):
        if assignment.target_agent_id == READER:
            raise RuntimeError("lỗi tổng hợp khi tạo run con (ngoài graph)")
        return real_start_child(self, assignment)

    monkeypatch.setattr(Coordinator, "_start_child", start_child)
    conversation_id, request_id = start(client, headers)

    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings_for())
        outcomes = [worker.poll_once()]
        for _ in range(2):
            due_now(engine, request_id)
            outcomes.extend(worker.resume_interrupted_runs())

    assert [(item.status, item.reason) for item in outcomes] == [
        ("retrying", "resume_from_checkpoint"), ("retrying", "resume_from_checkpoint"),
        ("succeeded", "attempts_exhausted")]
    root_id = outcomes[0].run_id
    runs_now = tree(engine, root_id)
    assert READER not in runs_now  # run con chưa từng được tạo
    assert runs_now[ANALYST].status == "succeeded"
    root = runs_now[ORCH]
    assert root.status == "succeeded" and root.failure is None
    lines = root.output["summary"].splitlines()
    assert lines[0].startswith("Yêu cầu gặp lỗi lặp lại sau 3 lượt thử")
    assert lines[1:] == [f"Kết quả từ {ANALYST}: Số liệu kho: ok", f"Chưa xong: {READER}."]
    request = request_row(engine, request_id)
    assert (request.status, request.failure_code, request.attempts) == ("finished", None, 3)
    with engine.connect() as conn:
        final = conn.execute(select(messages).where(messages.c.message_id == f"msg:{root_id}:final")).one()
        audit = conn.execute(select(audit_events.c.decision).where(
            audit_events.c.event == "worker.request_partial", audit_events.c.resource_id == request_id)).scalars().all()
        failed_notice = conn.execute(select(func.count()).select_from(notifications).where(
            notifications.c.notification_id == f"ntf:request-failed:{request_id}")).scalar_one()
        analyst_result = conn.execute(select(assignments.c.result).where(
            assignments.c.parent_run_id == root_id, assignments.c.target_agent_id == ANALYST)).scalar_one()
    assert final.text == root.output["summary"] and final.conversation_id == conversation_id
    # Nguồn của nhánh đã xong đi kèm tin (từ kết quả con trong assignment).
    assert {ref["source_id"] for ref in final.source_refs} >= {
        ref["source_id"] for result in analyst_result["metrics_results"] for ref in result["source_refs"]}
    assert audit == ["partial"] and failed_notice == 0

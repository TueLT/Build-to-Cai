"""Tracing LangSmith (Spec 038): cấu hình, id tất định, cây span qua nhiều lượt/process, che secret, cô lập lỗi.

Không gọi LangSmith thật: exporter là bộ thu trong bộ nhớ; test exporter LangSmith dùng `langsmith.Client` thật nhưng
chặn mọi request HTTP và bắt lô ở bước serialize. Model là scripted (FakeModel) hoặc client OpenAI giả.
"""

import json
import logging
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel

import test_harness_topology as topo
from harness.coordination.graphs import build_agent_graph
from harness.coordination.orchestrator import Coordinator
from harness.runtime.types import (
    DecisionInput, DelegateOutcome, DelegationRequest, FinalOutcome, KnowledgeQuery, KnowledgeResult, ToolCallOutcome,
    ToolCallResult,
)
from observability.ids import delegation_span_id, run_span_id, trace_id_for
from observability.masking import REDACTED, Masker, secret_values_from_env, sensitive_key
from observability.tracing import NOOP_TRACER, RunLineage, Span, Tracer, use_span
from runtime_config import (
    DEFAULT_LANGSMITH_ENDPOINT, ConfigurationError, apply_tracing_policy, tracing_enabled, tracing_settings,
)
from test_followup_delegation import INTAKE, NarrowScopes, RecordedProposals

FAKE_KEY = "lsv2_pt_" + "0" * 32 + "_fixture"


# --- Bộ thu span và lineage trong bộ nhớ ---


class CollectingExporter:
    def __init__(self):
        self.posts: list[Span] = []
        self.patches: list[Span] = []

    def export(self, posts, patches):
        self.posts.extend(posts)
        self.patches.extend(patches)

    def close(self):
        pass

    def all(self):
        return [*self.posts, *self.patches]


class FailingExporter(CollectingExporter):
    def export(self, posts, patches):
        raise RuntimeError("LangSmith không truy cập được (giả lập)")


class SlowExporter(CollectingExporter):
    """Exporter treo tới khi test nhả `release`: run phải xong mà không chờ export (không phụ thuộc tốc độ máy)."""

    def __init__(self):
        super().__init__()
        self.release = threading.Event()

    def export(self, posts, patches):
        self.release.wait(30)
        super().export(posts, patches)


class Clock:
    def __init__(self):
        self.now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def __call__(self):
        self.now += timedelta(milliseconds=1)
        return self.now


class StampedRuns(topo.FakeRunStore):
    def __init__(self, journal, stamps, clock):
        super().__init__(journal)
        self.stamps, self.clock = stamps, clock

    def create(self, run):
        self.stamps.setdefault(run.run_id, self.clock())
        return super().create(run)


class StampedAssignments(topo.FakeAssignmentStore):
    def __init__(self, journal, stamps, clock):
        super().__init__(journal)
        self.stamps, self.clock = stamps, clock

    def create(self, assignment):
        self.stamps.setdefault(assignment.assignment_id, self.clock())
        return super().create(assignment)


class MemoryLineage:
    """Như `PgTraceLineage` trên store giả: thời điểm tạo ghi lúc create (như `created_at` của DB)."""

    def __init__(self, runs, assignments, stamps):
        self.runs, self.assignments, self.stamps = runs, assignments, stamps

    def chain(self, run_id):
        chain = []
        current = self.runs.rows.get(run_id)
        while current is not None:
            assignment = next((row for row in self.assignments.rows.values() if row.child_run_id == current.run_id),
                              None)
            chain.append(RunLineage(
                run_id=current.run_id, org_id=current.org_id, agent_id=current.agent_id,
                created_at=self.stamps[current.run_id], parent_run_id=current.parent_run_id,
                conversation_id=current.conversation_id, request_id=current.request_id,
                assignment_id=assignment.assignment_id if assignment else None,
                assignment_created_at=self.stamps[assignment.assignment_id] if assignment else None,
                delegation_key=assignment.delegation_key if assignment else None))
            current = self.runs.rows.get(current.parent_run_id) if current.parent_run_id else None
        return list(reversed(chain))


class World:
    """Store + checkpointer dùng chung (như PostgreSQL); mỗi `process()` dựng tracer/coordinator mới (process khác)."""

    def __init__(self, *, final=False):
        journal, stamps, clock = [], {}, Clock()
        self.runs = StampedRuns(journal, stamps, clock)
        self.assignments = StampedAssignments(journal, stamps, clock)
        self.lineage = MemoryLineage(self.runs, self.assignments, stamps)
        self.checkpointer = InMemorySaver()
        self.effect = topo.FakeEffectPort()
        self.model = topo.FakeModel(journal, {
            (INTAKE, "act"): lambda c: DelegateOutcome(assignments=[DelegationRequest(
                delegation_key="investigation", target_agent_id=topo.COORDINATOR, objective="FIXTURE question",
                input_refs=["FIXTURE_alert"], allowed_scope_ref="MODEL_MUST_NOT_CONTROL")]),
            (topo.COORDINATOR, "act"): topo.plan_delegate,
            (topo.COORDINATOR, "synthesize"): (lambda c: FinalOutcome(summary="FIXTURE report",
                                                                      report=topo.fixture_report()))
            if final else topo.synthesize_ok,
            (INTAKE, "synthesize"): lambda c: FinalOutcome(summary="FIXTURE intake tổng hợp"),
            (topo.SHAREPOINT, "act"): topo.sharepoint_act,
            (topo.KB, "act"): topo.kb_act,
        })

    def process(self, tracer):
        wrap = tracer.wrap_tool_port
        raw = {
            INTAKE: build_agent_graph(model=self.model, effect=self.effect, checkpointer=self.checkpointer,
                                      effect_catalog=topo.FIXTURE_CATALOG),
            topo.COORDINATOR: build_agent_graph(model=self.model, effect=self.effect, checkpointer=self.checkpointer,
                                                effect_catalog=topo.FIXTURE_CATALOG),
            topo.SHAREPOINT: build_agent_graph(model=self.model, checkpointer=self.checkpointer,
                                               metrics=wrap(topo.FakeMetricsPort())),
            topo.KB: build_agent_graph(model=self.model, checkpointer=self.checkpointer,
                                       knowledge=wrap(topo.FakeKnowledgePort())),
        }
        graphs = {agent: tracer.wrap_graph(graph, metadata={"template_id": "fixture", "template_version": 1})
                  for agent, graph in raw.items()}
        delegates = {INTAKE: (topo.COORDINATOR,), topo.COORDINATOR: (topo.SHAREPOINT, topo.KB),
                     topo.SHAREPOINT: (), topo.KB: ()}
        return {agent: Coordinator(coordinator_agent_id=agent, graphs=graphs, delegates=delegates, runs=self.runs,
                                   assignments=self.assignments, child_scopes=NarrowScopes(),
                                   proposals=RecordedProposals()) for agent in graphs}

    def start(self, coordinators):
        root = coordinators[INTAKE].start_run(
            org_id=topo.ORG, initiator_id=topo.FIXTURE_INITIATOR, objective="FIXTURE follow-up",
            scope_ref="FIXTURE_ROOT", conversation_id="FIXTURE_conversation", request_id="FIXTURE_request")
        coordinators[INTAKE].dispatch_pending(root.run_id)
        return root

    def child(self, root):
        return self.runs.get(self.assignments.list_for_parent(root.run_id)[0].child_run_id)


def tracer_for(world, exporter, **kwargs):
    return Tracer(exporter=exporter, lineage=world.lineage, environment="test", background=False, **kwargs)


def by_id(spans):
    found = {}
    for span in spans:
        found.setdefault(span.id, []).append(span)
    return found


# --- 1. Cấu hình (ADR 007): CAI_ENV × bật/tắt × key ---


@pytest.fixture
def clean_tracing_env(monkeypatch):
    for name in ("CAI_TRACING_ENABLED", "LANGSMITH_API_KEY", "LANGSMITH_ENDPOINT", "LANGSMITH_PROJECT",
                 "LANGSMITH_WORKSPACE_ID", "CAI_TRACING_HIDE_INPUTS", "CAI_TRACING_HIDE_OUTPUTS"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


@pytest.mark.parametrize("environment", ["local", "test", "demo", "production"])
def test_tracing_off_by_default_in_every_environment(clean_tracing_env, environment):
    clean_tracing_env.setenv("CAI_ENV", environment)
    assert tracing_enabled() is False and tracing_settings() is None
    clean_tracing_env.setenv("CAI_TRACING_ENABLED", "false")
    clean_tracing_env.setenv("LANGSMITH_API_KEY", FAKE_KEY)  # có key mà tắt: vẫn không gửi gì
    assert tracing_settings() is None


@pytest.mark.parametrize("environment", ["local", "test", "demo"])
def test_tracing_on_in_poc_environments_with_defaults(clean_tracing_env, environment):
    clean_tracing_env.setenv("CAI_ENV", environment)
    clean_tracing_env.setenv("CAI_TRACING_ENABLED", "true")
    clean_tracing_env.setenv("LANGSMITH_API_KEY", FAKE_KEY)
    settings = tracing_settings()
    assert settings.endpoint == DEFAULT_LANGSMITH_ENDPOINT == "https://api.smith.langchain.com"
    assert settings.project == f"cai-{environment}" and settings.workspace_id is None
    assert settings.hide_inputs is False and settings.hide_outputs is False
    assert FAKE_KEY not in repr(settings)


def test_tracing_on_without_key_refuses_to_start(clean_tracing_env):
    clean_tracing_env.setenv("CAI_ENV", "demo")
    clean_tracing_env.setenv("CAI_TRACING_ENABLED", "true")
    with pytest.raises(ConfigurationError, match="LANGSMITH_API_KEY"):
        apply_tracing_policy()


def test_tracing_in_production_refuses_to_start_even_with_key(clean_tracing_env):
    clean_tracing_env.setenv("CAI_ENV", "production")
    clean_tracing_env.setenv("CAI_TRACING_ENABLED", "true")
    clean_tracing_env.setenv("LANGSMITH_API_KEY", FAKE_KEY)
    with pytest.raises(ConfigurationError, match="production") as exc:
        apply_tracing_policy()
    assert FAKE_KEY not in str(exc.value)


def test_tracing_settings_validation_does_not_echo_values(clean_tracing_env):
    clean_tracing_env.setenv("CAI_ENV", "local")
    clean_tracing_env.setenv("CAI_TRACING_ENABLED", "1")
    clean_tracing_env.setenv("LANGSMITH_API_KEY", FAKE_KEY)
    clean_tracing_env.setenv("LANGSMITH_ENDPOINT", "http://insecure.example.test")
    with pytest.raises(ConfigurationError, match="https") as exc:
        tracing_settings()
    assert "insecure" not in str(exc.value)
    clean_tracing_env.setenv("LANGSMITH_ENDPOINT", "https://eu.api.smith.langchain.com/")
    clean_tracing_env.setenv("LANGSMITH_PROJECT", "cai-poc")
    clean_tracing_env.setenv("LANGSMITH_WORKSPACE_ID", "ws-fixture")
    clean_tracing_env.setenv("CAI_TRACING_HIDE_INPUTS", "true")
    settings = tracing_settings()
    assert (settings.endpoint, settings.project, settings.workspace_id, settings.hide_inputs, settings.hide_outputs) == (
        "https://eu.api.smith.langchain.com", "cai-poc", "ws-fixture", True, False)
    clean_tracing_env.setenv("CAI_TRACING_HIDE_OUTPUTS", "co")
    with pytest.raises(ConfigurationError, match="CAI_TRACING_HIDE_OUTPUTS"):
        tracing_settings()


def test_auto_tracing_of_langchain_stays_off_even_when_cai_tracing_is_on(clean_tracing_env):
    clean_tracing_env.setenv("CAI_ENV", "test")
    clean_tracing_env.setenv("CAI_TRACING_ENABLED", "true")
    clean_tracing_env.setenv("LANGSMITH_API_KEY", FAKE_KEY)
    for name in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2"):
        clean_tracing_env.setenv(name, "true")
    apply_tracing_policy()
    import os
    assert os.environ["LANGSMITH_TRACING"] == "false" and os.environ["LANGCHAIN_TRACING_V2"] == "false"


def test_tracer_from_env_is_noop_when_off(clean_tracing_env, monkeypatch):
    from observability.factory import tracer_from_env

    clean_tracing_env.setenv("CAI_ENV", "test")
    monkeypatch.setattr("langsmith.Client.__init__", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no client")))
    assert tracer_from_env(engine=None) is NOOP_TRACER


# --- 2. Id tất định ---


def test_trace_id_derived_from_root_run_id():
    run_id = "run_" + "0123456789abcdef" * 2
    assert trace_id_for(run_id) == "01234567-89ab-cdef-0123-456789abcdef"
    assert trace_id_for(run_id) == str(run_span_id(run_id))
    assert trace_id_for("legacy-run") == trace_id_for("legacy-run") != trace_id_for("legacy-run-2")
    uuid.UUID(trace_id_for("legacy-run"))
    assert delegation_span_id("asg_1") == delegation_span_id("asg_1") != delegation_span_id("asg_2")


# --- 3. Một trace cho cả cây run, lồng qua nhiều lượt/process ---


def test_run_tree_is_one_trace_nested_across_processes_and_human_wait():
    world = World()
    exporter_a = CollectingExporter()
    tracer_a = tracer_for(world, exporter_a)
    root = world.start(world.process(tracer_a))
    child = world.child(root)
    assert child.status == "waiting_human"
    tracer_a.export_pending()

    # Process khác (cache trống) nhận quyết định duyệt của run con; run gốc chạy tiếp và kết thúc trong cùng lượt.
    exporter_b = CollectingExporter()
    tracer_b = tracer_for(world, exporter_b)
    world.process(tracer_b)[topo.COORDINATOR].decide(child.run_id, DecisionInput(choice="approve",
                                                                                  proposal_revision=1))
    assert world.runs.get(root.run_id).status == "succeeded"
    tracer_b.export_pending()

    spans = [*exporter_a.all(), *exporter_b.all()]
    trace_id = uuid.UUID(trace_id_for(root.run_id))
    assert {span.trace_id for span in spans} == {trace_id}
    index = by_id(spans)
    root_post = next(span for span in exporter_a.posts if span.id == trace_id)
    assert root_post.parent_id is None and root_post.name == INTAKE and "." not in root_post.dotted_order
    assert root_post.metadata["thread_id"] == "FIXTURE_conversation"
    assert root_post.metadata["request_id"] == "FIXTURE_request" and root_post.metadata["template_id"] == "fixture"

    # dotted_order đúng định dạng LangSmith (parser của SDK): đoạn đầu = trace id, đoạn cuối = id span, thời điểm khớp.
    from langsmith.run_trees import _parse_dotted_order
    for span in spans:
        segments = _parse_dotted_order(span.dotted_order)
        assert segments[0][1] == trace_id and segments[-1][1] == span.id
        assert segments[-1][0] == span.start_time.replace(tzinfo=None)

    # Mọi span con nằm dưới đúng dotted_order của cha.
    for span in spans:
        if span.parent_id is not None:
            parent = index[span.parent_id][0]
            assert span.dotted_order.startswith(parent.dotted_order + ".")
            assert span.start_time >= parent.start_time

    # Run con nằm dưới span giao việc của run cha; run cháu cũng vậy.
    for assignment in world.assignments.rows.values():
        delegation = index[delegation_span_id(assignment.assignment_id)]
        assert delegation[0].parent_id == run_span_id(assignment.parent_run_id)
        assert delegation[0].name == f"delegation:{assignment.delegation_key}"
        child_span = index[run_span_id(assignment.child_run_id)]
        assert {item.parent_id for item in child_span} == {delegation[0].id}

    # Run con: mở ở process A, đóng ở process B với cùng id + dotted_order.
    child_id = run_span_id(child.run_id)
    opened = [span for span in exporter_a.posts if span.id == child_id]
    closed = [span for span in exporter_b.patches if span.id == child_id]
    assert len(opened) == 1 and len(closed) == 1
    assert opened[0].dotted_order == closed[0].dotted_order and closed[0].outputs["status"] == "succeeded"
    delegation_closed = [span for span in exporter_b.patches
                         if span.id == delegation_span_id(world.assignments.list_for_parent(root.run_id)[0].assignment_id)]
    assert delegation_closed and delegation_closed[0].outputs["status"] == "succeeded"

    # Chờ người duyệt (process A) và resume bằng quyết định (process B).
    wait = next(span for span in exporter_a.posts if span.name == "human.wait")
    assert wait.inputs["wait_reason"] == "approval" and wait.outputs["proposal"]["revision"] == 1
    assert index[wait.parent_id][0].parent_id == child_id
    resume = next(span for span in exporter_b.posts if span.name == "resume:approval")
    assert resume.parent_id == child_id and resume.inputs["decision"]["choice"] == "approve"
    assert any(span.name == "resume:children" and span.parent_id == trace_id for span in exporter_b.posts)
    root_closed = next(span for span in exporter_b.patches if span.id == trace_id)
    assert root_closed.outputs["status"] == "succeeded" and root_closed.end_time is not None

    # Lời gọi tool của run cháu: args + kết quả.
    metrics = next(span for span in spans if span.name == "tool:metrics_query")
    assert metrics.run_type == "tool" and metrics.inputs["metric_query"]
    assert metrics.outputs["result"]["status"] == "ok"
    assert index[index[metrics.parent_id][0].parent_id][0].name == topo.SHAREPOINT


def test_traced_and_untraced_runs_reach_the_same_result():
    plain, traced = World(final=True), World(final=True)
    plain_root = plain.start(plain.process(NOOP_TRACER))
    traced_root = traced.start(traced.process(tracer_for(traced, CollectingExporter())))

    def comparable(output):
        # Nguồn hiển thị (sửa đổi Spec 050) mang assignment/run id sinh ngẫu nhiên của từng thế giới: so phần không có id.
        rest = {key: value for key, value in output.items() if key != "source_views"}
        return rest, [(item["title"], item["source_kind"], item.get("agent_id"), len(item["derived_from"]))
                      for item in output.get("source_views", [])]

    assert comparable(plain.runs.get(plain_root.run_id).output) == comparable(
        traced.runs.get(traced_root.run_id).output)
    assert plain.runs.get(plain_root.run_id).status == traced.runs.get(traced_root.run_id).status == "succeeded"


def test_noop_tracer_returns_objects_unchanged():
    graph, client, port, call = object(), object(), object(), (lambda request: request)
    assert NOOP_TRACER.wrap_graph(graph) is graph and NOOP_TRACER.wrap_openai(client) is client
    assert NOOP_TRACER.wrap_tool_port(port) is port and NOOP_TRACER.wrap_effect_call(call) is call


# --- 4. Span model: client OpenAI giả (parse + stream), token usage, tóm tắt suy nghĩ, sandbox ---


class _Decision(BaseModel):
    outcome_kind: str
    summary: str


def _fake_response():
    return SimpleNamespace(
        output_parsed=_Decision(outcome_kind="final", summary="xong"), status="completed",
        usage={"input_tokens": 120, "output_tokens": 30, "total_tokens": 150,
               "input_tokens_details": {"cached_tokens": 20}, "output_tokens_details": {"reasoning_tokens": 12}},
        output=[SimpleNamespace(type="reasoning", summary=[SimpleNamespace(text="Đọc số liệu rồi tính.")]),
                SimpleNamespace(type="code_interpreter_call", id="ci_1", code="import pandas\nprint(1)",
                                status="completed", outputs=[SimpleNamespace(type="logs", logs="1")])])


class _FakeStream:
    def __init__(self, response):
        self.response = response

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        return iter([SimpleNamespace(type="response.output_text.delta", delta="{")])

    def get_final_response(self):
        return self.response


class _FakeResponses:
    def __init__(self):
        self.requests = []

    def parse(self, **request):
        self.requests.append(request)
        return _fake_response()

    def stream(self, **request):
        self.requests.append(request)
        return _FakeStream(_fake_response())


def _parent_span():
    span_id = uuid.uuid4()
    started = datetime.now(timezone.utc)
    return Span(id=span_id, trace_id=span_id, parent_id=None, dotted_order=f"{started:%Y%m%dT%H%M%S%fZ}{span_id}",
                name="segment", run_type="chain", start_time=started, metadata={"run_id": "run_x"})


@pytest.mark.parametrize("mode", ["parse", "stream"])
def test_model_span_has_model_usage_reasoning_and_sandbox_child(mode):
    exporter = CollectingExporter()
    tracer = Tracer(exporter=exporter, lineage=None, environment="test", background=False)
    client = tracer.wrap_openai(SimpleNamespace(responses=_FakeResponses(), embeddings="kept"))
    request = dict(model="gpt-fixture", instructions="Bạn là agent.", max_output_tokens=500, text_format=_Decision,
                   reasoning={"summary": "auto"},
                   input=[{"role": "user", "content": [
                       {"type": "input_text", "text": json.dumps({"objective": "tính tỷ lệ"})},
                       {"type": "input_image", "detail": "auto", "image_url": "data:image/png;base64,QUFBQQ=="}]}])
    parent = _parent_span()
    with use_span(parent):
        if mode == "parse":
            response = client.responses.parse(**request)
        else:
            with client.responses.stream(**request) as stream:
                list(stream)
                response = stream.get_final_response()
    assert response.output_parsed.summary == "xong" and client.embeddings == "kept"
    tracer.export_pending()
    llm = next(span for span in exporter.posts if span.name == "openai.responses")
    assert llm.run_type == "llm" and llm.parent_id == parent.id and llm.metadata["ls_model_name"] == "gpt-fixture"
    assert llm.metadata["ls_provider"] == "openai" and llm.metadata["run_id"] == "run_x"
    assert llm.inputs["messages"][0] == {"role": "system", "content": "Bạn là agent."}
    assert llm.inputs["messages"][1]["content"] == [{"objective": "tính tỷ lệ"}, {"image": "image/png"}]
    assert "base64" not in json.dumps(llm.inputs)
    assert llm.outputs["output"] == {"outcome_kind": "final", "summary": "xong"}
    assert llm.outputs["reasoning_summary"] == "Đọc số liệu rồi tính."
    assert llm.outputs["usage_metadata"] == {"input_tokens": 120, "output_tokens": 30, "total_tokens": 150,
                                             "input_token_details": {"cache_read": 20},
                                             "output_token_details": {"reasoning": 12}}
    sandbox = next(span for span in exporter.posts if span.name == "tool:sandbox_run")
    assert sandbox.parent_id == llm.id and sandbox.inputs["code"].startswith("import pandas")
    assert sandbox.outputs == {"status": "completed", "logs": "1", "images": 0}


def test_model_error_is_recorded_and_reraised():
    exporter = CollectingExporter()
    tracer = Tracer(exporter=exporter, lineage=None, environment="test", background=False)

    class Broken:
        def parse(self, **request):
            raise TimeoutError("provider chậm")

    client = tracer.wrap_openai(SimpleNamespace(responses=Broken()))
    with use_span(_parent_span()), pytest.raises(TimeoutError):
        client.responses.parse(model="m", input="{}")
    tracer.export_pending()
    assert exporter.posts[0].error == "TimeoutError: provider chậm"


def test_outside_a_run_no_span_is_created():
    exporter = CollectingExporter()
    tracer = Tracer(exporter=exporter, lineage=None, environment="test", background=False)
    client = tracer.wrap_openai(SimpleNamespace(responses=_FakeResponses()))
    client.responses.parse(model="m", input="{}")
    assert tracer.export_pending() == 0


def test_denied_tool_result_is_not_exported():
    exporter = CollectingExporter()
    tracer = Tracer(exporter=exporter, lineage=None, environment="test", background=False)

    class Port:
        def call_tool(self, request, **kwargs):
            return ToolCallResult(tool_id=request.tool_id, call_id="c1", status="denied")

        def bound_tools(self, agent_id):
            return ["fleet"]

    port = tracer.wrap_tool_port(Port())
    assert port.bound_tools("a") == ["fleet"]
    with use_span(_parent_span()):
        port.call_tool(ToolCallOutcome(tool_id="fleet", args={"q": 1}), run_id="r", agent_id="a",
                       scope_ref="s", verify_manifest=False)
    tracer.export_pending()
    assert exporter.posts[0].name == "tool:fleet" and exporter.posts[0].outputs == {"status": "denied"}
    assert exporter.posts[0].inputs == {"tool_id": "fleet", "args": {"q": 1}}


# --- 5. Che dữ liệu ---


def test_masker_hides_secret_keys_env_secret_values_and_images():
    masker = Masker(secret_values_from_env({"OPENAI_API_KEY": "sk-fixture-value-123456", "CAI_ENV": "test",
                                            "CAI_FLEET_DB_MCP_SHARED_TOKEN": "shared-fixture-token",
                                            "CAI_MODEL_MAX_OUTPUT_TOKENS": "16000000"}))
    masked = masker({
        "headers": {"Authorization": "Bearer abcdefghijklmnop", "Content-Type": "application/json"},
        "api_key": "whatever-value", "password": {"nested": "x"}, "usage": {"input_tokens": 5, "token_count": 3},
        "text": "kết quả có sk-fixture-value-123456 và shared-fixture-token trong đó",
        "image": "data:image/png;base64,QUFBQQ==", "long": "x" * 200_000, "count": "16000000 dòng",
    })
    assert masked["count"] == "16000000 dòng"
    assert masked["headers"] == {"Authorization": REDACTED, "Content-Type": "application/json"}
    assert masked["api_key"] == REDACTED and masked["password"] == REDACTED
    assert masked["usage"] == {"input_tokens": 5, "token_count": 3}
    assert "sk-fixture" not in masked["text"] and "shared-fixture-token" not in masked["text"]
    assert "base64" not in masked["image"] and len(masked["long"]) < 101_000
    assert sensitive_key("x-api-key") and sensitive_key("client_secret") and not sensitive_key("input_tokens")
    assert not sensitive_key("max_output_tokens") and sensitive_key("access_token")
    assert not sensitive_key("input_token_details") and sensitive_key("X-Auth-Token")


def test_tracer_masks_before_export():
    exporter = CollectingExporter()
    tracer = Tracer(exporter=exporter, lineage=None, environment="test", background=False,
                    masker=Masker(["super-secret-env-value"]))
    with use_span(_parent_span()):
        span = tracer.start_child("tool:x", "tool", inputs={"args": {"token": "abc123456", "q": "super-secret-env-value"}})
        tracer.end(span, outputs={"result": "ok"}, error=RuntimeError("lỗi với super-secret-env-value"))
    tracer.export_pending()
    exported = exporter.posts[0]
    assert exported.inputs == {"args": {"token": REDACTED, "q": REDACTED}}
    assert "super-secret" not in exported.error


@pytest.fixture
def offline_client(monkeypatch):
    """`langsmith.Client` thật, mọi request HTTP bị chặn; lô bắt ở bước gửi."""
    import requests
    from langsmith import Client

    def no_network(*args, **kwargs):
        raise AssertionError("test không được gọi mạng")

    monkeypatch.setattr(requests.Session, "request", no_network)
    sent = []

    monkeypatch.setattr(Client, "_batch_ingest_run_ops", lambda self, ops: sent.extend(ops))

    def build(**kwargs):
        return Client(api_url="https://api.smith.langchain.com", api_key=FAKE_KEY, auto_batch_tracing=False,
                      **kwargs)

    return build, sent


def _decoded(op, field):
    raw = getattr(op, field)
    return json.loads(raw) if raw else None


@pytest.mark.parametrize("hide_inputs,hide_outputs", [(False, False), (True, False), (False, True)])
def test_langsmith_exporter_applies_hide_flags_and_secret_anonymizer(offline_client, hide_inputs, hide_outputs):
    from observability.langsmith_export import LangSmithExporter, secret_anonymizer
    from runtime_config import TracingSettings

    build, sent = offline_client
    settings = TracingSettings(api_key=FAKE_KEY, endpoint=DEFAULT_LANGSMITH_ENDPOINT, project="cai-test",
                               workspace_id=None, hide_inputs=hide_inputs, hide_outputs=hide_outputs,
                               environment="test")
    client = build(anonymizer=secret_anonymizer(), hide_inputs=hide_inputs, hide_outputs=hide_outputs)
    exporter = LangSmithExporter(settings, client=client)
    span = _parent_span()
    span.inputs = {"prompt": "header Authorization: Bearer abcdefghijklmnopqrstuvwxyz", "q": "tỷ lệ sẵn sàng"}
    span.outputs = {"answer": "token=ghp_" + "a" * 36}
    span.end_time = span.start_time
    exporter.export([span], [])
    assert len(sent) == 1
    op = sent[0]
    assert op.operation == "post" and str(op.trace_id) == str(span.trace_id)
    inputs, outputs = _decoded(op, "inputs"), _decoded(op, "outputs")
    if hide_inputs:
        assert not inputs
    else:
        assert inputs["q"] == "tỷ lệ sẵn sàng" and "abcdefghijklmnop" not in inputs["prompt"]
    if hide_outputs:
        assert not outputs
    else:
        assert "ghp_" + "a" * 36 not in outputs["answer"]
    body = json.loads(op._none)
    assert body["session_name"] == "cai-test" and body["dotted_order"] == span.dotted_order


def test_build_client_maps_settings(monkeypatch):
    from observability import langsmith_export
    from runtime_config import TracingSettings

    captured = {}
    monkeypatch.setattr("langsmith.Client", lambda **kwargs: captured.update(kwargs) or SimpleNamespace())
    langsmith_export.build_client(TracingSettings(api_key=FAKE_KEY, endpoint="https://eu.api.smith.langchain.com",
                                                  project="p", workspace_id="ws", hide_inputs=True, hide_outputs=False,
                                                  environment="demo"))
    assert captured["api_url"] == "https://eu.api.smith.langchain.com" and captured["api_key"] == FAKE_KEY
    assert captured["workspace_id"] == "ws" and captured["auto_batch_tracing"] is False
    assert captured["hide_inputs"] is True and captured["hide_outputs"] is False and callable(captured["anonymizer"])


# --- 6. Cô lập lỗi ---


def test_failing_exporter_never_breaks_a_run(caplog):
    world = World(final=True)
    tracer = Tracer(exporter=FailingExporter(), lineage=world.lineage, environment="test")
    with caplog.at_level(logging.WARNING, logger="cai.tracing"):
        root = world.start(world.process(tracer))
        assert tracer.flush(timeout=5)
    assert world.runs.get(root.run_id).status == "succeeded"
    assert any("gửi" in record.getMessage() for record in caplog.records)
    tracer.shutdown(timeout=1)


def test_slow_exporter_does_not_slow_a_run():
    world = World(final=True)
    exporter = SlowExporter()
    tracer = Tracer(exporter=exporter, lineage=world.lineage, environment="test")
    started = time.monotonic()
    root = world.start(world.process(tracer))
    # Export còn treo (tối đa 30 s) nhưng run đã xong: ngưỡng rộng để máy bận không làm test chập chờn.
    assert time.monotonic() - started < 20
    assert not exporter.release.is_set()
    assert world.runs.get(root.run_id).status == "succeeded"
    exporter.release.set()
    tracer.shutdown(timeout=1)


def test_broken_lineage_and_masker_never_break_a_run():
    class BrokenLineage:
        def chain(self, run_id):
            raise RuntimeError("DB tạm lỗi")

    class BrokenMasker(Masker):
        def __call__(self, value):
            raise RuntimeError("masker lỗi")

    world = World(final=True)
    root = world.start(world.process(Tracer(exporter=CollectingExporter(), lineage=BrokenLineage(),
                                            environment="test", background=False)))
    assert world.runs.get(root.run_id).status == "succeeded"
    world = World(final=True)
    exporter = CollectingExporter()
    tracer = tracer_for(world, exporter, masker=BrokenMasker())
    root = world.start(world.process(tracer))
    assert world.runs.get(root.run_id).status == "succeeded"
    assert tracer.export_pending() == 0  # span không che được thì bị bỏ, không gửi bản chưa che


def test_full_queue_drops_spans_without_blocking():
    world = World(final=True)
    tracer = tracer_for(world, CollectingExporter(), queue_max=2)
    root = world.start(world.process(tracer))
    assert world.runs.get(root.run_id).status == "succeeded"
    assert tracer.dropped > 0 and tracer.export_pending() == 2


# --- 7. fleet-db: nhật ký gọi tool tắt khi tracing bật ---


def test_fleet_db_call_log_turns_off_when_tracing_is_on(monkeypatch, tmp_path):
    from tests.fleet_support import load_fleet_db_server

    server = load_fleet_db_server()
    monkeypatch.delenv("CAI_TRACING_ENABLED", raising=False)
    monkeypatch.setenv("CAI_FLEET_DB_CALL_LOG", str(tmp_path / "calls.jsonl"))
    assert server.call_log_from_env().path == tmp_path / "calls.jsonl"
    monkeypatch.delenv("CAI_FLEET_DB_CALL_LOG")
    assert server.call_log_from_env().path == server.DEFAULT_CALL_LOG
    monkeypatch.setenv("CAI_TRACING_ENABLED", "true")
    assert server.call_log_from_env().path is None
    monkeypatch.setenv("CAI_FLEET_DB_CALL_LOG", str(tmp_path / "calls.jsonl"))
    assert server.call_log_from_env().path is None
    monkeypatch.setenv("CAI_TRACING_ENABLED", "false")
    monkeypatch.setenv("CAI_FLEET_DB_CALL_LOG", "off")
    assert server.call_log_from_env().path is None


def test_split_builtin_tools_name_their_span_by_the_tool_the_model_called():
    """Spec 063: một tên xuyên suốt — port dùng chung của `files_*` đặt tên span theo op của lời gọi; port knowledge đặt
    `tool:knowledge_read` khi đọc section, `tool:knowledge_search` khi tìm; port metrics là `tool:metrics_query`."""
    from harness.runtime.types import ConversationFilesQuery, MetricQuery, MetricsResult, MetricWindow, files_tool_id

    exporter = CollectingExporter()
    tracer = Tracer(exporter=exporter, lineage=None, environment="test", background=False)

    class Files:
        def run(self, query, **kwargs):
            return ToolCallResult(tool_id=files_tool_id(query.op), call_id="f1", status="ok")

    class Router:
        def retrieve_evidence(self, query, *, scope_ref, approved_corpora=frozenset(), **kwargs):
            return KnowledgeResult(status="ok", query_id="q1", strategy="outline")

    class Metrics:
        def read_metrics(self, query, *, scope_ref):
            return MetricsResult(status="no_data", metric_id=query.metric_id,
                                 window=MetricWindow(start=query.window_start, end=query.window_end), unit="u",
                                 formula_ref="f")

    files = tracer.wrap_tool_port(Files(), tool_id=lambda query: files_tool_id(query.op))
    with use_span(_parent_span()):
        files.run(ConversationFilesQuery(op="write", name="a.txt", content="x"), run_id="r")
        files.run(ConversationFilesQuery(op="list"), run_id="r")
        tracer.wrap_tool_port(Router()).retrieve_evidence(KnowledgeQuery(query="", section_refs=["c#1"]), scope_ref="s")
        tracer.wrap_tool_port(Router()).retrieve_evidence(KnowledgeQuery(query="q"), scope_ref="s")
        tracer.wrap_tool_port(Metrics()).read_metrics(MetricQuery(metric_id="m", window_start="2026-01-01",
                                                                   window_end="2026-01-02"), scope_ref="s")
    tracer.export_pending()
    names = sorted(span.name for span in exporter.posts if span.name.startswith("tool:"))
    assert names == ["tool:files_list", "tool:files_save", "tool:knowledge_read", "tool:knowledge_search",
                     "tool:metrics_query"]


def test_retrieval_rerank_and_ranking_spans_nest_under_the_tool_span():
    """knowledge_search: lời gọi rerank (llm) và bước xếp hạng (chain) là con của span `tool:knowledge_search`."""
    exporter = CollectingExporter()
    tracer = Tracer(exporter=exporter, lineage=None, environment="test", background=False)
    client = tracer.wrap_openai(SimpleNamespace(responses=_FakeResponses()))

    class Router:
        def retrieve_evidence(self, query, *, scope_ref, approved_corpora=frozenset()):
            client.responses.parse(model="rerank-model", input="{}")
            tracer.record_step("retrieval.rank", {"query": query.query}, {"candidates": [{"id": "kb/a", "rrf_rank": 1}]})
            return KnowledgeResult(status="ok", query_id="q1", strategy="indexed")

    with use_span(_parent_span()):
        tracer.wrap_tool_port(Router()).retrieve_evidence(KnowledgeQuery(query="mp007"), scope_ref="s")
    NOOP_TRACER.record_step("retrieval.rank", {}, {})  # tracing tắt: không làm gì
    tracer.record_step("retrieval.rank", {}, {})  # ngoài một lượt run: không có span cha → bỏ qua
    tracer.export_pending()
    tool = next(span for span in exporter.posts if span.name == "tool:knowledge_search")
    llm = next(span for span in exporter.posts if span.name == "openai.responses")
    ranking = next(span for span in exporter.posts if span.name == "retrieval.rank")
    assert llm.parent_id == tool.id and ranking.parent_id == tool.id and ranking.run_type == "chain"
    assert ranking.outputs == {"candidates": [{"id": "kb/a", "rrf_rank": 1}]}
    assert [span.name for span in exporter.posts].count("retrieval.rank") == 1


def test_context_build_span_precedes_the_model_span_under_the_same_parent():
    """`context:build`: thời gian dựng context trước lời gọi provider (trước đây không thấy trong trace) — span anh em
    ngay trước `openai.responses`, kèm số lần kiểm quyền/dòng audit/lần lấy policy của lượt."""
    from contextlib import contextmanager

    from harness.runtime.context_build import ContextBuildBoundary, ContextBuildModel
    from harness.runtime.types import ModelContext

    exporter = CollectingExporter()
    tracer = Tracer(exporter=exporter, lineage=None, environment="test", background=False)
    client = tracer.wrap_openai(SimpleNamespace(responses=_FakeResponses()))

    class Step:
        checks, policy_loads, audit_rows, closed = 5, 1, 3, 0

        def close(self):  # như `_AuthorizationStep.close`: gọi lại không làm gì
            Step.closed = 1

    class Services:
        @contextmanager
        def authorization_step(self):
            step = Step()
            yield step
            step.close()

    class Port:
        def decide(self, context):
            assert Step.closed == 1  # audit của lượt đã ghi trước lời gọi provider
            return client.responses.parse(model="m", input="{}")

    class SlowLayer:
        def __init__(self, model):
            self.model = model

        def decide(self, context):
            time.sleep(0.02)
            return self.model.decide(context)

    model = ContextBuildModel(SlowLayer(ContextBuildBoundary(Port())), Services(), trace=tracer.record_step)
    parent = _parent_span()
    with use_span(parent):
        model.decide(ModelContext(run_id="run_x", agent_id="a", phase="act", objective="o", scope_ref="s"))
    tracer.export_pending()
    build = next(span for span in exporter.posts if span.name == "context:build")
    llm = next(span for span in exporter.posts if span.name == "openai.responses")
    assert build.parent_id == llm.parent_id == parent.id and build.run_type == "chain"
    assert build.start_time <= build.end_time <= llm.start_time and build.dotted_order < llm.dotted_order
    assert build.outputs["duration_ms"] >= 15 and build.end_time - build.start_time >= timedelta(milliseconds=15)
    assert {key: build.outputs[key] for key in ("authorization_checks", "audit_rows", "policy_loads", "reached_model")} \
        == {"authorization_checks": 5, "audit_rows": 3, "policy_loads": 1, "reached_model": True}
    assert build.inputs == {"run_id": "run_x", "agent_id": "a"} and Step.closed == 1


def test_builtin_tool_ports_get_a_tool_span_with_child_steps():
    """`sandbox_run` (backend docker) và tool file hội thoại: `run` thành span `tool:<tool_id>`, bước bên trong
    (`sandbox:exec`, `sandbox:harvest`) là con của nó; method khác và port không khai `tool_id` không có span."""
    exporter = CollectingExporter()
    tracer = Tracer(exporter=exporter, lineage=None, environment="test", background=False)

    class Sandbox:
        def run(self, code, *, run_id, agent_id, scope_ref, call_id):
            tracer.record_step("sandbox:exec", {"call_id": call_id}, {"status": "completed", "exit_code": 0},
                               started_at=datetime.now(timezone.utc) - timedelta(milliseconds=5))
            tracer.record_step("sandbox:harvest", {"call_id": call_id}, {"files": 1, "bytes": 2})
            return ToolCallResult(tool_id="sandbox_run", call_id=call_id, status="ok")

        def allowed_files(self, run_id, scope_ref):
            return []

    class Memory:
        def run(self, query, **kwargs):
            return ToolCallResult(tool_id="memory", call_id="m1", status="ok")

    sandbox = tracer.wrap_tool_port(Sandbox(), tool_id="sandbox_run")
    parent = _parent_span()
    with use_span(parent):
        assert sandbox.allowed_files("r", "s") == []
        sandbox.run("print(1)", run_id="r", agent_id="a", scope_ref="s", call_id="c1")
        tracer.wrap_tool_port(Memory()).run({"command": "view"}, run_id="r")
    tracer.export_pending()
    tool = next(span for span in exporter.posts if span.name == "tool:sandbox_run")
    assert tool.parent_id == parent.id and tool.run_type == "tool"
    assert tool.inputs == {"tool_id": "sandbox_run", "args": "print(1)"} and tool.metadata["call_id"] == "c1"
    steps = {span.name: span for span in exporter.posts if span.name.startswith("sandbox:")}
    assert set(steps) == {"sandbox:exec", "sandbox:harvest"}
    assert all(span.parent_id == tool.id for span in steps.values())
    assert steps["sandbox:exec"].start_time == tool.start_time  # bắt đầu trước span cha → kẹp về span cha
    assert sorted(span.name for span in exporter.posts) == ["sandbox:exec", "sandbox:harvest", "tool:sandbox_run"]

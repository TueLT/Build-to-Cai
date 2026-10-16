"""Sandbox chạy code cho agent (Spec 024) — không gọi OpenAI: client giả `tests.sandbox_support`.

Phủ: cấu hình (ADR 007), validator (acceptance 1, 6), grant/nguồn `sandbox:<call_id>`, backend OpenAI (request shape,
include output, gom lần chạy, container hết hạn → tạo lại, dọn), runtime (file được phép, container theo quyền, file
sinh ra, trần), model port (tool hosted + include, file trong prompt, cite `sandbox:turn-<n>`, container hết hạn giữa
request, lỗi ghi audit), graph (kết quả sandbox vào `tool_results` cùng lượt để cite), gateway `result: file`.
Luồng PostgreSQL đầy đủ: `tests/integration/test_code_sandbox_flow.py`.
"""

import hashlib
import json
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

from agents.snapshot import TemplatePin
from agents.tool_catalog import BUILTIN_TOOL_DEFINITIONS
from domain.sources import parse_sandbox_source_id, sandbox_locator_inputs, sandbox_source_id, source_resource_id
from governance.auth.actions import Action
from harness.coordination.graphs import Budgets, _model_step, known_source_ids
from harness.runtime.budget import RunLimits
from harness.runtime.openai_model import OpenAIModelPort, _Decision
from harness.runtime.sandbox import (
    ProducedFile, RunFile, SandboxExecution, SandboxHandle, describe_table, publish_results, sandbox_results,
)
from harness.runtime.sandbox.config import (
    IDLE_TTL_CEILING, MAX_FILE_BYTES_CEILING, MAX_RETENTION_HOURS, sandbox_settings,
)
from harness.runtime.sandbox.openai_backend import INCLUDE_OUTPUTS, OpenAICodeInterpreterBackend
from harness.runtime.sandbox.runtime import MAX_EXCERPT_CHARS, SandboxRuntime, execution_result
from harness.runtime.types import FinalOutcome, ModelContext, ToolCallOutcome
from integrations.mcp_gateway import McpToolGateway
from persistence.sandbox import RunFileRejected
from runtime_config import ConfigurationError
from template.errors import TemplateError
from template.loader import check_template, template_content, template_digest
from tests.template_fixtures import load_template_dir
from template.model import Template, ToolBinding
from template.policy import agent_read_resources
from template.runtime import TemplateAgentRegistry
from tests.sandbox_support import FakeApiError, FakeOpenAI, FakeResponse, code_call, container_of, request_text
from tests.template_fixtures import FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
SANDBOX_TEMPLATE = FIXTURE_TEMPLATES / "_sample_sandbox"
LEAD, ANALYST = "data-lead", "ticket-analyst"
CSV = b"ticket_id,category,resolution_hours\nTCK-1,mang,2.5\nTCK-2,wifi,4.0\nTCK-3,mang,1.5\n"


@pytest.fixture
def sandbox_on(monkeypatch):
    monkeypatch.setenv("CAI_SANDBOX_BACKEND", "openai_code_interpreter")


@pytest.fixture
def template(sandbox_on) -> Template:
    return load_template_dir(SANDBOX_TEMPLATE)


# --- Cấu hình (ADR 007) ---


def test_settings_default_off_outside_local_and_on_in_local(monkeypatch):
    monkeypatch.delenv("CAI_SANDBOX_BACKEND", raising=False)
    monkeypatch.setenv("CAI_ENV", "test")
    settings = sandbox_settings()
    assert (settings.backend, settings.enabled, settings.retention_hours) == ("off", False, 0)
    assert (settings.max_file_bytes, settings.max_files_per_run) == (5_000_000, 20)
    monkeypatch.setenv("CAI_ENV", "local")
    # Spec 031 §2: local mặc định backend docker (sandbox tự host trên cùng server).
    settings = sandbox_settings()
    assert (settings.backend, settings.enabled, settings.exec_mode) == ("docker", True, True)
    assert (settings.image, settings.cpu, settings.memory_mb) == ("cai-sandbox-python:latest", 1.0, 1024)
    assert (settings.exec_timeout_seconds, settings.max_output_chars) == (120, 20_000)
    monkeypatch.setenv("CAI_ENV", "production")
    assert sandbox_settings().backend == "off"
    monkeypatch.setenv("CAI_SANDBOX_BACKEND", "openai_code_interpreter")
    assert sandbox_settings().enabled and not sandbox_settings().exec_mode
    monkeypatch.setenv("CAI_SANDBOX_BACKEND", "docker")
    assert sandbox_settings().exec_mode


@pytest.mark.parametrize("name,value", [
    ("CAI_SANDBOX_MAX_FILE_BYTES", "0"),
    ("CAI_SANDBOX_MAX_FILE_BYTES", str(MAX_FILE_BYTES_CEILING + 1)),
    ("CAI_SANDBOX_MAX_FILES_PER_RUN", "101"),
    ("CAI_SANDBOX_MAX_FILES_PER_RUN", "abc"),
    ("CAI_SANDBOX_FILE_RETENTION_HOURS", "-1"),
    ("CAI_SANDBOX_FILE_RETENTION_HOURS", str(MAX_RETENTION_HOURS + 1)),
    ("CAI_SANDBOX_FILE_RETENTION_HOURS", "1.5"),
    ("CAI_SANDBOX_CPU", "0"),
    ("CAI_SANDBOX_CPU", "9"),
    ("CAI_SANDBOX_MEMORY_MB", "0"),
    ("CAI_SANDBOX_EXEC_TIMEOUT_SECONDS", "0"),
    ("CAI_SANDBOX_EXEC_TIMEOUT_SECONDS", "601"),
    ("CAI_SANDBOX_MAX_OUTPUT_CHARS", "0"),
    ("CAI_SANDBOX_IDLE_TTL_SECONDS", "-1"),
    ("CAI_SANDBOX_IDLE_TTL_SECONDS", str(IDLE_TTL_CEILING + 1)),
    ("CAI_SANDBOX_IDLE_TTL_SECONDS", "abc"),
    ("CAI_SANDBOX_IMAGE", "bad image name"),
])
def test_settings_reject_invalid_values_without_echo(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigurationError) as error:
        sandbox_settings()
    assert name in str(error.value)


def test_retention_zero_and_ceiling_are_valid(monkeypatch):
    monkeypatch.setenv("CAI_SANDBOX_FILE_RETENTION_HOURS", "0")
    assert sandbox_settings().retention_hours == 0
    monkeypatch.setenv("CAI_SANDBOX_FILE_RETENTION_HOURS", str(MAX_RETENTION_HOURS))
    assert sandbox_settings().retention_hours == MAX_RETENTION_HOURS


def test_idle_ttl_default_and_zero_disables(monkeypatch):
    """Idle TTL (Spec 031 §2): mặc định 20 phút như provider hosted; 0 = tắt (hành vi cũ); trần 24 giờ."""
    monkeypatch.delenv("CAI_SANDBOX_IDLE_TTL_SECONDS", raising=False)
    assert sandbox_settings().idle_ttl_seconds == 1200
    monkeypatch.setenv("CAI_SANDBOX_IDLE_TTL_SECONDS", "0")
    assert sandbox_settings().idle_ttl_seconds == 0
    monkeypatch.setenv("CAI_SANDBOX_IDLE_TTL_SECONDS", str(IDLE_TTL_CEILING))
    assert sandbox_settings().idle_ttl_seconds == IDLE_TTL_CEILING


def test_idle_ttl_must_not_be_below_exec_timeout(monkeypatch):
    """Idle TTL bật phải ≥ exec timeout: mốc lần dùng cuối bump trước khi chạy nên lần chạy đang thực hiện (≤ exec
    timeout) không bao giờ bị job dọn coi là rảnh."""
    monkeypatch.setenv("CAI_SANDBOX_EXEC_TIMEOUT_SECONDS", "600")
    monkeypatch.setenv("CAI_SANDBOX_IDLE_TTL_SECONDS", "599")
    with pytest.raises(ConfigurationError) as error:
        sandbox_settings()
    assert "CAI_SANDBOX_IDLE_TTL_SECONDS" in str(error.value)
    monkeypatch.setenv("CAI_SANDBOX_IDLE_TTL_SECONDS", "600")
    assert sandbox_settings().idle_ttl_seconds == 600


# --- Validator (acceptance 1, 6) ---


def _variant(template: Template, change) -> Template:
    content = template_content(template)
    change(content)
    return Template.model_validate(content)


def _issues(error: TemplateError) -> str:
    return str(error)


def test_sample_template_validates_with_sandbox_on(template):
    assert {tool.tool_id: tool.result for tool in template.tools} == {
        "sandbox_run": "context", "files_list": "context", "files_read": "context", "files_save": "context",
        "ticket_export": "file", "ticket_lookup": "context"}
    assert all({"sandbox_run", "files_list", "files_read", "files_save"} <= set(agent.tools) for agent in template.agents)


def test_off_backend_rejects_template_binding_code_sandbox(template, monkeypatch):
    monkeypatch.setenv("CAI_SANDBOX_BACKEND", "off")
    with pytest.raises(TemplateError) as error:
        check_template(template)
    text = _issues(error.value)
    assert "tools[1]" in text and "hiện là off" in text
    # Tool file hội thoại (Spec 031 §1, Spec 063) không cần sandbox: file hội thoại là lưu trữ của platform.
    assert "files_" not in text
    # Không agent nào bind sandbox_run → Template vẫn seed được khi tắt (binding trong tools.yaml chỉ là catalog); skill
    # cần sandbox_run bỏ theo.
    def drop_sandbox_tools(agent):
        agent.update(tools=[t for t in agent["tools"] if t != "sandbox_run"])
        agent.update(skills=[s for s in agent.get("skills", []) if s != "analyzing-data"])

    without = _variant(template, lambda c: [drop_sandbox_tools(a) for a in c["agents"]])
    assert check_template(without) is without


def test_code_sandbox_only_for_openai_models(template, tmp_path):
    models = json.loads((REPO / "configs" / "models.json").read_text(encoding="utf-8"))
    models["models"]["model-coordinator"]["provider"] = "anthropic"
    models_file = tmp_path / "models.json"
    models_file.write_text(json.dumps(models), encoding="utf-8")
    with pytest.raises(TemplateError) as error:
        check_template(template, models_file=models_file)
    text = _issues(error.value)
    assert "agents/data-lead.yaml: tools[1]: sandbox_run backend hosted chỉ bind được cho agent dùng model provider " \
           "openai" in text
    assert "ticket-analyst" not in text  # model-specialist vẫn là openai


def test_result_file_only_for_read_connector_tools(template):
    def mark(tool_id):
        def change(content):
            for tool in content["tools"]:
                if tool["tool_id"] == tool_id:
                    tool["result"] = "file"
        return change

    with pytest.raises(TemplateError) as error:
        check_template(_variant(template, mark("sandbox_run")))
    assert "tools.yaml: tools[0].result: result: file chỉ dùng cho tool connector mcp đọc" in _issues(error.value)

    def write_tool(content):
        content["tools"].append({"tool_id": "ticket_write", "connector": "mcp", "result": "file",
                                 "params": {"server_ref": "directory:servicedesk", "remote_tool": "update_ticket_status",
                                            "risk_tier": "W"}})
    with pytest.raises(TemplateError) as error:
        check_template(_variant(template, write_tool))
    assert "tools[6].result: result: file chỉ dùng cho tool connector mcp đọc" in _issues(error.value)


def test_code_sandbox_binding_has_no_connector_and_result_default_keeps_digest(template):
    with pytest.raises(ValueError):
        ToolBinding(tool_id="sandbox_run", connector="mcp", params={"server_ref": "env:X"})
    assert "result" not in ToolBinding(tool_id="ticket_lookup", connector="mcp").model_dump()
    assert ToolBinding(tool_id="t", connector="mcp", result="file").model_dump()["result"] == "file"
    # Template cũ (không khai result) giữ nguyên nội dung/digest.
    sample_b = load_template_dir(FIXTURE_TEMPLATES / "_sample_b")
    assert all("result" not in tool for tool in template_content(sample_b)["tools"])


# --- Grant và nguồn ---


def test_code_sandbox_grant_and_source_ids(template):
    agent = next(a for a in template.agents if a.member_id == ANALYST)
    assert (Action.SOURCE_READ, "sandbox_run") in agent_read_resources(agent)
    definition = BUILTIN_TOOL_DEFINITIONS["sandbox_run"]
    assert {(r.action, r.resource_id) for r in definition.required_actions} == {(Action.SOURCE_READ, "sandbox_run")}
    source = sandbox_source_id("ci_abc-123")
    assert parse_sandbox_source_id(source) == "ci_abc-123" and source_resource_id(source) == "sandbox_run"
    assert parse_sandbox_source_id("sandbox:../x") is None and source_resource_id("sandbox:../x") == "sandbox:../x"
    with pytest.raises(ValueError):
        ToolCallOutcome(tool_id="sandbox_run", args={})


def test_describe_table_csv_json_text():
    assert describe_table(CSV) == ("text/csv", "csv", 3, ("ticket_id", "category", "resolution_hours"))
    body = json.dumps([{"a": 1, "b": 2}, {"a": 3, "c": 4}]).encode()
    assert describe_table(body) == ("application/json", "json", 2, ("a", "b", "c"))
    assert describe_table("một dòng chữ".encode())[:3] == ("text/plain", "txt", None)
    assert describe_table(b"\xff\xfe\x00")[0] == "application/octet-stream"


# --- Backend OpenAI (client giả) ---


def run_file(file_id: str, *, remote: str | None = None, source: str = "mcp:ticket_export:" + "a" * 32,
             run_id: str = "run-1") -> RunFile:
    return RunFile(file_id=file_id, run_id=run_id, name=f"{file_id}.csv", mime_type="text/csv", size_bytes=len(CSV),
                   digest=hashlib.sha256(CSV).hexdigest(), origin_source_id=source, row_count=3,
                   columns=("ticket_id",), remote_file_id=remote)


def test_backend_prepare_uploads_creates_container_without_network():
    client = FakeOpenAI()
    backend = OpenAICodeInterpreterBackend(client)
    handle, uploaded = backend.prepare(root_run_id="root", run_id="run-1", files=[run_file("rf_a")],
                                       content=lambda _: CSV, handle=None)
    assert handle.created and set(uploaded) == {"rf_a"} and handle.attached == uploaded
    (upload,) = [entry for entry in client.log if entry[0] == "files.create"]
    assert upload[2:4] == ("rf_a.csv", "user_data") and upload[4] == {"anchor": "created_at", "seconds": 2592000}
    (create,) = [entry for entry in client.log if entry[0] == "containers.create"]
    assert create[2] == (uploaded["rf_a"],) and create[3] == {"type": "disabled"}
    assert create[4] == {"anchor": "last_active_at", "minutes": 20}
    assert backend.request_tools(handle) == [{"type": "code_interpreter", "container": handle.container_id}]
    assert backend.request_options() == {"include": [INCLUDE_OUTPUTS]}


def test_backend_reuses_live_container_attaches_new_files_and_recreates_when_expired():
    client = FakeOpenAI()
    backend = OpenAICodeInterpreterBackend(client)
    first, uploaded = backend.prepare(root_run_id="root", run_id="run-1", files=[run_file("rf_a")],
                                      content=lambda _: CSV, handle=None)
    a = run_file("rf_a", remote=uploaded["rf_a"])
    second, more = backend.prepare(root_run_id="root", run_id="run-1", files=[a, run_file("rf_b")],
                                   content=lambda _: CSV, handle=first)
    assert second.container_id == first.container_id and not second.created and set(more) == {"rf_b"}
    assert client.container_file_names(first.container_id) == {"rf_a.csv", "rf_b.csv"}
    # Container hết hạn → container mới, gắn lại file đã upload (không upload lại).
    client.expire(first.container_id)
    b = run_file("rf_b", remote=more["rf_b"])
    third, again = backend.prepare(root_run_id="root", run_id="run-1", files=[a, b], content=lambda _: CSV,
                                   handle=second)
    assert third.created and third.container_id != first.container_id and again == {}
    assert client.container_file_names(third.container_id) == {"rf_a.csv", "rf_b.csv"}
    # File không còn được phép (không có trong `files`) → không dùng lại container đang gắn file đó.
    fourth, _ = backend.prepare(root_run_id="root", run_id="run-1", files=[b], content=lambda _: CSV, handle=third)
    assert fourth.created and client.container_file_names(fourth.container_id) == {"rf_b.csv"}


class _Concurrency:
    """Bọc một hàm của client giả: đếm số lời gọi chạy cùng lúc (đỉnh) để kiểm song song/tuần tự."""

    def __init__(self, call):
        self._call, self._lock, self._in_flight, self.peak, self.calls = call, threading.Lock(), 0, 0, 0

    def __call__(self, *args, **kwargs):
        with self._lock:
            self._in_flight += 1
            self.calls += 1
            self.peak = max(self.peak, self._in_flight)
        time.sleep(0.02)
        try:
            return self._call(*args, **kwargs)
        finally:
            with self._lock:
                self._in_flight -= 1


def test_backend_uploads_in_parallel_and_never_attaches_concurrently():
    # Agent điều phối resume sau agent con: nhiều file export mới. Upload song song; gắn vào container đang sống thì
    # OpenAI trả 409 `container_modified_concurrently` nếu song song → nhiều file mới thì tạo container mới một lời gọi.
    client = FakeOpenAI()
    backend = OpenAICodeInterpreterBackend(client)
    first, _ = backend.prepare(root_run_id="root", run_id="run-1", files=[], content=lambda _: CSV, handle=None)
    uploads = client.files.create = _Concurrency(client.files.create)
    attaches = client.containers.files.create = _Concurrency(client.containers.files.create)
    files = [run_file(f"rf_{n}") for n in range(12)]
    second, uploaded = backend.prepare(root_run_id="root", run_id="run-1", files=files, content=lambda _: CSV,
                                       handle=first)
    assert set(uploaded) == {f"rf_{n}" for n in range(12)} and second.attached == uploaded
    assert uploads.peak > 1  # upload không gọi tuần tự từng file
    assert second.created and second.container_id != first.container_id and attaches.calls == 0
    assert client.container_file_names(second.container_id) == {f"rf_{n}.csv" for n in range(12)}
    # Ít file mới: gắn vào container đang sống, từng file một.
    kept = [run_file(f"rf_{n}", remote=uploaded[f"rf_{n}"]) for n in range(12)]
    third, _ = backend.prepare(root_run_id="root", run_id="run-1", files=kept + [run_file("rf_x"), run_file("rf_y")],
                               content=lambda _: CSV, handle=second)
    assert third.container_id == second.container_id and not third.created
    assert attaches.calls == 2 and attaches.peak == 1


def test_runtime_open_reports_prepare_stats():
    client = FakeOpenAI()
    store = MemoryStore([run_file("rf_a")])
    runtime = runtime_for(store, client)
    turn = runtime.open(run_id="run-1", agent_id=ANALYST, scope_ref="scope")
    assert turn.prepare_stats["container_created"] and turn.prepare_stats["files"] == 1
    assert turn.prepare_stats["attached_now"] == 1 and turn.prepare_stats["duration_ms"] >= 0
    store.files["rf_b"] = run_file("rf_b")
    store.contents["rf_b"] = CSV
    turn = runtime.open(run_id="run-1", agent_id=ANALYST, scope_ref="scope")
    assert not turn.prepare_stats["container_created"]
    assert turn.prepare_stats["files"] == 2 and turn.prepare_stats["attached_now"] == 1


def test_backend_collects_calls_outputs_and_produced_files():
    client = FakeOpenAI()
    backend = OpenAICodeInterpreterBackend(client)
    handle, _ = backend.prepare(root_run_id="root", run_id="run-1", files=[run_file("rf_a")],
                                content=lambda _: CSV, handle=None)
    response = FakeResponse(output_parsed=None, output=[
        code_call("ci_1", handle.container_id, "import pandas as pd", logs="3 dòng"),
        code_call("ci_2", handle.container_id, "raise ValueError", status="failed"),
        type("Msg", (), {"type": "message"})()])
    executions = backend.collect(response)
    assert [(e.call_id, e.code, e.output_text(), e.ok) for e in executions] == [
        ("ci_1", "import pandas as pd", "3 dòng", True), ("ci_2", "raise ValueError", "", False)]
    kept = client.produce(handle.container_id, "/mnt/data/out.csv", b"a,b\n1,2\n")
    client.produce(handle.container_id, "/mnt/data/big.bin", b"x" * 100)
    produced = backend.produced_files(handle, known=set(), max_bytes=50, limit=5)
    assert [(p.remote_id, p.name, p.content) for p in produced] == [(kept, "out.csv", b"a,b\n1,2\n")]
    assert backend.produced_files(handle, known={kept}, max_bytes=50, limit=5) == []


def test_backend_cleanup_ignores_missing_and_reports_failures():
    client = FakeOpenAI()
    backend = OpenAICodeInterpreterBackend(client)
    handle, uploaded = backend.prepare(root_run_id="root", run_id="run-1", files=[run_file("rf_a"), run_file("rf_b")],
                                       content=lambda _: CSV, handle=None)
    client.fail_delete.add(uploaded["rf_b"])
    failures = backend.cleanup(container_ids=[handle.container_id, "cntr_gone"], remote_file_ids=list(uploaded.values()))
    assert failures == [(uploaded["rf_b"], "FakeApiError")]
    assert client.containers_store[handle.container_id]["status"] == "deleted"
    assert client.active_file_ids() == {uploaded["rf_b"]}
    assert backend.container_gone(FakeApiError(404, "x"))
    assert backend.container_gone(FakeApiError(400, "Container is expired"))
    assert not backend.container_gone(FakeApiError(400, "invalid schema"))
    assert not backend.container_gone(RuntimeError("timeout"))


# --- Runtime (kho giả trong bộ nhớ) ---


class MemoryStore:
    def __init__(self, files: list[RunFile], *, budget: int = 5) -> None:
        self.files = {item.file_id: item for item in files}
        self.contents = {item.file_id: CSV for item in files}
        self.containers: dict[str, dict] = {}
        self.executions: list[dict] = []
        self.produced: list[RunFile] = []
        self.budget = budget

    def root_run_id(self, run_id):
        return "root"

    def visible_files(self, run_id):
        return [item for item in self.files.values() if item.run_id == run_id]

    def file_content(self, file_id):
        return self.contents[file_id]

    def mark_uploaded(self, uploaded):
        for file_id, remote in uploaded.items():
            self.files[file_id] = replace(self.files[file_id], remote_file_id=remote)

    def active_container(self, run_id):
        active = [c for c in self.containers.values() if c["run_id"] == run_id and c["status"] == "active"]
        return active[-1]["handle"] if active else None

    def save_container(self, *, run_id, handle, backend, replaced):
        for container in self.containers.values():
            if container["run_id"] == run_id and container["handle"].container_id != handle.container_id:
                container["status"] = "retired"
        self.containers[handle.container_id] = {"run_id": run_id, "handle": handle, "status": "active",
                                                "backend": backend}

    def known_produced(self, run_id):
        return {item.file_id for item in self.produced}

    def produced_budget(self, run_id):
        return self.budget - len(self.produced)

    def save_produced(self, *, run_id, agent_id, call_id, container_id, produced):
        item = RunFile(file_id=produced.remote_id, run_id=run_id, name=f"sandbox-{produced.name}", mime_type="text/csv",
                       size_bytes=len(produced.content), digest=hashlib.sha256(produced.content).hexdigest(),
                       origin_source_id=sandbox_source_id(call_id))
        self.produced.append(item)
        return item

    def record_execution(self, **values):
        self.executions.append(values)


def runtime_for(store, client, allowed=lambda scope, source: True):
    return SandboxRuntime(OpenAICodeInterpreterBackend(client), store, permits=allowed, max_file_bytes=1000)


def test_runtime_only_attaches_permitted_files_and_replaces_container_when_permission_drops():
    client = FakeOpenAI()
    denied = "mcp:ticket_lookup:" + "b" * 32
    store = MemoryStore([run_file("rf_a"), run_file("rf_b", source=denied), run_file("rf_other", run_id="run-2")])
    allowed = {"rf_a", "rf_b"}
    runtime = runtime_for(store, client, lambda scope, source: source != denied or "rf_b" in allowed)
    turn = runtime.open(run_id="run-1", agent_id=ANALYST, scope_ref="scope")
    assert [f.file_id for f in turn.files] == ["rf_a", "rf_b"]  # file của run khác không bao giờ vào
    first = turn.handle.container_id
    assert client.container_file_names(first) == {"rf_a.csv", "rf_b.csv"}
    allowed.discard("rf_b")  # quyền đọc nguồn của rf_b bị thu hồi giữa run
    turn = runtime.open(run_id="run-1", agent_id=ANALYST, scope_ref="scope")
    assert [f.file_id for f in turn.files] == ["rf_a"] and turn.handle.container_id != first
    assert client.container_file_names(turn.handle.container_id) == {"rf_a.csv"}
    assert store.containers[first]["status"] == "retired"  # container cũ chờ dọn


def test_runtime_finish_records_each_execution_and_saves_produced_files():
    client = FakeOpenAI()
    store = MemoryStore([run_file("rf_a")], budget=1)
    runtime = runtime_for(store, client)
    turn = runtime.open(run_id="run-1", agent_id=ANALYST, scope_ref="scope")
    container = turn.handle.container_id
    client.produce(container, "/mnt/data/tong-hop.csv", b"x,y\n1,2\n")
    client.produce(container, "/mnt/data/thua.csv", b"x\n")  # vượt trần số file của cây run
    response = FakeResponse(output_parsed=None, output=[code_call("ci_1", container, "df = 1", logs="ok"),
                                                        code_call("ci_2", container, "print(2)", logs="2")])
    results = turn.finish(response, 1234)
    assert [(r.tool_id, r.call_id, r.status) for r in results] == [("sandbox_run", "ci_1", "ok"),
                                                                    ("sandbox_run", "ci_2", "ok")]
    assert [e["execution"].call_id for e in store.executions] == ["ci_1", "ci_2"]
    assert all(e["duration_ms"] == 1234 and [f.file_id for f in e["files"]] == ["rf_a"] for e in store.executions)
    assert [len(e["produced"]) for e in store.executions] == [0, 1]  # file gắn với lần chạy cuối của lượt
    assert [item.name for item in store.produced] == ["sandbox-tong-hop.csv"]
    evidence = results[1].evidence[0]
    assert evidence.source_ref.source_id == "sandbox:ci_2" and evidence.source_ref.provider == "sandbox"
    assert sandbox_locator_inputs(evidence.source_ref.locator) == ["mcp:ticket_export:" + "a" * 32]
    assert evidence.source_ref.locator.startswith("sandbox://ci_2?inputs=")
    assert "print(2)" in evidence.excerpt and "2" in evidence.excerpt
    assert store.executions[1]["content_hash"] == evidence.source_ref.content_hash
    assert any("phân tích thăm dò" in note for note in results[0].limitations)
    assert any("sandbox-tong-hop.csv" in note for note in results[1].limitations)


def test_execution_result_truncates_and_marks_failures():
    long = SandboxExecution(call_id="ci_x", container_id="c", code="x" * (MAX_EXCERPT_CHARS + 10), status="failed")
    result = execution_result(long, files=[])
    assert result.status == "error" and result.truncated and len(result.evidence[0].excerpt) == MAX_EXCERPT_CHARS
    assert result.error.code == "tool_error"


# --- Model port ---


def decision(**overrides) -> _Decision:
    body = dict.fromkeys(_Decision.model_fields)
    body.update(outcome_kind="final", summary="xong")
    return _Decision.model_validate({**body, **overrides})


@pytest.fixture
def registry(template):
    pin = TemplatePin(org_id=template.org_id, version=1, digest=template_digest(template))
    return TemplateAgentRegistry(template, pin, REPO / "configs" / "models.json", revisions={},
                                 active_agent_ids={agent.member_id for agent in template.agents})


def model_port(registry, client, runtime):
    return OpenAIModelPort(client, registry, max_output_tokens=1000, request_timeout_seconds=30, sandbox=runtime)


CONTEXT = ModelContext(run_id="run-1", agent_id=ANALYST, phase="act", objective="tính trung bình", scope_ref="scope")


def test_model_port_adds_hosted_tool_include_and_file_list_and_resolves_turn_refs(registry):
    client = FakeOpenAI()
    store = MemoryStore([run_file("rf_a")])
    port = model_port(registry, client, runtime_for(store, client))

    def handler(request):
        container = container_of(request)
        report = {"observations": [{"statement": "Thời gian xử lý trung bình nhóm mạng là 2,0 giờ",
                                    "claim_type": "metric", "source_refs": ["sandbox:turn-2"], "metric_id": None,
                                    "formula_ref": None}],
                  "hypotheses": [], "limitations": [], "recommended_action": None, "source_refs": ["sandbox:turn-1"]}
        return FakeResponse(output_parsed=decision(report=report), output=[
            code_call("ci_read", container, "pd.read_csv('/mnt/data/rf_a.csv')", logs="3 rows"),
            code_call("ci_mean", container, "df.groupby('category').mean()", logs="mang 2.0")])

    client.responses.handler = handler
    with sandbox_results() as executed:
        outcome = port.decide(CONTEXT)
    (request,) = client.responses.calls
    assert request["tools"] == [{"type": "code_interpreter", "container": container_of(request)}]
    assert request["include"] == ["code_interpreter_call.outputs"]
    text = request_text(request)  # Spec 041 §3: khối sandbox (file đổi theo lượt) ở message developer cuối input
    assert "- rf_a.csv (file_id rf_a, text/csv, 3 dòng" in text and "rf_a.csv" not in request["instructions"]
    assert "glob('/mnt/data/*<tên>')" in text
    assert "phân tích thăm dò" in text and "sandbox:turn-<n>" in text
    assert CSV.decode() not in text  # nội dung file không vào context
    assert isinstance(outcome, FinalOutcome)
    assert outcome.report.observations[0].source_refs == ["sandbox:ci_mean"]
    assert outcome.report.source_refs == ["sandbox:ci_read"]
    assert [result.call_id for result in executed] == ["ci_read", "ci_mean"]
    assert len(store.executions) == 2


def test_model_port_traces_sandbox_prepare(registry):
    client = FakeOpenAI()
    client.responses.handler = lambda request: FakeResponse(output_parsed=decision())
    steps = []
    port = OpenAIModelPort(client, registry, max_output_tokens=1000, request_timeout_seconds=30,
                           sandbox=runtime_for(MemoryStore([run_file("rf_a")]), client),
                           trace=lambda name, inputs, outputs: steps.append((name, dict(inputs), dict(outputs))))
    port.decide(CONTEXT)
    ((name, inputs, outputs),) = [step for step in steps if step[0] == "sandbox:prepare"]
    assert inputs == {"run_id": "run-1", "agent_id": ANALYST}
    assert outputs["files"] == 1 and outputs["attached_now"] == 1 and outputs["container_created"]
    assert "duration_ms" in outputs


def test_model_port_without_code_sandbox_binding_sends_no_hosted_tool(registry, template):
    client = FakeOpenAI()
    client.responses.handler = lambda request: FakeResponse(output_parsed=decision())
    other = TemplateAgentRegistry(
        Template.model_validate({**template_content(template), "agents": [
            {**a, "tools": [t for t in a["tools"] if t != "sandbox_run"]} for a in template_content(template)["agents"]]}),
        registry.template_pin, REPO / "configs" / "models.json", revisions={},
        active_agent_ids={LEAD, ANALYST})
    port = model_port(other, client, runtime_for(MemoryStore([]), client))
    assert isinstance(port.decide(CONTEXT), FinalOutcome)
    (request,) = client.responses.calls
    assert "tools" not in request and "include" not in request and "sandbox_run:" not in request_text(request)


def test_model_port_reports_sandbox_disabled_when_runtime_missing(registry):
    client = FakeOpenAI()
    client.responses.handler = lambda request: FakeResponse(output_parsed=decision())
    port = model_port(registry, client, None)
    port.decide(CONTEXT)
    (request,) = client.responses.calls
    assert "tools" not in request and "sandbox_run chưa bật" in request_text(request)


def test_model_port_recreates_expired_container_and_retries_once(registry):
    client = FakeOpenAI()
    store = MemoryStore([run_file("rf_a")])
    port = model_port(registry, client, runtime_for(store, client))
    client.responses.handler = lambda request: FakeResponse(output_parsed=decision(), output=[
        code_call("ci_after", container_of(request), "print(1)", logs="1")])
    client.responses.fail_next_request = FakeApiError(400, "Container is expired")
    outcome = port.decide(CONTEXT)
    assert isinstance(outcome, FinalOutcome)
    first, second = client.responses.calls
    assert container_of(first) != container_of(second)
    assert client.container_file_names(container_of(second)) == {"rf_a.csv"}
    assert [e["execution"].container_id for e in store.executions] == [container_of(second)]


def test_model_port_fails_turn_when_execution_cannot_be_recorded(registry):
    client = FakeOpenAI()
    store = MemoryStore([run_file("rf_a")])

    def broken(**values):
        raise RuntimeError("db down")

    store.record_execution = broken
    port = model_port(registry, client, runtime_for(store, client))
    client.responses.handler = lambda request: FakeResponse(output_parsed=decision(), output=[
        code_call("ci_1", container_of(request), "print(1)")])
    with sandbox_results() as executed:
        outcome = port.decide(CONTEXT)
    assert outcome.outcome_kind == "failure" and outcome.code == "sandbox_record_failed" and executed == []


def test_model_port_other_provider_errors_are_not_retried(registry):
    client = FakeOpenAI()
    port = model_port(registry, client, runtime_for(MemoryStore([]), client))
    client.responses.fail_next_request = FakeApiError(500, "server error")
    outcome = port.decide(CONTEXT)
    assert (outcome.outcome_kind, outcome.code) == ("failure", "model_call_failed")
    assert len(client.responses.calls) == 1


# --- Graph: kết quả sandbox vào tool_results cùng lượt ---


class PublishingModel:
    """Model giả: mỗi lượt publish một lần chạy code rồi trả final cite chính lần chạy đó."""

    def decide(self, context):
        result = execution_result(SandboxExecution(call_id="ci_g", container_id="c", code="1+1", outputs=(
            {"type": "logs", "logs": "2"},)), files=[])
        publish_results([result])
        return FinalOutcome(summary="2", report={"observations": [
            {"statement": "Kết quả là 2", "claim_type": "observation", "source_refs": ["sandbox:ci_g"]}]})


def test_model_step_merges_sandbox_results_so_the_same_turn_can_cite_them():
    state = {"run_id": "run-1", "agent_id": ANALYST, "objective": "x", "scope_ref": "s", "tool_results": []}
    context = ModelContext(run_id="run-1", agent_id=ANALYST, phase="act", objective="x", scope_ref="s")
    update = _model_step(PublishingModel(), state, context, Budgets(run=RunLimits(steps=4)))
    assert update["model_steps"] == 1  # nhiều lần chạy code trong một lượt vẫn là một bước model
    assert [item["tool_id"] for item in update["tool_results"]] == ["sandbox_run"]
    assert "sandbox:ci_g" in known_source_ids({**state, **update})


# --- Gateway `result: file` ---


class MemoryFiles:
    max_file_bytes = 10_000

    def __init__(self, reject: RunFileRejected | None = None) -> None:
        self.stored: list[dict] = []
        self.reject = reject

    def store_tool_result(self, **values):
        if self.reject is not None:
            raise self.reject
        self.stored.append(values)
        mime, _, rows, columns = describe_table(values["content"])
        return RunFile(file_id="rf_1", run_id=values["run_id"], name="ticket-export-1.csv", mime_type=mime,
                       size_bytes=len(values["content"]), digest=hashlib.sha256(values["content"]).hexdigest(),
                       origin_source_id=values["source_id"], row_count=rows, columns=columns)


def gateway(template, files, audits):
    return McpToolGateway(template, permits=lambda *args: True, audit=audits.append, files=files)


def test_result_file_stores_full_output_and_model_sees_only_summary(template):
    files, audits = MemoryFiles(), []
    result = gateway(template, files, audits).call_tool(
        ToolCallOutcome(tool_id="ticket_export", args={}), run_id="run-1", agent_id=ANALYST, scope_ref="s",
        verify_manifest=True)
    assert result.status == "ok" and not result.truncated
    (stored,) = files.stored
    assert stored["content"].decode().count("\n") == 49 and stored["source_id"] == f"mcp:ticket_export:{result.call_id}"
    summary = json.loads(result.evidence[0].excerpt)
    assert summary["file_id"] == "rf_1" and summary["rows"] == 48 and summary["columns"][0] == "ticket_id"
    assert "TCK-2001" not in result.evidence[0].excerpt  # model không thấy nội dung
    assert audits[-1].result == "ok"
    # Binding `result: context` giữ hành vi cũ (kết quả vào context).
    lookup = gateway(template, files, audits).call_tool(
        ToolCallOutcome(tool_id="ticket_lookup", args={"ticket_id": "TCK-1001"}), run_id="run-1", agent_id=ANALYST,
        scope_ref="s", verify_manifest=True)
    assert "TCK-1001" in lookup.evidence[0].excerpt and len(files.stored) == 1


def test_result_file_summary_carries_small_structured_content_as_meta(template, monkeypatch):
    """Spec 028 §3: server trả CSV + structuredContent (mốc dữ liệu, số dòng bị cắt) → file chỉ có CSV, model thấy
    structuredContent trong tóm tắt (`meta`); structuredContent quá trần bị bỏ kèm ghi chú."""
    import integrations.mcp_gateway as gateway_module
    from mcp.types import CallToolResult, TextContent

    meta = {"sim_now": "2026-09-29T06:00:00+07:00", "rows": 2, "truncated": False}
    responses = [CallToolResult(content=[TextContent(type="text", text="a,b\n1,2\n3,4\n")], structuredContent=meta),
                 CallToolResult(content=[TextContent(type="text", text="a\n1\n")],
                                structuredContent={"x": "y" * (gateway_module.FILE_META_MAX_CHARS + 1)})]
    monkeypatch.setattr(gateway_module, "call_tool", lambda *args, **kwargs: responses.pop(0))
    files, audits = MemoryFiles(), []
    result = gateway(template, files, audits).call_tool(
        ToolCallOutcome(tool_id="ticket_export", args={}), run_id="run-1", agent_id=ANALYST, scope_ref="s",
        verify_manifest=False)
    summary = json.loads(result.evidence[0].excerpt)
    assert summary["meta"] == meta and summary["rows"] == 2
    assert files.stored[0]["content"] == b"a,b\n1,2\n3,4\n"  # file chỉ có phần văn bản
    big = gateway(template, files, audits).call_tool(
        ToolCallOutcome(tool_id="ticket_export", args={}), run_id="run-1", agent_id=ANALYST, scope_ref="s",
        verify_manifest=False)
    assert "meta" not in json.loads(big.evidence[0].excerpt)
    assert any("structuredContent" in note for note in big.limitations)


def test_result_file_errors_when_file_too_large_or_no_store(template):
    audits = []
    rejected = gateway(template, MemoryFiles(RunFileRejected("response_too_large", "quá trần")), audits).call_tool(
        ToolCallOutcome(tool_id="ticket_export", args={}), run_id="run-1", agent_id=ANALYST, scope_ref="s",
        verify_manifest=False)
    assert (rejected.status, rejected.error.code) == ("error", "response_too_large")
    assert audits[-1].result == "response_too_large" and audits[-1].decision == "allow"
    missing = gateway(template, None, audits).call_tool(
        ToolCallOutcome(tool_id="ticket_export", args={}), run_id="run-1", agent_id=ANALYST, scope_ref="s",
        verify_manifest=False)
    assert (missing.status, missing.error.code) == ("error", "config_error")


def test_produced_file_type_is_data_only():
    assert ProducedFile(remote_id="x", name="a.csv", content=b"1").content == b"1"
    assert SandboxHandle(container_id="c").attached == {}

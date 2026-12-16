"""Backend `agentcore` của `sandbox_run` (Spec 124 §3, ADR 023): session AgentCore Code Interpreter theo cây run.

Client giả kiểm mọi request theo model dịch vụ `bedrock-agentcore` của botocore (đúng tên tham số, kiểu, enum) và chạy
lệnh thật trên máy test: thư mục làm việc của session là thư mục tạm, `executeCommand`/`startCommandExecution` chạy
bằng bash, nên script phụ (liệt kê file, đọc kết quả) được chạy thật. Không gọi AWS.
"""

import hashlib
import itertools
import subprocess
import sys
import time
from datetime import UTC, datetime

import boto3
import pytest
from botocore.exceptions import ClientError
from botocore.model import ServiceModel
from botocore.validate import ParamValidator

from harness.runtime.sandbox import RunFile
from harness.runtime.sandbox.agentcore_backend import AgentCoreExecBackend
from harness.runtime.sandbox.config import AGENTCORE, sandbox_settings
from harness.runtime.sandbox.docker_backend import CONTAINER_PREFIX, SandboxUnavailable
from harness.runtime.sandbox.exec_runtime import SandboxExecRuntime
from runtime_config import ConfigurationError

SERVICE = ServiceModel(boto3.session.Session()._loader.load_service_model("bedrock-agentcore", "service-2"),
                       "bedrock-agentcore")
INTERPRETER = "cai_staging_sandbox-AbCdEf1234"
_ids = itertools.count(1)


def _validate(operation: str, params: dict) -> None:
    report = ParamValidator().validate(params, SERVICE.operation_model(operation).input_shape)
    assert not report.has_errors(), report.generate_report()


def _denied(operation: str) -> ClientError:
    return ClientError({"Error": {"Code": "AccessDeniedException",
                                  "Message": "User: arn:aws:sts::123456789012:assumed-role/x is not authorized"}},
                       operation)


class FakeAgentCore:
    """Data plane `bedrock-agentcore` giả: session trong bộ nhớ, lệnh chạy thật bằng bash trên máy test."""

    def __init__(self, *, text_reads: bool = False, deny: str | None = None) -> None:
        self.sessions: dict[str, dict] = {}
        self.tasks: dict[str, subprocess.Popen] = {}
        self.calls: list[str] = []
        self.text_reads = text_reads
        self.deny = deny

    def _record(self, operation: str, params: dict) -> None:
        _validate(operation, params)
        self.calls.append(operation if operation != "InvokeCodeInterpreter" else params["name"])
        if self.deny == operation:
            raise _denied(operation)

    def start_code_interpreter_session(self, **params):
        self._record("StartCodeInterpreterSession", params)
        session = f"sess{next(_ids):06d}"
        self.sessions[session] = {"name": params["name"], "status": "READY",
                                  "createdAt": datetime.now(UTC), "timeout": params["sessionTimeoutSeconds"]}
        return {"codeInterpreterIdentifier": INTERPRETER, "sessionId": session, "createdAt": datetime.now(UTC)}

    def get_code_interpreter_session(self, **params):
        self._record("GetCodeInterpreterSession", params)
        return {"sessionId": params["sessionId"], "status": self.sessions[params["sessionId"]]["status"]}

    def list_code_interpreter_sessions(self, **params):
        self._record("ListCodeInterpreterSessions", params)
        items = [{"codeInterpreterIdentifier": INTERPRETER, "sessionId": session, "name": data["name"],
                  "status": data["status"], "createdAt": data["createdAt"], "lastUpdatedAt": data["createdAt"]}
                 for session, data in self.sessions.items() if data["status"] == params.get("status", data["status"])]
        start = int(params.get("nextToken") or 0)
        size = params.get("maxResults", 10)
        page = {"items": items[start:start + size]}
        if start + size < len(items):
            page["nextToken"] = str(start + size)
        return page

    def stop_code_interpreter_session(self, **params):
        self._record("StopCodeInterpreterSession", params)
        self.sessions[params["sessionId"]]["status"] = "TERMINATED"
        return {"sessionId": params["sessionId"]}

    def invoke_code_interpreter(self, **params):
        self._record("InvokeCodeInterpreter", params)
        if self.sessions[params["sessionId"]]["status"] != "READY":
            raise ClientError({"Error": {"Code": "ResourceNotFoundException", "Message": "session"}},
                              "InvokeCodeInterpreter")
        arguments = params["arguments"]
        handler = getattr(self, f"_{params['name']}")
        return {"sessionId": params["sessionId"], "stream": iter([{"result": handler(arguments)}])}

    # --- Tool trong session ---

    @staticmethod
    def _text(text: str) -> list[dict]:
        return [{"type": "text", "text": text}]

    @staticmethod
    def _local_command(command: str) -> str:
        """AgentCore có `python3`; máy test Windows dùng interpreter của venv hiện tại."""
        executable = sys.executable.replace("\\", "/")
        return command.replace("python3 ", f"'{executable}' ")

    def _executeCommand(self, arguments):
        proc = subprocess.run(["sh", "-c", self._local_command(arguments["command"])],
                              capture_output=True, text=True, timeout=60)
        return {"content": self._text(proc.stdout), "isError": proc.returncode != 0,
                "structuredContent": {"stdout": proc.stdout, "stderr": proc.stderr, "exitCode": proc.returncode}}

    def _writeFiles(self, arguments):
        from pathlib import Path

        for item in arguments["content"]:
            target = Path(item["path"])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(item["blob"] if "blob" in item else item["text"].encode("utf-8"))
        return {"content": self._text(f"wrote {len(arguments['content'])} file(s)")}

    def _readFiles(self, arguments):
        from pathlib import Path

        blocks = []
        for path in arguments["paths"]:
            data = Path(path).read_bytes()
            resource = ({"type": "text", "uri": f"file://{path}", "text": data.decode("utf-8", "replace")}
                        if self.text_reads else {"type": "blob", "uri": f"file://{path}", "blob": data})
            blocks.append({"type": "resource", "resource": resource})
        return {"content": blocks}

    def _startCommandExecution(self, arguments):
        task = f"task{next(_ids)}"
        self.tasks[task] = subprocess.Popen(["sh", "-c", self._local_command(arguments["command"])])
        return {"content": self._text(task), "structuredContent": {"taskId": task, "taskStatus": "submitted"}}

    def _getTask(self, arguments):
        proc = self.tasks[arguments["taskId"]]
        code = proc.poll()
        status = "working" if code is None else ("completed" if code == 0 else "failed")
        return {"content": self._text(status), "structuredContent": {"taskId": arguments["taskId"],
                                                                      "taskStatus": status}}

    def _stopTask(self, arguments):
        proc = self.tasks[arguments["taskId"]]
        proc.kill()
        proc.wait()
        return {"content": self._text("canceled"), "structuredContent": {"taskId": arguments["taskId"],
                                                                          "taskStatus": "canceled"}}


def make_backend(tmp_path, client, **kwargs) -> AgentCoreExecBackend:
    options = {"exec_timeout_seconds": 20, "max_output_chars": 1000, "session_timeout_seconds": 3600}
    options.update(kwargs)
    return AgentCoreExecBackend(client=client, interpreter_id=INTERPRETER, workdir=str(tmp_path / "work"), **options)


def run_file(name: str, content: bytes, *, file_id: str = "rf_1") -> RunFile:
    return RunFile(file_id=file_id, run_id="run_child", name=name, mime_type="text/csv", size_bytes=len(content),
                   digest=hashlib.sha256(content).hexdigest(), origin_source_id="file:x")


CSV = "kênh,chi_phí\nmeta,120\ntiktok,80\n".encode()
CODE = """
import csv
rows = list(csv.DictReader(open('chi-phi.csv', encoding='utf-8')))
total = sum(int(row['chi_phí']) for row in rows)
open('tong.txt', 'w').write(str(total))
print('tổng', total)
"""


def test_runs_code_on_run_files_and_harvests_only_new_files(tmp_path):
    client = FakeAgentCore()
    backend = make_backend(tmp_path, client)
    name, created = backend.prepare_container("run_root")
    assert (name, created) == (f"{CONTAINER_PREFIX}run_root", True)
    session = next(iter(client.sessions.values()))
    assert session["name"] == name and session["timeout"] == 3600
    synced = backend.sync_files("run_root", [run_file("chi phí.csv", CSV)], lambda file_id: CSV)
    assert synced == {"rf_1": "chi-phi.csv"}
    execution = backend.exec("run_root", "call_1", CODE, container=name)
    assert (execution.status, execution.exit_code, execution.container_id) == ("completed", 0, name)
    assert execution.output_text().strip() == "tổng 200"
    produced = backend.harvest("run_root", skip_digests={run_file("x", CSV).digest}, known=set(), max_bytes=10_000,
                               limit=10)
    assert [(item.name, item.content) for item in produced] == [("tong.txt", b"200")]
    assert produced[0].remote_id == f"tong.txt:{hashlib.sha256(b'200').hexdigest()[:16]}"
    # Lần sau: session dùng lại, file đầu vào cùng digest không ghi lại, file đã harvest bỏ qua.
    writes = client.calls.count("writeFiles")
    assert backend.prepare_container("run_root") == (name, False)
    backend.sync_files("run_root", [run_file("chi phí.csv", CSV)], lambda file_id: CSV)
    assert client.calls.count("writeFiles") == writes
    assert backend.harvest("run_root", skip_digests=set(), known={produced[0].remote_id}, max_bytes=10_000,
                           limit=10) == []
    assert client.calls.count("StartCodeInterpreterSession") == 1


def test_another_worker_finds_the_session_by_name(tmp_path):
    client = FakeAgentCore()
    for index in range(12):  # trang đầu của ListCodeInterpreterSessions không có session cần tìm
        client.start_code_interpreter_session(codeInterpreterIdentifier=INTERPRETER, name=f"other-{index}",
                                              sessionTimeoutSeconds=60)
    make_backend(tmp_path, client).prepare_container("run_root")
    other = make_backend(tmp_path, client)
    assert other.prepare_container("run_root") == (f"{CONTAINER_PREFIX}run_root", False)
    assert client.calls.count("StartCodeInterpreterSession") == 13


def test_failed_code_reports_exit_code_and_stderr(tmp_path):
    backend = make_backend(tmp_path, FakeAgentCore())
    execution = backend.exec("run_root", "call_err", "print('trước lỗi')\nraise ValueError('dữ liệu sai')\n")
    assert (execution.status, execution.exit_code) == ("failed", 1)
    assert "trước lỗi" in execution.output_text() and "ValueError: dữ liệu sai" in execution.output_text()


def test_output_is_capped(tmp_path):
    backend = make_backend(tmp_path, FakeAgentCore(), max_output_chars=50)
    execution = backend.exec("run_root", "call_big", "print('x' * 5000)")
    assert execution.output_text().endswith("[output cắt còn 50 ký tự]")
    assert len(execution.output_text()) < 120


def test_code_over_the_time_limit_is_stopped(tmp_path):
    client = FakeAgentCore()
    backend = make_backend(tmp_path, client, exec_timeout_seconds=1)
    started = time.monotonic()
    execution = backend.exec("run_root", "call_slow", "import time\ntime.sleep(30)\n")
    assert execution.status == "timeout" and "vượt 1s" in execution.output_text()
    assert time.monotonic() - started < 10
    assert "stopTask" in client.calls


def test_binary_files_survive_a_text_read(tmp_path):
    """`readFiles` trả văn bản (byte lạ bị thay ký tự) → sha256 lệch → đọc lại qua base64, byte đúng."""
    backend = make_backend(tmp_path, FakeAgentCore(text_reads=True))
    backend.exec("run_root", "call_png", "open('anh.png', 'wb').write(bytes(range(256)))")
    produced = backend.harvest("run_root", skip_digests=set(), known=set(), max_bytes=10_000, limit=10)
    assert [(item.name, item.content) for item in produced] == [("anh.png", bytes(range(256)))]


def test_harvest_skips_exec_files_skills_large_files_and_respects_the_limit(tmp_path):
    from agents.snapshot import PinnedSkillFile

    backend = make_backend(tmp_path, FakeAgentCore())
    script = b"print('deck')\n"
    pinned = PinnedSkillFile(path="scripts/deck.py", sha256=hashlib.sha256(script).hexdigest(), size=len(script))
    assert backend.sync_skill_files("run_root", [("creating-pptx", pinned)], lambda digest: script) == [
        (tmp_path / "work/skills/creating-pptx/scripts/deck.py").as_posix()]
    backend.exec("run_root", "call_files", "import os\nos.makedirs('out', exist_ok=True)\n"
                 "open('out/a.csv','w').write('a')\nopen('b.csv','w').write('b')\nopen('big.bin','wb').write(b'0'*5000)")
    produced = backend.harvest("run_root", skip_digests=set(), known=set(), max_bytes=1000, limit=1)
    assert [item.name for item in produced] == ["b.csv"]
    everything = backend.harvest("run_root", skip_digests=set(), known=set(), max_bytes=1000, limit=10)
    assert [item.remote_id.split(":")[0] for item in everything] == ["b.csv", "out/a.csv"]


def test_expired_session_is_replaced_and_files_written_again(tmp_path):
    client = FakeAgentCore()
    backend = make_backend(tmp_path, client)
    backend.prepare_container("run_root")
    backend.sync_files("run_root", [run_file("chi-phi.csv", CSV)], lambda file_id: CSV)
    for data in client.sessions.values():
        data["status"] = "TERMINATED"  # AWS hết thời gian sống của session
    backend._checked.clear()  # lần kiểm READY gần nhất đã quá cũ
    assert backend.prepare_container("run_root") == (f"{CONTAINER_PREFIX}run_root", True)
    writes = client.calls.count("writeFiles")
    backend.sync_files("run_root", [run_file("chi-phi.csv", CSV)], lambda file_id: CSV)
    assert client.calls.count("writeFiles") == writes + 1


def test_cleanup_stops_every_ready_session_with_the_tree_name(tmp_path):
    client = FakeAgentCore()
    first, second = make_backend(tmp_path, client), make_backend(tmp_path, client)
    first.prepare_container("run_root")
    # Hai worker mở session cùng lúc (AWS cho trùng tên): dọn phải dừng cả hai.
    client.start_code_interpreter_session(codeInterpreterIdentifier=INTERPRETER, name=f"{CONTAINER_PREFIX}run_root",
                                          sessionTimeoutSeconds=60)
    assert second.cleanup_containers([f"{CONTAINER_PREFIX}run_root"]) == []
    assert {data["status"] for data in client.sessions.values()} == {"TERMINATED"}
    assert second.sandbox_roots() == set() and second.remove_roots(["run_root"]) == []


def test_aws_errors_become_structured_unavailable_without_details(tmp_path):
    backend = make_backend(tmp_path, FakeAgentCore(deny="StartCodeInterpreterSession"))
    with pytest.raises(SandboxUnavailable) as caught:
        backend.prepare_container("run_root")
    assert "AccessDeniedException" in str(caught.value) and "123456789012" not in str(caught.value)


def test_runtime_runs_through_agentcore_and_records_the_execution(tmp_path):
    from tests.unit.test_sandbox_exec import FakeStore

    store = FakeStore([run_file("data.csv", b"data")])
    runtime = SandboxExecRuntime(make_backend(tmp_path, FakeAgentCore()), store, permits=lambda scope, source: True,
                                 max_file_bytes=1000)
    result = runtime.run("print(open('data.csv').read())\nopen('ket-qua.txt','w').write('xong')", run_id="run_child",
                         agent_id="agent_a", scope_ref="scope", call_id="call1")
    assert result.status == "ok"
    assert store.containers == [("run_child", f"{CONTAINER_PREFIX}run_root", "agentcore", None)]
    assert store.touched == [f"{CONTAINER_PREFIX}run_root"]
    assert [item.name for item in store.saved] == ["ket-qua.txt"]
    assert store.executions[0]["backend"] == "agentcore"


def test_unavailable_agentcore_is_a_tool_error_not_a_crash(tmp_path):
    from tests.unit.test_sandbox_exec import FakeStore

    runtime = SandboxExecRuntime(make_backend(tmp_path, FakeAgentCore(deny="StartCodeInterpreterSession")),
                                 FakeStore([]), permits=lambda scope, source: True, max_file_bytes=1000)
    result = runtime.run("print(1)", run_id="run_child", agent_id="agent_a", scope_ref="scope", call_id="call1")
    assert result.status == "error" and result.error.code == "unavailable"


# --- Cấu hình ---


def test_agentcore_settings_require_interpreter_and_region(monkeypatch):
    monkeypatch.setenv("CAI_SANDBOX_BACKEND", AGENTCORE)
    for name in ("CAI_SANDBOX_AGENTCORE_INTERPRETER_ID", "CAI_SANDBOX_AGENTCORE_REGION", "AWS_REGION",
                 "AWS_DEFAULT_REGION", "CAI_SANDBOX_AGENTCORE_SESSION_TIMEOUT_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ConfigurationError, match="INTERPRETER_ID"):
        sandbox_settings()
    monkeypatch.setenv("CAI_SANDBOX_AGENTCORE_INTERPRETER_ID", INTERPRETER)
    with pytest.raises(ConfigurationError, match="REGION"):
        sandbox_settings()
    monkeypatch.setenv("AWS_REGION", "ap-southeast-1")
    settings = sandbox_settings()
    assert settings.exec_mode and settings.enabled
    assert (settings.agentcore_interpreter_id, settings.agentcore_region,
            settings.agentcore_session_timeout_seconds) == (INTERPRETER, "ap-southeast-1", 3600)
    monkeypatch.setenv("CAI_SANDBOX_AGENTCORE_SESSION_TIMEOUT_SECONDS", "60")
    with pytest.raises(ConfigurationError, match="SESSION_TIMEOUT"):
        sandbox_settings()  # ngắn hơn trần thời gian một lần chạy (120 giây)
    monkeypatch.setenv("CAI_SANDBOX_AGENTCORE_SESSION_TIMEOUT_SECONDS", "30000")
    with pytest.raises(ConfigurationError, match="28800"):
        sandbox_settings()

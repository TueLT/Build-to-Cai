"""Backend `docker` của `sandbox_run` (Spec 031 §2): container không mạng, trần cứng, audit/file theo Spec 024.

Chạy bằng runner giả (không cần daemon Docker); kịch bản hạ tầng thật là test integration (`tests/integration`,
skip khi không có Docker).
"""

import hashlib
import subprocess
from pathlib import Path

import pytest

from harness.runtime.sandbox import RunFile, SandboxHandle
from harness.runtime.sandbox.config import TMPFS_TMP_BYTES
from harness.runtime.sandbox.docker_backend import (
    CONTAINER_PREFIX, DockerExecBackend, SandboxUnavailable, safe_name,
)
from harness.runtime.sandbox.exec_runtime import SandboxExecRuntime


class FakeRunner:
    """`docker` CLI giả: kịch bản theo lệnh (ps/run/exec/rm) và kết quả cài sẵn."""

    def __init__(self, *, exec_stdout: bytes = b"", exec_stderr: bytes = b"", exec_returncode: int = 0,
                 fail_run_stderr: bytes = b"", exec_timeout: bool = False) -> None:
        self.calls: list[list[str]] = []
        self._exec = (exec_stdout, exec_stderr, exec_returncode)
        self._fail_run = fail_run_stderr
        self._exec_timeout = exec_timeout

    def __call__(self, args: list[str], *, timeout: int | None = None) -> subprocess.CompletedProcess:
        self.calls.append(list(args))
        if args[0] == "exec":
            if self._exec_timeout:
                raise subprocess.TimeoutExpired(cmd="docker exec", timeout=timeout)
            return subprocess.CompletedProcess(args, self._exec[2], self._exec[0], self._exec[1])
        if args[0] == "ps":
            return subprocess.CompletedProcess(args, 0, b"", b"")
        if args[0] == "run" and self._fail_run:
            return subprocess.CompletedProcess(args, 1, b"", self._fail_run)
        return subprocess.CompletedProcess(args, 0, b"container-id\n", b"")

    def ran(self, *prefix: str) -> bool:
        return any(args[:len(prefix)] == list(prefix) for args in self.calls)


def make_backend(tmp_path: Path, runner: FakeRunner, **kwargs) -> DockerExecBackend:
    return DockerExecBackend(image="cai-sandbox-python:latest", workspace_root=str(tmp_path / "ws"), cpu=1.0,
                             memory_mb=1024, exec_timeout_seconds=120, max_output_chars=1000, runner=runner,
                             user="10001:10001", **kwargs)


def run_file(name: str, content: bytes, *, file_id: str = "rf_1", source: str = "file:x") -> RunFile:
    return RunFile(file_id=file_id, run_id="run_child", name=name, mime_type="text/plain",
                   size_bytes=len(content), digest=hashlib.sha256(content).hexdigest(), origin_source_id=source)


# --- Container & isolation ---


def test_container_created_without_network_readonly_with_limits(tmp_path):
    runner = FakeRunner()
    backend = make_backend(tmp_path, runner)
    container = backend.ensure_container("run_root")
    assert container.startswith(CONTAINER_PREFIX)
    run_args = next(args for args in runner.calls if args[0] == "run")
    assert run_args[run_args.index("--network") + 1] == "none"
    assert "--read-only" in run_args
    assert run_args[run_args.index("--memory") + 1] == "1024m"
    assert run_args[run_args.index("--pids-limit") + 1] == "128"
    assert run_args[run_args.index("--user") + 1] == "10001:10001"
    assert f"size={TMPFS_TMP_BYTES}" in run_args[run_args.index("--tmpfs") + 1]
    assert "/work" in run_args[run_args.index("-v") + 1]


def test_container_reused_when_running(tmp_path):
    runner = FakeRunner()
    backend = make_backend(tmp_path, runner)
    ws = str((tmp_path / "ws" / "run_root").resolve())
    skills = str((tmp_path / "ws" / ".skills" / "run_root").resolve())

    def state_running(args, *, timeout=None):
        runner.calls.append(list(args))
        if args[0] == "ps":
            return subprocess.CompletedProcess(args, 0, b"running\n", b"")
        if args[:2] == ["container", "inspect"]:
            # Spec 063 §3: label `cai.skills` (thư mục skill mount chỉ đọc) cũng phải khớp.
            value = skills if "cai.skills" in args[3] else ws
            return subprocess.CompletedProcess(args, 0, value.encode() + b"\n", b"")
        return subprocess.CompletedProcess(args, 0, b"", b"")

    backend._run = state_running
    assert backend.ensure_container("run_root") == f"{CONTAINER_PREFIX}run_root"
    assert not runner.ran("run")


def test_skill_files_mounted_read_only_and_synced(tmp_path):
    """Spec 063 §3 (C1): scripts/assets của skill nằm ngoài run files area, mount chỉ đọc ở /work/skills."""
    import hashlib

    from agents.snapshot import PinnedSkillFile

    runner = FakeRunner()
    backend = make_backend(tmp_path, runner)
    backend.ensure_container("run_root")
    run_args = next(args for args in runner.calls if args[0] == "run")
    mounts = [run_args[i + 1] for i, item in enumerate(run_args) if item == "-v"]
    assert any(mount.endswith(":/work/skills:ro") for mount in mounts)
    content = b"print('deck')\n"
    item = PinnedSkillFile(path="scripts/deck.py", sha256=hashlib.sha256(content).hexdigest(), size=len(content))
    written = backend.sync_skill_files("run_root", [("creating-pptx", item)], lambda digest: content)
    assert written == ["/work/skills/creating-pptx/scripts/deck.py"]
    assert (tmp_path / "ws" / ".skills" / "run_root" / "creating-pptx" / "scripts" / "deck.py").read_bytes() == content
    # Không nằm trong run files area → không bị harvest thành file của run.
    assert not backend.harvest("run_root", skip_digests=set(), known=set(), max_bytes=10_000, limit=10)


def test_container_recreated_when_workspace_changed(tmp_path):
    runner = FakeRunner()
    backend = make_backend(tmp_path, runner)

    def stale_workspace(args, *, timeout=None):
        runner.calls.append(list(args))
        if args[0] == "ps":
            return subprocess.CompletedProcess(args, 0, b"running\n", b"")
        if args[:2] == ["container", "inspect"]:
            return subprocess.CompletedProcess(args, 0, b"/tmp/da-xoa/run_root\n", b"")
        return subprocess.CompletedProcess(args, 0, b"", b"")

    backend._run = stale_workspace
    assert backend.ensure_container("run_root") == f"{CONTAINER_PREFIX}run_root"
    assert runner.ran("rm", "-f", f"{CONTAINER_PREFIX}run_root")
    assert runner.ran("run")


def test_missing_image_points_to_build_command(tmp_path):
    runner = FakeRunner(fail_run_stderr=b"Unable to find image 'cai-sandbox-python:latest' locally")
    backend = make_backend(tmp_path, runner)
    with pytest.raises(SandboxUnavailable, match="sandbox:build"):
        backend.ensure_container("run_root")


def test_daemon_down_is_structured_error(tmp_path):
    runner = FakeRunner(fail_run_stderr=b"Cannot connect to the Docker daemon at unix:///var/run/docker.sock")
    backend = make_backend(tmp_path, runner)
    with pytest.raises(SandboxUnavailable, match="daemon"):
        backend.ensure_container("run_root")


# --- exec ---


def test_exec_runs_python_and_returns_output(tmp_path):
    runner = FakeRunner(exec_stdout=b"3\n")
    backend = make_backend(tmp_path, runner)
    execution = backend.exec("run_root", "call1", "print(1+2)")
    assert execution.status == "completed"
    assert execution.output_text().strip() == "3"
    exec_args = runner.calls[-1]
    assert exec_args[:2] == ["exec", "-w"]
    assert exec_args[-2:] == ["python3", f"/work/.cai-exec/call1.py"]
    assert (tmp_path / "ws" / "run_root" / ".cai-exec" / "call1.py").read_text() == "print(1+2)"


def test_exec_timeout_kills_container_and_reports(tmp_path):
    runner = FakeRunner(exec_timeout=True)
    backend = make_backend(tmp_path, runner)
    execution = backend.exec("run_root", "call1", "while True: pass")
    assert execution.status == "timeout"
    assert runner.ran("rm", "-f", f"{CONTAINER_PREFIX}run_root")


def test_exec_output_truncated_to_cap(tmp_path):
    runner = FakeRunner(exec_stdout=b"x" * 5000)
    backend = make_backend(tmp_path, runner)
    execution = backend.exec("run_root", "call1", "print('x' * 5000)")
    assert len(execution.output_text()) <= 1000 + 60  # trần + dòng ghi chú cắt
    assert "cắt" in execution.output_text()


def test_exec_failed_returncode_is_failed_status(tmp_path):
    runner = FakeRunner(exec_stderr=b"ZeroDivisionError", exec_returncode=1)
    backend = make_backend(tmp_path, runner)
    assert backend.exec("run_root", "call1", "1/0").status == "failed"


# --- workspace ---


def test_sync_files_idempotent_and_renames_collision(tmp_path):
    runner = FakeRunner()
    backend = make_backend(tmp_path, runner)
    first = run_file("báo cáo.csv", b"a,b\n1,2\n", file_id="rf_1")
    second = run_file("báo cáo.csv", b"x\n", file_id="rf_2")  # cùng tên sau khi bỏ dấu → thêm hậu tố digest
    synced = backend.sync_files("run_root", [first, second],
                                lambda file_id: b"a,b\n1,2\n" if file_id == "rf_1" else b"x\n")
    ws = tmp_path / "ws" / "run_root"
    assert synced == {"rf_1": "bao-cao.csv", "rf_2": f"bao-cao-{hashlib.sha256(b'x\n').hexdigest()[:8]}.csv"}
    assert (ws / "bao-cao.csv").read_bytes() == b"a,b\n1,2\n"
    # Cùng digest → không ghi lại (idempotent theo digest).
    backend.sync_files("run_root", [first], lambda file_id: b"a,b\n1,2\n")
    suffix = hashlib.sha256(b"x\n").hexdigest()[:8]
    assert sorted(p.name for p in ws.iterdir()) == [f"bao-cao-{suffix}.csv", "bao-cao.csv"]


def test_harvest_skips_inputs_exec_dir_known_and_over_size(tmp_path):
    runner = FakeRunner()
    backend = make_backend(tmp_path, runner)
    ws = backend.workspace("run_root")
    (ws / "input.csv").write_bytes(b"a\n1\n")
    (ws / ".cai-exec").mkdir()
    (ws / ".cai-exec" / "c.py").write_text("print(1)")
    (ws / "big.bin").write_bytes(b"z" * 9999)
    (ws / "known.txt").write_bytes(b"known")
    (ws / "new.txt").write_bytes(b"new")
    produced = backend.harvest("run_root", skip_digests={hashlib.sha256(b"a\n1\n").hexdigest()},
                               known={f"known.txt:{hashlib.sha256(b'known').hexdigest()[:16]}"},
                               max_bytes=100, limit=10)
    names = sorted(item.name for item in produced)
    assert names == ["new.txt"]  # input bỏ theo digest, .cai-exec bỏ, big.bin quá trần, known.txt đã biết
    assert produced[0].remote_id == f"new.txt:{hashlib.sha256(b'new').hexdigest()[:16]}"


def test_harvest_picks_up_changed_input_content(tmp_path):
    runner = FakeRunner()
    backend = make_backend(tmp_path, runner)
    ws = backend.workspace("run_root")
    (ws / "input.csv").write_bytes(b"a\n1\n")
    (ws / "input.csv").write_bytes(b"a\n2\n")  # code ghi đè file đầu vào
    produced = backend.harvest("run_root", skip_digests={hashlib.sha256(b"a\n1\n").hexdigest()}, known=set(),
                               max_bytes=100, limit=10)
    assert [item.name for item in produced] == ["input.csv"]


def test_cleanup_removes_container_and_workspace(tmp_path):
    runner = FakeRunner()
    backend = make_backend(tmp_path, runner)
    ws = backend.workspace("run_root")
    (ws / "f.txt").write_text("x")
    failures = backend.cleanup_containers([f"{CONTAINER_PREFIX}run_root"])
    assert failures == []
    assert not ws.exists()
    assert runner.ran("rm", "-f", f"{CONTAINER_PREFIX}run_root")


def test_stop_containers_keeps_workspace(tmp_path):
    """Idle TTL (Spec 031 §2): hủy container của cây run chưa kết thúc nhưng GIỮ run files area — lần chạy sau tạo lại
    container (khác `cleanup_containers` chỉ dùng khi cây đã kết thúc)."""
    runner = FakeRunner()
    backend = make_backend(tmp_path, runner)
    ws = backend.workspace("run_root")
    (ws / "f.txt").write_text("x")
    assert backend.stop_containers([f"{CONTAINER_PREFIX}run_root"]) == []
    assert runner.ran("rm", "-f", f"{CONTAINER_PREFIX}run_root")
    assert ws.exists() and (ws / "f.txt").read_text() == "x"


def test_safe_name_blocks_traversal():
    assert safe_name("../../etc/passwd") == "etc-passwd"
    assert safe_name("báo cáo.xlsx") == "bao-cao.xlsx"


# --- SandboxExecRuntime ---


class FakeStore:
    """`SandboxStore` tối giản: file cài sẵn, container nhớ trong bộ nhớ, đếm lần gọi để test audit."""

    def __init__(self, files, *, budget=10, tree_digests=(), known=()) -> None:
        self._files = list(files)
        self._budget = budget
        self._tree_digests = set(tree_digests)
        self._known = set(known)
        self.saved: list = []
        self.executions: list = []
        self.containers: list = []
        self.touched: list[str] = []

    def root_run_id(self, run_id):
        return "run_root"

    def visible_files(self, run_id):
        return list(self._files)

    def file_content(self, file_id):
        return b"data"

    def active_container(self, run_id):
        return None

    def save_container(self, *, run_id, handle, backend, replaced=None):
        self.containers.append((run_id, handle.container_id, backend, replaced))

    def touch_container(self, container_id):
        self.touched.append(container_id)

    def known_produced(self, run_id):
        return set(self._known)

    def tree_digests(self, run_id):
        return set(self._tree_digests)

    def produced_budget(self, run_id):
        return self._budget

    def save_produced(self, *, run_id, agent_id, call_id, container_id, produced):
        self.saved.append(produced)
        return run_file(produced.name, produced.content, file_id=f"rf_{len(self.saved) + 10}")

    def record_execution(self, **kwargs):
        self.executions.append(kwargs)


def make_runtime(tmp_path, store, runner, *, permits=lambda scope, source: True, trace=None):
    backend = make_backend(tmp_path, runner)
    return SandboxExecRuntime(backend, store, permits=permits, max_file_bytes=1000, trace=trace)


def test_runtime_runs_and_records_audit_with_produced_files(tmp_path):
    runner = FakeRunner(exec_stdout=b"ok")
    file = run_file("data.csv", b"data")  # digest khớp `file_content` của store (b"data")
    store = FakeStore([file])
    runtime = make_runtime(tmp_path, store, runner)
    result = runtime.run("print('ok')", run_id="run_child", agent_id="agent_a", scope_ref="scope", call_id="call1")
    assert result.status == "ok"
    assert result.evidence[0].source_ref.source_id == "sandbox:call1"
    # File của run vào workspace, audit ghi một lần, file đầu vào không bị harvest lại.
    assert (tmp_path / "ws" / "run_root" / "data.csv").read_bytes() == b"data"
    assert len(store.executions) == 1
    assert store.executions[0]["backend"] == "docker"
    assert [item.name for item in store.saved] == []
    assert store.containers and store.containers[0][2] == "docker"


def test_runtime_filters_files_without_source_read(tmp_path):
    runner = FakeRunner(exec_stdout=b"ok")
    allowed = run_file("ok.csv", b"data", file_id="rf_ok", source="file:ok")
    denied = run_file("secret.csv", b"s\n", file_id="rf_no", source="file:no")
    store = FakeStore([allowed, denied])
    runtime = make_runtime(tmp_path, store, runner, permits=lambda scope, source: source == "file:ok")
    runtime.run("print('ok')", run_id="run_child", agent_id="agent_a", scope_ref="scope", call_id="call1")
    assert not (tmp_path / "ws" / "run_root" / "secret.csv").exists()
    assert [item.name for item in store.executions[0]["files"]] == ["ok.csv"]


def test_runtime_budget_zero_blocks_harvest(tmp_path):
    runner = FakeRunner(exec_stdout=b"open('out.txt','w').write('x')")
    store = FakeStore([], budget=0)
    runtime = make_runtime(tmp_path, store, runner)
    # Giả lập code đã ghi file trước khi harvest (exec giả không ghi thật): đặt file lạ vào workspace.
    runtime.run("open('out.txt','w').write('x')", run_id="run_child", agent_id="agent_a", scope_ref="scope",
                call_id="call1")
    (tmp_path / "ws" / "run_root" / "out.txt").write_text("x")
    assert store.saved == []


def test_runtime_touches_container_each_run_for_idle_ttl(tmp_path):
    """Idle TTL (Spec 031 §2): mỗi lần gọi bump mốc lần dùng cuối của container (cả khi container được dùng lại) để job
    dọn không hủy nhầm container đang được dùng; container hủy do idle được tạo lại ở lần chạy sau."""
    runner = FakeRunner(exec_stdout=b"ok")
    store = FakeStore([])
    runtime = make_runtime(tmp_path, store, runner)
    runtime.run("print(1)", run_id="run_child", agent_id="agent_a", scope_ref="scope", call_id="call1")
    runtime.run("print(2)", run_id="run_child", agent_id="agent_a", scope_ref="scope", call_id="call2")
    assert store.touched == [f"{CONTAINER_PREFIX}run_root"] * 2
    assert store.executions[0]["backend"] == "docker"


def test_runtime_daemon_down_is_structured_tool_error(tmp_path):
    runner = FakeRunner(fail_run_stderr=b"Cannot connect to the Docker daemon")
    store = FakeStore([])
    runtime = make_runtime(tmp_path, store, runner)
    result = runtime.run("print(1)", run_id="run_child", agent_id="agent_a", scope_ref="scope", call_id="call1")
    assert result.status == "error"
    assert result.error.code == "unavailable"
    assert "sandbox" in result.error.message
    assert store.executions == []  # không có lần chạy nào thiếu audit


def test_runtime_harvests_new_file_into_run_files(tmp_path):
    runner = FakeRunner(exec_stdout=b"")
    store = FakeStore([], budget=10)
    runtime = make_runtime(tmp_path, store, runner)

    original_exec = runtime._backend.exec

    def exec_with_output(root_run_id, call_id, code, **kwargs):
        (tmp_path / "ws" / root_run_id / "result.csv").write_bytes(b"s\n1\n")
        return original_exec(root_run_id, call_id, code, **kwargs)

    runtime._backend.exec = exec_with_output
    result = runtime.run("import pandas", run_id="run_child", agent_id="agent_a", scope_ref="scope", call_id="call1")
    assert result.status == "ok"
    assert [item.name for item in store.saved] == ["result.csv"]
    assert store.executions[0]["produced"]


def test_runtime_never_harvests_files_of_other_runs_in_tree(tmp_path):
    """Q14 (08/10/2026): `/work` dùng chung cho cả cây run — file đầu vào đã materialize cho run khác và file run khác đã
    tạo không thành file mới của run này; chỉ file code của lần chạy này tạo ra mới được lưu."""
    runner = FakeRunner(exec_stdout=b"")
    sibling_input = b"input of sibling"
    sibling_output = b"made by sibling"
    store = FakeStore([], budget=10, tree_digests={hashlib.sha256(sibling_input).hexdigest()},
                      known={f"sibling-out.csv:{hashlib.sha256(sibling_output).hexdigest()[:16]}"})
    runtime = make_runtime(tmp_path, store, runner)
    ws = tmp_path / "ws" / "run_root"
    ws.mkdir(parents=True)
    (ws / "sibling-input.csv").write_bytes(sibling_input)  # run anh em đã materialize (không thuộc file của run này)
    (ws / "sibling-out.csv").write_bytes(sibling_output)  # run anh em đã harvest (container_file_id đã biết)
    original_exec = runtime._backend.exec

    def exec_with_output(root_run_id, call_id, code, **kwargs):
        (ws / "mine.csv").write_bytes(b"mine")
        return original_exec(root_run_id, call_id, code, **kwargs)

    runtime._backend.exec = exec_with_output
    runtime.run("print(1)", run_id="run_child", agent_id="agent_a", scope_ref="scope", call_id="call1")
    assert [item.name for item in store.saved] == ["mine.csv"]


def test_runtime_traces_prepare_with_container_created(tmp_path):
    """Q12: span `sandbox:prepare` (thời gian chuẩn bị, số file, container mới hay dùng lại) như backend hosted."""
    steps: list = []
    runner = FakeRunner(exec_stdout=b"ok")
    store = FakeStore([run_file("data.csv", b"data")])
    runtime = make_runtime(tmp_path, store, runner, trace=lambda name, inputs, outputs, **extra: steps.append(
        (name, dict(inputs), dict(outputs))))
    runtime.run("print(1)", run_id="run_child", agent_id="agent_a", scope_ref="scope", call_id="call1")
    name, inputs, outputs = steps[0]
    assert name == "sandbox:prepare" and inputs == {"run_id": "run_child", "agent_id": "agent_a"}
    assert outputs["container_created"] is True and outputs["files"] == 1 and outputs["duration_ms"] >= 0
    assert outputs["backend"] == "docker"


def test_runtime_traces_exec_and_harvest_without_rechecking_the_container(tmp_path):
    """Spec 038: `sandbox:exec` (trạng thái, exit code, thời gian) và `sandbox:harvest` (số file, byte); container vừa
    chuẩn bị không bị kiểm lại (`docker ps` một lần mỗi lần chạy)."""
    steps: list = []
    runner = FakeRunner(exec_stderr=b"Traceback", exec_returncode=1)
    store = FakeStore([], budget=10)
    runtime = make_runtime(tmp_path, store, runner, trace=lambda name, inputs, outputs, **extra: steps.append(
        (name, dict(outputs), extra)))
    original_exec = runtime._backend.exec

    def exec_with_output(root_run_id, call_id, code, **kwargs):
        (tmp_path / "ws" / root_run_id / "out.csv").write_bytes(b"a\n")
        return original_exec(root_run_id, call_id, code, **kwargs)

    runtime._backend.exec = exec_with_output
    runtime.run("1/0", run_id="run_child", agent_id="agent_a", scope_ref="scope", call_id="call1")
    assert [name for name, _, _ in steps] == ["sandbox:prepare", "sandbox:exec", "sandbox:harvest"]
    _, executed, extra = steps[1]
    assert executed["status"] == "failed" and executed["exit_code"] == 1 and executed["duration_ms"] >= 0
    assert extra["error"] == "sandbox status failed" and "started_at" in extra
    assert steps[2][1]["files"] == 1 and steps[2][1]["bytes"] == 2
    assert sum(1 for args in runner.calls if args[0] == "ps") == 1


def test_docker_ps_failure_reports_returncode_even_with_empty_stderr(tmp_path):
    """Worker chạy lâu từng gặp `docker ps` lỗi với stderr rỗng: lỗi phải mang returncode để chẩn đoán được."""
    runner = FakeRunner()
    backend = make_backend(tmp_path, runner)

    def ps_fails(args, *, timeout=None):
        runner.calls.append(list(args))
        return subprocess.CompletedProcess(args, 125 if args[0] == "ps" else 0, b"", b"")

    backend._run = ps_fails
    with pytest.raises(SandboxUnavailable, match=r"docker ps lỗi \(returncode 125\): stderr rỗng"):
        backend.ensure_container("run_root")
    result = SandboxExecRuntime(backend, FakeStore([]), permits=lambda scope, source: True, max_file_bytes=10).run(
        "print(1)", run_id="run_child", agent_id="agent_a", scope_ref="scope", call_id="call1")
    assert result.status == "error" and "returncode 125" in result.error.message

"""Backend `docker` của `sandbox_run` trên daemon thật (Spec 031 §2, acceptance 1 và 3 của Spec 031 phần sandbox).

Không cần PostgreSQL: `DockerExecBackend` + `SandboxExecRuntime` (store giả). Skip khi máy không có Docker daemon hoặc
chưa build image (`npm run sandbox:build`).

Bằng chứng guardrail: container không mạng (DNS/socket lỗi), rootfs read-only (ghi / bị chặn, /work và /tmp ghi được),
trần thời gian (timeout hủy container), hai cây run không thấy file của nhau, file sinh ra harvest thành file của run.
"""

import hashlib
import subprocess
import uuid

import pytest

from harness.runtime.sandbox.docker_backend import CONTAINER_PREFIX, DockerExecBackend
from harness.runtime.sandbox.exec_runtime import SandboxExecRuntime

IMAGE = "cai-sandbox-python:latest"
# Cây run test đã tạo trong phiên: fixture chỉ dọn container của chính test (không đụng sandbox của dev stack đang chạy).
CREATED: set[str] = set()


def fresh_id() -> str:
    """Run id độc nhất mỗi lần chạy test: không đụng container/workspace của phiên trước."""
    root = f"t{uuid.uuid4().hex[:12]}"
    CREATED.add(root)
    return root


def _docker_ok() -> bool:
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=30).returncode == 0  # noqa: S603, S607
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _image_present() -> bool:
    try:
        return subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True,  # noqa: S603, S607
                              timeout=30).returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(not _docker_ok() or not _image_present(),
                                reason=f"cần Docker daemon và image {IMAGE} (npm run sandbox:build)")


def make_backend(tmp_path, *, exec_timeout_seconds: int = 60) -> DockerExecBackend:
    return DockerExecBackend(image=IMAGE, workspace_root=str(tmp_path / "ws"), cpu=1.0, memory_mb=512,
                             exec_timeout_seconds=exec_timeout_seconds, max_output_chars=20_000,
                             user="10001:10001")


@pytest.fixture(autouse=True)
def _cleanup_sandbox_containers():
    """Dọn container sandbox của chính test (test tạo container ngoài DB nên job dọn của worker không thấy); chỉ theo
    tên `cai-sbx-<cây run test>` — không xóa container sandbox khác trên máy."""
    yield
    names = [f"{CONTAINER_PREFIX}{root}" for root in sorted(CREATED)]
    if names:
        subprocess.run(["docker", "rm", "-f", *names], capture_output=True, timeout=60)  # noqa: S603, S607
    CREATED.clear()


def run_file(name: str, content: bytes, *, file_id: str = "rf_1"):
    from harness.runtime.sandbox import RunFile

    return RunFile(file_id=file_id, run_id="run_child", name=name, mime_type="text/plain", size_bytes=len(content),
                   digest=hashlib.sha256(content).hexdigest(), origin_source_id="file:x")


class FakeStore:
    """`SandboxStore` tối giản cho runtime (file cài sẵn; container/audit nhớ trong bộ nhớ)."""

    def __init__(self, files=()) -> None:
        self._files = list(files)
        self.saved: list = []
        self.executions: list = []
        self.root = fresh_id()

    def root_run_id(self, run_id):
        return self.root

    def visible_files(self, run_id):
        return list(self._files)

    def file_content(self, file_id):
        return b"data"  # khớp digest của `run_file("vao.csv", b"data")`

    def active_container(self, run_id):
        return None

    def save_container(self, *, run_id, handle, backend, replaced=None):
        pass

    def touch_container(self, container_id):
        pass

    def known_produced(self, run_id):
        return set()

    def tree_digests(self, run_id):
        return set()

    def produced_budget(self, run_id):
        return 10

    def save_produced(self, *, run_id, agent_id, call_id, container_id, produced):
        self.saved.append(produced)
        return produced and run_file(produced.name, produced.content, file_id=f"rf_{len(self.saved) + 10}")

    def record_execution(self, **kwargs):
        self.executions.append(kwargs)


def test_code_runs_on_real_daemon(tmp_path):
    backend = make_backend(tmp_path)
    execution = backend.exec(fresh_id(), "call1", "import pandas as pd\nprint(pd.__version__.split('.')[0])")
    assert execution.status == "completed"
    assert execution.output_text().strip().isdigit()


def test_network_denied(tmp_path):
    backend = make_backend(tmp_path)
    code = ("import socket\n"
            "try:\n"
            "    socket.create_connection(('example.com', 443), timeout=5)\n"
            "    print('CONNECTED')\n"
            "except OSError as error:\n"
            "    print('BLOCKED', type(error).__name__)\n")
    execution = backend.exec(fresh_id(), "call_net", code)
    assert execution.status == "completed"  # code chạy xong — nhưng mạng bị chặn
    assert "CONNECTED" not in execution.output_text()
    assert "BLOCKED" in execution.output_text()


def test_rootfs_readonly_but_work_and_tmp_writable(tmp_path):
    backend = make_backend(tmp_path)
    root = fresh_id()
    code = ("import os\n"
            "results = []\n"
            "for path in ('/etc/nope.txt', '/work/out.txt', '/tmp/out.txt'):\n"
            "    try:\n"
            "        with open(path, 'w') as handle:\n"
            "            handle.write('x')\n"
            "        results.append(f'{path}=OK')\n"
            "    except OSError:  # rootfs read-only (Errno 30) hoặc PermissionError — đều là bị chặn\n"
            "        results.append(f'{path}=DENIED')\n"
            "print(';'.join(results))\n")
    execution = backend.exec(root, "call_fs", code)
    text = execution.output_text()
    assert "/etc/nope.txt=DENIED" in text
    assert "/work/out.txt=OK" in text
    assert "/tmp/out.txt=OK" in text
    assert (tmp_path / "ws" / root / "out.txt").exists()  # /work là workspace của cây run trên host


def test_timeout_kills_container(tmp_path):
    backend = make_backend(tmp_path, exec_timeout_seconds=3)
    root = fresh_id()
    execution = backend.exec(root, "call_slow", "import time; time.sleep(30)")
    assert execution.status == "timeout"
    # Container đã bị hủy: lần chạy sau tạo container mới (không treo tài nguyên).
    state = subprocess.run(["docker", "ps", "-a", "--filter", f"name=^{CONTAINER_PREFIX}{root}$",
                            "--format", "{{.State}}"], capture_output=True, timeout=30)  # noqa: S603, S607
    assert state.stdout.decode().split() != ["running"]


def test_two_run_trees_isolated(tmp_path):
    backend = make_backend(tmp_path)
    backend.sync_files(tree_a := fresh_id(), [run_file("riêng-a.txt", b"secret-a")], lambda file_id: b"secret-a")
    backend.sync_files(tree_b := fresh_id(), [run_file("riêng-b.txt", b"secret-b")], lambda file_id: b"secret-b")
    seen = backend.exec(tree_b, "call_b", "import os; print(sorted(os.listdir('/work')))")
    text = seen.output_text()
    assert "riêng-b.txt" not in text  # tên file bị fold ASCII ở workspace
    assert "rieng-b.txt" in text
    assert "rieng-a.txt" not in text  # cây A không lộ sang cây B


def test_runtime_harvests_produced_file_and_records_audit(tmp_path):
    backend = make_backend(tmp_path)
    store = FakeStore([run_file("vao.csv", b"data")])
    runtime = SandboxExecRuntime(backend, store, permits=lambda scope, source: True, max_file_bytes=1_000_000)
    code = ("data = open('/work/vao.csv').read()\n"
            "open('/work/ra.csv', 'w').write('x\\n' + data + '\\n')\n"
            "print('done')\n")
    result = runtime.run(code, run_id="run_child", agent_id="agent_a", scope_ref="scope", call_id="call1")
    assert result.status == "ok"
    assert result.evidence[0].source_ref.source_id == "sandbox:call1"
    assert [item.name for item in store.saved] == ["ra.csv"]
    assert len(store.executions) == 1 and store.executions[0]["backend"] == "docker"


def test_cleanup_removes_container_and_workspace(tmp_path):
    backend = make_backend(tmp_path)
    root = fresh_id()
    backend.ensure_container(root)
    ws = backend.workspace(root)
    assert backend.cleanup_containers([f"{CONTAINER_PREFIX}{root}"]) == []
    assert not ws.exists()

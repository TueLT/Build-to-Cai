"""Backend sandbox `docker` (Spec 031 §2): code chạy trong container trên cùng server, platform là bên chạy.

- Một sandbox container mỗi **cây run** (`cai-sbx-<root_run_id>`, Project Lead 08/10/2026 Q1 — mọi run trong cây dùng
  chung, rủi ro đọc chéo file giữa các agent của cùng một yêu cầu được chấp nhận cho PoC): `--network none`, rootfs
  read-only (chỉ `/work` ghi được qua volume và `/tmp` tmpfs), user non-root, trần CPU/RAM/PID. Container chết hoặc bị
  hủy (timeout) → tạo lại ở lần chạy sau; state trong container không phải bộ nhớ của run — file bền nằm trong platform
  (`run_files`, `conversation_files` — PostgreSQL).
- Run files area `<CAI_SANDBOX_WORKSPACE_DIR>/<root_run_id>` (mount vào `/work`): file của run được materialize vào gốc
  `/work` trước khi chạy (idempotent theo digest), file code sinh ra được quét sau khi chạy (trừ thư mục `.cai-exec` và
  mọi file đã thuộc cây run — Q14). Xóa cùng container khi run gốc kết thúc (Q12).
- Mỗi lần chạy: ghi code vào `.cai-exec/<call_id>.py` rồi `docker exec` python3. Quá thời gian → hủy container (giải
  phóng CPU/RAM), lần chạy sau tạo container mới.
- Daemon Docker không dùng được/thiếu image → `SandboxUnavailable` (lỗi có cấu trúc, caller trả kết quả lỗi cho model),
  không làm sập run. Gọi Docker CLI qua subprocess để platform không thêm dependency; runner test inject được.
"""

import hashlib
import os
import re
import shutil
import subprocess
import unicodedata
from collections.abc import Callable
from pathlib import Path

from harness.runtime.sandbox import ProducedFile, SandboxExecution

# Thư mục ẩn trong run files area: file code của các lần chạy (không quét khi harvest).
EXEC_DIR = ".cai-exec"
CONTAINER_PREFIX = "cai-sbx-"
_SAFE = re.compile(r"[^A-Za-z0-9._-]+")
# `docker run`/`docker exec` lỗi hạ tầng (daemon dừng, thiếu quyền) — phân biệt với code chạy lỗi (đã lowercase).
_DAEMON_MARKERS = ("cannot connect to the docker daemon", "permission denied", "is the docker daemon running",
                   "no such file or directory")


class SandboxUnavailable(Exception):
    """Daemon Docker không dùng được hoặc thiếu image sandbox: không chạy code được lượt này."""


def safe_name(name: str) -> str:
    """Tên file ASCII an toàn cho run files area (bỏ dấu, ký tự lạ → `-`), không ra khỏi thư mục."""
    folded = unicodedata.normalize("NFKD", name.replace("đ", "d").replace("Đ", "D"))
    cleaned = _SAFE.sub("-", "".join(char for char in folded if not unicodedata.combining(char))).strip("-.")
    return (cleaned or "file")[:120]


def _in_daemon_error(stderr: str) -> bool:
    low = stderr.lower()
    return any(marker in low for marker in _DAEMON_MARKERS)


Runner = Callable[..., subprocess.CompletedProcess]


def cli_runner(args: list[str], *, timeout: int | None = None) -> subprocess.CompletedProcess:
    """Chạy `docker <args>`; không cài CLI → `SandboxUnavailable` ngay (lỗi cấu hình deployment, không phải lỗi code)."""
    try:
        return subprocess.run(["docker", *args], capture_output=True, timeout=timeout)  # noqa: S603, S607
    except FileNotFoundError as exc:
        raise SandboxUnavailable("không có Docker CLI trên máy chủ") from exc


class DockerExecBackend:
    """Thực thi code trong container Docker theo cây run (Spec 031 §2). Không mạng, rootfs read-only, trần cứng."""

    name = "docker"

    def __init__(self, *, image: str, workspace_root: str, cpu: float, memory_mb: int, exec_timeout_seconds: int,
                 max_output_chars: int, runner: Runner | None = None, user: str | None = None) -> None:
        self._image = image
        self._workspace_root = Path(workspace_root)
        self._cpu = cpu
        self._memory_mb = memory_mb
        self._exec_timeout = exec_timeout_seconds
        self._max_output_chars = max_output_chars
        self._run = runner or cli_runner
        if user is not None:
            self._user = user
        elif os.name == "posix" and os.getuid() != 0:
            self._user = f"{os.getuid()}:{os.getgid()}"
        else:
            self._user = "10001:10001"

    # --- Run files area ---

    def container_name(self, root_run_id: str) -> str:
        return f"{CONTAINER_PREFIX}{root_run_id}"[:127]

    def workspace(self, root_run_id: str) -> Path:
        """Run files area (`/work`) của cây run; volume của container trỏ đúng đây nên code chỉ ghi được trong này.

        Quyền mở cho user của container (khác uid với worker): thư mục 0777, file 0666 — đây là scratch của mã
        không tin cậy, ranh giới an toàn là container (không mạng, rootfs read-only), không phải quyền file host.
        """
        path = self._workspace_root / root_run_id
        path.mkdir(parents=True, exist_ok=True)
        try:
            path.chmod(0o777)
        except OSError:  # filesystem không hỗ trợ chmod (một số mount): cứ thử chạy
            pass
        return path

    def sync_files(self, root_run_id: str, files, content: Callable[[str], bytes]) -> dict[str, str]:
        """Materialize file của run vào run files area (idempotent: cùng digest thì không ghi lại). Trả `file_id` → tên
        trong `/work` để chú thích cho model và loại khỏi harvest."""
        ws = self.workspace(root_run_id)
        used: dict[str, str] = {}
        synced: dict[str, str] = {}
        for item in files:
            name = safe_name(item.name)
            if name in used:
                stem, dot, ext = name.partition(".")
                name = f"{stem or 'file'}-{item.digest[:8]}{'.' + ext if dot else ''}"
            used[name] = item.digest
            synced[item.file_id] = name
            target = ws / name
            if not target.exists() or hashlib.sha256(target.read_bytes()).hexdigest() != item.digest:
                target.write_bytes(content(item.file_id))
                self._readable(target)
        return synced

    @staticmethod
    def _readable(target: Path) -> None:
        try:
            target.chmod(0o666)
        except OSError:
            pass

    # --- Container ---

    def _container_state(self, name: str) -> str | None:
        proc = self._run(["ps", "-a", "--filter", f"name=^{name}$", "--format", "{{.State}}"])
        if proc.returncode != 0:
            # Kèm returncode: worker chạy lâu từng gặp lỗi này với stderr rỗng (không chẩn đoán được).
            raise SandboxUnavailable(_failure("docker ps", proc))
        states = proc.stdout.decode("utf-8", "replace").split()
        return states[0] if states else None

    def _container_workspace(self, name: str) -> str | None:
        """Label `cai.workspace` của container (đường dẫn tuyệt đối đã mount vào `/work`), None khi không có."""
        proc = self._run(["container", "inspect", "-f",
                          '{{index .Config.Labels "cai.workspace"}}', name])
        if proc.returncode != 0:
            return None
        value = proc.stdout.decode("utf-8", "replace").strip()
        return value if value not in ("", "<no value>") else None

    def ensure_container(self, root_run_id: str) -> str:
        """Container đang chạy của cây run → dùng lại; chết, lệch thư mục mount (đổi cấu hình, tmp đã xóa) → tạo lại.
        Trả tên container."""
        return self.prepare_container(root_run_id)[0]

    def prepare_container(self, root_run_id: str) -> tuple[str, bool]:
        """Như `ensure_container`, kèm cờ container vừa được tạo (span `sandbox:prepare`, Q12)."""
        name = self.container_name(root_run_id)
        ws = str(self.workspace(root_run_id).resolve())
        state = self._container_state(name)
        if state is not None and (state != "running" or self._container_workspace(name) != ws):
            self.kill_container(name)
            state = None
        if state is None:
            proc = self._run([
                "run", "-d", "--name", name,
                "--network", "none",          # không mạng, kể cả DNS (Spec 031 §2)
                "--read-only",                # rootfs chỉ đọc: code chỉ ghi được /work (volume) và /tmp (tmpfs)
                "--tmpfs", f"/tmp:rw,size={64 * 1024 * 1024},noexec",
                "-v", f"{ws}:/work:rw", "-w", "/work",
                "--cpus", str(self._cpu), "--memory", f"{self._memory_mb}m",
                "--pids-limit", "128",
                "--user", self._user,
                "--label", "cai.sandbox=1", "--label", f"cai.root_run_id={root_run_id}",
                "--label", f"cai.workspace={ws}",
                self._image, "sleep", "infinity",
            ], timeout=120)
            if proc.returncode != 0:
                stderr = _stderr(proc)
                if "unable to find image" in stderr.lower() or "no such image" in stderr.lower():
                    raise SandboxUnavailable(f"thiếu image sandbox ({self._image}); build bằng `npm run sandbox:build`")
                if _in_daemon_error(stderr):
                    raise SandboxUnavailable(f"daemon Docker không dùng được (returncode {proc.returncode})")
                raise SandboxUnavailable(_failure("không tạo được container sandbox: docker run", proc))
            return name, True
        return name, False

    def kill_container(self, name: str) -> None:
        """Hủy container (timeout hoặc dọn): lần chạy sau tạo container mới, run files area giữ nguyên."""
        self._run(["rm", "-f", name], timeout=60)

    # --- Chạy code ---

    def exec(self, root_run_id: str, call_id: str, code: str, *, container: str | None = None) -> SandboxExecution:
        """Một lần chạy: ghi code vào run files area, `docker exec` python3, trần thời gian + trần ký tự output.
        `container`: container caller vừa chuẩn bị (`prepare_container`) — không kiểm lại; None thì tự đảm bảo."""
        container = container or self.ensure_container(root_run_id)
        name = f"{call_id}.py"
        target = self.workspace(root_run_id) / EXEC_DIR / name
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            target.parent.chmod(0o777)
        except OSError:
            pass
        target.write_text(code, encoding="utf-8")
        self._readable(target)
        try:
            proc = self._run(["exec", "-w", "/work", container, "python3", f"/work/{EXEC_DIR}/{name}"],
                             timeout=self._exec_timeout)
        except subprocess.TimeoutExpired:
            # Trần thời gian cứng: hủy container để không treo tài nguyên; run files area giữ output đã ghi kịp.
            self.kill_container(container)
            return SandboxExecution(call_id=call_id, container_id=container, code=code, outputs=(
                {"type": "logs", "logs": f"code vượt {self._exec_timeout}s, bị hủy"},), status="timeout")
        stdout = proc.stdout.decode("utf-8", "replace")
        stderr = proc.stderr.decode("utf-8", "replace")
        # 125/126/127 là mã lỗi của Docker CLI (daemon dừng, không gọi được lệnh); mã khác là exit code của code.
        if proc.returncode in (125, 126, 127) and _in_daemon_error(stderr):
            raise SandboxUnavailable(f"daemon Docker lỗi giữa chừng (returncode {proc.returncode})")
        logs = stdout if not stderr else (f"{stdout}\n[stderr]\n{stderr}" if stdout else f"[stderr]\n{stderr}")
        if len(logs) > self._max_output_chars:
            logs = f"{logs[:self._max_output_chars]}\n[output cắt còn {self._max_output_chars} ký tự]"
        return SandboxExecution(call_id=call_id, container_id=container, code=code,
                                outputs=({"type": "logs", "logs": logs},) if logs else (),
                                status="completed" if proc.returncode == 0 else "failed", exit_code=proc.returncode)

    # --- File sinh ra ---

    def harvest(self, root_run_id: str, *, skip_digests: set[str], known: set[str], max_bytes: int,
                limit: int) -> list[ProducedFile]:
        """File mới/sửa trong run files area (trừ `.cai-exec` và file có digest trong `skip_digests` — mọi file đã thuộc
        cây run, Q14): `(đường dẫn tương đối):<digest16>` là
        `container_file_id`, harvest lần sau bỏ qua. Quá `max_bytes` hoặc hết `limit` thì bỏ."""
        ws = self.workspace(root_run_id)
        out: list[ProducedFile] = []
        for path in sorted(ws.rglob("*")):
            if len(out) >= limit:
                break
            if not path.is_file() or EXEC_DIR in path.relative_to(ws).parts:
                continue
            data = path.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            if digest in skip_digests or len(data) > max_bytes:
                continue
            remote = f"{path.relative_to(ws).as_posix()}:{digest[:16]}"
            if remote in known:
                continue
            out.append(ProducedFile(remote_id=remote, name=path.name, content=data))
        return out

    # --- Dọn ---

    def cleanup_containers(self, container_ids) -> list[tuple[str, str]]:
        """Xóa container theo tên và run files area của cây tương ứng (`cai-sbx-<root_run_id>`). Mục không còn coi như
        xong."""
        failures: list[tuple[str, str]] = []
        for name in container_ids:
            root = name.removeprefix(CONTAINER_PREFIX) if name.startswith(CONTAINER_PREFIX) else None
            try:
                self.kill_container(name)
                if root and not root.startswith("/") and ".." not in Path(root).parts:
                    shutil.rmtree(self._workspace_root / root, ignore_errors=True)
            except Exception as error:  # noqa: BLE001 — dọn dẹp không được làm chết worker
                failures.append((name, type(error).__name__))
        return failures


def _stderr(proc: subprocess.CompletedProcess) -> str:
    return proc.stderr.decode("utf-8", "replace").strip()


def _failure(command: str, proc: subprocess.CompletedProcess) -> str:
    """Lỗi lệnh Docker CLI kèm returncode (stderr có thể rỗng)."""
    return f"{command} lỗi (returncode {proc.returncode}): {_stderr(proc) or 'stderr rỗng'}"

"""Backend sandbox `docker` (Spec 031 §2): code chạy trong container trên cùng server, platform là bên chạy.

- Một sandbox container mỗi **cây run** (`cai-sbx-<root_run_id>`, Project Lead 08/10/2026 Q1 — mọi run trong cây dùng
  chung, rủi ro đọc chéo file giữa các agent của cùng một yêu cầu được chấp nhận cho PoC): `--network none`, rootfs
  read-only (chỉ `/work` ghi được qua volume và `/tmp` tmpfs), user non-root, trần CPU/RAM/PID. Container chết hoặc bị
  hủy (timeout) → tạo lại ở lần chạy sau; state trong container không phải bộ nhớ của run — file bền nằm trong platform
  (`run_files`, `conversation_files` — metadata trong PostgreSQL, byte trong kho blob, Spec 064).
- Run files area `<CAI_SANDBOX_WORKSPACE_DIR>/<root_run_id>` (mount vào `/work`): file của run được materialize vào gốc
  `/work` trước khi chạy (idempotent theo digest), file code sinh ra được quét sau khi chạy (trừ thư mục `.cai-exec` và
  mọi file đã thuộc cây run — Q14). Xóa cùng container khi run gốc kết thúc (Q12). Spec 064: `sandbox_roots` /
  `remove_roots` cho job dọn mồ côi (thư mục/container của cây run không còn trong DB) — chỉ container mount thư mục
  ngay dưới gốc run files area của chính backend này.
- Spec 063 §3 (C1): file `scripts/`/`assets/` của skill nằm ở `<CAI_SANDBOX_WORKSPACE_DIR>/.skills/<root_run_id>/` (ngoài
  run files area nên không bị harvest), mount **chỉ đọc** vào `/work/skills` lúc tạo container; chép theo digest trước mỗi
  lần chạy (bind mount thấy file mới ngay). Container cũ thiếu mount này được tạo lại.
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
# Spec 063 §3: thư mục file skill theo cây run (dưới gốc run files area, tên ẩn nên không bị tính là cây run mồ côi).
SKILLS_DIR = ".skills"
SKILLS_MOUNT = "/work/skills"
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

    def skills_dir(self, root_run_id: str) -> Path:
        """Thư mục file skill của cây run (mount chỉ đọc vào `/work/skills`); quyền mở cho user của container."""
        path = self._workspace_root / SKILLS_DIR / root_run_id
        path.mkdir(parents=True, exist_ok=True)
        for item in (path.parent, path):
            try:
                item.chmod(0o777)
            except OSError:
                pass
        return path

    def sync_skill_files(self, root_run_id: str, files, content: Callable[[str], bytes]) -> list[str]:
        """Chép file `scripts/`/`assets/` của skill (`(skill_id, PinnedSkillFile)`) vào thư mục skill của cây run
        (idempotent theo digest). Trả đường dẫn trong container."""
        base = self.skills_dir(root_run_id)
        written = []
        for skill_id, item in files:
            parts = [skill_id, *item.path.split("/")]
            if any(part in ("", ".", "..") or part.startswith(".") for part in parts):
                continue
            target = base.joinpath(*parts)
            if not target.exists() or hashlib.sha256(target.read_bytes()).hexdigest() != item.sha256:
                target.parent.mkdir(parents=True, exist_ok=True)
                for folder in [*reversed(target.relative_to(base).parents)][1:]:
                    try:
                        (base / folder).chmod(0o777)
                    except OSError:
                        pass
                target.write_bytes(content(item.sha256))
                self._readable(target)
            written.append(f"{SKILLS_MOUNT}/{'/'.join(parts)}")
        return written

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
        return self._container_label(name, "cai.workspace")

    def _container_label(self, name: str, label: str) -> str | None:
        proc = self._run(["container", "inspect", "-f", f'{{{{index .Config.Labels "{label}"}}}}', name])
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
        skills = str(self.skills_dir(root_run_id).resolve())
        state = self._container_state(name)
        if state is not None and (state != "running" or self._container_workspace(name) != ws
                                  or self._container_label(name, "cai.skills") != skills):
            self.kill_container(name)
            state = None
        if state is None:
            proc = self._run([
                "run", "-d", "--name", name,
                "--network", "none",          # không mạng, kể cả DNS (Spec 031 §2)
                "--read-only",                # rootfs chỉ đọc: code chỉ ghi được /work (volume) và /tmp (tmpfs)
                "--tmpfs", f"/tmp:rw,size={64 * 1024 * 1024},noexec",
                "-v", f"{ws}:/work:rw", "-w", "/work",
                # Spec 063 §3: file scripts/assets của skill, chỉ đọc (lồng trong /work, không bị harvest).
                "-v", f"{skills}:{SKILLS_MOUNT}:ro",
                "--cpus", str(self._cpu), "--memory", f"{self._memory_mb}m",
                "--pids-limit", "128",
                "--user", self._user,
                "--label", "cai.sandbox=1", "--label", f"cai.root_run_id={root_run_id}",
                "--label", f"cai.workspace={ws}", "--label", f"cai.skills={skills}",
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

    def stop_containers(self, container_ids) -> list[tuple[str, str]]:
        """Idle TTL (Spec 031 §2): hủy container của cây run **chưa kết thúc** để trả CPU/RAM — khác `cleanup_containers`,
        KHÔNG xóa run files area: lần chạy sau tạo lại container cùng tên, file materialize lại từ `run_files`. Container
        không còn (đã tạo lại, đã dọn) coi như xong."""
        failures: list[tuple[str, str]] = []
        for name in container_ids:
            try:
                self.kill_container(name)
            except Exception as error:  # noqa: BLE001 — dọn dẹp không được làm chết worker
                failures.append((name, type(error).__name__))
        return failures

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
                    shutil.rmtree(self._workspace_root / SKILLS_DIR / root, ignore_errors=True)
            except Exception as error:  # noqa: BLE001 — dọn dẹp không được làm chết worker
                failures.append((name, type(error).__name__))
        return failures

    # --- Mồ côi (Spec 064) ---

    def _ours(self, workspace_label: str) -> bool:
        """Container mount một thư mục ngay dưới gốc run files area của backend này (không đụng container của
        deployment/phiên test khác dùng chung daemon Docker)."""
        if not workspace_label:
            return False
        parent = os.path.normcase(os.path.normpath(str(Path(workspace_label).parent)))
        return parent == os.path.normcase(os.path.normpath(str(self._workspace_root.resolve())))

    def sandbox_roots(self) -> set[str]:
        """`root_run_id` đang có thư mục run files area hoặc container `cai-sbx-*` (label `cai.sandbox=1`) của backend
        này. Docker không dùng được → chỉ tính thư mục."""
        roots = set()
        if self._workspace_root.is_dir():
            roots.update(path.name for path in self._workspace_root.iterdir()
                         if path.is_dir() and not path.name.startswith(".") and _SAFE.sub("", path.name) == path.name)
        try:
            proc = self._run(["ps", "-a", "--filter", "label=cai.sandbox=1", "--format",
                              '{{.Names}}\t{{.Label "cai.root_run_id"}}\t{{.Label "cai.workspace"}}'], timeout=60)
        except (SandboxUnavailable, subprocess.TimeoutExpired):
            return roots
        if proc.returncode != 0:
            return roots
        for line in proc.stdout.decode("utf-8", "replace").splitlines():
            name, _, rest = line.partition("\t")
            root, _, workspace = rest.partition("\t")
            if name.startswith(CONTAINER_PREFIX) and root and self._ours(workspace.strip()):
                roots.add(root.strip())
        return roots

    def remove_roots(self, root_run_ids) -> list[tuple[str, str]]:
        """Xóa container + run files area của các cây run (đã không còn trong DB). Không có Docker CLI/daemon thì vẫn xóa
        thư mục (container không thể đang chạy trên daemon này)."""
        failures: list[tuple[str, str]] = []
        for root in root_run_ids:
            if not root or root.startswith((".", "/")) or ".." in Path(root).parts or _SAFE.sub("", root) != root:
                failures.append((root, "invalid_root"))
                continue
            try:
                self.kill_container(self.container_name(root))
            except SandboxUnavailable:
                pass
            except Exception as error:  # noqa: BLE001 — dọn dẹp không được làm chết worker
                failures.append((root, type(error).__name__))
                continue
            shutil.rmtree(self._workspace_root / root, ignore_errors=True)
            shutil.rmtree(self._workspace_root / SKILLS_DIR / root, ignore_errors=True)
        return failures


def _stderr(proc: subprocess.CompletedProcess) -> str:
    return proc.stderr.decode("utf-8", "replace").strip()


def _failure(command: str, proc: subprocess.CompletedProcess) -> str:
    """Lỗi lệnh Docker CLI kèm returncode (stderr có thể rỗng)."""
    return f"{command} lỗi (returncode {proc.returncode}): {_stderr(proc) or 'stderr rỗng'}"

"""Backend local: mỗi phiên một process `python -m computer.sessiond` trên cùng máy (Spec 170 §3).

- Process tách khỏi worker (`start_new_session`): worker khởi động lại thì phiên vẫn sống; `sessiond` tự tắt sau
  `max_seconds` + 5 phút.
- Thư mục phiên `<CAI_DATA_DIR>/computer/<session_id>` (0700). File cấu hình chứa token bị `sessiond` xoá ngay khi đọc.
- Sandbox: bubblewrap. Thiếu bubblewrap thì desktop bị từ chối; browser chạy không sandbox chỉ ở `CAI_ENV=local|test`
  (fail closed).
- Environment của `sessiond` lọc theo danh sách: không mang secret của worker (DB, key model…).
"""

import base64
import contextlib
import json
import logging
import os
import secrets
import shutil
import signal
import subprocess
import sys
import time

from computer import sandbox as sb
from computer.backends import (
    BackendUnavailable,
    ComputerBackend,
    Handle,
    ProfileSnapshot,
    StartRequest,
)
from computer.client import SessiondClient, SessiondError
from computer.sessiond import build_archive
from runtime_config import data_dir, deployment_environment

log = logging.getLogger(__name__)

READY_TIMEOUT = 30.0
# Hơn LAUNCH_TIMEOUT của sessiond (lần mở Chromium đầu trên máy lạnh) cộng khôi phục hồ sơ.
START_TIMEOUT = 90.0
BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_ENV_PASSTHROUGH = ("PATH", "LANG", "LC_ALL", "TZ", "PYTHONPATH", "VIRTUAL_ENV", "PLAYWRIGHT_BROWSERS_PATH",
                    sb.CHROMIUM_ENV)


def sessions_root() -> str:
    return os.path.join(data_dir(), "computer")


def session_dir(session_id: str) -> str:
    if not session_id.replace("-", "").replace("_", "").isalnum():
        raise ValueError("session id không hợp lệ")
    return os.path.join(sessions_root(), session_id)


def _sandbox_mode(kind: str) -> str:
    if sb.bubblewrap_available():
        return "bwrap"
    if kind == "desktop":
        raise BackendUnavailable("Desktop cần bubblewrap (bwrap) trên máy chạy worker")
    if deployment_environment() in ("local", "test"):
        log.warning("computer: không có bubblewrap; trình duyệt chạy không sandbox (chỉ local/test)")
        return "none"
    raise BackendUnavailable("Trình duyệt cần bubblewrap (bwrap) ở môi trường này")


class LocalBackend(ComputerBackend):
    name = "local"
    kinds = frozenset({"browser", "desktop"})

    def start(self, request: StartRequest) -> Handle:
        mode = _sandbox_mode(request.kind)
        try:
            chromium = sb.find_chromium()
        except sb.SandboxUnavailable as exc:
            raise BackendUnavailable(str(exc)) from None
        directory = session_dir(request.session_id)
        os.makedirs(sessions_root(), mode=0o700, exist_ok=True)
        os.makedirs(directory, mode=0o700, exist_ok=True)
        token = secrets.token_urlsafe(32)
        ready = os.path.join(directory, "ready.json")
        with contextlib.suppress(FileNotFoundError):
            os.unlink(ready)
        config = {"kind": request.kind, "token": token, "session_dir": directory,
                  "viewport": list(request.viewport), "rules": request.rules.to_json(), "sandbox": mode,
                  "chromium": chromium, "max_seconds": request.max_seconds, "ready_file": ready,
                  "max_download_bytes": request.max_download_bytes, "max_downloads": request.max_downloads}
        config_path = os.path.join(directory, "config.json")
        fd = os.open(config_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(config, handle)
        env = {key: os.environ[key] for key in _ENV_PASSTHROUGH if key in os.environ}
        env["HOME"] = directory
        log_fd = os.open(os.path.join(directory, "sessiond.log"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            proc = subprocess.Popen([sys.executable, "-m", "computer.sessiond", "--config-file", config_path],
                                    cwd=BACKEND_DIR, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=log_fd, start_new_session=True, close_fds=True)
        except OSError as exc:
            raise BackendUnavailable(f"không chạy được sessiond: {type(exc).__name__}") from None
        finally:
            os.close(log_fd)
        port = self._wait_ready(proc, ready, directory)
        handle = Handle(session_id=request.session_id, backend=self.name, kind=request.kind, external_id=str(proc.pid),
                        endpoint=f"http://127.0.0.1:{port}", token=token)
        try:
            with SessiondClient(handle.endpoint, token) as client:
                params = {}
                if request.profile_archive:
                    params["profile"] = base64.b64encode(request.profile_archive).decode()
                client.call("start", params, timeout=START_TIMEOUT)
        except SessiondError as exc:
            log.error("computer: sessiond không khởi động được (%s): %s", exc.code, _log_tail(directory))
            self.stop(handle)
            raise BackendUnavailable(f"máy tính không khởi động được: {exc.code}") from None
        return handle

    def _wait_ready(self, proc: subprocess.Popen, ready: str, directory: str) -> int:
        deadline = time.monotonic() + READY_TIMEOUT
        while time.monotonic() < deadline:
            if os.path.exists(ready):
                with open(ready, encoding="utf-8") as handle:
                    return int(json.load(handle)["port"])
            if proc.poll() is not None:
                break
            time.sleep(0.05)
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        log.error("computer: sessiond không sẵn sàng: %s", _log_tail(directory))
        raise BackendUnavailable("máy tính không khởi động được")

    def alive(self, handle: Handle) -> bool:
        try:
            with SessiondClient(handle.endpoint, handle.token, open_timeout=3) as client:
                health = client.call("health", timeout=5)
        except SessiondError:
            return False
        return bool(health.get("browser_running"))

    def snapshot_profile(self, handle: Handle, *, close: bool) -> ProfileSnapshot:
        try:
            with SessiondClient(handle.endpoint, handle.token, open_timeout=3) as client:
                result = client.call("export_profile", {"close": close}, timeout=60)
            return ProfileSnapshot(archive=base64.b64decode(result["profile"]))
        except SessiondError:
            pass
        # sessiond đã chết (worker/máy khởi động lại): hồ sơ còn trên đĩa.
        directory = self._directory_of(handle)
        home = os.path.join(directory, "home") if directory else ""
        if home and os.path.isdir(home):
            return ProfileSnapshot(archive=build_archive(home, handle.kind))
        return ProfileSnapshot()

    def stop(self, handle: Handle) -> None:
        stopped = False
        try:
            with SessiondClient(handle.endpoint, handle.token, open_timeout=3) as client:
                client.call("shutdown", timeout=5)
            stopped = True
        except SessiondError:
            pass
        pid = _int(handle.external_id)
        if pid and _is_sessiond(pid):
            deadline = time.monotonic() + (15 if stopped else 0)
            while time.monotonic() < deadline and _is_sessiond(pid):
                time.sleep(0.1)
            if _is_sessiond(pid):
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(pid, signal.SIGKILL)
        directory = self._directory_of(handle)
        if directory:
            shutil.rmtree(directory, ignore_errors=True)

    def cdp_endpoint(self, handle: Handle) -> tuple[str, dict[str, str]]:
        client_url = handle.endpoint.replace("http://", "ws://", 1).replace("https://", "wss://", 1)
        return client_url + "/cdp", {"Authorization": f"Bearer {handle.token}"}

    def _directory_of(self, handle: Handle) -> str | None:
        try:
            return session_dir(handle.session_id)
        except ValueError:
            return None


def _int(value: str) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _is_sessiond(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as handle:
            cmdline = handle.read().split(b"\x00")
    except OSError:
        return False
    return b"computer.sessiond" in cmdline


def _log_tail(directory: str, limit: int = 2000) -> str:
    try:
        with open(os.path.join(directory, "sessiond.log"), "rb") as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(0, handle.tell() - limit))
            return handle.read().decode("utf-8", "replace")
    except OSError:
        return "(không có log)"

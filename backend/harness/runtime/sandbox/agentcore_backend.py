"""Backend sandbox `agentcore` (Spec 124 §3, ADR 023): code chạy trong Amazon Bedrock AgentCore Code Interpreter.

Cùng giao diện với backend `docker` (`SandboxExecRuntime` dùng nguyên luật quyền file, harvest, audit và trace của
Spec 031 §2); khác ở chỗ chạy:

- Một **session** Code Interpreter mỗi cây run (như một container mỗi cây run của backend docker). Định danh phía platform
  là tên session `cai-sbx-<root_run_id>` (lưu như `container_id`, idle TTL và job dọn dùng tên này); `sessionId` của AWS
  tra theo tên (cache trong process, rồi `ListCodeInterpreterSessions` trạng thái `READY`) nên worker khác dùng lại được.
  AWS cho trùng tên session: khi dọn, mọi session `READY` cùng tên đều bị dừng.
- Interpreter là **custom** (Terraform, `modules/platform/sandbox.tf`): network mode `VPC` trong subnet cô lập, security
  group không có egress, execution role không có quyền nào (chặn đường đọc credential qua metadata của microVM và quyền
  S3 của chế độ `SANDBOX`, xem ADR 023).
- File của run ghi vào `/work` của session bằng `writeFiles` (idempotent theo digest trong một session), file skill ở
  `/work/skills/<skill_id>/` (không mount chỉ đọc được như docker: harvest bỏ qua thư mục này), code ghi vào
  `/work/.cai-exec/<call_id>.py`.
- Chạy: `startCommandExecution` (stdout/stderr/exit code ghi ra file trong `.cai-exec`), hỏi `getTask` tới khi xong;
  quá `CAI_SANDBOX_EXEC_TIMEOUT_SECONDS` thì `stopTask` (không được thì dừng cả session), kết quả `timeout`. Kết quả đọc
  bằng script phụ trong session (cắt theo `CAI_SANDBOX_MAX_OUTPUT_CHARS`), không phụ thuộc cách `getTask` trả output.
- Harvest: script phụ liệt kê file trong `/work` kèm sha256 (trừ `.cai-exec`, `skills`), file mới đọc bằng `readFiles`;
  byte nhận về phải khớp sha256 đã liệt kê (không khớp thì đọc lại qua base64, vẫn lệch thì bỏ file).
- Session tự kết thúc sau `CAI_SANDBOX_AGENTCORE_SESSION_TIMEOUT_SECONDS` (AWS tối đa 8 giờ), nên không có cây run mồ
  côi trên máy: `sandbox_roots` rỗng. Session hết hạn giữa cây run → lần chạy sau mở session mới và ghi lại file.
- Lỗi AWS (quyền, throttling, mạng, session không còn) → `SandboxUnavailable` (lỗi có cấu trúc cho model, run không
  sập), không tự chuyển sang backend khác (Q7 của Spec 031).

Client là `boto3.client("bedrock-agentcore")` (data plane); test inject client giả hoặc `botocore.stub.Stubber`.
"""

import hashlib
import json
import shlex
import time
from base64 import b64decode
from collections.abc import Callable
from typing import Any

from harness.runtime.sandbox import ProducedFile, SandboxExecution
from harness.runtime.sandbox.docker_backend import CONTAINER_PREFIX, EXEC_DIR, SandboxUnavailable, safe_name

# Thư mục file của run trong session: chỉ dẫn của model nói file nằm ở /work (như backend docker).
WORKDIR = "/work"
SKILLS_SUBDIR = "skills"
FINISHED = {"completed", "failed", "canceled"}
# Session đã kiểm `READY` trong khoảng này thì không hỏi lại (một lần chạy gọi chuẩn bị, ghi file, chạy, harvest).
READY_CHECK_SECONDS = 30.0
# Nhịp hỏi `getTask`: bắt đầu nhanh cho code ngắn, giãn dần tới trần.
POLL_START_SECONDS = 0.25
POLL_MAX_SECONDS = 2.0


def init_command(workdir: str) -> str:
    """Tạo thư mục làm việc (thử sudo không hỏi mật khẩu khi user của session không phải root), kiểm ghi được."""
    root = shlex.quote(workdir)
    return (f"(mkdir -p {root} 2>/dev/null || sudo -n mkdir -p {root}) && "
            f"(test -w {root} || sudo -n chown \"$(id -u):$(id -g)\" {root}) && "
            f"mkdir -p {root}/{EXEC_DIR} {root}/{SKILLS_SUBDIR} && test -w {root}")


LIST_SOURCE = f'''import hashlib, json, os, sys
root = sys.argv[1]
out = []
for base, dirs, files in os.walk(root):
    rel = os.path.relpath(base, root)
    parts = [] if rel == "." else rel.split(os.sep)
    if parts and parts[0] in ({EXEC_DIR!r}, {SKILLS_SUBDIR!r}):
        dirs[:] = []
        continue
    dirs.sort()
    for name in sorted(files):
        path = os.path.join(base, name)
        if os.path.islink(path) or not os.path.isfile(path):
            continue
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        out.append([os.path.relpath(path, root).replace(os.sep, "/"), os.path.getsize(path), digest.hexdigest()])
print(json.dumps(out))
'''

RESULT_SOURCE = f'''import json, sys
root, call, limit = sys.argv[1], sys.argv[2], int(sys.argv[3])
base = root + "/" + {EXEC_DIR!r} + "/" + call
def part(suffix):
    try:
        with open(base + suffix, encoding="utf-8", errors="replace") as handle:
            return handle.read(limit + 1)
    except OSError:
        return ""
code = part(".code").strip()
print(json.dumps({{"stdout": part(".out"), "stderr": part(".err"), "exit_code": int(code) if code.lstrip("-").isdigit() else None}}))
'''


class AgentCoreExecBackend:
    """Thực thi code trong session AgentCore Code Interpreter theo cây run (Spec 124 §3)."""

    name = "agentcore"

    def __init__(self, *, client: Any, interpreter_id: str, exec_timeout_seconds: int, max_output_chars: int,
                 session_timeout_seconds: int, workdir: str = WORKDIR, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._client = client
        # Lệnh chạy trong AgentCore là shell POSIX; chuẩn hoá cả đường dẫn được
        # truyền từ harness/test chạy trên Windows trước khi quote cho shell.
        self._workdir = workdir.replace("\\", "/").rstrip("/") or "/"
        self._list_script = f"{self._workdir}/{EXEC_DIR}/_cai_list.py"
        self._result_script = f"{self._workdir}/{EXEC_DIR}/_cai_result.py"
        self._interpreter = interpreter_id
        self._exec_timeout = exec_timeout_seconds
        self._max_output_chars = max_output_chars
        self._session_timeout = session_timeout_seconds
        self._clock = clock
        self._sleep = sleep
        self._sessions: dict[str, str] = {}
        self._checked: dict[str, float] = {}
        # sessionId → {đường dẫn trong /work: sha256} đã ghi trong session đó (ghi lại khi session mới).
        self._written: dict[str, dict[str, str]] = {}

    # --- Session ---

    def container_name(self, root_run_id: str) -> str:
        return f"{CONTAINER_PREFIX}{root_run_id}"[:100]

    def prepare_container(self, root_run_id: str) -> tuple[str, bool]:
        name = self.container_name(root_run_id)
        _, created = self._session(name, create=True)
        return name, created

    def ensure_container(self, root_run_id: str) -> str:
        return self.prepare_container(root_run_id)[0]

    def _session(self, name: str, *, create: bool) -> tuple[str | None, bool]:
        cached = self._sessions.get(name)
        if cached is not None and self._ready(cached):
            return cached, False
        self._forget(name)
        found = self._find(name)
        if found:
            self._sessions[name] = found[0]
            self._checked[found[0]] = self._clock()
            return found[0], False
        if not create:
            return None, False
        response = self._call("StartCodeInterpreterSession", self._client.start_code_interpreter_session,
                              codeInterpreterIdentifier=self._interpreter, name=name,
                              sessionTimeoutSeconds=self._session_timeout)
        session = response["sessionId"]
        try:
            self._command(session, init_command(self._workdir), label=f"chuẩn bị {self._workdir}")
            self._write(session, [{"path": self._list_script, "text": LIST_SOURCE},
                                  {"path": self._result_script, "text": RESULT_SOURCE}])
        except SandboxUnavailable:
            self._stop(session)
            raise
        self._sessions[name] = session
        self._checked[session] = self._clock()
        return session, True

    def _ready(self, session: str) -> bool:
        if self._clock() - self._checked.get(session, float("-inf")) < READY_CHECK_SECONDS:
            return True
        try:
            response = self._client.get_code_interpreter_session(codeInterpreterIdentifier=self._interpreter,
                                                                 sessionId=session)
        except Exception:  # noqa: BLE001 — session không còn/không đọc được: tra lại theo tên hoặc mở session mới
            return False
        if response.get("status") != "READY":
            return False
        self._checked[session] = self._clock()
        return True

    def _find(self, name: str) -> list[str]:
        """sessionId của mọi session `READY` mang tên này (AWS không buộc tên duy nhất), mới nhất trước."""
        found: list[tuple[Any, str]] = []
        token = None
        while True:
            kwargs: dict[str, Any] = {"codeInterpreterIdentifier": self._interpreter, "status": "READY",
                                      "maxResults": 100}
            if token:
                kwargs["nextToken"] = token
            page = self._call("ListCodeInterpreterSessions", self._client.list_code_interpreter_sessions, **kwargs)
            found.extend((item.get("createdAt") or 0, item["sessionId"]) for item in page.get("items", [])
                         if item.get("name") == name and item.get("status") == "READY")
            token = page.get("nextToken")
            if not token:
                break
        return [session for _, session in sorted(found, key=lambda pair: str(pair[0]), reverse=True)]

    def _forget(self, name: str) -> None:
        session = self._sessions.pop(name, None)
        if session is not None:
            self._written.pop(session, None)
            self._checked.pop(session, None)

    def _stop(self, session: str) -> None:
        self._written.pop(session, None)
        self._checked.pop(session, None)
        self._call("StopCodeInterpreterSession", self._client.stop_code_interpreter_session,
                   codeInterpreterIdentifier=self._interpreter, sessionId=session)

    def kill_container(self, name: str) -> None:
        """Dừng mọi session `READY` của cây run (timeout hoặc dọn); lần chạy sau mở session mới."""
        self._forget(name)
        for session in self._find(name):
            self._stop(session)

    def stop_containers(self, container_ids) -> list[tuple[str, str]]:
        """Idle TTL (Spec 031 §2): dừng session để trả tài nguyên; file bền nằm trong platform (`run_files`)."""
        return self.cleanup_containers(container_ids)

    def cleanup_containers(self, container_ids) -> list[tuple[str, str]]:
        failures: list[tuple[str, str]] = []
        for name in container_ids:
            try:
                self.kill_container(name)
            except Exception as error:  # noqa: BLE001 — dọn dẹp không được làm chết worker
                failures.append((name, type(error).__name__))
        return failures

    def sandbox_roots(self) -> set[str]:
        """Không có state trên máy worker; session AWS tự hết hạn (Spec 064 không cần dọn mồ côi cho backend này)."""
        return set()

    def remove_roots(self, root_run_ids) -> list[tuple[str, str]]:
        return []

    # --- File ---

    def sync_files(self, root_run_id: str, files, content: Callable[[str], bytes]) -> dict[str, str]:
        """Ghi file của run vào `/work` của session (bỏ qua file đã ghi cùng digest trong session này). Đặt tên như
        backend docker. Trả `file_id` → tên trong `/work`."""
        session = self._require(root_run_id)
        written = self._written.setdefault(session, {})
        used: dict[str, str] = {}
        synced: dict[str, str] = {}
        for item in files:
            name = safe_name(item.name)
            if name in used:
                stem, dot, ext = name.partition(".")
                name = f"{stem or 'file'}-{item.digest[:8]}{'.' + ext if dot else ''}"
            used[name] = item.digest
            synced[item.file_id] = name
            path = f"{self._workdir}/{name}"
            if written.get(path) != item.digest:
                self._write(session, [{"path": path, "blob": content(item.file_id)}])
                written[path] = item.digest
        return synced

    def sync_skill_files(self, root_run_id: str, files, content: Callable[[str], bytes]) -> list[str]:
        """File `scripts/`/`assets/` của skill vào `/work/skills/<skill_id>/` (Spec 063 §3; không chỉ đọc được như docker,
        harvest bỏ qua thư mục này)."""
        session = self._require(root_run_id)
        written = self._written.setdefault(session, {})
        paths = []
        for skill_id, item in files:
            parts = [skill_id, *item.path.split("/")]
            if any(part in ("", ".", "..") or part.startswith(".") for part in parts):
                continue
            path = f"{self._workdir}/{SKILLS_SUBDIR}/{'/'.join(parts)}"
            if written.get(path) != item.sha256:
                self._write(session, [{"path": path, "blob": content(item.sha256)}])
                written[path] = item.sha256
            paths.append(path)
        return paths

    def _require(self, root_run_id: str) -> str:
        session, _ = self._session(self.container_name(root_run_id), create=True)
        assert session is not None
        return session

    # --- Chạy code ---

    def exec(self, root_run_id: str, call_id: str, code: str, *, container: str | None = None) -> SandboxExecution:
        name = container or self.container_name(root_run_id)
        session = self._require(root_run_id)
        stem = f"{self._workdir}/{EXEC_DIR}/{call_id}"
        self._write(session, [{"path": f"{stem}.py", "text": code}])
        command = (f"cd {shlex.quote(self._workdir)} && python3 {shlex.quote(stem + '.py')} > {shlex.quote(stem + '.out')} "
                   f"2> {shlex.quote(stem + '.err')}; echo $? > {shlex.quote(stem + '.code')}")
        started = self._invoke(session, "startCommandExecution", {"command": command})
        task = (started.get("structuredContent") or {}).get("taskId")
        if not task:
            raise SandboxUnavailable("AgentCore không trả taskId cho lần chạy")
        if not self._wait(session, task):
            try:
                self._invoke(session, "stopTask", {"taskId": task})
            except SandboxUnavailable:
                self.kill_container(name)
            return SandboxExecution(call_id=call_id, container_id=name, code=code, outputs=(
                {"type": "logs", "logs": f"code vượt {self._exec_timeout}s, bị hủy"},), status="timeout")
        raw = self._command(session, f"python3 {shlex.quote(self._result_script)} {shlex.quote(self._workdir)} "
                                     f"{shlex.quote(call_id)} {self._max_output_chars}", label="đọc kết quả")
        try:
            result = json.loads(raw)
        except ValueError as exc:
            raise SandboxUnavailable("AgentCore trả kết quả lần chạy không đọc được") from exc
        stdout, stderr, exit_code = result.get("stdout") or "", result.get("stderr") or "", result.get("exit_code")
        logs = stdout if not stderr else (f"{stdout}\n[stderr]\n{stderr}" if stdout else f"[stderr]\n{stderr}")
        if len(logs) > self._max_output_chars:
            logs = f"{logs[:self._max_output_chars]}\n[output cắt còn {self._max_output_chars} ký tự]"
        return SandboxExecution(call_id=call_id, container_id=name, code=code,
                                outputs=({"type": "logs", "logs": logs},) if logs else (),
                                status="completed" if exit_code == 0 else "failed", exit_code=exit_code)

    def _wait(self, session: str, task: str) -> bool:
        """Hỏi `getTask` tới khi task xong (True) hoặc quá trần thời gian (False)."""
        deadline = self._clock() + self._exec_timeout
        delay = POLL_START_SECONDS
        while True:
            status = (self._invoke(session, "getTask", {"taskId": task}).get("structuredContent") or {}).get(
                "taskStatus")
            if status in FINISHED:
                return True
            remaining = deadline - self._clock()
            if remaining <= 0:
                return False
            self._sleep(min(delay, remaining))
            delay = min(delay * 2, POLL_MAX_SECONDS)

    # --- File sinh ra ---

    def harvest(self, root_run_id: str, *, skip_digests: set[str], known: set[str], max_bytes: int,
                limit: int) -> list[ProducedFile]:
        session = self._require(root_run_id)
        raw = self._command(session, f"python3 {shlex.quote(self._list_script)} {shlex.quote(self._workdir)}",
                            label="liệt kê file")
        try:
            listing = json.loads(raw)
        except ValueError as exc:
            raise SandboxUnavailable("AgentCore trả danh sách file không đọc được") from exc
        written = self._written.get(session, {})
        out: list[ProducedFile] = []
        for relative, size, digest in listing:
            if len(out) >= limit:
                break
            path = f"{self._workdir}/{relative}"
            if digest in skip_digests or size > max_bytes or written.get(path) == digest:
                continue
            remote = f"{relative}:{digest[:16]}"
            if remote in known:
                continue
            data = self._read(session, path, digest)
            if data is None:
                continue
            out.append(ProducedFile(remote_id=remote, name=relative.rsplit("/", 1)[-1], content=data))
        return out

    def _read(self, session: str, path: str, digest: str) -> bytes | None:
        result = self._invoke(session, "readFiles", {"paths": [path]})
        for block in result.get("content") or []:
            resource = block.get("resource") or {}
            if resource.get("blob") is not None:
                data = resource["blob"]
            elif resource.get("text") is not None:
                data = resource["text"].encode("utf-8")
            else:
                continue
            if hashlib.sha256(data).hexdigest() == digest:
                return data
        # Văn bản bị đổi mã hoặc cắt: đọc lại byte qua base64.
        encoded = self._command(session, f"base64 -w 0 {shlex.quote(path)}", label="đọc file")
        try:
            data = b64decode(encoded.strip(), validate=True)
        except ValueError:
            return None
        return data if hashlib.sha256(data).hexdigest() == digest else None

    # --- Gọi AWS ---

    def _write(self, session: str, content: list[dict[str, Any]]) -> None:
        self._invoke(session, "writeFiles", {"content": content})

    def _command(self, session: str, command: str, *, label: str) -> str:
        result = self._invoke(session, "executeCommand", {"command": command})
        structured = result.get("structuredContent") or {}
        if result.get("isError") or structured.get("exitCode") not in (0, None):
            raise SandboxUnavailable(f"AgentCore lỗi khi {label} (exit {structured.get('exitCode')})")
        stdout = structured.get("stdout")
        if stdout is None:
            stdout = "".join(block.get("text") or "" for block in result.get("content") or []
                             if block.get("type") == "text")
        return stdout

    def _invoke(self, session: str, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        response = self._call("InvokeCodeInterpreter", self._client.invoke_code_interpreter,
                              codeInterpreterIdentifier=self._interpreter, sessionId=session, name=tool,
                              arguments=arguments)
        result = None
        try:
            for event in response["stream"]:
                if "result" in event:
                    result = event["result"]
                else:
                    kind = next(iter(event), "unknown")
                    raise SandboxUnavailable(f"AgentCore {tool}: {kind}")
        except SandboxUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 — lỗi stream (EventStreamError, mạng): lỗi có cấu trúc cho run
            raise SandboxUnavailable(f"AgentCore {tool} lỗi ({_error_code(exc)})") from exc
        if result is None:
            raise SandboxUnavailable(f"AgentCore {tool} không trả kết quả")
        if result.get("isError") and tool != "executeCommand":
            text = " ".join(block.get("text") or "" for block in result.get("content") or [])[:300]
            raise SandboxUnavailable(f"AgentCore {tool} báo lỗi: {text or 'không có chi tiết'}")
        return result

    @staticmethod
    def _call(operation: str, method: Callable[..., Any], **kwargs: Any) -> Any:
        try:
            return method(**kwargs)
        except SandboxUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 — lỗi AWS (quyền, throttling, mạng): lỗi có cấu trúc cho run
            raise SandboxUnavailable(f"AgentCore {operation} lỗi ({_error_code(exc)})") from exc


def _error_code(error: Exception) -> str:
    """Mã lỗi AWS (ClientError) hoặc tên lớp lỗi; không kèm thông điệp (có thể chứa ARN/tài khoản)."""
    response = getattr(error, "response", None)
    if isinstance(response, dict):
        code = (response.get("Error") or {}).get("Code")
        if code:
            return str(code)
    return type(error).__name__


def agentcore_client(region: str) -> Any:
    """Client data plane `bedrock-agentcore`; credential từ role của task (ECS) hoặc chuỗi mặc định của boto3."""
    import boto3
    from botocore.config import Config

    return boto3.client("bedrock-agentcore", region_name=region,
                        config=Config(retries={"mode": "standard", "max_attempts": 4},
                                      connect_timeout=10, read_timeout=60))

"""Cấu hình sandbox chạy code (Spec 024 §3, Spec 031 §2, ADR 007): đọc từ environment, có validation và trần.

- `CAI_SANDBOX_BACKEND`: `docker` | `agentcore` | `openai_code_interpreter` | `off`. Không đặt: `docker` ở `CAI_ENV=local` (Spec 031
  §2; Project Lead 08/10/2026 Q2 — docker là mặc định, hướng rời OpenAI Code Interpreter), `off` ở môi trường khác (bật
  tường minh, ví dụ `CAI_SANDBOX_BACKEND=docker` cho bản demo). `openai_code_interpreter` vẫn chọn được. `off` thì
  Template bind `code_sandbox` bị từ chối lúc seed/lưu (`template.validate`), không lặng lẽ bỏ qua. Docker không dùng
  được/thiếu image → lỗi có cấu trúc cho run, không tự chuyển sang OpenAI (Q7).
- `CAI_SANDBOX_MAX_FILE_BYTES`: trần byte của một file của run (kết quả tool `result: file`, file sandbox sinh ra).
- `CAI_SANDBOX_MAX_FILES_PER_RUN`: số file tối đa **một run** (một agent trong cây) được tạo (R-03, 04/10/2026; trước đó
  tính cho cả cây). Cả cây run (một request) còn chặn ở `MAX_FILES_PER_TREE`, trần cứng của platform không đổi bằng env.
- `CAI_SANDBOX_FILE_RETENTION_HOURS`: giữ file đã upload lên provider bao nhiêu giờ sau khi cây run kết thúc
  (0 = xóa ngay ở lượt dọn kế tiếp của worker).

Backend `docker` (Spec 031 §2) — code chạy trong container trên cùng server, không cần VM riêng:

- `CAI_SANDBOX_WORKSPACE_DIR`: gốc của run files area theo cây run (`<gốc>/<root_run_id>`, mount vào `/work`; tên
  biến giữ nguyên); thiếu thì dùng `<CAI_DATA_DIR>/sandbox` (Spec 064; mặc định `var/data/sandbox` dưới thư mục làm
  việc, gitignore). Thư mục là cache dựng lại được từ `run_files` + kho blob nên xóa khi run gốc kết thúc là an toàn
  (Q12); lần chạy sau materialize lại.
- `CAI_SANDBOX_IMAGE`: image sandbox (`cai-sandbox-python`, build bằng `npm run sandbox:build`).
- `CAI_SANDBOX_CPU` / `CAI_SANDBOX_MEMORY_MB` / `CAI_SANDBOX_EXEC_TIMEOUT_SECONDS` / `CAI_SANDBOX_MAX_OUTPUT_CHARS`:
  trần cứng mỗi container/lần chạy. Container không mạng (`--network none`), rootfs read-only, chỉ `/work` ghi được.
- `CAI_SANDBOX_IDLE_TTL_SECONDS`: container của cây run **chưa kết thúc** không có lần chạy code nào quá N giây thì job
  dọn của worker hủy container để trả CPU/RAM (run pause chờ duyệt, worker chết giữa chừng); run files area giữ nguyên,
  lần chạy sau tạo lại container. 0 = tắt; bật (> 0) thì phải ≥ `CAI_SANDBOX_EXEC_TIMEOUT_SECONDS` để không bao giờ hủy
  container đang có lần chạy (mốc lần dùng cuối được bump trước khi chạy).

Backend `agentcore` (Spec 124 §3, ADR 023) — code chạy như tool call (như docker) trong session Amazon Bedrock AgentCore
Code Interpreter của deployment AWS; dùng chung trần CPU/thời gian/output ở trên (CPU/RAM do AWS cố định):

- `CAI_SANDBOX_AGENTCORE_INTERPRETER_ID`: id của custom code interpreter (Terraform tạo, network mode VPC không egress).
  Bắt buộc khi chọn backend này.
- `CAI_SANDBOX_AGENTCORE_REGION`: region của interpreter; không đặt thì `AWS_REGION`/`AWS_DEFAULT_REGION`.
- `CAI_SANDBOX_AGENTCORE_SESSION_TIMEOUT_SECONDS`: thời gian sống tối đa của một session (AWS: tối đa 28800); mặc định
  3600, phải ≥ `CAI_SANDBOX_EXEC_TIMEOUT_SECONDS`.

Giá trị sai thì API/worker/seed dừng với lỗi rõ ràng (không echo giá trị environment). Daemon Docker được kiểm khi dùng
lần đầu (lỗi có cấu trúc cho run), không chặn khởi động worker không dùng sandbox.
"""

import os
from dataclasses import dataclass

from runtime_config import ConfigurationError, deployment_environment, positive_number, sandbox_data_dir

BACKEND_ENV = "CAI_SANDBOX_BACKEND"
MAX_FILE_BYTES_ENV = "CAI_SANDBOX_MAX_FILE_BYTES"
MAX_FILES_ENV = "CAI_SANDBOX_MAX_FILES_PER_RUN"
RETENTION_ENV = "CAI_SANDBOX_FILE_RETENTION_HOURS"
WORKSPACE_DIR_ENV = "CAI_SANDBOX_WORKSPACE_DIR"
IMAGE_ENV = "CAI_SANDBOX_IMAGE"
CPU_ENV = "CAI_SANDBOX_CPU"
MEMORY_MB_ENV = "CAI_SANDBOX_MEMORY_MB"
EXEC_TIMEOUT_ENV = "CAI_SANDBOX_EXEC_TIMEOUT_SECONDS"
MAX_OUTPUT_ENV = "CAI_SANDBOX_MAX_OUTPUT_CHARS"
IDLE_TTL_ENV = "CAI_SANDBOX_IDLE_TTL_SECONDS"
AGENTCORE_INTERPRETER_ENV = "CAI_SANDBOX_AGENTCORE_INTERPRETER_ID"
AGENTCORE_REGION_ENV = "CAI_SANDBOX_AGENTCORE_REGION"
AGENTCORE_SESSION_TIMEOUT_ENV = "CAI_SANDBOX_AGENTCORE_SESSION_TIMEOUT_SECONDS"

OPENAI_CODE_INTERPRETER = "openai_code_interpreter"
DOCKER = "docker"
AGENTCORE = "agentcore"
OFF = "off"
BACKENDS = (OPENAI_CODE_INTERPRETER, DOCKER, AGENTCORE, OFF)
# Backend mà platform là bên chạy code (tool call thường, Spec 031 §2): cùng `SandboxExecRuntime`.
EXEC_BACKENDS = (DOCKER, AGENTCORE)

# Đề xuất khởi điểm, chưa chốt (xem .env.example). Trần cứng của platform: Template/env không vượt được.
DEFAULT_MAX_FILE_BYTES = 5_000_000
MAX_FILE_BYTES_CEILING = 50_000_000
DEFAULT_MAX_FILES = 20
MAX_FILES_CEILING = 100
# R-03: trần số file của cả cây run (mọi agent của một request) — chặn tổng dung lượng khi nhiều agent cùng export.
MAX_FILES_PER_TREE = 100
DEFAULT_RETENTION_HOURS = 0
# File trên provider có hạn cứng 30 ngày (lưới an toàn khi job dọn lỗi), nên giữ lâu hơn không có nghĩa.
MAX_RETENTION_HOURS = 720

# Backend docker (Spec 031 §2): run files area mặc định `<CAI_DATA_DIR>/sandbox` (Spec 064, `sandbox_data_dir`); trần
# tài nguyên mỗi container/lần chạy.
DEFAULT_IMAGE = "cai-sandbox-python:latest"
DEFAULT_CPU = 1.0
CPU_CEILING = 8.0
DEFAULT_MEMORY_MB = 1024
MEMORY_MB_CEILING = 32768
DEFAULT_EXEC_TIMEOUT_SECONDS = 120
EXEC_TIMEOUT_CEILING = 600
DEFAULT_MAX_OUTPUT_CHARS = 20_000
MAX_OUTPUT_CHARS_CEILING = 200_000
# Idle TTL: container cây run chưa kết thúc quá lâu không dùng bị job dọn hủy (trả CPU/RAM; lần chạy sau tạo lại từ run
# files area). Mặc định 20 phút như idle expiry phía provider của backend hosted; 0 = tắt. Trần 24 giờ.
DEFAULT_IDLE_TTL_SECONDS = 1200
IDLE_TTL_CEILING = 86_400
# Kích thước tmpfs `/tmp` trong container (byte): rootfs read-only, code chỉ ghi được /work và /tmp này.
TMPFS_TMP_BYTES = 64 * 1024 * 1024
# Trần số process trong container: chặn fork bomb.
PIDS_LIMIT = 128
# Backend agentcore: thời gian sống của session (AWS StartCodeInterpreterSession: 1–28800 giây, mặc định của AWS 900).
DEFAULT_AGENTCORE_SESSION_TIMEOUT_SECONDS = 3600
AGENTCORE_SESSION_TIMEOUT_CEILING = 28_800


@dataclass(frozen=True)
class SandboxSettings:
    backend: str
    max_file_bytes: int
    max_files_per_run: int
    retention_hours: int
    workspace_dir: str = ""
    image: str = DEFAULT_IMAGE
    cpu: float = DEFAULT_CPU
    memory_mb: int = DEFAULT_MEMORY_MB
    exec_timeout_seconds: int = DEFAULT_EXEC_TIMEOUT_SECONDS
    max_output_chars: int = DEFAULT_MAX_OUTPUT_CHARS
    idle_ttl_seconds: int = DEFAULT_IDLE_TTL_SECONDS
    agentcore_interpreter_id: str = ""
    agentcore_region: str = ""
    agentcore_session_timeout_seconds: int = DEFAULT_AGENTCORE_SESSION_TIMEOUT_SECONDS

    @property
    def enabled(self) -> bool:
        return self.backend != OFF

    @property
    def exec_mode(self) -> bool:
        """Backend `docker`/`agentcore`: code chạy như tool call thường, platform là bên chạy (Spec 031 §2, Spec 124 §3)."""
        return self.backend in EXEC_BACKENDS


def sandbox_backend() -> str:
    raw = os.environ.get(BACKEND_ENV, "").strip()
    if not raw:
        # Spec 031 §2 (Q2): local mặc định docker (sandbox tự host); môi trường khác tắt trừ khi cấu hình tường minh.
        return DOCKER if deployment_environment() == "local" else OFF
    if raw not in BACKENDS:
        raise ConfigurationError(f"{BACKEND_ENV} phải là một trong: {', '.join(BACKENDS)}")
    return raw


def _bounded(name: str, default: int, ceiling: int) -> int:
    value = positive_number(name, integer=True, default=str(default))
    if value > ceiling:
        raise ConfigurationError(f"{name} không được vượt {ceiling}")
    return value


def _bounded_float(name: str, default: float, ceiling: float) -> float:
    value = positive_number(name, default=str(default))
    if value > ceiling:
        raise ConfigurationError(f"{name} không được vượt {ceiling}")
    return value


def retention_hours() -> int:
    raw = os.environ.get(RETENTION_ENV, str(DEFAULT_RETENTION_HOURS)).strip()
    try:
        value = int(raw)
    except ValueError:
        raise ConfigurationError(f"{RETENTION_ENV} phải là số nguyên từ 0 tới {MAX_RETENTION_HOURS}") from None
    if not 0 <= value <= MAX_RETENTION_HOURS:
        raise ConfigurationError(f"{RETENTION_ENV} phải là số nguyên từ 0 tới {MAX_RETENTION_HOURS}")
    return value


def _workspace_dir() -> str:
    raw = os.environ.get(WORKSPACE_DIR_ENV, "").strip()
    if not raw:
        return sandbox_data_dir()
    if "\x00" in raw:
        raise ConfigurationError(f"{WORKSPACE_DIR_ENV} không hợp lệ")
    return raw


def _image() -> str:
    raw = os.environ.get(IMAGE_ENV, "").strip()
    if not raw:
        return DEFAULT_IMAGE
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._:/-")
    if not set(raw) <= allowed or raw.startswith(("-", "/")):
        raise ConfigurationError(f"{IMAGE_ENV} không hợp lệ")
    return raw


def _idle_ttl_seconds(exec_timeout_seconds: int) -> int:
    """Idle TTL của container backend docker; 0 = tắt. Bật (> 0) thì phải ≥ exec timeout: mốc lần dùng cuối được bump
    trước khi chạy, lần chạy đang thực hiện luôn có `updated_at` mới hơn TTL nên job dọn không hủy nhầm container."""
    raw = os.environ.get(IDLE_TTL_ENV, "").strip()
    if not raw:
        return DEFAULT_IDLE_TTL_SECONDS
    try:
        value = int(raw)
    except ValueError:
        raise ConfigurationError(f"{IDLE_TTL_ENV} phải là số nguyên từ 0 tới {IDLE_TTL_CEILING}") from None
    if not 0 <= value <= IDLE_TTL_CEILING:
        raise ConfigurationError(f"{IDLE_TTL_ENV} phải là số nguyên từ 0 tới {IDLE_TTL_CEILING}")
    if 0 < value < exec_timeout_seconds:
        raise ConfigurationError(f"{IDLE_TTL_ENV} phải ≥ {EXEC_TIMEOUT_ENV} khi bật (> 0)")
    return value


def _agentcore(backend: str, exec_timeout_seconds: int) -> dict:
    """Cấu hình backend agentcore; backend khác không đọc các biến này."""
    if backend != AGENTCORE:
        return {}
    interpreter = os.environ.get(AGENTCORE_INTERPRETER_ENV, "").strip()
    if not interpreter:
        raise ConfigurationError(f"{AGENTCORE_INTERPRETER_ENV} bắt buộc khi {BACKEND_ENV}={AGENTCORE}")
    if not set(interpreter) <= set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._:/-"):
        raise ConfigurationError(f"{AGENTCORE_INTERPRETER_ENV} không hợp lệ")
    region = (os.environ.get(AGENTCORE_REGION_ENV, "").strip() or os.environ.get("AWS_REGION", "").strip()
              or os.environ.get("AWS_DEFAULT_REGION", "").strip())
    if not region:
        raise ConfigurationError(f"{AGENTCORE_REGION_ENV} (hoặc AWS_REGION) bắt buộc khi {BACKEND_ENV}={AGENTCORE}")
    timeout = _bounded(AGENTCORE_SESSION_TIMEOUT_ENV, DEFAULT_AGENTCORE_SESSION_TIMEOUT_SECONDS,
                       AGENTCORE_SESSION_TIMEOUT_CEILING)
    if timeout < exec_timeout_seconds:
        raise ConfigurationError(f"{AGENTCORE_SESSION_TIMEOUT_ENV} phải ≥ {EXEC_TIMEOUT_ENV}")
    return {"agentcore_interpreter_id": interpreter, "agentcore_region": region,
            "agentcore_session_timeout_seconds": timeout}


def sandbox_settings() -> SandboxSettings:
    exec_timeout = _bounded(EXEC_TIMEOUT_ENV, DEFAULT_EXEC_TIMEOUT_SECONDS, EXEC_TIMEOUT_CEILING)
    backend = sandbox_backend()
    return SandboxSettings(
        backend=backend,
        max_file_bytes=_bounded(MAX_FILE_BYTES_ENV, DEFAULT_MAX_FILE_BYTES, MAX_FILE_BYTES_CEILING),
        max_files_per_run=_bounded(MAX_FILES_ENV, DEFAULT_MAX_FILES, MAX_FILES_CEILING),
        retention_hours=retention_hours(),
        workspace_dir=_workspace_dir(),
        image=_image(),
        cpu=_bounded_float(CPU_ENV, DEFAULT_CPU, CPU_CEILING),
        memory_mb=_bounded(MEMORY_MB_ENV, DEFAULT_MEMORY_MB, MEMORY_MB_CEILING),
        exec_timeout_seconds=exec_timeout,
        max_output_chars=_bounded(MAX_OUTPUT_ENV, DEFAULT_MAX_OUTPUT_CHARS, MAX_OUTPUT_CHARS_CEILING),
        idle_ttl_seconds=_idle_ttl_seconds(exec_timeout),
        **_agentcore(backend, exec_timeout),
    )

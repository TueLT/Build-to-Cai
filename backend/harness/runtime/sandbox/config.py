"""Cấu hình sandbox chạy code (Spec 024 §3, ADR 007): đọc từ environment, có validation và trần.

- `CAI_SANDBOX_BACKEND`: `openai_code_interpreter` | `off`. Không đặt: bật (`openai_code_interpreter`) ở
  `CAI_ENV=local`, tắt ở môi trường khác. `off` thì Template bind `code_sandbox` bị từ chối lúc seed/lưu
  (`template.validate`), không lặng lẽ bỏ qua.
- `CAI_SANDBOX_MAX_FILE_BYTES`: trần byte của một file của run (kết quả tool `result: file`, file sandbox sinh ra).
- `CAI_SANDBOX_MAX_FILES_PER_RUN`: số file tối đa **một run** (một agent trong cây) được tạo (R-03, 04/10/2026; trước đó
  tính cho cả cây). Cả cây run (một request) còn chặn ở `MAX_FILES_PER_TREE`, trần cứng của platform không đổi bằng env.
- `CAI_SANDBOX_FILE_RETENTION_HOURS`: giữ file đã upload lên provider bao nhiêu giờ sau khi cây run kết thúc
  (0 = xóa ngay ở lượt dọn kế tiếp của worker).

Giá trị sai thì API/worker/seed dừng với lỗi rõ ràng (không echo giá trị environment).
"""

import os
from dataclasses import dataclass

from runtime_config import ConfigurationError, deployment_environment, positive_number

BACKEND_ENV = "CAI_SANDBOX_BACKEND"
MAX_FILE_BYTES_ENV = "CAI_SANDBOX_MAX_FILE_BYTES"
MAX_FILES_ENV = "CAI_SANDBOX_MAX_FILES_PER_RUN"
RETENTION_ENV = "CAI_SANDBOX_FILE_RETENTION_HOURS"

OPENAI_CODE_INTERPRETER = "openai_code_interpreter"
OFF = "off"
BACKENDS = (OPENAI_CODE_INTERPRETER, OFF)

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


@dataclass(frozen=True)
class SandboxSettings:
    backend: str
    max_file_bytes: int
    max_files_per_run: int
    retention_hours: int

    @property
    def enabled(self) -> bool:
        return self.backend != OFF


def sandbox_backend() -> str:
    raw = os.environ.get(BACKEND_ENV, "").strip()
    if not raw:
        return OPENAI_CODE_INTERPRETER if deployment_environment() == "local" else OFF
    if raw not in BACKENDS:
        raise ConfigurationError(f"{BACKEND_ENV} phải là một trong: {', '.join(BACKENDS)}")
    return raw


def _bounded(name: str, default: int, ceiling: int) -> int:
    value = positive_number(name, integer=True, default=str(default))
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


def sandbox_settings() -> SandboxSettings:
    return SandboxSettings(
        backend=sandbox_backend(),
        max_file_bytes=_bounded(MAX_FILE_BYTES_ENV, DEFAULT_MAX_FILE_BYTES, MAX_FILE_BYTES_CEILING),
        max_files_per_run=_bounded(MAX_FILES_ENV, DEFAULT_MAX_FILES, MAX_FILES_CEILING),
        retention_hours=retention_hours(),
    )

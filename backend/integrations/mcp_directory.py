"""Danh mục connector MCP của deployment (Spec 016 §2): allowlist server và nguồn cho trang "Kết nối".

Deployment khai danh mục trong một file YAML theo môi trường, đường dẫn qua `CAI_MCP_DIRECTORY_FILE`
(tương đối thì tính từ gốc repo; local: `configs/environments/local/mcp-directory.yaml`). Danh mục thay
`CAI_MCP_ALLOWED_SERVERS` của Spec 012: origin được phép = origin của các mục trong danh mục. Không đặt
biến = danh mục rỗng = không server nào được phép (fail closed như trước). Egress guard của Spec 012 §4
(HTTPS, http chỉ loopback ở local/test, chặn địa chỉ nội bộ, cùng origin, timeout, trần byte) giữ nguyên
trong `mcp_client`.

Định dạng:

```yaml
connectors:
  - connector_id: google-workspace        # ^[a-z][a-z0-9-]{0,62}$, duy nhất
    name: Google Drive và Sheets
    description: Đọc file được share cho service account của org (chỉ đọc)
    url: http://127.0.0.1:8766/mcp        # endpoint Streamable HTTP; không userinfo/query/fragment
    auth_ref: env:MCP_GOOGLE_TOKEN        # tùy chọn: bearer token, giá trị đọc từ env lúc gọi
    risk_tier: RX                         # tier ghi vào binding khi bật (R | RX, mặc định RX)
    org_oauth: true                       # tùy chọn (Spec 018): server có luồng kết nối tài khoản theo org
```

`org_oauth: true` (Spec 018) khai server hỗ trợ kết nối tài khoản của org qua OAuth, theo giao thức quản trị
`integrations.mcp_account` (`/admin/oauth/start|status|disconnect` cùng origin với `url`, bearer `auth_ref` + header
`X-Cai-Org-Id`). Bắt buộc có `auth_ref`: endpoint quản trị không được mở cho client không xác thực.

URL không phải secret (credential chỉ qua `auth_ref`). Template tham chiếu một mục bằng
`server_ref: directory:<connector_id>` (binding do trang "Kết nối" ghi); binding `env:NAME` cũ vẫn chạy
nếu origin của URL nằm trong danh mục.
"""

import os
import threading
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator, model_validator

from template.connectors import CONNECTOR_ID_PATTERN, ENV_REF_PATTERN

DIRECTORY_FILE_ENV = "CAI_MCP_DIRECTORY_FILE"
REPO_ROOT = Path(__file__).resolve().parents[2]
# Trần số mục: danh mục do người vận hành viết tay, không phải dữ liệu người dùng.
MAX_ENTRIES = 50


class DirectoryError(ValueError):
    """Danh mục sai cấu hình; message không chứa giá trị secret."""


class DirectoryEntry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    connector_id: Annotated[str, StringConstraints(pattern=CONNECTOR_ID_PATTERN)]
    name: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    description: Annotated[str, StringConstraints(max_length=1000)] = ""
    url: Annotated[str, StringConstraints(min_length=1, max_length=2000)]
    auth_ref: Annotated[str, StringConstraints(pattern=ENV_REF_PATTERN)] | None = None
    risk_tier: Literal["R", "RX"] = "RX"
    org_oauth: bool = False

    @model_validator(mode="after")
    def _oauth_needs_auth(self) -> "DirectoryEntry":
        if self.org_oauth and self.auth_ref is None:
            raise ValueError("org_oauth: true cần auth_ref (bearer token tới endpoint quản trị của server)")
        return self

    @field_validator("url")
    @classmethod
    def _url(cls, value: str) -> str:
        parts = urlsplit(value.strip())
        if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
            raise ValueError("url phải là URL http(s)")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("url không được chứa userinfo, query hay fragment (credential chỉ qua auth_ref)")
        return value.strip()

    @property
    def origin(self) -> str:
        from integrations.mcp_client import normalize_origin  # tránh vòng import lúc nạp module

        return normalize_origin(self.url)


class McpDirectory(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    connectors: tuple[DirectoryEntry, ...] = Field(default=(), max_length=MAX_ENTRIES)

    @field_validator("connectors")
    @classmethod
    def _unique(cls, value: tuple[DirectoryEntry, ...]) -> tuple[DirectoryEntry, ...]:
        seen: set[str] = set()
        for entry in value:
            if entry.connector_id in seen:
                raise ValueError(f"connector_id '{entry.connector_id}' khai trùng")
            seen.add(entry.connector_id)
        return value

    def get(self, connector_id: str) -> DirectoryEntry | None:
        return next((entry for entry in self.connectors if entry.connector_id == connector_id), None)

    def origins(self) -> frozenset[str]:
        return frozenset(entry.origin for entry in self.connectors)


EMPTY = McpDirectory()
_cache: dict[tuple[str, int, int], McpDirectory] = {}
_lock = threading.Lock()


def directory_path() -> Path | None:
    raw = os.environ.get(DIRECTORY_FILE_ENV, "").strip()
    if not raw:
        return None
    path = Path(raw)
    return path if path.is_absolute() else REPO_ROOT / path


def parse_directory(text: str, *, label: str = "danh mục MCP") -> McpDirectory:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        raise DirectoryError(f"{label}: YAML không hợp lệ") from None
    if data is None:
        return EMPTY
    try:
        return McpDirectory.model_validate(data)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in exc.errors())
        raise DirectoryError(f"{label} không hợp lệ: {problems}") from None


def load_directory() -> McpDirectory:
    """Danh mục hiện hành; đọc lại khi file đổi (mtime/size) để sửa file không cần khởi động lại."""
    path = directory_path()
    if path is None:
        return EMPTY
    try:
        stat = path.stat()
    except OSError:
        raise DirectoryError(f"không đọc được file {DIRECTORY_FILE_ENV} ({path.name})") from None
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    with _lock:
        cached = _cache.get(key)
    if cached is not None:
        return cached
    directory = parse_directory(path.read_text(encoding="utf-8"), label=f"{DIRECTORY_FILE_ENV} ({path.name})")
    with _lock:
        _cache.clear()
        _cache[key] = directory
    return directory

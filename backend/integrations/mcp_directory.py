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
    user_oauth: true                      # tùy chọn (Spec 032): tài khoản riêng của từng người
    default_account_mode: personal        # Spec 175: bắt buộc khi có cả org_oauth và user_oauth (personal | shared)
    listed: true                          # Spec 175: false = ẩn khỏi trang Kết nối, chỉ cho binding cũ chạy tiếp
    internal: false                       # tùy chọn (Spec 130 §9): endpoint trong mạng riêng của deployment
    allow_write: false                    # tùy chọn (Spec 022): cho Template bind tool ghi W/X (mặc định false)
    preview_tool: sheets_preview_write    # tùy chọn (Spec 032): tool xem trước (dry-run) cho thẻ duyệt tool ghi
    max_output_chars: 20000               # tùy chọn (Spec 022 §3): giới hạn riêng của connector
    max_response_bytes: 2000000           #   (không khai = env chung CAI_MCP_MAX_OUTPUT_CHARS,
    timeout_seconds: 30                   #   CAI_MCP_MAX_RESPONSE_BYTES, CAI_MCP_TIMEOUT_SECONDS)
    resource_scope:                       # tùy chọn (Spec 039): loại phạm vi tài nguyên server tự kiểm
      kind: folders                       #   tên loại (hiển thị, kiểm cấu hình)
      header: X-Cai-Allowed-Folders       #   header mang id đã resolve (bắt đầu X-Cai-)
      required: false                     #   true: lời gọi không có phạm vi bị từ chối (fail closed)
    tool_prefixes: [facebook_, instagram_] # tùy chọn (Spec 132): chỉ tool có tên bắt đầu bằng các tiền tố này
    human_approval: true                  # tùy chọn (Spec 132, plan B3): mọi tool ghi luôn chờ người duyệt
    picker: true                          # tùy chọn (Spec 131 §5): server có trang chọn file (Google Picker)
    reuse_tools: [export_x, describe_x]   # tùy chọn (Spec 052): tool (tên ở server) được tái dùng kết quả trong một request
    url_args: [url]                       # tùy chọn (Spec 111 §6): đối số là URL phải đã thấy trong hội thoại/dữ liệu đã đọc
    reuse_cover_args:                     # tùy chọn (R-03): arg của tool trong reuse_tools → loại, cho tái dùng file phủ
      columns: columns
      filters: filters
      limit: limit
```

`reuse_tools` (Spec 052 B2): công tắc tái dùng kết quả theo **từng tool** của deployment (Template không có trường này).
Ngoài công tắc vẫn cần: binding tier R/RX, manifest đã pin khai `readOnlyHint` + `idempotentHint` (annotation do server
khai nên không đủ một mình), kết quả gốc `ok`, không bị cắt, và connector khai `data_version` trong `_meta` của kết quả.

`reuse_cover_args` (R-03): deployment khai ngữ nghĩa vài arg của tool `result: file` để một file đã export trong request
**phủ** lời gọi mới hẹp hơn (tái dùng file, không gọi server, không tính trần file). Loại: `columns` = danh sách cột
(chuỗi cách dấu phẩy hoặc mảng; rỗng = mọi cột), `filters` = lọc bằng/nằm trong theo cột trên từng dòng kết quả (object
JSON hoặc chuỗi JSON `{"cot": giá_trị | [giá_trị, …]}`; rỗng = không lọc), `limit` = trần số dòng. File gốc phủ khi: mọi
arg khác bằng nhau (thiếu = mặc định của inputSchema), cột cần có trong file, mỗi lọc của file gốc cũng có ở lời gọi mới
với tập giá trị con, cột của lọc hẹp hơn có trong file, và `meta.truncated` của file gốc là `false` (khi đó `limit` không
đổi kết quả). Model nhận file gốc kèm ghi chú lọc lại trong sandbox. Chỉ khai cho tool mà lọc/chọn cột áp trên dòng kết quả.

`resource_scope` (Spec 039): agent khai `connector_scopes.<connector_id>.read|write` trong Template; gateway tính phạm vi
hiệu lực mỗi lần gọi (`integrations.tool_scopes`) và gửi trong `header`. Mục không khai thì agent không khai phạm vi cho
mục đó được (seed/validate báo lỗi, lời gọi bị từ chối).

`human_approval` (Spec 132 §5, plan B3): sàn duyệt của deployment cho connector đăng bài, chi tiền hay nhắn khách hàng:
mọi effect gọi tool ghi của mục đi đường người duyệt, Template khai `approval: auto` cũng không hạ được (bộ duyệt tự động
không bao giờ duyệt thay).

`url_args` (Spec 111 §6): tên đối số (của mọi tool của mục) mang URL trang mà server sẽ mở, như `url` của `web_fetch`.
cAI chỉ gọi khi URL đã có nguyên văn trong tin của requester hoặc trong dữ liệu run đã đọc (kết quả tìm kiếm, trang đã
đọc, tài liệu, file), để model bị prompt injection không ghép dữ liệu riêng vào URL gửi ra ngoài
(`harness.runtime.url_provenance`); chưa thấy → lỗi `url_not_seen`, không gọi server. Mục nào cho agent mở URL bất kỳ
(đọc web, trình duyệt) đều nên khai.

`allow_write` (Spec 022 §1) là trần của deployment: mục không khai `allow_write: true` thì seed/validate Template
bind tool tier W/X trỏ tới mục đó bị từ chối, và gate lúc gọi cũng từ chối (fail closed) nếu mục bị đổi về `false`.
Binding `server_ref: env:NAME` không có mục danh mục nên không bao giờ ghi được.

Giới hạn theo connector (Spec 022 §3) không được vượt trần cứng của platform: `CAI_MCP_MAX_OUTPUT_CHARS_CEILING`,
`CAI_MCP_MAX_RESPONSE_BYTES_CEILING`, `CAI_MCP_TIMEOUT_SECONDS_CEILING` (số dương, validate như ADR 007); vượt trần
→ lỗi lúc load danh mục.

`internal: true` (Spec 130 §9.7): server chạy trong mạng riêng của deployment (ECS Service Connect, ví dụ
`http://mcp-google:8766/mcp`): mục này được trỏ tới địa chỉ nội bộ và dùng `http` ở mọi môi trường. Mục khác vẫn theo
egress guard (HTTPS, chặn địa chỉ nội bộ ngoài local/test). Chỉ người vận hành viết danh mục nên cờ không mở SSRF cho
dữ liệu người dùng; đừng bật cho server bên ngoài.

`org_oauth: true` (Spec 018) khai server hỗ trợ kết nối tài khoản của org qua OAuth, theo giao thức quản trị
`integrations.mcp_account` (`/admin/oauth/start|status|disconnect` cùng origin với `url`, bearer `auth_ref` + header
`X-Cai-Org-Id`). Bắt buộc có `auth_ref`: endpoint quản trị không được mở cho client không xác thực.

Chế độ tài khoản (Spec 175 §1): `user_oauth: true` = mục có chế độ **Cá nhân** (agent dùng tài khoản của người hỏi),
`org_oauth: true` = có chế độ **Dùng chung** (tài khoản của tổ chức). Mục có cả hai thì khai `default_account_mode`;
admin của org gốc chọn chế độ (`org_connector_modes`), không chọn thì theo mặc định. Mục chỉ một cờ thì chế độ là cờ đó.
`listed: false`: mục không hiện ở trang Kết nối và không bật được; chỉ để binding của Template version cũ đã ghim chạy tiếp
(`google-personal` sau khi gộp vào `google-workspace`).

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

from runtime_config import ConfigurationError, positive_number
from template.connectors import CONNECTOR_ID_PATTERN, ENV_REF_PATTERN

DIRECTORY_FILE_ENV = "CAI_MCP_DIRECTORY_FILE"
# Trần cứng của platform cho giới hạn theo connector (Spec 022 §3). Đề xuất, chưa chốt: giá trị khởi điểm
# (xem .env.example).
OUTPUT_CHARS_CEILING_ENV = "CAI_MCP_MAX_OUTPUT_CHARS_CEILING"
RESPONSE_BYTES_CEILING_ENV = "CAI_MCP_MAX_RESPONSE_BYTES_CEILING"
TIMEOUT_CEILING_ENV = "CAI_MCP_TIMEOUT_SECONDS_CEILING"
DEFAULT_OUTPUT_CHARS_CEILING = "50000"
DEFAULT_RESPONSE_BYTES_CEILING = "5000000"
DEFAULT_TIMEOUT_CEILING = "120"
REPO_ROOT = Path(__file__).resolve().parents[2]
# Trần số mục: danh mục do người vận hành viết tay, không phải dữ liệu người dùng.
MAX_ENTRIES = 50


# Spec 175: chế độ tài khoản của connector.
PERSONAL = "personal"
SHARED = "shared"
AccountMode = Literal["personal", "shared"]


class DirectoryError(ValueError):
    """Danh mục sai cấu hình; message không chứa giá trị secret."""


# Header do platform tự đặt (Spec 018): phạm vi tài nguyên không được dùng trùng.
RESERVED_SCOPE_HEADERS = frozenset({"x-cai-org-id"})


class ResourceScopeDecl(BaseModel):
    """Loại phạm vi tài nguyên connector hỗ trợ (Spec 039) và cách cAI truyền phạm vi hiệu lực cho server.

    `kind`: tên loại (ví dụ `folders` của Google) để hiển thị và kiểm cấu hình.
    `header`: header HTTP mang danh sách id đã resolve, nối bằng dấu phẩy (bắt đầu `X-Cai-`, không trùng header platform);
    server tự kiểm tài nguyên của lời gọi nằm trong phạm vi. `required: true`: lời gọi không có phạm vi (agent không khai,
    binding không khai) bị từ chối thay vì gọi không giới hạn.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,31}$")]
    header: Annotated[str, StringConstraints(pattern=r"^X-Cai-[A-Za-z0-9-]{1,60}$")]
    required: bool = False

    @field_validator("header")
    @classmethod
    def _not_reserved(cls, value: str) -> str:
        if value.lower() in RESERVED_SCOPE_HEADERS:
            raise ValueError(f"header {value} do platform đặt, không dùng cho phạm vi tài nguyên")
        return value


class DirectoryEntry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    connector_id: Annotated[str, StringConstraints(pattern=CONNECTOR_ID_PATTERN)]
    name: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    description: Annotated[str, StringConstraints(max_length=1000)] = ""
    url: Annotated[str, StringConstraints(min_length=1, max_length=2000)]
    auth_ref: Annotated[str, StringConstraints(pattern=ENV_REF_PATTERN)] | None = None
    risk_tier: Literal["R", "RX"] = "RX"
    org_oauth: bool = False
    # Spec 032: connector có account Google cá nhân theo từng người dùng (token phía server theo (org, subject)).
    user_oauth: bool = False
    # Spec 175 §1: chế độ mặc định khi mục có cả hai loại tài khoản; mục một loại thì là loại đó.
    default_account_mode: AccountMode | None = None
    # Spec 175 §1: false = ẩn khỏi trang Kết nối và không bật được (binding cũ đã ghim vẫn chạy).
    listed: bool = True
    # Spec 022: trần ghi của deployment; Template không vượt được.
    allow_write: bool = False
    # Spec 130 §9.7: endpoint trong mạng riêng của deployment (bỏ chặn địa chỉ nội bộ và cho http với riêng mục này).
    internal: bool = False
    # Spec 032 §3: tool chỉ đọc của server trả bản xem trước (dry-run) của một lời gọi tool ghi, đối số
    # `{tool: <tên tool ghi>, args: <chuỗi JSON>}`; cAI gọi lúc tạo đề xuất effect `kind: tool` để thẻ duyệt có diff.
    preview_tool: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.-]{1,128}$")] | None = None
    # Spec 022 §3: giới hạn riêng; None = env chung. Trần kiểm ở `parse_directory`.
    max_output_chars: int | None = Field(default=None, gt=0)
    max_response_bytes: int | None = Field(default=None, gt=0)
    timeout_seconds: float | None = Field(default=None, gt=0)
    # Spec 039: loại phạm vi tài nguyên server hỗ trợ (agent khai `connector_scopes` cho mục này); None = không hỗ trợ.
    resource_scope: ResourceScopeDecl | None = None
    # Spec 132 §1: server phục vụ nhiều product (Meta: Page + quảng cáo) → mục chỉ liệt kê và bật được tool có tên bắt
    # đầu bằng một trong các tiền tố này; rỗng = mọi tool của server.
    tool_prefixes: tuple[Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,40}$")], ...] = Field(
        default=(), max_length=10)
    # Spec 132 §5 (plan B3): tool ghi của mục luôn chờ người duyệt; Template không hạ xuống bộ duyệt tự động được.
    human_approval: bool = False
    # Spec 131 §5: server có trang chọn file (`/admin/picker/start`, Google Picker cho hồ sơ `drive.file`); FE hiện nút
    # "Chọn file cho cAI" trên dòng tài khoản. Chỉ cho mục có tài khoản (org_oauth/user_oauth).
    picker: bool = False
    # Spec 052 B2: tool (tên ở server) được tái dùng kết quả đọc trong một request; rỗng = không tái dùng.
    reuse_tools: tuple[Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.-]{1,128}$")], ...] = ()
    # R-03: tên arg → loại, để file `result: file` đã có phủ lời gọi mới hẹp hơn (xem docstring module); rỗng = chỉ tái
    # dùng lời gọi trùng hệt.
    # Spec 111 §6: đối số mang URL server sẽ mở; URL phải đã thấy trong tin requester/dữ liệu run đã đọc. Rỗng = không kiểm.
    url_args: tuple[Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.-]{1,128}$")], ...] = Field(
        default=(), max_length=10)
    reuse_cover_args: dict[Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.-]{1,128}$")],
                           Literal["columns", "filters", "limit"]] = Field(default_factory=dict, max_length=20)

    @model_validator(mode="after")
    def _oauth_needs_auth(self) -> "DirectoryEntry":
        if (self.org_oauth or self.user_oauth) and self.auth_ref is None:
            raise ValueError("org_oauth/user_oauth: true cần auth_ref (bearer token tới endpoint quản trị của server)")
        modes = self.account_modes
        if len(modes) == 2 and self.default_account_mode is None:
            raise ValueError("mục có cả org_oauth và user_oauth cần default_account_mode (personal | shared)")
        if self.default_account_mode is not None and self.default_account_mode not in modes:
            raise ValueError(f"default_account_mode '{self.default_account_mode}' cần "
                             f"{'user_oauth' if self.default_account_mode == PERSONAL else 'org_oauth'}: true")
        if self.picker and not (self.org_oauth or self.user_oauth):
            raise ValueError("picker: true cần org_oauth hoặc user_oauth (chọn file theo tài khoản đã kết nối)")
        return self

    @property
    def account_modes(self) -> tuple[str, ...]:
        """Chế độ tài khoản mục hỗ trợ (Spec 175 §1): `personal` (user_oauth), `shared` (org_oauth); rỗng = không có."""
        return tuple(mode for mode, on in ((PERSONAL, self.user_oauth), (SHARED, self.org_oauth)) if on)

    @property
    def default_mode(self) -> str | None:
        modes = self.account_modes
        return self.default_account_mode or (modes[0] if modes else None)

    def mode_for(self, chosen: str | None) -> str | None:
        """Chế độ hiệu lực: chế độ admin đã chọn nếu mục còn hỗ trợ, không thì mặc định; None = mục không có tài khoản."""
        return chosen if chosen in self.account_modes else self.default_mode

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

    def internal_origins(self) -> frozenset[str]:
        """Origin chỉ của mục `internal: true` (một origin vừa có mục internal vừa có mục thường thì không tính)."""
        public = {entry.origin for entry in self.connectors if not entry.internal}
        return frozenset(entry.origin for entry in self.connectors if entry.internal and entry.origin not in public)


EMPTY = McpDirectory()
_cache: dict[tuple, McpDirectory] = {}
_lock = threading.Lock()


def directory_path() -> Path | None:
    raw = os.environ.get(DIRECTORY_FILE_ENV, "").strip()
    if not raw:
        return None
    path = Path(raw)
    return path if path.is_absolute() else REPO_ROOT / path


def limit_ceilings() -> dict[str, float]:
    """Trần cứng của platform cho `max_output_chars`, `max_response_bytes`, `timeout_seconds` (Spec 022 §3)."""
    try:
        return {
            "max_output_chars": positive_number(OUTPUT_CHARS_CEILING_ENV, integer=True,
                                                default=DEFAULT_OUTPUT_CHARS_CEILING),
            "max_response_bytes": positive_number(RESPONSE_BYTES_CEILING_ENV, integer=True,
                                                  default=DEFAULT_RESPONSE_BYTES_CEILING),
            "timeout_seconds": positive_number(TIMEOUT_CEILING_ENV, default=DEFAULT_TIMEOUT_CEILING),
        }
    except ConfigurationError as error:
        raise DirectoryError(str(error)) from None


CEILING_ENVS = {"max_output_chars": OUTPUT_CHARS_CEILING_ENV, "max_response_bytes": RESPONSE_BYTES_CEILING_ENV,
                "timeout_seconds": TIMEOUT_CEILING_ENV}


def _ceiling_problems(directory: McpDirectory, ceilings: dict[str, float]) -> list[str]:
    problems = []
    for index, entry in enumerate(directory.connectors):
        for name, ceiling in ceilings.items():
            value = getattr(entry, name)
            if value is not None and value > ceiling:
                problems.append(f"connectors.{index}.{name}: {value} vượt trần {CEILING_ENVS[name]}={ceiling:g}")
    return problems


def parse_directory(text: str, *, label: str = "danh mục MCP") -> McpDirectory:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        raise DirectoryError(f"{label}: YAML không hợp lệ") from None
    if data is None:
        return EMPTY
    try:
        directory = McpDirectory.model_validate(data)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in exc.errors())
        raise DirectoryError(f"{label} không hợp lệ: {problems}") from None
    problems = _ceiling_problems(directory, limit_ceilings())
    if problems:
        raise DirectoryError(f"{label} không hợp lệ: {'; '.join(problems)}")
    return directory


def load_directory() -> McpDirectory:
    """Danh mục hiện hành; đọc lại khi file đổi (mtime/size) để sửa file không cần khởi động lại."""
    path = directory_path()
    if path is None:
        return EMPTY
    try:
        stat = path.stat()
    except OSError:
        raise DirectoryError(f"không đọc được file {DIRECTORY_FILE_ENV} ({path.name})") from None
    # Trần nằm trong khóa cache: đổi env trần thì kiểm lại danh mục.
    key = (str(path), stat.st_mtime_ns, stat.st_size, tuple(sorted(limit_ceilings().items())))
    with _lock:
        cached = _cache.get(key)
    if cached is not None:
        return cached
    directory = parse_directory(path.read_text(encoding="utf-8"), label=f"{DIRECTORY_FILE_ENV} ({path.name})")
    with _lock:
        _cache.clear()
        _cache[key] = directory
    return directory

"""Connector library tối thiểu mà Template được phép binding (ADR 009 §2).

Connector là code của platform; Template chỉ chọn connector và khai tham số. Mỗi connector có
model tham số riêng (field lạ bị từ chối) và phạm vi dùng: nguồn corpus, nguồn `metrics_query`, hoặc
tool connector (`tool`: tool ID ngoài built-in, ADR 011 D2). Thêm loại connector mới là ngoại lệ duy
nhất của isolation rule, cần sửa file này.

Spec 032: `workspace_drive` (corpus từ Drive qua MCP server Google của deployment, token của org — thay cách cũ
`google_drive` dùng refresh token ingestion riêng, ADR 008, vẫn giữ cho Template khác) và `allowed_folders` của binding
`mcp` (giới hạn thư mục phía server Google).
"""

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

# Tham chiếu môi trường: giá trị thật lấy lúc chạy, không nằm trong Template.
ENV_REF_PATTERN = r"^env:[A-Z][A-Z0-9_]*$"
EnvRef = Annotated[str, StringConstraints(pattern=ENV_REF_PATTERN)]
# Mục trong danh mục connector của deployment (Spec 016 §2): `directory:<connector_id>`.
CONNECTOR_ID_PATTERN = r"^[a-z][a-z0-9-]{0,62}$"
DIRECTORY_REF_PREFIX = "directory:"
SERVER_REF_PATTERN = r"^(env:[A-Z][A-Z0-9_]*|directory:[a-z][a-z0-9-]{0,62})$"
ServerRef = Annotated[str, StringConstraints(pattern=SERVER_REF_PATTERN)]

Usage = Literal["corpus", "metrics", "tool"]


class _Params(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _inside_fixtures(value: str) -> str:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or "\\" in value or not value.startswith("fixtures/"):
        raise ValueError("path phải là đường dẫn tương đối trong fixtures/")
    return value


class FixtureFileParams(_Params):
    """File dữ liệu tổng hợp nằm trong `fixtures/` của chính Template."""

    path: str

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        return _inside_fixtures(value)


class GoogleDriveParams(_Params):
    """Cách cũ (ADR 008): thư mục Drive đọc bằng refresh token ingestion riêng (`CAI_GOOGLE_INGESTION_*`)."""

    folder_ref: EnvRef


# Id thư mục/file Drive, hoặc `env:NAME` (giá trị lấy lúc chạy, Spec 032).
DRIVE_REF_PATTERN = r"^(env:[A-Z][A-Z0-9_]*|[A-Za-z0-9_-]{1,200})$"
DriveRef = Annotated[str, StringConstraints(pattern=DRIVE_REF_PATTERN)]
DirectoryRef = Annotated[str, StringConstraints(pattern=r"^directory:[a-z][a-z0-9-]{0,62}$")]
MAX_FOLDER_REFS = 20
MAX_FILE_REFS = 50
# Spec 039: tham chiếu tài nguyên trong phạm vi agent (`connector_scopes`) — cùng dạng id Drive (chữ, số, `_`, `-`; không
# có dấu phẩy vì danh sách đi trong một header) hoặc `env:NAME`. Loại tài nguyên do mục danh mục connector khai.
SCOPE_REF_PATTERN = DRIVE_REF_PATTERN
MAX_SCOPE_REFS = MAX_FOLDER_REFS
# Loại file đọc được của corpus Drive (Spec 034): Google Docs, Google Sheets, file text (`text/*`).
DriveFileType = Literal["document", "spreadsheet", "text"]


class WorkspaceDriveParams(_Params):
    """Corpus từ Google Docs/Sheets/file text trên Drive qua MCP server Google của deployment (Spec 032 §1).

    Đọc bằng kết nối Google của org (trang Kết nối, Spec 018) — không dùng refresh token ingestion riêng. `server_ref`
    là mục danh mục connector (`directory:<id>`, bearer lấy từ `auth_ref` của mục). Nguồn là `folder_id` (mọi Docs/
    Sheets/text trực tiếp trong thư mục; `recursive: true` thì cả thư mục con) hoặc `file_ids`; nhận `env:NAME`.
    `file_types` (Spec 034, tùy chọn, chỉ với `folder_id`): chỉ nạp các loại khai (`document`, `spreadsheet`, `text`) —
    thư mục của phòng ban để Docs cạnh Sheets thì corpus chỉ lấy Docs; không khai = mọi loại đọc được (hành vi cũ).
    Nội dung nạp lúc seed và khi làm mới (`POST /corpora/{id}/refresh`) thành snapshot trong DB; run ghim snapshot.
    """

    server_ref: DirectoryRef
    folder_id: DriveRef | None = None
    file_ids: tuple[DriveRef, ...] | None = Field(default=None, min_length=1, max_length=MAX_FILE_REFS)
    recursive: bool = False
    file_types: tuple[DriveFileType, ...] | None = Field(default=None, min_length=1, max_length=3)

    @model_validator(mode="after")
    def _one_source(self) -> "WorkspaceDriveParams":
        if (self.folder_id is None) == (self.file_ids is None):
            raise ValueError("khai đúng một trong folder_id hoặc file_ids")
        if self.recursive and self.folder_id is None:
            raise ValueError("recursive chỉ dùng với folder_id")
        if self.file_types is not None:
            if self.folder_id is None:
                raise ValueError("file_types chỉ dùng với folder_id (file_ids đã chọn đúng file)")
            if len(set(self.file_types)) != len(self.file_types):
                raise ValueError("file_types không được trùng")
        return self

    @property
    def directory_id(self) -> str:
        return self.server_ref[len(DIRECTORY_REF_PREFIX):]


class GoogleSheetsParams(_Params):
    """Bảng số liệu trên Sheets; schema do Template khai (Spec 009 §6).

    Header của Sheet là `row_id, date, <dimensions...>, metric_id, value`; `dimensions` là tên cột
    chiều, cách nhau bằng dấu phẩy. `definitions` là file JSON trong `fixtures/` của Template:
    `{"version": ..., "definitions": {"<metric_id>": {"unit", "formula_ref", "baseline_value"?}}}`.
    """

    spreadsheet_ref: EnvRef
    range: str | None = None
    dimensions: Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_-]*(,[A-Za-z][A-Za-z0-9_-]*)*$")]
    definitions: str

    @field_validator("definitions")
    @classmethod
    def _definitions(cls, value: str) -> str:
        return _inside_fixtures(value)

    @property
    def dimension_columns(self) -> tuple[str, ...]:
        return tuple(self.dimensions.split(","))


# Tên tool phía MCP server (MCP spec: 1–128 ký tự chữ, số, `_`, `-`, `.`).
REMOTE_TOOL_PATTERN = r"^[A-Za-z0-9_.-]{1,128}$"


# Tier ghi (Spec 022 §1): W = ghi có thể hoàn tác, X = ghi không hoàn tác / tác động lớn.
WRITE_TIERS = frozenset({"W", "X"})
# Spec 091 §1: thứ tự tier để so với sàn suy ra từ annotation (Template chỉ được bằng hoặc cao hơn).
TIER_ORDER = {"R": 0, "RX": 1, "W": 2, "X": 3}


def derived_tier(annotations: dict) -> str | None:
    """Sàn tier từ annotation MCP của server (Spec 091 §1, ADR 017), áp mặc định MCP cho trường thiếu
    (`destructiveHint` true, `openWorldHint` true). Server không khai `readOnlyHint` → None (không có sàn), trừ khi khai
    `destructiveHint: true` (tự nhận là tool phá dữ liệu → X)."""
    read_only = annotations.get("readOnlyHint")
    if read_only is True:
        return "R" if annotations.get("openWorldHint") is False else "RX"
    if read_only is False:
        return "W" if annotations.get("destructiveHint") is False else "X"
    return "X" if annotations.get("destructiveHint") is True else None


def default_tier(annotations: dict, read_floor: str | None = None) -> str:
    """Tier điền vào binding không khai `risk_tier`: sàn suy ra (không có sàn → X); tool đọc lấy tier cao hơn giữa sàn
    và `read_floor` (tier R/RX của mục danh mục, như khi bật connector)."""
    tier = derived_tier(annotations) or "X"
    if tier not in WRITE_TIERS and read_floor is not None and TIER_ORDER[read_floor] > TIER_ORDER[tier]:
        return read_floor
    return tier


def below_floor(tier: str, annotations: dict) -> bool:
    """`risk_tier` khai thấp hơn sàn suy ra từ annotation (Template không được hạ, ADR 011 D8)."""
    floor = derived_tier(annotations)
    return floor is not None and TIER_ORDER[tier] < TIER_ORDER[floor]


def outward(annotations: dict) -> bool:
    """Tool ghi chạm ra ngoài org (`openWorldHint` true hoặc thiếu, mặc định MCP) → effect luôn cần người (Spec 091 §3)."""
    return annotations.get("openWorldHint") is not False


class McpParams(_Params):
    """Tool của một MCP server qua Streamable HTTP (Spec 012 §1).

    URL server là tham chiếu `env:NAME` hoặc một mục của danh mục connector deployment
    (`directory:<connector_id>`, Spec 016); bearer token chỉ là `env:NAME`. Giá trị đọc lúc discover/gọi,
    không nằm trong Template, prompt, log hay audit. `risk_tier` (R: đọc nội bộ, RX: đọc từ ngoài, W/X: ghi — Spec
    022) tùy chọn từ Spec 091: không khai thì platform điền tier suy ra từ annotation khi pin manifest (`default_tier`);
    khai thì không thấp hơn sàn đó. Tool W/X chỉ chạy qua effect sau khi được duyệt, và chỉ trên mục danh mục khai
    `allow_write: true`. Chưa điền tier (`None`) thì coi là tool ghi (không gọi trực tiếp được).

    `allowed_folders` (Spec 032 §2): danh sách id thư mục (hoặc `env:NAME`) mà tool chỉ được thấy/ghi trong đó. cAI gửi
    danh sách đã resolve trong header `X-Cai-Allowed-Folders` của mọi request của binding (model không sửa được); server
    Google kiểm file nằm trong cây thư mục đó. Biến `env:` chưa đặt → lời gọi bị từ chối (`config_error`), không mở
    rộng quyền. Không khai = hành vi cũ (tài khoản thấy gì thì tool thấy nấy).

    Spec 039: cách nên dùng là khai tool **một lần** (không `allowed_folders`) và khai phạm vi theo agent
    (`AgentMember.connector_scopes`); `allowed_folders` của binding vẫn nhận (tương thích), có cả hai thì phạm vi hiệu
    lực là giao theo id (`integrations.tool_scopes`).
    """

    server_ref: ServerRef
    remote_tool: Annotated[str, StringConstraints(pattern=REMOTE_TOOL_PATTERN)]
    auth_ref: EnvRef | None = None
    risk_tier: Literal["R", "RX", "W", "X"] | None = None
    # Spec 032: loại account của server khi gọi tool — `org` (mặc định, account chung của org, bỏ qua subject) hoặc
    # `user` (account cá nhân của requester; cAI gửi `X-Cai-Subject-Id` = initiator của run, thiếu → fail closed).
    account: Literal["org", "user"] = "org"
    allowed_folders: tuple[DriveRef, ...] | None = Field(default=None, min_length=1, max_length=MAX_FOLDER_REFS)

    @property
    def writes(self) -> bool:
        return self.risk_tier is None or self.risk_tier in WRITE_TIERS

    @property
    def directory_id(self) -> str | None:
        """`connector_id` khi `server_ref` là mục danh mục; None với `env:NAME`."""
        if self.server_ref.startswith(DIRECTORY_REF_PREFIX):
            return self.server_ref[len(DIRECTORY_REF_PREFIX):]
        return None


@dataclass(frozen=True)
class ConnectorSpec:
    params: type[_Params]
    usages: frozenset[str]


CONNECTORS: dict[str, ConnectorSpec] = {
    "fixture_file": ConnectorSpec(FixtureFileParams, frozenset({"corpus", "metrics"})),
    "google_drive": ConnectorSpec(GoogleDriveParams, frozenset({"corpus"})),
    "workspace_drive": ConnectorSpec(WorkspaceDriveParams, frozenset({"corpus"})),
    "google_sheets": ConnectorSpec(GoogleSheetsParams, frozenset({"metrics"})),
    "mcp": ConnectorSpec(McpParams, frozenset({"tool"})),
}

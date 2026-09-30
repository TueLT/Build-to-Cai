"""Connector library tối thiểu mà Template được phép binding (ADR 009 §2).

Connector là code của platform; Template chỉ chọn connector và khai tham số. Mỗi connector có
model tham số riêng (field lạ bị từ chối) và phạm vi dùng: nguồn corpus, nguồn `read_metrics`, hoặc
tool connector (`tool`: tool ID ngoài built-in, ADR 011 D2). Thêm loại connector mới là ngoại lệ duy
nhất của isolation rule, cần sửa file này.
"""

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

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
    folder_ref: EnvRef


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


class McpParams(_Params):
    """Tool của một MCP server qua Streamable HTTP (Spec 012 §1).

    URL server là tham chiếu `env:NAME` hoặc một mục của danh mục connector deployment
    (`directory:<connector_id>`, Spec 016); bearer token chỉ là `env:NAME`. Giá trị đọc lúc discover/gọi,
    không nằm trong Template, prompt, log hay audit. `risk_tier` do Template khai (R: đọc nội bộ, RX: đọc từ
    ngoài, W/X: ghi — Spec 022). Tool W/X chỉ chạy qua effect `kind: tool` sau khi con người duyệt, và chỉ trên
    mục danh mục khai `allow_write: true`. Annotation của server không cấp hay hạ tier.
    """

    server_ref: ServerRef
    remote_tool: Annotated[str, StringConstraints(pattern=REMOTE_TOOL_PATTERN)]
    auth_ref: EnvRef | None = None
    risk_tier: Literal["R", "RX", "W", "X"]
    # Spec 032: loại account của server khi gọi tool — `org` (mặc định, account chung của org, bỏ qua subject) hoặc
    # `user` (account cá nhân của requester; cAI gửi `X-Cai-Subject-Id` = initiator của run, thiếu → fail closed).
    account: Literal["org", "user"] = "org"

    @property
    def writes(self) -> bool:
        return self.risk_tier in WRITE_TIERS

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
    "google_sheets": ConnectorSpec(GoogleSheetsParams, frozenset({"metrics"})),
    "mcp": ConnectorSpec(McpParams, frozenset({"tool"})),
}

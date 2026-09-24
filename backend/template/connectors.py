"""Connector library tối thiểu mà Template được phép binding (ADR 009 §2).

Connector là code của platform; Template chỉ chọn connector và khai tham số. Mỗi connector có
model tham số riêng (field lạ bị từ chối) và phạm vi dùng: nguồn corpus và/hoặc nguồn `read_metrics`.
Thêm loại connector mới là ngoại lệ duy nhất của isolation rule, cần sửa file này.
"""

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

# Tham chiếu môi trường: giá trị thật lấy lúc chạy, không nằm trong Template.
ENV_REF_PATTERN = r"^env:[A-Z][A-Z0-9_]*$"
EnvRef = Annotated[str, StringConstraints(pattern=ENV_REF_PATTERN)]

Usage = Literal["corpus", "metrics"]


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


@dataclass(frozen=True)
class ConnectorSpec:
    params: type[_Params]
    usages: frozenset[str]


CONNECTORS: dict[str, ConnectorSpec] = {
    "fixture_file": ConnectorSpec(FixtureFileParams, frozenset({"corpus", "metrics"})),
    "google_drive": ConnectorSpec(GoogleDriveParams, frozenset({"corpus"})),
    "google_sheets": ConnectorSpec(GoogleSheetsParams, frozenset({"metrics"})),
}

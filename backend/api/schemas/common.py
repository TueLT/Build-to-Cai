"""Kiểu dùng chung cho wire contract tuần 1 (Spec 004 §1)."""

from datetime import datetime, timedelta
from typing import Annotated

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field


class ContractModel(BaseModel):
    """Base cho mọi model trên wire: field lạ bị reject, không nhận org_id ngầm."""

    model_config = ConfigDict(extra="forbid")


class CommandModel(ContractModel):
    """Body của mutation; unknown fields bị reject theo Spec 004 §1."""


def _require_utc(value: datetime) -> datetime:
    if value.utcoffset() != timedelta(0):
        raise ValueError("timestamp phải là UTC (offset +00:00)")
    return value


# ID là chuỗi opaque; client không suy luận cấu trúc.
OpaqueId = Annotated[str, Field(min_length=1)]
# Timestamp RFC3339 bắt buộc có timezone và phải là UTC.
UtcDatetime = Annotated[AwareDatetime, AfterValidator(_require_utc)]
# Version/revision/sequence là số nguyên không âm; chưa chốt giá trị khởi đầu.
Version = Annotated[int, Field(ge=0)]
Revision = Annotated[int, Field(ge=0)]
Sequence = Annotated[int, Field(ge=0)]
# Pagination cursor opaque; lifetime chưa chốt (Spec 004 §1).
Cursor = Annotated[str, Field(min_length=1)]


class ErrorBody(ContractModel):
    """Error shape chung; danh sách `code` cuối chưa chốt nên để chuỗi mở."""

    code: str = Field(min_length=1)
    message: str
    correlation_id: OpaqueId
    retryable: bool

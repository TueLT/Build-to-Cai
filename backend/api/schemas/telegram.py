"""View và command Telegram gateway (Spec 024): liên kết tài khoản và resolve định danh.

Không trả token hay nội dung tin nhắn; `code` chỉ tồn tại ở response của tạo code và ở body của
lần xác nhận duy nhất.
"""

from typing import Literal

from pydantic import Field

from api.schemas.common import ContractModel, OpaqueId, UtcDatetime

Channel = Literal["telegram"]


class LinkedIdentityView(ContractModel):
    """Một binding của viewer: kênh, id phía kênh và tên hiển thị phía kênh."""

    channel: Channel
    external_id: str = Field(min_length=1, max_length=64)
    display_name: str = Field(min_length=0, max_length=128)
    linked_at: UtcDatetime


class LinkStatusView(ContractModel):
    items: list[LinkedIdentityView]


class LinkCodeView(ContractModel):
    """Code một lần; hết hạn sau ~10 phút, chỉ hiện một lần duy nhất."""

    code: str = Field(min_length=1, max_length=32)
    expires_at: UtcDatetime


class ConfirmLinkCommand(ContractModel):
    """Gateway gửi sau khi user `/start <code>` trong DM bot; `display_name` là tên phía Telegram."""

    code: str = Field(min_length=1, max_length=64)
    channel: Channel
    external_id: str = Field(min_length=1, max_length=64)
    display_name: str = Field(min_length=0, max_length=128, default="")


class ConfirmLinkView(ContractModel):
    """Binding vừa ghi; gateway dùng để cache ánh xạ telegram id → principal."""

    channel: Channel
    external_id: str = Field(min_length=1, max_length=64)
    principal_id: OpaqueId
    org_id: OpaqueId


class ResolvedIdentityView(ContractModel):
    """Kết quả tra binding của gateway; không thấy → 404 che tồn tại."""

    channel: Channel
    external_id: str = Field(min_length=1, max_length=64)
    principal_id: OpaqueId
    org_id: OpaqueId
    display_name: str = Field(min_length=0, max_length=128)

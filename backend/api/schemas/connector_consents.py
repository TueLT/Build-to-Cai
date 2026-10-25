"""View và command đồng ý cho agent dùng tài khoản riêng (Spec 164 §7)."""

from typing import Literal

from pydantic import Field

from api.schemas.common import CommandModel, ContractModel, OpaqueId, UtcDatetime

ConsentScope = Literal["once", "always"]


class ConnectorConsentView(ContractModel):
    consent_id: str
    connector_id: str
    connector_name: str
    agent_id: str | None = Field(description="null = mọi agent")
    agent_name: str | None = None
    scope: ConsentScope
    conversation_id: str | None = None
    expires_at: UtcDatetime | None = None
    used: bool = Field(default=False, description="`once` đã gắn vào một lượt (đã dùng)")
    created_at: UtcDatetime


class ConsentsRevokedView(ContractModel):
    revoked: int = Field(ge=0, description="Số đồng ý đã thu hồi (0 = chưa có đồng ý nào)")


class ConnectorConsentsView(ContractModel):
    items: list[ConnectorConsentView] = Field(description="Đồng ý `always` của tôi")
    once: list[ConnectorConsentView] = Field(
        description="Đồng ý `once` của tôi trong hội thoại `conversation_id` (đã dùng hay chưa, mới nhất trước, tối đa 50; "
                    "rỗng khi không truyền): thẻ \"Cho phép\" đã trả lời thì không vẽ lại")


class GrantConsentCommand(CommandModel):
    agent_id: OpaqueId | None = Field(default=None, description="null = mọi agent (chỉ với `always`)")
    scope: ConsentScope
    conversation_id: OpaqueId | None = Field(default=None, description="Bắt buộc với `once`: hội thoại của thẻ")

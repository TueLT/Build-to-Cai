"""View và command trang "Kết nối" (Spec 016 §3): danh mục connector MCP của deployment cho org.

Không trả URL đầy đủ hay credential: chỉ origin đã chuẩn hóa của mục danh mục.
"""

from typing import Literal

from pydantic import Field

from api.schemas.common import CommandModel, ContractModel, OpaqueId, UtcDatetime, Version

Reachability = Literal["reachable", "unreachable", "blocked", "misconfigured"]
RiskTier = Literal["R", "RX"]
# Lý do một tool của server không bind được (mã ổn định để FE dịch).
UnbindableReason = Literal["destructive_hint", "unsupported_schema", "tool_id_invalid", "tool_id_conflict"]


class ConnectorToolView(ContractModel):
    tool_id: OpaqueId
    remote_tool: str | None = None
    bound_agents: list[OpaqueId]


class ConnectorView(ContractModel):
    """Một mục danh mục: đã bật cho org chưa (có binding trong Template hiện hành), truy cập được không."""

    connector_id: OpaqueId
    name: str
    description: str
    origin: str
    risk_tier: RiskTier
    enabled: bool
    tools: list[ConnectorToolView]
    reachability: Reachability
    error_code: str | None = None
    latency_ms: int | None = None
    checked_at: UtcDatetime | None = None


class ConnectorDirectoryView(ContractModel):
    template_version: Version
    items: list[ConnectorView]


class ConnectorPreviewTool(ContractModel):
    remote_tool: str
    # Tool ID sẽ ghi vào `tools.yaml` khi bật.
    tool_id: str
    description: str
    # Annotation server tự khai: chỉ để hiển thị, không cấp gì.
    read_only_hint: bool | None = None
    bindable: bool
    reason: UnbindableReason | None = None


class ConnectorPreviewView(ContractModel):
    """Kết quả `initialize` + `tools/list` qua egress guard; `manifest_digest` gửi lại khi bật."""

    connector_id: OpaqueId
    origin: str
    template_version: Version
    manifest_digest: OpaqueId
    enabled: bool
    tools: list[ConnectorPreviewTool]


class EnableConnectorCommand(CommandModel):
    expected_template_version: Version
    manifest_digest: OpaqueId
    # Tên tool phía server (`remote_tool`) admin đã chọn trong bản xem trước.
    tools: list[OpaqueId] = Field(min_length=1, max_length=50)


class DisableConnectorCommand(CommandModel):
    expected_template_version: Version


class ConnectorReceipt(ContractModel):
    """Kết quả bật/tắt: Template version mới đã đặt hiện hành."""

    connector_id: OpaqueId
    template_version: Version
    enabled: bool
    tool_ids: list[OpaqueId]
    # Tắt: agent bị gỡ tool của connector trong cùng version.
    removed_from_agents: list[OpaqueId]

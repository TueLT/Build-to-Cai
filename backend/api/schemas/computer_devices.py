"""View và command của máy tính của chính người dùng (Spec 173 §8).

Không bao giờ trả token máy, hash token hay địa chỉ relay. Token máy chỉ có trong trả lời của `POST /helper/pair` (một
lần, cho helper).
"""

from typing import Annotated, Literal

from pydantic import Field

from api.schemas.common import CommandModel, ContractModel, OpaqueId, UtcDatetime

DeviceId = Annotated[str, Field(pattern=r"^cd_[a-f0-9]{32}$")]
DeviceName = Annotated[str, Field(min_length=1, max_length=80)]
SiteName = Annotated[str, Field(min_length=1, max_length=253)]


class ComputerDeviceView(ContractModel):
    """Một máy đã ghép. `online`: helper đang nối (nhịp trong 90 giây)."""

    device_id: DeviceId
    principal_id: OpaqueId
    name: str
    platform: str | None = None
    helper_version: str | None = None
    status: Literal["active", "revoked"]
    online: bool
    connected_at: UtcDatetime | None = None
    last_seen_at: UtcDatetime | None = None
    created_at: UtcDatetime
    revoked_at: UtcDatetime | None = None


class ComputerDevicesView(ContractModel):
    items: list[ComputerDeviceView]


class DevicePairingView(ContractModel):
    """Mã ghép một lần (`ABCD-EFGH`), dán vào `cai-helper pair --code`."""

    code: Annotated[str, Field(pattern=r"^[0-9A-Z]{4}-[0-9A-Z]{4}$")]
    expires_at: UtcDatetime


class RenameDeviceCommand(CommandModel):
    name: DeviceName


class DeviceRevokedReceipt(ContractModel):
    device_id: DeviceId
    revoked: bool


class DeviceSiteView(ContractModel):
    site: str
    created_at: UtcDatetime


class DeviceSitesView(ContractModel):
    items: list[DeviceSiteView]


class AddDeviceSiteCommand(CommandModel):
    """Host hoặc site (`www.` bỏ đi; cho phép cả subdomain)."""

    site: SiteName


class DeviceSiteReceipt(ContractModel):
    site: str
    items: list[DeviceSiteView]
    removed: bool | None = None


class ConversationDeviceView(ContractModel):
    """Máy dùng cho hội thoại (None = máy cloud) và các máy của người gọi để chọn."""

    device: ComputerDeviceView | None = None
    devices: list[ComputerDeviceView]


class SelectConversationDeviceCommand(CommandModel):
    device_id: DeviceId | None = None


class HelperPairCommand(CommandModel):
    code: Annotated[str, Field(min_length=8, max_length=16)]
    name: Annotated[str, Field(max_length=80)] | None = None
    platform: Annotated[str, Field(max_length=40)] | None = None
    version: Annotated[str, Field(max_length=40)] | None = None


class HelperPairReceipt(ContractModel):
    device_id: DeviceId
    token: str
    name: str

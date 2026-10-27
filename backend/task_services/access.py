"""Mục nào của app người gọi dùng được (Spec 140 §11, PR 8b): một lần gọi `GET /me/access` thay cho các lần gọi thử trả
403 mỗi khi mở app (Quản trị, Tickets, Model, Khóa API, phần quản trị Kết nối, Dữ liệu, Mạng máy tính, Tổ chức) — console không
còn lỗi, bớt 5–8 request.

- Mỗi cờ gọi đúng đường kiểm quyền của route nó đại diện (probe `can_*` của chính service đó), nên cờ không lệch khỏi route;
  mọi decision vẫn được audit như khi gọi route.
- Cờ chỉ để giao diện ẩn/hiện mục; route vẫn tự kiểm quyền. Usage (`/settings/usage`) và cấu hình role (`/admin/roles`)
  cùng quyền `admin.view` với dashboard nên dùng cờ `admin`.
"""
from task_services.admin import AdminServices
from task_services.computer import ComputerServices
from task_services.connectors import ConnectorServices
from task_services.data_rights import DataRightsServices
from task_services.model_settings import ModelSettingsServices
from task_services.org_settings import OrgSettingsServices
from task_services.platform import PlatformServices
from task_services.provider_keys import ProviderKeyServices
from task_services.tickets import TicketServices


class AccessServices:
    def __init__(self, services: PlatformServices):
        self.services = services

    def get(self, caller: str) -> dict[str, bool]:
        tickets = TicketServices(self.services).capabilities(caller)
        return {
            "admin": AdminServices(self.services).can_view(caller),
            "tickets": tickets["can_create"] or tickets["can_manage"],
            "model_settings": ModelSettingsServices(self.services).can_read(caller),
            "provider_keys": ProviderKeyServices(self.services).can_list(caller),
            "connectors_admin": ConnectorServices(self.services).can_list(caller),
            "data_export": DataRightsServices(self.services).can_export(caller),
            "computer_policy": ComputerServices(self.services).can_manage_policy(caller),
            "org_settings": OrgSettingsServices(self.services).can_manage(caller),
        }

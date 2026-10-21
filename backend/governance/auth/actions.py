"""Registry action/resource tuần 1 (Spec 005 §3); phân loại do code quyết, không tin LLM."""

from dataclasses import dataclass
from enum import StrEnum


class ResourceType(StrEnum):
    CONVERSATION = "conversation"
    AGENT = "agent"
    ROUTINE = "routine"
    REQUEST = "request"
    TASK = "task"
    SOURCE = "source"
    KNOWLEDGE = "knowledge"
    REPORT = "report"
    APPROVAL = "approval"
    EFFECT = "effect"
    NOTIFICATION = "notification"
    # Tool connector (ADR 011 D7, Spec 012 §5): resource `tool:<tool_id>`.
    TOOL = "tool"
    # Dashboard quản trị của một org (Spec 013 §1): resource_id = org_id; Template khai `org:<org_id>`.
    ADMIN = "admin"
    # Danh mục connector của org (Spec 016 §3): resource_id = org_id; Template khai `org:<org_id>`.
    CONNECTOR = "connector"
    # Liên kết định danh ngoài của một principal (ADR 012 D4, Spec 027): resource_id = principal_id
    # chủ sở hữu; owner rule S2 cấp cho chính mình, Template không khai action này.
    IDENTITY = "identity"
    # Tùy chọn cá nhân của một principal (Spec 040: agent ghim): resource_id = principal_id chủ sở hữu; owner rule S2
    # cấp cho chính mình, Template không khai action này.
    PREFERENCE = "preference"
    # Kho memory bền của một agent (Spec 054): resource_id = agent_id; Template khai `agent:<agent_id>`.
    MEMORY = "memory"
    # Quản trị role của org (tab Role config, Spec 056): resource_id = org_id; Template khai `org:<org_id>`.
    ROLE = "role"
    # Yêu cầu sửa Template gửi admin duyệt (Spec 058): resource_id = org_id; Template khai `org:<org_id>`.
    TEMPLATE = "template"
    # Ticket yêu cầu thay đổi của org (Spec 065): resource_id = org_id; Template khai `org:<org_id>`.
    TICKET = "ticket"
    # Org con (space) của một org gốc (Spec 087 §6): resource_id = org_id của org cha; Template khai `org:self`.
    SPACE = "space"
    # Góp ý trong app của một principal (Spec 140 §7): resource_id = principal_id người gửi; owner rule S2 cấp cho chính
    # mình, Template không khai action này.
    FEEDBACK = "feedback"


class ActionKind(StrEnum):
    READ = "read"
    # Chạy agent: kiểm requester ∩ agent ∩ scope nhưng không bind digest, vì không có
    # nội dung nào được human duyệt trước; effect phía sau tự có digest (Project Lead 19/09).
    EXECUTION = "execution"
    EFFECT = "effect"


class Action(StrEnum):
    CONVERSATION_READ = "conversation.read"
    CONVERSATION_CREATE = "conversation.create"
    CONVERSATION_WRITE = "conversation.write"
    AGENT_EXECUTE = "agent.execute"
    AGENT_READ = "agent.read"
    AGENT_CONFIGURE = "agent.configure"
    # Tạo agent mới trong org (Spec 014 §1): resource_id = org_id; Template khai `org:<org_id>`.
    AGENT_CREATE = "agent.create"
    ROUTINE_READ = "routine.read"
    ROUTINE_CONFIGURE = "routine.configure"
    ROUTINE_TRIGGER = "routine.trigger"
    REQUEST_READ = "request.read"
    REQUEST_CANCEL = "request.cancel"
    REQUEST_REPLY = "request.reply"
    TASK_READ = "task.read"
    TASK_CREATE = "task.create"
    SOURCE_READ = "source.read"
    KNOWLEDGE_RETRIEVE = "knowledge.retrieve"
    REPORT_PUBLISH = "report.publish"
    APPROVAL_READ = "approval.read"
    APPROVAL_DECIDE = "approval.decide"
    EFFECT_READ = "effect.read"
    NOTIFICATION_READ = "notification.read"
    NOTIFICATION_CREATE = "notification.create"
    NOTIFICATION_MARK_READ = "notification.mark_read"
    # Gọi tool connector (MCP M1); quyền đọc dữ liệu trả về vẫn là `source.read` (addendum P-A1, P-A2).
    TOOL_EXECUTE = "tool.execute"
    # Xem dashboard quản trị chỉ đọc của org (Spec 013 §1): chỉ metadata, không cấp quyền đọc nội dung.
    ADMIN_VIEW = "admin.view"
    # Bật/tắt connector trong danh mục của deployment cho org (Spec 016 §3): ghi Template version mới.
    CONNECTOR_MANAGE = "connector.manage"
    # Xem liên kết định danh ngoài của chính mình (ADR 012 D4, Spec 027): resource_id = principal_id.
    IDENTITY_READ = "identity.read"
    # Tạo code liên kết / xác nhận / gỡ liên kết định danh ngoài (ADR 012 D3–D4, Spec 027).
    IDENTITY_LINK = "identity.link"
    # Đọc / ghi tùy chọn cá nhân của chính mình (Spec 040: agent ghim): resource_id = principal_id.
    PREFERENCE_READ = "preference.read"
    PREFERENCE_WRITE = "preference.write"
    # Đọc / ghi kho memory của một agent từ ngoài run (Spec 054: route/FE xem, sửa): resource_id = agent_id.
    MEMORY_READ = "memory.read"
    MEMORY_WRITE = "memory.write"
    # Quản trị role + permission của org (Spec 056): xem/sửa/thêm/xóa role trong Template, mỗi lần lưu
    # ghi Template version mới; resource_id = org_id, Template khai `org:<org_id>`.
    ROLE_MANAGE = "role.manage"
    # Gửi yêu cầu sửa Template cho admin duyệt (Spec 058): người không có quyền ghi đề xuất thay đổi; thay đổi chỉ
    # được áp bằng quyền của admin sau khi duyệt. resource_id = org_id, Template khai `org:<org_id>`.
    TEMPLATE_PROPOSE = "template.propose"
    # Ticket (Spec 065): `ticket.create` tạo ticket và xem/bình luận ticket của chính mình; `ticket.manage` xem mọi ticket
    # của org, bình luận, đổi trạng thái. resource_id = org_id, Template khai `org:<org_id>`.
    TICKET_CREATE = "ticket.create"
    TICKET_MANAGE = "ticket.manage"
    # Mở và quản lý org con (space) từ màn Spaces của org cha (Spec 087 §6): chỉ số đếm, không đọc nội dung org con.
    # resource_id = org_id của org cha, Template khai `org:self`.
    SPACE_MANAGE = "space.manage"
    # Gửi góp ý trong app (Spec 140 §7): resource_id = principal_id của chính mình (owner rule S2).
    FEEDBACK_SUBMIT = "feedback.submit"


@dataclass(frozen=True)
class ActionSpec:
    resource_type: ResourceType
    kind: ActionKind

    @property
    def requires_payload_digest(self) -> bool:
        return self.kind is ActionKind.EFFECT


_READ = ActionKind.READ
_EXECUTION = ActionKind.EXECUTION
_EFFECT = ActionKind.EFFECT

ACTION_REGISTRY: dict[Action, ActionSpec] = {
    Action.CONVERSATION_READ: ActionSpec(ResourceType.CONVERSATION, _READ),
    Action.CONVERSATION_CREATE: ActionSpec(ResourceType.CONVERSATION, _EFFECT),
    Action.CONVERSATION_WRITE: ActionSpec(ResourceType.CONVERSATION, _EFFECT),
    Action.AGENT_EXECUTE: ActionSpec(ResourceType.AGENT, _EXECUTION),
    Action.AGENT_READ: ActionSpec(ResourceType.AGENT, _READ),
    Action.AGENT_CONFIGURE: ActionSpec(ResourceType.AGENT, _EFFECT),
    Action.AGENT_CREATE: ActionSpec(ResourceType.AGENT, _EFFECT),
    Action.ROUTINE_READ: ActionSpec(ResourceType.ROUTINE, _READ),
    Action.ROUTINE_CONFIGURE: ActionSpec(ResourceType.ROUTINE, _EFFECT),
    Action.ROUTINE_TRIGGER: ActionSpec(ResourceType.ROUTINE, _EFFECT),
    Action.REQUEST_READ: ActionSpec(ResourceType.REQUEST, _READ),
    Action.REQUEST_CANCEL: ActionSpec(ResourceType.REQUEST, _EFFECT),
    Action.REQUEST_REPLY: ActionSpec(ResourceType.REQUEST, _EFFECT),
    Action.TASK_READ: ActionSpec(ResourceType.TASK, _READ),
    Action.TASK_CREATE: ActionSpec(ResourceType.TASK, _EFFECT),
    Action.SOURCE_READ: ActionSpec(ResourceType.SOURCE, _READ),
    Action.KNOWLEDGE_RETRIEVE: ActionSpec(ResourceType.KNOWLEDGE, _READ),
    Action.REPORT_PUBLISH: ActionSpec(ResourceType.REPORT, _EFFECT),
    Action.APPROVAL_READ: ActionSpec(ResourceType.APPROVAL, _READ),
    Action.APPROVAL_DECIDE: ActionSpec(ResourceType.APPROVAL, _EFFECT),
    Action.EFFECT_READ: ActionSpec(ResourceType.EFFECT, _READ),
    Action.NOTIFICATION_READ: ActionSpec(ResourceType.NOTIFICATION, _READ),
    Action.NOTIFICATION_CREATE: ActionSpec(ResourceType.NOTIFICATION, _EFFECT),
    Action.NOTIFICATION_MARK_READ: ActionSpec(ResourceType.NOTIFICATION, _EFFECT),
    # Gọi tool chỉ đọc: requester ∩ agent ∩ scope như chạy agent, không bind digest (M1 không có tool ghi).
    Action.TOOL_EXECUTE: ActionSpec(ResourceType.TOOL, _EXECUTION),
    Action.ADMIN_VIEW: ActionSpec(ResourceType.ADMIN, _READ),
    Action.CONNECTOR_MANAGE: ActionSpec(ResourceType.CONNECTOR, _EFFECT),
    Action.IDENTITY_READ: ActionSpec(ResourceType.IDENTITY, _READ),
    Action.IDENTITY_LINK: ActionSpec(ResourceType.IDENTITY, _EFFECT),
    Action.PREFERENCE_READ: ActionSpec(ResourceType.PREFERENCE, _READ),
    Action.PREFERENCE_WRITE: ActionSpec(ResourceType.PREFERENCE, _EFFECT),
    # Memory của agent (Spec 054): đọc/ghi kho `/memories` của agent từ ngoài run (route/FE); trong run
    # vẫn là `source.read` trên tool `memory` sinh từ binding.
    Action.MEMORY_READ: ActionSpec(ResourceType.MEMORY, _READ),
    Action.MEMORY_WRITE: ActionSpec(ResourceType.MEMORY, _EFFECT),
    # Quản trị role của org (Spec 056): action effect nên mỗi lần lưu bind digest và cần Idempotency-Key.
    Action.ROLE_MANAGE: ActionSpec(ResourceType.ROLE, _EFFECT),
    # Gửi yêu cầu sửa Template (Spec 058): action effect nên bind digest của nội dung yêu cầu.
    Action.TEMPLATE_PROPOSE: ActionSpec(ResourceType.TEMPLATE, _EFFECT),
    # Ticket (Spec 065): không có nội dung nào được người duyệt trước (ticket chỉ là trao đổi, không đổi Template) nên
    # không bind digest, như chạy agent; thay đổi Template của ticket vẫn qua `template_update` (luôn người duyệt).
    Action.TICKET_CREATE: ActionSpec(ResourceType.TICKET, _EXECUTION),
    Action.TICKET_MANAGE: ActionSpec(ResourceType.TICKET, _EXECUTION),
    # Spaces (Spec 087 §6): mỗi thao tác ghi bind digest; xem danh sách cũng kiểm action này (chỉ người quản lý space).
    Action.SPACE_MANAGE: ActionSpec(ResourceType.SPACE, _EFFECT),
    # Góp ý (Spec 140 §7): chỉ là lời nhắn gửi admin, không đổi gì nên không bind digest, như tạo ticket.
    Action.FEEDBACK_SUBMIT: ActionSpec(ResourceType.FEEDBACK, _EXECUTION),
}


def lookup_action(value: object) -> tuple[Action, ActionSpec] | None:
    """Trả None khi action không nằm trong registry; caller phải deny."""
    try:
        action = Action(value)
    except (ValueError, TypeError):
        return None
    spec = ACTION_REGISTRY.get(action)
    if spec is None:
        return None
    return action, spec


def registry_snapshot() -> dict[str, dict[str, str]]:
    """Dạng dữ liệu của registry để tính policy_version."""
    return {
        action.value: {"resource_type": spec.resource_type.value, "kind": spec.kind.value}
        for action, spec in sorted(ACTION_REGISTRY.items())
    }

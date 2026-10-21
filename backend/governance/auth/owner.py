"""Platform rule S2 (Spec 009 §4, O5): owner luôn truy cập item của chính mình.

Item "của mình" là conversation, request, notification, routine của principal, approval mà
principal là người duyệt, trạng thái effect của run do principal khởi tạo và task được giao cho
principal hoặc do principal yêu cầu (assignee và requester đều là owner của task để đọc; assignee
gửi kết quả human task, requester hủy — Spec 009 §3, S4). Các resource
này mang ID của owner (quy ước `resource_id = principal_id`, xem `task_services.platform`), nên
rule được vật chất hóa thành grant theo principal lúc load policy (S8): evaluator giữ nguyên ngữ
nghĩa khớp chính xác, fail-closed. Membership của record (created_by, approver_ref, recipient...)
vẫn do PlatformServices kiểm; grant này không mở item của người khác.

Áp dụng cho mọi policy sinh từ Template (`template.policy`); policy viết tay (chỉ dùng trong test)
phải tự khai grant self nếu cần.
`task.read` xét resource_id = assignee_ref, và thêm resource_id = requester khi viewer là requester
của task (`PlatformServices._task_read_resources`); grant owner vì vậy chỉ mở task giao cho hoặc do
chính principal yêu cầu. Membership (requester/assignee) vẫn kiểm từ record.
"""

from governance.auth.actions import ACTION_REGISTRY, Action
from governance.auth.policy import Grant, PrincipalType

OWNER_ACTIONS: tuple[Action, ...] = (
    Action.CONVERSATION_READ,
    Action.CONVERSATION_CREATE,
    Action.CONVERSATION_WRITE,
    Action.REQUEST_READ,
    Action.REQUEST_REPLY,
    Action.REQUEST_CANCEL,
    Action.NOTIFICATION_READ,
    Action.NOTIFICATION_MARK_READ,
    Action.ROUTINE_READ,
    Action.ROUTINE_CONFIGURE,
    Action.ROUTINE_TRIGGER,
    Action.APPROVAL_READ,
    Action.APPROVAL_DECIDE,
    Action.EFFECT_READ,
    Action.TASK_READ,
    # Liên kết định danh ngoài (ADR 012 D4, Spec 027): ai cũng tự quản liên kết của chính mình,
    # không cần role; Template không khai action này.
    Action.IDENTITY_READ,
    Action.IDENTITY_LINK,
    # Tùy chọn cá nhân (Spec 040: agent ghim): ai cũng tự đọc/ghi của chính mình; Template không khai action này.
    Action.PREFERENCE_READ,
    Action.PREFERENCE_WRITE,
    # Góp ý trong app (Spec 140 §7): ai cũng gửi được dưới tên chính mình; Template không khai action này.
    Action.FEEDBACK_SUBMIT,
)

OWNER_GRANT_PREFIX = "platform:owner"


def owner_grants(principal_id: str) -> list[Grant]:
    """Grant owner của một user principal; resource_id là chính principal."""
    return [
        Grant(
            grant_id=f"{OWNER_GRANT_PREFIX}:{principal_id}:{action.value}",
            principal_type=PrincipalType.USER,
            principal_id=principal_id,
            action=action,
            resource_type=ACTION_REGISTRY[action].resource_type,
            resource_id=principal_id,
        )
        for action in OWNER_ACTIONS
    ]

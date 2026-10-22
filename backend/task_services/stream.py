"""Đọc outbox event cho một viewer cụ thể (Spec 004 §5, ADR 004 D02).

Ba quy tắc chi phối file này:

1. **Cursor không phải grant.** Cursor chỉ nói "đã xử lý tới delivery_seq nào"; mọi event, kể cả
   metadata, vẫn phải qua kiểm quyền của viewer *hiện tại* ở cả live lẫn replay. Quyền đổi giữa
   chừng thì lượt đọc kế tiếp áp dụng ngay vì mỗi lượt resolve lại context và policy.
2. **Cursor ràng buộc viewer/org.** Cursor mang org_id + viewer_id; đưa cursor của người khác
   (hay cursor sửa tay) thì không đọc được gì thêm, chỉ nhận `reset_required`.
3. **Không hở khi chuyển replay → live.** Chỉ có một biến cursor: mỗi lô đọc `delivery_seq >
   cursor` rồi đẩy cursor lên đúng seq lớn nhất *đã xét* (kể cả event bị lọc quyền), nên không
   có khoảng nào bị bỏ qua và cũng không lặp vô hạn ở event bị deny.

Event chỉ mang ref/identity; nội dung thật vẫn phải đọc lại bằng REST theo quyền hiện hành.
"""

import base64
import binascii
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from governance.auth.actions import Action, ResourceType
from governance.auth.context import ExecutionContext
from persistence import outbox
from persistence.audit import append_audit
from task_services.platform import Denied, PlatformServices

logger = logging.getLogger("cai.stream")
# Event có event_type không nằm trong EVENT_ACCESS: không đoán quyền, bỏ kèm log + audit (B7).
DROP_NO_ACCESS_RULE = "no_access_rule"

CURSOR_VERSION = "cai-stream-v1"
_CURSOR_SEPARATOR = "|"

AudienceKind = Literal["conversation", "user"]


@dataclass(frozen=True)
class EventAccess:
    """Quyền cần có để *thấy* một loại event; phải khớp quyền đọc view tương ứng ở REST.

    `action = None` nghĩa là chỉ cần đúng recipient, đúng như GET /notifications hiện tại.
    Stream không được lỏng hơn REST, và cũng không nên chặt hơn (sẽ giấu event mà viewer đọc được).
    """

    audience_kind: AudienceKind
    action: tuple[Action, ResourceType] | None = None


# Audience của event nằm ở cột `audience`: {"conversation_id": ...} hoặc {"user_ids": [...]}.
EVENT_ACCESS: dict[str, EventAccess] = {
    "message.created": EventAccess("conversation"),
    "request.status_changed": EventAccess("conversation"),
    "run.status_changed": EventAccess("conversation"),
    "assignment.completed": EventAccess("conversation"),
    "approval.requested": EventAccess("user", (Action.APPROVAL_READ, ResourceType.APPROVAL)),
    "approval.decided": EventAccess("user", (Action.APPROVAL_READ, ResourceType.APPROVAL)),
    "effect.status_changed": EventAccess("user", (Action.EFFECT_READ, ResourceType.EFFECT)),
    "task.created": EventAccess("user", (Action.TASK_READ, ResourceType.TASK)),
    "task.status_changed": EventAccess("user", (Action.TASK_READ, ResourceType.TASK)),
    "notification.created": EventAccess("user"),
    # Routine chỉ creator đọc được (GET /routines lọc theo creator + `routine.read` trên chính mình).
    "routine.changed": EventAccess("user", (Action.ROUTINE_READ, ResourceType.ROUTINE)),
    # Spec 025: dòng hoạt động của run theo conversation của run gốc — cùng quyền đọc run (GET /runs/{id} kế thừa
    # quyền đọc conversation). Q1/Q2: mọi người đọc được run thấy bước, args tool rút gọn, "Đang suy nghĩ…".
    "run.step_started": EventAccess("conversation"),
    "run.step_finished": EventAccess("conversation"),
    "tool.call_started": EventAccess("conversation"),
    "tool.call_finished": EventAccess("conversation"),
    "sandbox.exec": EventAccess("conversation"),
    "assignment.dispatched": EventAccess("conversation"),
    # Spec 054 §3: kế hoạch của run đổi — cùng quyền đọc run/kế hoạch (GET /runs/{id}/plan kế thừa quyền hội thoại).
    "run.plan_updated": EventAccess("conversation"),
}


# --- Phần thuần: cursor và audience ---


def encode_cursor(*, org_id: str, viewer_id: str, delivery_seq: int) -> str:
    """Cursor opaque với FE nhưng server đọc được; không ký vì cursor không cấp quyền gì."""
    raw = _CURSOR_SEPARATOR.join((CURSOR_VERSION, org_id, viewer_id, str(delivery_seq)))
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")


def decode_cursor(cursor: str, *, org_id: str, viewer_id: str) -> int | None:
    """delivery_seq của cursor, hoặc None khi cursor hỏng/không thuộc viewer này."""
    if not cursor:
        return None
    padding = "=" * (-len(cursor) % 4)
    try:
        raw = base64.urlsafe_b64decode(cursor + padding).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return None
    parts = raw.split(_CURSOR_SEPARATOR)
    if len(parts) != 4:
        return None
    version, cursor_org, cursor_viewer, seq = parts
    if version != CURSOR_VERSION or cursor_org != org_id or cursor_viewer != viewer_id:
        return None
    if not seq.isdigit():
        return None
    return int(seq)


def audience_subject(
    audience: Mapping[str, Any] | None, *, viewer_id: str
) -> tuple[AudienceKind, str] | None:
    """Viewer nằm trong audience nào; None nghĩa là không thuộc audience (deny, fail closed)."""
    if not isinstance(audience, Mapping):
        return None
    conversation_id = audience.get("conversation_id")
    user_ids = audience.get("user_ids")
    if isinstance(conversation_id, str) and conversation_id and user_ids is None:
        return ("conversation", conversation_id)
    if isinstance(user_ids, list) and conversation_id is None:
        return ("user", viewer_id) if viewer_id in user_ids else None
    return None


@dataclass(frozen=True)
class StartDecision:
    """Quyết định thuần cho lúc subscribe: bắt đầu từ seq nào và có phải reset không."""

    delivery_seq: int
    reset_required: bool


def start_decision(
    raw_cursor: str | None,
    *,
    org_id: str,
    viewer_id: str,
    head_seq: int,
    expired_below_seq: int,
) -> StartDecision:
    """Bootstrap (không cursor) bắt đầu ở head; cursor lạ/quá hạn/vượt head → reset_required."""
    if raw_cursor is None:
        return StartDecision(head_seq, reset_required=False)
    seq = decode_cursor(raw_cursor, org_id=org_id, viewer_id=viewer_id)
    if seq is None or seq > head_seq or seq < expired_below_seq:
        return StartDecision(head_seq, reset_required=True)
    return StartDecision(seq, reset_required=False)


# --- Phần cần DB/policy ---


@dataclass(frozen=True)
class VisibleEvent:
    delivery_seq: int
    cursor: str
    row: dict[str, Any]


@dataclass(frozen=True)
class StreamStart:
    cursor: str
    delivery_seq: int
    reset_required: bool
    org_id: str | None = None


@dataclass(frozen=True)
class StreamBatch:
    events: list[VisibleEvent]
    cursor: str
    delivery_seq: int
    # Lô có kiểm lại danh tính viewer (False: nhịp im lặng của org đã biết, xem `next_batch`).
    identity_checked: bool = True


class StreamService:
    """Trả event mà viewer hiện tại được phép thấy, kèm cursor mới."""

    def __init__(self, services: PlatformServices, *, retention: timedelta) -> None:
        self._services = services
        self._engine = services.engine
        self._retention = retention

    def start(self, verified_user_id: str, raw_cursor: str | None) -> StreamStart:
        context = self._services.viewer(verified_user_id)
        decision = start_decision(
            raw_cursor,
            org_id=context.org_id,
            viewer_id=verified_user_id,
            head_seq=outbox.stream_head(self._engine, org_id=context.org_id),
            expired_below_seq=outbox.expired_below(
                self._engine, org_id=context.org_id, cutoff=datetime.now(UTC) - self._retention
            ),
        )
        return StreamStart(
            cursor=encode_cursor(
                org_id=context.org_id, viewer_id=verified_user_id, delivery_seq=decision.delivery_seq
            ),
            delivery_seq=decision.delivery_seq,
            reset_required=decision.reset_required,
            org_id=context.org_id,
        )

    def next_batch(self, verified_user_id: str, *, after_seq: int, limit: int, org_id: str | None = None,
                   check_identity: bool = True) -> StreamBatch:
        """Kiểm lại danh tính và quyền mỗi lô có event: quyền bị thu hồi có hiệu lực ngay ở lô kế tiếp.

        `org_id` là org của stream lúc mở: đọc outbox của org đó trước, rồi mới resolve danh tính (danh tính giờ thuộc org
        khác thì `Denied`, stream reset). Với `check_identity=False`, nhịp không có event mới trả lô rỗng mà không resolve
        danh tính: không có gì để lộ, và resolve là phần đắt nhất của một nhịp poll khi hàng trăm tab cùng mở (kiểm tải A7,
        Spec 150 §7). `api.stream` vẫn kiểm theo nhịp heartbeat để người bị thu hồi quyền nhận `reset_required` cả khi org
        im lặng."""
        if org_id is None:
            context = self._services.viewer(verified_user_id)
            rows = outbox.read_after(self._engine, org_id=context.org_id, after_seq=after_seq, limit=limit)
        else:
            rows = outbox.read_after(self._engine, org_id=org_id, after_seq=after_seq, limit=limit)
            if not rows and not check_identity:
                return StreamBatch(
                    events=[],
                    cursor=encode_cursor(org_id=org_id, viewer_id=verified_user_id, delivery_seq=after_seq),
                    delivery_seq=after_seq,
                    identity_checked=False,
                )
            context = self._services.viewer(verified_user_id)
            if context.org_id != org_id:
                raise Denied("stream_org_changed")
        visible: list[VisibleEvent] = []
        cursor_seq = after_seq
        # Cả lô dùng chung một policy và một transaction audit (lô kiểm quyền, Spec 059); quyền đọc conversation kiểm một
        # lần cho mỗi conversation của lô (một run phát hàng chục event cho cùng hội thoại).
        members: dict[str, bool] = {}
        with self._services.authorization_batch(context):
            for row in rows:
                cursor_seq = int(row.delivery_seq)
                if row.event_type not in EVENT_ACCESS:
                    self.record_dropped(verified_user_id, dict(row._mapping), DROP_NO_ACCESS_RULE)
                    continue
                if not self._permits(context, verified_user_id, row, members):
                    continue  # event của người khác/đã mất quyền: không lộ cả metadata
                visible.append(
                    VisibleEvent(
                        delivery_seq=cursor_seq,
                        cursor=encode_cursor(
                            org_id=context.org_id, viewer_id=verified_user_id, delivery_seq=cursor_seq
                        ),
                        row=dict(row._mapping),
                    )
                )
        return StreamBatch(
            events=visible,
            cursor=encode_cursor(
                org_id=context.org_id, viewer_id=verified_user_id, delivery_seq=cursor_seq
            ),
            delivery_seq=cursor_seq,
        )

    def delta_visible(self, verified_user_id: str, delta: Mapping[str, Any]) -> bool:
        """Delta tạm (Spec 021 `message.delta`, Spec 025 `run.reasoning_delta`): cùng luật như event audience
        conversation — viewer hiện tại phải là member của conversation (tức đọc được run của conversation). Danh
        tính không còn resolve → `Denied` (reset)."""
        context = self._services.viewer(verified_user_id)
        if delta.get("org_id") != context.org_id:
            return False
        if delta.get("frame") == "conversation.typing" and delta.get("user_id") == verified_user_id:
            return False  # Spec 060: không báo "đang nhập" lại cho chính người nhập
        return self._services.is_conversation_member(context.org_id, str(delta.get("conversation_id")),
                                                     verified_user_id)

    def record_dropped(self, verified_user_id: str, row: Mapping[str, Any], reason: str | None) -> None:
        """Event bị bỏ vì thiếu wire model/luật quyền hoặc sai contract: log + audit, không lộ payload.

        Audit chỉ ghi metadata (event_id, event_type trong reason); payload/audience không vào audit.
        """
        logger.warning("stream bỏ event %s (%s) cho viewer %s: %s", row.get("event_id"), row.get("event_type"),
                       verified_user_id, reason)
        with self._engine.begin() as conn:
            append_audit(conn, org_id=row["org_id"], actor_id=verified_user_id, event="stream.event_dropped",
                         resource_type="event", resource_id=str(row.get("event_id")), decision="deny",
                         reason_code=f"{reason}:{row.get('event_type')}")

    def _permits(self, context: ExecutionContext, viewer_id: str, row: Any, members: dict[str, bool]) -> bool:
        access = EVENT_ACCESS.get(row.event_type)
        if access is None:
            return False  # event_type lạ: deny, không đoán quyền
        subject = audience_subject(row.audience, viewer_id=viewer_id)
        if subject is None or subject[0] != access.audience_kind:
            return False
        kind, reference = subject
        if kind == "conversation":
            if reference not in members:
                members[reference] = self._services.is_conversation_member(context.org_id, reference, viewer_id,
                                                                           context=context)
            return members[reference]
        if access.action is None:
            return True  # recipient là chính viewer; tương đương GET /notifications
        action, resource_type = access.action
        try:
            self._services.authorize(context, action, resource_type, reference)
        except Denied:
            return False
        return True

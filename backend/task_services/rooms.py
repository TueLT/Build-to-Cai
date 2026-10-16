"""Phòng nhiều người (Spec 055 slice 4, §1 và §6).

Phòng khai trong Template (`rooms.yaml`); hội thoại của phòng tạo lười lần đầu một thành viên mở phòng, ID xác định theo
(org, room_id), `created_by` = principal hệ thống của org (`kind = service`, không đăng nhập, không có grant), `target_agent_id`
= lead. Không có bảng participant:

- **Thành viên** = principal `user` đang active giữ một role của phòng theo Template **hiện hành** (mất role là mất phòng ở
  lần kiểm sau), **và** grant `conversation.read` như hội thoại riêng (hai tầng; `PlatformServices` kiểm tầng grant, có
  audit). Người không phải thành viên nhận 404 (che sự tồn tại), deny vẫn audit.
- **Xem riêng trước** (Q10.4): câu trả lời/kết quả lưu trong phòng mà có thành viên (khác requester) không đọc được ít nhất
  một nguồn trong `source_refs` → `messages.visibility = 'private'`. Tính bằng policy hiện hành, không audit (đây là tính
  khán giả của một tin, không phải truy cập); đọc tin vẫn kiểm quyền nguồn theo người xem như trước.
- **Thông báo**: người được `ask_member` hỏi (`room.question`) và người được @ trong phòng (`room.mention`).

Module không chứa logic của kịch bản nào; phòng nào, role nào, agent nào đều do Template khai.
"""

import hashlib
from typing import Any

from sqlalchemy import Connection, func, insert, select, update

from governance.auth.actions import Action, ResourceType
from governance.auth.context import ResourceRef
from governance.auth.decision import Authorization
from persistence.notifications import next_notification_sequence
from persistence.outbox import append_event
from persistence.schema import (
    conversations, member_profiles, notifications, principals, role_memberships,
)
from template.model import Room
from template.repository import current_pin, load_template

ROOM_KIND = "room"
DIRECT_KIND = "direct"
# Principal hệ thống của org là `created_by` của hội thoại phòng; ID có `:` nên không trùng principal_id dạng slug của
# người/agent trong Template.
SYSTEM_PRINCIPAL_PREFIX = "system:"
SYSTEM_DISPLAY_NAME = "Hệ thống"
# Số màu ổn định của thành viên (chip/huy hiệu "cho <Người>" của web); theo principal_id, không theo thứ tự danh sách.
MEMBER_COLORS = 8

_rooms_cache: dict[tuple[str, int], tuple[Room, ...]] = {}


def room_conversation_id(org_id: str, room_id: str) -> str:
    """ID hội thoại của phòng: xác định theo (org, room_id), để mở lần hai (hoặc hai người mở cùng lúc) ra cùng hội thoại."""
    return "conv_room_" + hashlib.sha256(f"{org_id}\n{room_id}".encode("utf-8")).hexdigest()[:32]


def system_principal_id(org_id: str) -> str:
    return f"{SYSTEM_PRINCIPAL_PREFIX}{org_id}"


def member_color(principal_id: str) -> int:
    """Chỉ số màu ổn định (0..MEMBER_COLORS-1) của một người; giống nhau ở mọi phòng và mọi lần tải."""
    return int(hashlib.sha256(principal_id.encode("utf-8")).hexdigest()[:8], 16) % MEMBER_COLORS


def is_room(conversation: Any) -> bool:
    value = conversation.get("kind") if isinstance(conversation, dict) else getattr(conversation, "kind", None)
    return value == ROOM_KIND


def current_rooms(conn: Connection, org_id: str) -> tuple[int | None, tuple[Room, ...]]:
    """(version hiện hành, phòng của Template hiện hành); org chưa có Template → (None, ())."""
    pin = current_pin(conn, org_id)
    if pin is None:
        return None, ()
    key = (org_id, pin.version)
    if key not in _rooms_cache:
        # Version bất biến nên cache theo (org, version) là đủ; Template mới = version mới.
        _rooms_cache[key] = load_template(conn, org_id, pin.version).rooms
    return pin.version, _rooms_cache[key]


def current_room(conn: Connection, org_id: str, room_id: str) -> tuple[int | None, Room | None]:
    version, rooms = current_rooms(conn, org_id)
    return version, next((room for room in rooms if room.id == room_id), None)


def role_holders(conn: Connection, org_id: str, version: int, role_ids: tuple[str, ...]) -> list[str]:
    """Người (principal `user` active) giữ ít nhất một role trong `role_ids` ở Template version đó; sắp theo ID."""
    if not role_ids:
        return []
    rows = conn.execute(
        select(role_memberships.c.principal_id).distinct()
        .join(principals, (principals.c.org_id == role_memberships.c.org_id)
              & (principals.c.principal_id == role_memberships.c.principal_id))
        .where(role_memberships.c.org_id == org_id, role_memberships.c.template_version == version,
               role_memberships.c.role_id.in_(sorted(role_ids)),
               principals.c.kind == "user", principals.c.status == "active")
    ).scalars().all()
    return sorted(rows)


def room_member_ids(conn: Connection, org_id: str, room_id: str) -> list[str]:
    """Người giữ role của phòng theo Template hiện hành (tầng membership; tầng grant do caller kiểm)."""
    version, room = current_room(conn, org_id, room_id)
    if version is None or room is None:
        return []
    return role_holders(conn, org_id, version, room.roles)


def member_cards(conn: Connection, org_id: str, principal_ids: list[str]) -> list[dict[str, Any]]:
    """Thành viên phòng cho web: tên hiển thị, vị trí theo Template hiện hành, chỉ số màu ổn định."""
    if not principal_ids:
        return []
    pin = current_pin(conn, org_id)
    names = dict(conn.execute(select(principals.c.principal_id, principals.c.display_name).where(
        principals.c.org_id == org_id, principals.c.principal_id.in_(principal_ids))).all())
    positions = dict(conn.execute(select(member_profiles.c.principal_id, member_profiles.c.position).where(
        member_profiles.c.org_id == org_id, member_profiles.c.template_version == pin.version,
        member_profiles.c.principal_id.in_(principal_ids))).all()) if pin is not None else {}
    return [{"principal_id": principal_id, "display_name": names.get(principal_id) or principal_id,
             "position": positions.get(principal_id) or "", "color_index": member_color(principal_id)}
            for principal_id in principal_ids]


def ensure_room_conversation(conn: Connection, org_id: str, room: Room) -> str:
    """Bảo đảm hội thoại của phòng tồn tại (tạo lười, idempotent theo ID xác định); trả conversation_id.

    `target_agent_id` là lead lúc tạo; tin không nhắc @ đi tới lead của Template hiện hành (`PlatformServices`)."""
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    system = system_principal_id(org_id)
    conn.execute(pg_insert(principals).values(principal_id=system, org_id=org_id, kind="service",
                                              display_name=SYSTEM_DISPLAY_NAME)
                 .on_conflict_do_nothing(index_elements=["org_id", "principal_id"]))
    conversation_id = room_conversation_id(org_id, room.id)
    conn.execute(pg_insert(conversations).values(
        conversation_id=conversation_id, org_id=org_id, created_by=system, target_agent_id=room.lead,
        kind=ROOM_KIND, room_id=room.id).on_conflict_do_nothing())
    return conversation_id


def room_conversation_ids(conn: Connection, org_id: str, room_ids: list[str]) -> dict[str, str]:
    """room_id → conversation_id của các phòng đã được mở."""
    if not room_ids:
        return {}
    return dict(conn.execute(select(conversations.c.room_id, conversations.c.conversation_id).where(
        conversations.c.org_id == org_id, conversations.c.kind == ROOM_KIND,
        conversations.c.room_id.in_(room_ids))).all())


# --- Xem riêng trước (Q10.4) ---


def unreadable_members(conn: Connection, *, org_id: str, conversation_id: str, requester_id: str,
                       source_ids: list[str]) -> list[str]:
    """Thành viên phòng (khác requester) không đọc được ít nhất một nguồn trong `source_ids`; hội thoại riêng hoặc tin không
    nguồn → []. Policy hiện hành, khớp chính xác như `PlatformServices.authorize`; không audit (không có truy cập nào xảy
    ra). Nguồn `file:` của hội thoại phòng chưa hỗ trợ (đọc file theo chủ hội thoại) nên coi như không đọc được."""
    from domain.sources import is_report_source, parse_file_source_id, source_resource_id
    from governance.auth.evaluator import PolicyEvaluator
    from persistence.identity import PgContextResolver
    from template.repository import TemplatePolicyRepository

    # Nút "báo cáo của agent con" không phải nguồn: người xem đọc được nó khi đọc được các nguồn nó dựa trên (cùng danh
    # sách) — sửa đổi Spec 050, 04/10/2026.
    source_ids = [source_id for source_id in source_ids if not is_report_source(source_id)]
    if not source_ids:
        return []
    row = conn.execute(select(conversations.c.kind, conversations.c.room_id).where(
        conversations.c.org_id == org_id, conversations.c.conversation_id == conversation_id)).one_or_none()
    if row is None or row.kind != ROOM_KIND:
        return []
    others = [member for member in room_member_ids(conn, org_id, row.room_id) if member != requester_id]
    if not others:
        return []
    engine = conn.engine
    resolver = PgContextResolver(engine)
    evaluator = PolicyEvaluator(TemplatePolicyRepository(engine).current_policy(org_id), resolver)
    blocked = []
    for member in others:
        context = resolver.resolve_viewer_context(org_id, member)
        if context is None:
            blocked.append(member)
            continue
        for source_id in source_ids:
            if parse_file_source_id(source_id) is not None:
                blocked.append(member)
                break
            resource = ResourceRef(org_id=org_id, resource_type=ResourceType.SOURCE,
                                   resource_id=source_resource_id(source_id))
            if evaluator.authorize(context, Action.SOURCE_READ, resource).authorization is not Authorization.ALLOW:
                blocked.append(member)
                break
    return blocked


# --- Route /rooms, chia sẻ tin ---


class RoomServices:
    """`GET /rooms`, `POST /rooms/{room_id}/open`, `POST /messages/{message_id}/share`; kiểm quyền qua
    `PlatformServices.authorize` (có audit) trước khi đọc/ghi."""

    def __init__(self, platform: Any) -> None:
        self._platform = platform
        self._engine = platform.engine

    def list_rooms(self, verified_user_id: str) -> list[dict[str, Any]]:
        """Phòng của Template hiện hành mà viewer là thành viên, kèm `conversation_id` nếu phòng đã được mở."""
        context = self._platform.viewer(verified_user_id)
        self._platform.authorize(context, Action.CONVERSATION_READ, ResourceType.CONVERSATION, verified_user_id)
        with self._engine.connect() as conn:
            version, rooms = current_rooms(conn, context.org_id)
            mine = []
            for room in rooms:
                members = role_holders(conn, context.org_id, version, room.roles)
                if verified_user_id in members:
                    mine.append((room, members))
            opened = room_conversation_ids(conn, context.org_id, [room.id for room, _ in mine])
            return [self._view(conn, context.org_id, room, members, opened.get(room.id)) for room, members in mine]

    def open(self, verified_user_id: str, room_id: str) -> dict[str, Any]:
        """Bảo đảm hội thoại của phòng tồn tại (tạo lười, ID xác định); không phải thành viên → 404 có audit."""
        from domain.canonical import proposal_content_digest
        from task_services.platform import NotFound

        context = self._platform.viewer(verified_user_id)
        with self._engine.connect() as conn:
            version, room = current_room(conn, context.org_id, room_id)
            members = role_holders(conn, context.org_id, version, room.roles) if room is not None else []
        if room is None or verified_user_id not in members:
            self._platform.audit_membership_denial(context, "room_not_member", resource_type="room",
                                                   resource_id=room_id)
            raise NotFound(room_id)
        self._platform.authorize(context, Action.CONVERSATION_READ, ResourceType.CONVERSATION, verified_user_id)
        digest = proposal_content_digest(action="room.open", recipient_ref=room_id, canonical_payload={"room_id": room_id})
        self._platform.authorize(context, Action.CONVERSATION_CREATE, ResourceType.CONVERSATION, verified_user_id,
                                 payload_digest=digest)
        with self._engine.begin() as conn:
            conversation_id = ensure_room_conversation(conn, context.org_id, room)
            return self._view(conn, context.org_id, room, members, conversation_id)

    def share(self, verified_user_id: str, message_id: str, *, acknowledge_disclosure: bool = False) -> dict[str, Any]:
        """Requester chia sẻ câu trả lời đang "xem riêng" với cả phòng (Q10.4). Kiểm lại lúc chia sẻ: vẫn là thành viên
        phòng, vẫn đọc được mọi nguồn của tin (có audit). Tin đã ở `room` → trả lại như cũ (idempotent).

        Issue #109: có thành viên không đọc được nguồn của câu trả lời thì chia sẻ là một quyết định tiết lộ của requester —
        phải xác nhận (`acknowledge_disclosure`, thiếu → `Conflict`); sau đó họ đọc được chữ của câu trả lời, không kèm
        nguồn/báo cáo/file (`redact_unreadable_sources` theo `shared_by`). Ghi audit `message.share` kèm danh sách người
        được đọc dù thiếu quyền nguồn."""
        from domain.canonical import proposal_content_digest
        from persistence.audit import append_audit
        from persistence.schema import messages, runs, turn_requests
        from task_services.platform import Conflict, NotFound

        platform = self._platform
        context = platform.viewer(verified_user_id)
        with self._engine.connect() as conn:
            row = conn.execute(select(messages).where(messages.c.org_id == context.org_id,
                                                      messages.c.message_id == message_id)).one_or_none()
            if row is None:
                raise NotFound(message_id)
            requester = None
            if row.request_id:
                requester = conn.execute(select(turn_requests.c.requester_id).where(
                    turn_requests.c.org_id == context.org_id,
                    turn_requests.c.request_id == row.request_id)).scalar_one_or_none()
            if requester is None and row.run_id:
                requester = conn.execute(select(runs.c.initiator_id).where(
                    runs.c.org_id == context.org_id, runs.c.run_id == row.run_id)).scalar_one_or_none()
        conversation = platform._read_conversation(context, verified_user_id, row.conversation_id)
        platform._require_member(context, requester == verified_user_id, "message_not_requester",
                                 resource_type="message", resource_id=message_id)
        if not is_room(conversation):
            raise Conflict("chỉ tin trong phòng mới chia sẻ được")
        from domain.sources import evidence_refs

        sources = evidence_refs(row.source_refs or [])  # nút báo cáo của agent con không phải nguồn
        for source in sources:
            platform.authorize(context, Action.SOURCE_READ, ResourceType.SOURCE, source["source_id"])
        digest = proposal_content_digest(action="message.share", recipient_ref=message_id,
                                         canonical_payload={"message_id": message_id, "visibility": "room"})
        platform.authorize(context, Action.CONVERSATION_WRITE, ResourceType.CONVERSATION, verified_user_id,
                           payload_digest=digest)
        disclosed: list[str] = []
        if row.visibility != "room":
            with self._engine.connect() as conn:
                disclosed = unreadable_members(conn, org_id=context.org_id, conversation_id=row.conversation_id,
                                               requester_id=verified_user_id,
                                               source_ids=[source["source_id"] for source in sources])
            if disclosed and not acknowledge_disclosure:
                raise Conflict(f"{len(disclosed)} thành viên không đọc được nguồn của câu trả lời này; cần xác nhận "
                               "chia sẻ (họ đọc được nội dung, không kèm nguồn)")
            # Chưa có event "tin đã đổi" trong contract SSE: thành viên khác thấy bản chia sẻ ở lần tải lại hội thoại.
            with self._engine.begin() as conn:
                conn.execute(update(messages).where(messages.c.org_id == context.org_id,
                                                    messages.c.message_id == message_id)
                             .values(visibility="room", shared_by=verified_user_id, shared_at=func.now()))
                append_audit(conn, org_id=context.org_id, actor_id=verified_user_id, event="message.share",
                             resource_type="message", resource_id=message_id, decision="allow",
                             reason_code=f"disclosed:{','.join(disclosed)}" if disclosed else None,
                             payload_digest=digest)
        return {"message_id": message_id, "conversation_id": row.conversation_id, "visibility": "room",
                "disclosed_to": disclosed}

    @staticmethod
    def _view(conn: Connection, org_id: str, room: Room, members: list[str],
              conversation_id: str | None) -> dict[str, Any]:
        return {"room_id": room.id, "name": room.name, "lead_agent_id": room.lead, "agent_ids": list(room.agents),
                "role_ids": list(room.roles), "conversation_id": conversation_id,
                "members": member_cards(conn, org_id, members)}


# --- Câu hỏi `ask_member` (Q10.7/Q15/Q31) ---

MAX_MEMBER_QUESTIONS_ENV = "CAI_MAX_MEMBER_QUESTIONS"
DEFAULT_MAX_MEMBER_QUESTIONS = 3
# Câu hỏi của `ask_member` là tin `msg:<run>:wait:<run>:member:<rev>:<rev>` (graph: wait_id `<run>:member:<rev>`).
MEMBER_QUESTION_PATTERN = "msg:%:wait:%:member:%"


def max_member_questions() -> int:
    from runtime_config import positive_number

    return positive_number(MAX_MEMBER_QUESTIONS_ENV, integer=True, default=str(DEFAULT_MAX_MEMBER_QUESTIONS))


def request_of_run(conn: Connection, org_id: str, run_id: str) -> str | None:
    """Request gốc của cây chứa run (run con không mang request_id)."""
    from persistence.schema import runs

    seen: set[str] = set()
    current: str | None = run_id
    while current is not None and current not in seen:
        seen.add(current)
        row = conn.execute(select(runs.c.request_id, runs.c.parent_run_id).where(
            runs.c.org_id == org_id, runs.c.run_id == current)).one_or_none()
        if row is None:
            return None
        if row.request_id is not None:
            return row.request_id
        current = row.parent_run_id
    return None


class PgMemberQuestions:
    """`MemberQuestionPort` của graph: người được hỏi là thành viên phòng (role của phòng ở Template hiện hành + grant
    `conversation.read`, có audit), không phải requester, và request chưa hỏi đủ `CAI_MAX_MEMBER_QUESTIONS` câu."""

    def __init__(self, platform: Any, *, limit: int | None = None) -> None:
        self._platform = platform
        self._engine = platform.engine
        self._limit = limit

    def problem(self, run_id: str, addressee: str) -> str | None:
        from harness.runtime.messages import platform_message
        from persistence.schema import messages, runs
        from task_services.platform import Denied

        limit = self._limit if self._limit is not None else max_member_questions()
        with self._engine.connect() as conn:
            run = conn.execute(select(runs.c.org_id, runs.c.initiator_id, runs.c.conversation_id).where(
                runs.c.run_id == run_id)).one_or_none()
            if run is None or run.conversation_id is None:
                return platform_message("member.not_available")
            conversation = conn.execute(select(conversations.c.kind, conversations.c.room_id).where(
                conversations.c.org_id == run.org_id,
                conversations.c.conversation_id == run.conversation_id)).one_or_none()
            if conversation is None or conversation.kind != ROOM_KIND:
                return platform_message("member.not_available")
            if addressee == run.initiator_id:
                return platform_message("member.is_requester", member=addressee)
            if addressee not in room_member_ids(conn, run.org_id, conversation.room_id):
                return platform_message("member.not_member", member=addressee)
            request_id = request_of_run(conn, run.org_id, run_id)
            asked = conn.execute(select(messages.c.message_id).where(
                messages.c.org_id == run.org_id, messages.c.conversation_id == run.conversation_id,
                messages.c.request_id == request_id, messages.c.message_id.like(MEMBER_QUESTION_PATTERN))
            ).scalars().all() if request_id else []
            if len(asked) >= limit:
                return platform_message("member.limit", limit=str(limit))
        try:
            context = self._platform.viewer(addressee, run.org_id)
            if context.org_id != run.org_id:
                return platform_message("member.not_member", member=addressee)
            self._platform.authorize(context, Action.CONVERSATION_READ, ResourceType.CONVERSATION, addressee)
        except Denied:
            return platform_message("member.not_member", member=addressee)
        return None

    def display_name(self, run_id: str, principal_id: str) -> str:
        from persistence.schema import runs

        with self._engine.connect() as conn:
            name = conn.execute(select(principals.c.display_name).join(
                runs, runs.c.org_id == principals.c.org_id).where(
                runs.c.run_id == run_id, principals.c.principal_id == principal_id)).scalar_one_or_none()
        return name or principal_id


# --- Thông báo ---


def notify(conn: Connection, *, org_id: str, recipient_id: str, kind: str, notification_id: str, conversation_id: str,
           summary: str, correlation_id: str) -> None:
    """Một thông báo trỏ tới hội thoại phòng (idempotent theo `notification_id`), cùng transaction với thay đổi gây ra nó."""
    if conn.execute(select(notifications.c.notification_id).where(
            notifications.c.notification_id == notification_id)).first() is not None:
        return
    sequence = next_notification_sequence(conn, org_id, recipient_id)
    conn.execute(insert(notifications).values(notification_id=notification_id, org_id=org_id, recipient_id=recipient_id,
                                              sequence=sequence, kind=kind, target_ref=conversation_id,
                                              summary=summary))
    append_event(conn, org_id=org_id, aggregate_type="notification", aggregate_id=notification_id,
                 event_type="notification.created", payload={"notification_id": notification_id, "sequence": sequence},
                 audience={"user_ids": [recipient_id]}, correlation_id=correlation_id)


def notify_mentions(conn: Connection, *, org_id: str, conversation_id: str, message_id: str, author_id: str,
                    addressed_to: list[str]) -> list[str]:
    """Người (`user:<id>`) được @ trong tin của phòng nhận thông báo `room.mention`; chỉ người là thành viên phòng hiện hành,
    không tự thông báo cho người gửi. Trả danh sách người đã được thông báo."""
    row = conn.execute(select(conversations.c.kind, conversations.c.room_id).where(
        conversations.c.org_id == org_id, conversations.c.conversation_id == conversation_id)).one_or_none()
    if row is None or row.kind != ROOM_KIND:
        return []
    members = set(room_member_ids(conn, org_id, row.room_id))
    mentioned = sorted({ref.split(":", 1)[1] for ref in addressed_to or []
                        if isinstance(ref, str) and ref.startswith("user:")} & members - {author_id})
    author = conn.execute(select(principals.c.display_name).where(
        principals.c.org_id == org_id, principals.c.principal_id == author_id)).scalar_one_or_none() or author_id
    for recipient in mentioned:
        notify(conn, org_id=org_id, recipient_id=recipient, kind="room.mention",
               notification_id=f"ntf:mention:{message_id}:{recipient}", conversation_id=conversation_id,
               summary=f"{author} nhắc bạn trong phòng. Mở phòng để xem.", correlation_id=message_id)
    return mentioned

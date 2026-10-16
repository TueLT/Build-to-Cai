"""Ticket yêu cầu thay đổi (Spec 065): người dùng mô tả vấn đề/nhu cầu, admin quyết định thay đổi.

- **Mô hình (§1):** ticket số `T-n` theo org (bộ đếm `ticket_counters`), `open` → `in_progress` → `resolved` / `rejected`;
  một luồng bình luận (`ticket_comments`) giữa người gửi và người xử lý. Đổi trạng thái tự thêm dòng hệ thống; `template_update`
  áp thành công thêm dòng "Đã xử lý ở Template vN" và ghi `resolved_version` (§6).
- **Quyền (§2):** `ticket.create` trên `org:<org_id>` → tạo ticket, xem/bình luận ticket của chính mình; `ticket.manage` → xem
  mọi ticket của org, bình luận, đổi trạng thái. Ticket chỉ hiện với người gửi và người có `ticket.manage`; người khác có
  quyền ticket nhận 404 (che sự tồn tại), người không có quyền ticket nào nhận 403. Mọi kiểm quyền qua
  `PlatformServices.authorize` (có audit).
- **Trích đoạn (§3):** lưu lúc tạo (câu hỏi, câu trả lời — mỗi phần ≤ `EXCERPT_PART_MAX_CHARS`, cắt có đánh dấu — và tên tool đã
  chạy trong cây run, không input/output). Chỉ lấy từ yêu cầu của chính người gửi trong hội thoại đang chạy; `source` chỉ là
  tham chiếu, không cấp quyền đọc.
- **Thông báo (§9):** ticket mới → mọi người có `ticket.manage`; bình luận/đổi trạng thái → phía bên kia (người gửi ↔ người
  xử lý đã bình luận/đổi trạng thái; chưa có người xử lý → mọi người có `ticket.manage`). Mỗi (sự kiện, người nhận) một
  notification (`source_effect_key`).
- **Space (Spec 087 §9):** ticket tạo trong org con lưu ở hàng đợi org cha (`org_id` = org cha, `source_org_id` = org con;
  số `T-n` theo bộ đếm org cha). `ticket.create` vẫn kiểm ở org con, `area` theo Template của org con. Trong org con không ai
  xử lý ticket (`ticket.manage` chỉ ở org gốc): người gửi xem/bình luận ticket của mình mà chính space đó gửi. Ở org gốc,
  người không có `ticket.manage` chỉ thấy ticket gửi từ org gốc. Thông báo cho người gửi đi vào org con đã gửi.

Bản tối giản theo spec (bare-bones): không gán người xử lý, không hạn, không độ khẩn, không bộ lọc ngoài trạng thái/từ khóa.
"""

import hashlib
import json
import os
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, insert, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from api.errors import ApiError
from governance.auth.actions import Action, ResourceType
from governance.auth.policy import PrincipalType
from persistence.audit import append_audit
from persistence.notifications import next_notification_sequence
from persistence.orgs import org_tree, root_org
from persistence.outbox import append_event
from persistence.schema import (
    TICKET_STATUSES, TICKET_TYPES, idempotency_keys, messages, notifications, orgs, principals, run_steps, runs,
    ticket_comments, ticket_counters, tickets, turn_requests,
)
from task_services.platform import Conflict, Denied, NotFound
from template.repository import current_pin, load_template

TICKET_REF_PREFIX = "T-"
LIST_LIMIT = 100
TITLE_MAX_CHARS = 120
TEXT_MAX_CHARS = 8000
EXCERPT_PART_MAX_CHARS = 2000
CUT_MARK = " … [đã cắt]"
NOTIFY_CREATED = "ticket.created"
NOTIFY_UPDATED = "ticket.updated"
UNKNOWN_AREA = "unknown"
AREA_KINDS = ("agent", "skill", "role")
_REF = re.compile(r"^\s*(?:t-|#)?\s*(\d{1,9})\s*$", re.IGNORECASE)
_PREVIOUS = re.compile(r"^previous(?:-(\d{1,2}))?$")


class TicketError(ValueError):
    """Đối số ticket sai (422 khi qua API, `invalid_args` khi agent gọi)."""


def ticket_ref(number: int) -> str:
    return f"{TICKET_REF_PREFIX}{number}"


def parse_ticket_ref(value: Any) -> int:
    """`T-3`, `t-3`, `#3`, `3` → 3."""
    match = _REF.match(str(value if value is not None else ""))
    if match is None or int(match.group(1)) < 1:
        raise TicketError(f"'{value}' không phải số ticket (dạng T-3).")
    return int(match.group(1))


def cut(value: str | None, limit: int = EXCERPT_PART_MAX_CHARS) -> tuple[str, bool]:
    """Cắt chuỗi ≤ `limit` ký tự (kể cả dấu cắt); trả (chuỗi, đã cắt)."""
    text_value = (value or "").strip()
    if len(text_value) <= limit:
        return text_value, False
    return text_value[: limit - len(CUT_MARK)].rstrip() + CUT_MARK, True


def _now() -> datetime:
    return datetime.now(UTC)


def _replay(conn, org: str, caller: str, operation: str, key: str | None, payload: dict[str, Any]) -> int | None:
    """Idempotency-Key của route (Spec 003 §2): cùng key + payload → số ticket cũ; khác payload → 409. None = làm mới."""
    if key is None:
        return None
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                 {"key": f"{org}:{caller}:{operation}:{key}"})
    row = conn.execute(select(idempotency_keys.c.payload_digest, idempotency_keys.c.result_ref).where(
        idempotency_keys.c.org_id == org, idempotency_keys.c.requester_id == caller,
        idempotency_keys.c.operation == operation, idempotency_keys.c.idempotency_key == key)).one_or_none()
    if row is None:
        return None
    if row.payload_digest != digest:
        raise Conflict("Idempotency-Key đã dùng với payload khác")
    return int(row.result_ref["number"])


def _remember(conn, org: str, caller: str, operation: str, key: str | None, payload: dict[str, Any],
              number: int) -> None:
    if key is None:
        return
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    conn.execute(insert(idempotency_keys).values(org_id=org, requester_id=caller, operation=operation,
                                                 idempotency_key=key, payload_digest=digest,
                                                 result_ref={"number": number}))


def _is_service_principal(principal_id: str) -> bool:
    """Principal hệ thống của Telegram gateway (ADR 012 D9) giữ role admin để gọi API nhưng không xử lý ticket."""
    from gateways.telegram.config import SERVICE_PRINCIPAL_DEFAULT, SERVICE_PRINCIPAL_ENV

    configured = os.environ.get(SERVICE_PRINCIPAL_ENV, "").strip()
    return principal_id == configured or principal_id.startswith(SERVICE_PRINCIPAL_DEFAULT)


class TicketServices:
    def __init__(self, services) -> None:
        self.services = services
        self.engine = services.engine

    # --- Quyền ---

    def _holds(self, context, action: Action) -> bool:
        """Probe có audit (như `can_manage` của Spec 056)."""
        try:
            self.services.authorize(context, action, ResourceType.TICKET, context.org_id)
        except Denied:
            return False
        return True

    def _queue(self, org_id: str) -> tuple[str, str | None]:
        """(org lưu ticket, org con gửi): ticket của space nằm ở hàng đợi org cha (Spec 087 §9); org gốc → (org, None)."""
        with self.engine.connect() as conn:
            root = root_org(conn, org_id)
        return (root, org_id) if root != org_id else (org_id, None)

    def access(self, caller: str) -> tuple[Any, bool, bool]:
        """(context, có `ticket.create`, có `ticket.manage`). Trong space không ai xử lý ticket (người xử lý ở org cha)."""
        context = self.services.viewer(caller)
        _, source = self._queue(context.org_id)
        manage = source is None and self._holds(context, Action.TICKET_MANAGE)
        create = self._holds(context, Action.TICKET_CREATE)
        return context, create, manage

    def capabilities(self, caller: str) -> dict[str, bool]:
        _, create, manage = self.access(caller)
        return {"can_create": create, "can_manage": manage}

    def managers(self, org: str) -> list[str]:
        """Người (đang active) giữ `ticket.manage` trên org theo policy hiện hành; bỏ principal hệ thống (gateway Telegram).
        Chỉ để gửi thông báo; quyền thật vẫn kiểm bằng `authorize`."""
        policy = self.services.policy_document(org)
        holders = {grant.principal_id for grant in policy.grants
                   if grant.principal_type is PrincipalType.USER and grant.action is Action.TICKET_MANAGE
                   and grant.resource_type is ResourceType.TICKET and grant.resource_id == org
                   and not _is_service_principal(grant.principal_id)}
        if not holders:
            return []
        with self.engine.connect() as conn:
            return list(conn.execute(select(principals.c.principal_id).where(
                principals.c.org_id == org, principals.c.kind == "user", principals.c.status == "active",
                principals.c.principal_id.in_(sorted(holders))).order_by(principals.c.principal_id)).scalars())

    def _visible(self, caller: str, number: int):
        """(context, ticket row, có `ticket.manage`) khi caller được xem; không quyền ticket nào → 403; ticket của người khác
        (caller chỉ có `ticket.create`) hoặc không tồn tại → 404."""
        context, create, manage = self.access(caller)
        if not (create or manage):
            raise Denied("ticket_access_denied")
        store, source = self._queue(context.org_id)
        row = self._row(store, number)
        mine = row is not None and row.created_by == caller and row.source_org_id == source
        if row is None or not (manage or mine):
            if row is not None:
                self.services.audit_membership_denial(context, "ticket_not_owner", resource_type="ticket",
                                                      resource_id=row.ticket_id)
            raise NotFound(ticket_ref(number))
        return context, row, manage

    def _row(self, org: str, number: int, conn=None):
        statement = select(tickets).where(tickets.c.org_id == org, tickets.c.number == number)
        if conn is not None:
            return conn.execute(statement).one_or_none()
        with self.engine.connect() as own:
            return own.execute(statement).one_or_none()

    # --- Lựa chọn khu vực (area) theo Template hiện hành ---

    def area_options(self, org: str) -> list[dict[str, str]]:
        with self.engine.connect() as conn:
            pin = current_pin(conn, org)
            if pin is None:
                return []
            template = load_template(conn, org, pin.version)
        options = [{"area": f"agent:{agent.member_id}", "label": agent.display_name} for agent in template.agents]
        options += [{"area": f"skill:{skill.skill_id}", "label": skill.name} for skill in template.skills]
        options += [{"area": f"role:{role.role_id}", "label": role.title} for role in template.roles]
        return options

    def _check_area(self, org: str, area: str | None) -> str | None:
        if area is None or not area.strip():
            return None
        area = area.strip()
        if area == UNKNOWN_AREA:
            return area
        known = {item["area"] for item in self.area_options(org)}
        if area not in known:
            raise TicketError(f"area '{area}' không có trong Template hiện hành; dùng agent:<id>, skill:<id>, role:<id> "
                              f"hoặc {UNKNOWN_AREA}.")
        return area

    # --- Tạo ---

    def create(self, caller: str, *, title: str, type: str, description: str, area: str | None = None,
               excerpt: dict[str, Any] | None = None, source: dict[str, Any] | None = None,
               via_agent_id: str | None = None, run_id: str | None = None,
               idempotency_key: str | None = None) -> dict[str, Any]:
        context = self.services.viewer(caller)
        self.services.authorize(context, Action.TICKET_CREATE, ResourceType.TICKET, context.org_id)
        org, source_org = self._queue(context.org_id)
        title, description = (title or "").strip(), (description or "").strip()
        if not title:
            raise TicketError("Thiếu tiêu đề ticket.")
        if len(title) > TITLE_MAX_CHARS:
            raise TicketError(f"Tiêu đề dài quá {TITLE_MAX_CHARS} ký tự.")
        if type not in TICKET_TYPES:
            raise TicketError(f"type phải là một trong {', '.join(TICKET_TYPES)}.")
        if not description:
            raise TicketError("Thiếu mô tả (chuyện gì xảy ra, mong đợi gì).")
        if type == "wrong_answer" and via_agent_id is not None and not excerpt:
            # §1: ticket "trả lời sai" tạo từ hội thoại phải kèm trích đoạn của câu đó.
            raise TicketError("Ticket wrong_answer tạo từ hội thoại cần excerpt_from (câu hỏi/câu trả lời bị sai).")
        area = self._check_area(context.org_id, area)
        ticket_id = f"tkt_{uuid.uuid4().hex}"
        request = {"title": title, "type": type, "description": description, "area": area}
        with self.engine.begin() as conn:
            replayed = _replay(conn, org, caller, "ticket.create", idempotency_key, request)
            if replayed is not None:
                return self.get(caller, replayed)
            number = conn.execute(pg_insert(ticket_counters).values(org_id=org, last_number=1).on_conflict_do_update(
                index_elements=["org_id"], set_={"last_number": ticket_counters.c.last_number + 1})
                .returning(ticket_counters.c.last_number)).scalar_one()
            conn.execute(insert(tickets).values(
                ticket_id=ticket_id, org_id=org, number=number, title=title, type=type,
                description=description[:TEXT_MAX_CHARS], area=area, excerpt=excerpt, source=source,
                status="open", created_by=caller, source_org_id=source_org))
            for audit_org in (org, source_org) if source_org else (org,):
                append_audit(conn, org_id=audit_org, actor_id=caller, event="ticket.created", resource_type="ticket",
                             resource_id=ticket_id, decision="allow", run_id=run_id, agent_id=via_agent_id,
                             reason_code=type)
            _remember(conn, org, caller, "ticket.create", idempotency_key, request, number)
            name = self._name(conn, org, caller)
            if source_org:
                name = f"{name}, {self._org_names(conn, {source_org}).get(source_org, source_org)}"
            for recipient in self.managers(org):
                if recipient != caller:
                    self._notify(conn, org, recipient, kind=NOTIFY_CREATED, number=number,
                                 key=f"{NOTIFY_CREATED}:{ticket_id}", correlation=run_id,
                                 summary=f"{ticket_ref(number)}: {title} (từ {name})")
        return self.get(caller, number)

    # --- Đọc ---

    def listing(self, caller: str, *, status: str | None = None, query: str | None = None,
                limit: int = LIST_LIMIT) -> dict[str, Any]:
        context, create, manage = self.access(caller)
        if not (create or manage):
            raise Denied("ticket_access_denied")
        if status is not None and status not in TICKET_STATUSES:
            raise TicketError(f"status phải là một trong {', '.join(TICKET_STATUSES)}.")
        store, source = self._queue(context.org_id)
        statement = select(tickets).where(tickets.c.org_id == store)
        if not manage:
            statement = statement.where(tickets.c.created_by == caller, tickets.c.source_org_id.is_(None) if source is None
                                        else tickets.c.source_org_id == source)
        if status:
            statement = statement.where(tickets.c.status == status)
        if query and query.strip():
            needle = f"%{query.strip()}%"
            number = _REF.match(query)
            statement = statement.where(or_(tickets.c.title.ilike(needle), tickets.c.description.ilike(needle),
                                            *( [tickets.c.number == int(number.group(1))] if number else [])))
        statement = statement.order_by(tickets.c.updated_at.desc(), tickets.c.number.desc()).limit(
            max(1, min(limit, LIST_LIMIT)))
        with self.engine.connect() as conn:
            rows = conn.execute(statement).all()
            latest = self._latest_comments(conn, store, [row.ticket_id for row in rows])
            names = self._names(conn, store, {row.created_by for row in rows}
                                | {item.author_id for item in latest.values()}
                                | {item.via_agent_id for item in latest.values() if item.via_agent_id})
            spaces = self._org_names(conn, {row.source_org_id for row in rows})
        return {"items": [self._summary(row, names, latest.get(row.ticket_id), spaces) for row in rows],
                "can_create": create, "can_manage": manage}

    def get(self, caller: str, number: int) -> dict[str, Any]:
        context, row, manage = self._visible(caller, number)
        with self.engine.connect() as conn:
            comments = conn.execute(select(ticket_comments).where(
                ticket_comments.c.org_id == row.org_id, ticket_comments.c.ticket_id == row.ticket_id)
                .order_by(ticket_comments.c.created_seq)).all()
            names = self._names(conn, row.org_id, {row.created_by} | {item.author_id for item in comments}
                                | {item.via_agent_id for item in comments if item.via_agent_id})
            spaces = self._org_names(conn, {row.source_org_id})
        detail = self._summary(row, names, comments[-1] if comments else None, spaces)
        detail.update(description=row.description, excerpt=row.excerpt, source=row.source,
                      comments=[self._comment(item, names) for item in comments],
                      can_manage=manage, can_comment=True)
        return detail

    # --- Bình luận, trạng thái ---

    def comment(self, caller: str, number: int, text_value: str, *, via_agent_id: str | None = None,
                run_id: str | None = None, idempotency_key: str | None = None) -> dict[str, Any]:
        context, row, _ = self._visible(caller, number)
        body = (text_value or "").strip()
        if not body:
            raise TicketError("Bình luận trống.")
        request = {"ticket": row.ticket_id, "text": body}
        with self.engine.begin() as conn:
            if _replay(conn, row.org_id, caller, "ticket.comment", idempotency_key, request) is not None:
                return self.get(caller, number)
            _remember(conn, row.org_id, caller, "ticket.comment", idempotency_key, request, number)
            self._add(conn, row.org_id, row, caller, "comment", body[:TEXT_MAX_CHARS], via_agent_id=via_agent_id,
                      run_id=run_id, event="ticket.commented")
        return self.get(caller, number)

    def set_status(self, caller: str, number: int, status: str, *, via_agent_id: str | None = None,
                   run_id: str | None = None) -> dict[str, Any]:
        context, row, manage = self._visible(caller, number)
        if not manage:
            if row.org_id != context.org_id:
                # Spec 087 §9: ticket của space do org cha xử lý.
                self.services.audit_membership_denial(context, "ticket_managed_by_parent", resource_type="ticket",
                                                      resource_id=row.ticket_id)
                raise Denied("ticket_managed_by_parent")
            self.services.authorize(context, Action.TICKET_MANAGE, ResourceType.TICKET, context.org_id)
        if status not in TICKET_STATUSES:
            raise TicketError(f"status phải là một trong {', '.join(TICKET_STATUSES)}.")
        if status == row.status:
            # Idempotent (PUT): đã ở trạng thái đó → không thêm dòng, không thông báo.
            return self.get(caller, number)
        with self.engine.begin() as conn:
            moved = conn.execute(update(tickets).where(
                tickets.c.org_id == context.org_id, tickets.c.ticket_id == row.ticket_id,
                tickets.c.status == row.status).values(status=status, updated_at=_now(), version=tickets.c.version + 1)
                .returning(tickets.c.ticket_id)).one_or_none()
            if moved is None:
                raise TicketError(f"{ticket_ref(number)} vừa được đổi trạng thái; đọc lại rồi thử lại.")
            self._add(conn, context.org_id, row, caller, "status", f"Đổi trạng thái: {row.status} → {status}",
                      via_agent_id=via_agent_id, run_id=run_id, event="ticket.status_changed", touch=False)
        return self.get(caller, number)

    def record_resolution(self, caller: str, numbers: list[int], version: int, *, via_agent_id: str | None = None,
                          run_id: str | None = None) -> list[int]:
        """Sau `template_update` áp thành công (§6): dòng "Đã xử lý ở Template vN" + `resolved_version` trên từng ticket
        caller được xử lý (`ticket.manage`). Trạng thái không đổi. Trả các số ticket đã ghi."""
        context, _, manage = self.access(caller)
        if not manage or not numbers:
            return []
        done = []
        with self.engine.begin() as conn:
            for number in dict.fromkeys(numbers):
                row = self._row(context.org_id, number, conn)
                if row is None:
                    continue
                conn.execute(update(tickets).where(tickets.c.org_id == context.org_id,
                                                   tickets.c.ticket_id == row.ticket_id)
                             .values(resolved_version=version, updated_at=_now(), version=tickets.c.version + 1))
                self._add(conn, context.org_id, row, caller, "resolution", f"Đã xử lý ở Template v{version}",
                          via_agent_id=via_agent_id, run_id=run_id, event="ticket.resolved_version", touch=False)
                done.append(number)
        return done

    def _add(self, conn, org: str, row, actor: str, kind: str, body: str, *, via_agent_id: str | None,
             run_id: str | None, event: str, touch: bool = True) -> str:
        comment_id = f"tkc_{uuid.uuid4().hex}"
        conn.execute(insert(ticket_comments).values(
            comment_id=comment_id, org_id=org, ticket_id=row.ticket_id, author_id=actor, via_agent_id=via_agent_id,
            kind=kind, text=body))
        if touch:
            conn.execute(update(tickets).where(tickets.c.org_id == org, tickets.c.ticket_id == row.ticket_id)
                         .values(updated_at=_now(), version=tickets.c.version + 1))
        append_audit(conn, org_id=org, actor_id=actor, event=event, resource_type="ticket", resource_id=row.ticket_id,
                     decision="allow", run_id=run_id, agent_id=via_agent_id, reason_code=kind)
        name = self._name(conn, org, actor)
        if via_agent_id:
            name = f"{name} (qua {self._name(conn, org, via_agent_id)})"
        ref = ticket_ref(row.number)
        summary = {"comment": f"{ref}: {name} bình luận: {cut(body, 160)[0]}",
                   "status": f"{ref}: {name} — {body.lower()}",
                   "resolution": f"{ref}: {body.lower()}"}[kind]
        for recipient in self._other_side(conn, org, row, actor):
            # Người gửi từ space nhận thông báo trong space đó (Spec 087 §9).
            target = row.source_org_id if row.source_org_id and recipient == row.created_by else org
            self._notify(conn, target, recipient, kind=NOTIFY_UPDATED, number=row.number,
                         key=f"{NOTIFY_UPDATED}:{comment_id}", summary=summary, correlation=run_id)
        return comment_id

    def _other_side(self, conn, org: str, row, actor: str) -> list[str]:
        """§9: người gửi ↔ người xử lý (người khác người gửi đã bình luận/đổi trạng thái); chưa có người xử lý → mọi người có
        `ticket.manage`. Không gửi cho chính người làm."""
        if actor != row.created_by:
            recipients = [row.created_by]
        else:
            handlers = list(dict.fromkeys(conn.execute(select(ticket_comments.c.author_id).where(
                ticket_comments.c.org_id == org, ticket_comments.c.ticket_id == row.ticket_id,
                ticket_comments.c.author_id != row.created_by).order_by(ticket_comments.c.created_seq)).scalars()))
            recipients = handlers or self.managers(org)
        return [item for item in recipients if item != actor]

    @staticmethod
    def _notify(conn, org: str, recipient: str, *, kind: str, number: int, key: str, summary: str,
                correlation: str | None) -> None:
        notification_id = f"ntf_{uuid.uuid4().hex}"
        sequence = next_notification_sequence(conn, org, recipient)
        inserted = conn.execute(pg_insert(notifications).values(
            notification_id=notification_id, org_id=org, recipient_id=recipient, sequence=sequence, kind=kind,
            target_ref=ticket_ref(number), summary=summary[:1000], source_effect_key=key,
        ).on_conflict_do_nothing(index_elements=["org_id", "source_effect_key", "recipient_id"])
            .returning(notifications.c.notification_id)).one_or_none()
        if inserted is None:
            return
        append_event(conn, org_id=org, aggregate_type="notification", aggregate_id=notification_id,
                     event_type="notification.created", payload={"notification_id": notification_id, "sequence": sequence},
                     audience={"user_ids": [recipient]}, correlation_id=correlation or notification_id)

    # --- View ---

    @staticmethod
    def _names(conn, org: str, ids: set[str]) -> dict[str, str]:
        """Tên theo org lưu ticket; id chỉ có ở space (agent của space viết thay người gửi) lấy tên trong cây org."""
        ids = {item for item in ids if item}
        if not ids:
            return {}
        rows = conn.execute(select(principals.c.org_id, principals.c.principal_id, principals.c.display_name).where(
            principals.c.org_id.in_(sorted(org_tree(conn, org))), principals.c.principal_id.in_(sorted(ids)))).all()
        names: dict[str, str] = {}
        for row in sorted(rows, key=lambda item: item.org_id == org):  # dòng của chính org ghi sau cùng, được ưu tiên
            names[row.principal_id] = row.display_name or row.principal_id
        return names

    @staticmethod
    def _org_names(conn, ids: set[str | None]) -> dict[str, str]:
        ids = {item for item in ids if item}
        if not ids:
            return {}
        return {row.org_id: row.name or row.org_id for row in conn.execute(
            select(orgs.c.org_id, orgs.c.name).where(orgs.c.org_id.in_(sorted(ids))))}

    def _name(self, conn, org: str, principal_id: str) -> str:
        return self._names(conn, org, {principal_id}).get(principal_id, principal_id)

    @staticmethod
    def _latest_comments(conn, org: str, ticket_ids: list[str]) -> dict[str, Any]:
        if not ticket_ids:
            return {}
        ranked = select(ticket_comments, func.row_number().over(
            partition_by=ticket_comments.c.ticket_id, order_by=ticket_comments.c.created_seq.desc()).label("rank")).where(
            ticket_comments.c.org_id == org, ticket_comments.c.ticket_id.in_(ticket_ids)).subquery()
        return {row.ticket_id: row for row in conn.execute(select(ranked).where(ranked.c.rank == 1))}

    @staticmethod
    def _comment(row, names: dict[str, str]) -> dict[str, Any]:
        return {"comment_id": row.comment_id, "author_id": row.author_id,
                "author_name": names.get(row.author_id, row.author_id), "via_agent_id": row.via_agent_id,
                "via_agent_name": names.get(row.via_agent_id, row.via_agent_id) if row.via_agent_id else None,
                "kind": row.kind, "text": row.text, "created_at": row.created_at}

    def _summary(self, row, names: dict[str, str], latest, spaces: dict[str, str] | None = None) -> dict[str, Any]:
        return {"ticket_id": row.ticket_id, "number": row.number, "ref": ticket_ref(row.number), "title": row.title,
                "type": row.type, "status": row.status, "area": row.area, "created_by": row.created_by,
                "created_by_name": names.get(row.created_by, row.created_by), "created_at": row.created_at,
                "updated_at": row.updated_at, "resolved_version": row.resolved_version,
                "source_org_id": row.source_org_id,
                "source_org_name": (spaces or {}).get(row.source_org_id, row.source_org_id) if row.source_org_id else None,
                "last_comment": self._comment(latest, names) if latest is not None else None}


# --- Trích đoạn (§3) ---


def build_excerpt(engine, run_id: str, requester: str, excerpt_from: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """(excerpt, source) từ một yêu cầu trước của chính requester trong hội thoại của run đang chạy.

    `excerpt_from`: `previous` (yêu cầu ngay trước yêu cầu này), `previous-N` (N yêu cầu trước) hoặc `run_id` gốc của một
    yêu cầu trong cùng hội thoại. Chỉ yêu cầu do requester gửi (trích đoạn là dữ liệu chính họ chia sẻ)."""
    selector = (excerpt_from or "").strip()
    with engine.connect() as conn:
        root_id = run_id
        for _ in range(16):
            parent = conn.execute(select(runs.c.parent_run_id).where(runs.c.run_id == root_id)).scalar()
            if not parent:
                break
            root_id = parent
        root = conn.execute(select(runs.c.org_id, runs.c.request_id, runs.c.conversation_id).where(
            runs.c.run_id == root_id)).one_or_none()
        if root is None or not root.conversation_id:
            raise TicketError("Lần chạy này không thuộc hội thoại nào nên không trích được.")
        current = conn.execute(select(turn_requests.c.enqueue_sequence).where(
            turn_requests.c.org_id == root.org_id, turn_requests.c.request_id == root.request_id)).scalar()
        base = select(turn_requests).where(
            turn_requests.c.org_id == root.org_id, turn_requests.c.conversation_id == root.conversation_id,
            turn_requests.c.requester_id == requester, turn_requests.c.run_id.is_not(None))
        previous = _PREVIOUS.match(selector)
        if previous is not None:
            back = int(previous.group(1) or 1)
            if current is not None:
                base = base.where(turn_requests.c.enqueue_sequence < current)
            request = conn.execute(base.order_by(turn_requests.c.enqueue_sequence.desc())
                                   .offset(max(back, 1) - 1).limit(1)).one_or_none()
        else:
            request = conn.execute(base.where(turn_requests.c.run_id == selector)).one_or_none()
        if request is None:
            raise TicketError(f"Không tìm thấy yêu cầu '{selector}' của requester trong hội thoại này (dùng previous, "
                              "previous-2…).")
        question = conn.execute(select(messages.c.text).where(
            messages.c.org_id == root.org_id, messages.c.message_id == request.message_id)).scalar()
        answer = conn.execute(select(messages.c.text).where(
            messages.c.org_id == root.org_id, messages.c.conversation_id == root.conversation_id,
            messages.c.run_id == request.run_id, messages.c.author_ref != requester, messages.c.thread_id.is_(None),
            messages.c.text.is_not(None)).order_by(messages.c.sequence.desc()).limit(1)).scalar()
        steps = conn.execute(select(run_steps.c.agent_id, run_steps.c.kind, run_steps.c.detail).where(
            run_steps.c.org_id == root.org_id, run_steps.c.root_run_id == request.run_id,
            run_steps.c.kind.in_(("tool_call", "sandbox_exec"))).order_by(run_steps.c.created_seq)).all()
    tools: list[dict[str, str]] = []
    for step in steps:
        tool_id = (step.detail or {}).get("tool_id") or ("sandbox_run" if step.kind == "sandbox_exec" else None)
        item = {"agent_id": step.agent_id, "tool_id": str(tool_id)} if tool_id else None
        if item and item not in tools:
            tools.append(item)
    question_text, question_cut = cut(question)
    answer_text, answer_cut = cut(answer)
    excerpt = {"question": question_text, "answer": answer_text or None, "tools": tools, "run_id": request.run_id,
               "truncated": question_cut or answer_cut}
    return excerpt, {"conversation_id": root.conversation_id, "run_id": request.run_id}


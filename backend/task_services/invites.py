"""Lời mời vào tổ chức (Spec 114, plan production AD-2): mời qua email hoặc bằng link, chọn role và space, nhận lời mời
bằng đăng nhập Google.

- **Quyền:** tạo, xem, thu hồi cần `role.manage` trên org gốc của caller (như thêm người, Spec 061); lời mời có space cần
  thêm `space.manage` (như đổi người của space, Spec 087 §6). Chỉ ở org gốc: trong space → 409
  `template_managed_by_parent`. Mỗi thao tác bind digest, có audit (`invite.created`, `invite.revoked`).
- **Token:** 32 byte ngẫu nhiên, chỉ lưu SHA-256; trả cho admin một lần (`accept_path` = `/invite#<token>`) và nằm trong
  email. Token ở phần `#` của link nên trình duyệt không gửi lên server: không vào log của web/ALB, không vào `Referer`.
- **Một lần, 7 ngày:** lời mời dùng được một lần, hết hạn sau `INVITE_TTL_SECONDS`; thu hồi được khi đang chờ. Mỗi email
  một lời mời đang chờ trong org: mời lại cùng email thì lời mời cũ bị thu hồi. Tối đa `INVITES_PENDING_LIMIT` lời mời
  đang chờ mỗi org. Email đã thuộc một người (ở bất kỳ org nào, email Google là duy nhất) → 409 `google_email_taken`.
- **Nhận lời mời** (công khai, danh tính là cookie `cai_signup` do callback Google cấp cho tài khoản chưa liên kết):
  `preview` cho trang `/invite` (tổ chức, người mời, space, role, email được mời đã che, hạn); `accept` trong một
  transaction: kiểm lời mời còn dùng được, email Google khớp (lời mời qua email), tài khoản chưa thuộc ai; tạo người ở
  org gốc với role của lời mời (Template version mới), liên kết email + `sub`, thêm vào space với role trong space
  (version mới của space), đánh dấu đã nhận, audit `invite.accepted`; rồi phiên `cai_session` như lần đăng nhập đầu.
  Role hay space trong lời mời đã bị gỡ khỏi Template → 409 `invite_outdated` (admin mời lại).
- Lời mời không tồn tại, đã dùng, đã thu hồi hay hết hạn đều là 404 `invite_invalid` như nhau.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import Connection, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from api.errors import ApiError
from governance.auth.actions import Action, ResourceType
from mailer.outbox import enqueue_email
from mailer.templates import normalize_locale
from persistence.audit import append_audit
from persistence.google_identities import normalize_email
from persistence.schema import google_identities, org_invites, orgs, principals, user_preferences
from persistence.tenancy import bind_request_org, system_scope
from runtime_config import INVITE_TTL_SECONDS, INVITES_PENDING_LIMIT, app_base_url, session_secret
from task_services import template_writes as writes
from task_services.auth import INVITE_PATH, AuthServices, Device, mask_email, read_signup_ticket
from task_services.google_identity import email_taken
from task_services.member_admin import load_people_state
from task_services.platform import NotFound, PlatformServices, utcnow
from task_services.spaces import bind_space_people, space_managers
from template.errors import TemplateError
from template.model import Template
from template.org_create import link_google_identity
from template.people import PeopleFile, Person, SupervisorAssignment, bind_people
from template.repository import current_pin
from template.store import TemplateManagedByParent, TemplateStore, lock_org

NEXT_PATH = "/"
RECENT_DAYS = 30
LIST_LIMIT = 100
INVITE_EMAIL_TEMPLATE = "invite"
EMAIL_TIMEZONE = ZoneInfo("Asia/Ho_Chi_Minh")
MAX_MEMBER_SLUG = 40


class InviteInvalid(Exception):
    """Không có, đã dùng, đã thu hồi hoặc hết hạn → 404 `invite_invalid` (không phân biệt)."""


def invite_invalid() -> ApiError:
    return ApiError(404, "invite_invalid", "Lời mời không còn dùng được. Nhờ quản trị viên gửi lời mời mới.")


def invite_outdated() -> ApiError:
    return ApiError(409, "invite_outdated",
                    "Role hoặc space trong lời mời đã thay đổi. Nhờ quản trị viên gửi lời mời mới.")


def ticket_invalid() -> ApiError:
    return ApiError(401, "signup_ticket_invalid", "Phiên đăng nhập Google đã hết hạn; đăng nhập Google lại.")


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def accept_path(token: str) -> str:
    return f"{INVITE_PATH}#{token}"


def member_slug(email: str) -> str:
    """`an.nguyen@example.com` → `an-nguyen` (không dấu, chỉ a-z0-9 và `-`)."""
    local = email.partition("@")[0]
    folded = unicodedata.normalize("NFKD", local.replace("đ", "d").replace("Đ", "D"))
    slug = re.sub(r"[^a-z0-9]+", "-", "".join(c for c in folded if not unicodedata.combining(c)).lower()).strip("-")
    return slug[:MAX_MEMBER_SLUG].rstrip("-") or "nguoi-moi"


def format_expiry(moment: datetime, locale: str) -> str:
    local = moment.astimezone(EMAIL_TIMEZONE)
    if locale == "en":
        return f"{local:%Y-%m-%d %H:%M} (Vietnam time)"
    return f"{local:%H:%M %d/%m/%Y} (giờ Việt Nam)"


def _status(row, now: datetime) -> str:
    if row.status == "pending" and row.expires_at <= now:
        return "expired"
    return row.status


def _role_options(template: Template) -> list[dict[str, str]]:
    return [{"role_id": role.role_id, "title": role.title} for role in template.roles]


def _space_manager_roles(template: Template) -> set[str]:
    return {role.role_id for role in template.roles
            if any(permission.action is Action.SPACE_MANAGE for permission in role.permissions)}


def _template_of(conn: Connection, org_id: str) -> Template | None:
    pin = current_pin(conn, org_id)
    if pin is None:
        return None
    template, _, _ = load_people_state(conn, org_id, pin.version)
    return template


def _taken_anywhere(engine, email: str, sub: str | None = None) -> bool:
    """Email (hoặc `sub`) Google đã liên kết với một người ở bất kỳ tenant nào (email Google là duy nhất toàn cục)."""
    condition = google_identities.c.email == email
    if sub is not None:
        condition = or_(condition, google_identities.c.sub == sub)
    with system_scope("invite: email Google đã liên kết ở tenant khác"), engine.connect() as conn:
        return conn.execute(select(google_identities.c.principal_id).where(condition).limit(1)).first() is not None


@dataclass(frozen=True)
class InviteAccepted:
    org_id: str
    member_id: str
    next: str
    session_token: str


class InviteServices:
    """Phía quản trị: tạo, liệt kê, thu hồi lời mời của org gốc."""

    def __init__(self, services: PlatformServices) -> None:
        self.services = services
        self.engine = services.engine

    def _manage(self, caller: str, payload: dict[str, Any], *, space: bool = False):
        context = self.services.viewer(caller)
        digest = writes.digest_of(payload)
        self.services.authorize(context, Action.ROLE_MANAGE, ResourceType.ROLE, context.org_id, payload_digest=digest)
        if space:
            self.services.authorize(context, Action.SPACE_MANAGE, ResourceType.SPACE, context.org_id,
                                    payload_digest=digest)
        with self.engine.connect() as conn:
            parent = conn.execute(select(orgs.c.parent_org_id).where(orgs.c.org_id == context.org_id)).scalar_one_or_none()
        if parent is not None:
            # Spec 087 §7: người và email Google thuộc org gốc; lời mời cũng vậy.
            raise TemplateManagedByParent(context.org_id, parent)
        return context, digest

    # --- Đọc ---

    def list(self, caller: str) -> dict[str, Any]:
        """Lời mời đang chờ (cả đã hết hạn) và lời mời đã nhận/thu hồi trong `RECENT_DAYS` ngày, mới nhất trước; kèm lựa
        chọn cho form (role của org gốc, space và role của từng space)."""
        context, _ = self._manage(caller, {"operation": "invite.list"})
        root = context.org_id
        now = utcnow()
        with self.engine.connect() as conn:
            rows = conn.execute(select(org_invites).where(
                org_invites.c.org_id == root,
                or_(org_invites.c.status == "pending", org_invites.c.created_at >= now - timedelta(days=RECENT_DAYS)))
                .order_by(org_invites.c.created_seq.desc()).limit(LIST_LIMIT)).all()
            names = self._names(conn, root, rows)
            options = self._options(conn, root)
        spaces = {space["org_id"]: space["name"] for space in options["spaces"]}
        return {"items": [self._view(row, names, spaces, now) for row in rows], "options": options,
                "pending_limit": INVITES_PENDING_LIMIT}

    @staticmethod
    def _names(conn: Connection, root: str, rows) -> dict[str, str]:
        ids = {row.created_by for row in rows} | {row.accepted_principal_id for row in rows if row.accepted_principal_id}
        if not ids:
            return {}
        return dict(conn.execute(select(principals.c.principal_id, principals.c.display_name).where(
            principals.c.org_id == root, principals.c.principal_id.in_(sorted(ids)))).all())

    @staticmethod
    def _options(conn: Connection, root: str) -> dict[str, Any]:
        template = _template_of(conn, root)
        managers = _space_manager_roles(template) if template is not None else set()
        spaces = []
        for row in conn.execute(select(orgs.c.org_id, orgs.c.name).where(
                orgs.c.parent_org_id == root, orgs.c.status == "active").order_by(orgs.c.name, orgs.c.org_id)):
            space_template = _template_of(conn, row.org_id)
            spaces.append({"org_id": row.org_id, "name": row.name,
                           "roles": _role_options(space_template) if space_template is not None else []})
        return {"roles": [option | {"manages_spaces": option["role_id"] in managers}
                          for option in (_role_options(template) if template is not None else [])],
                "spaces": spaces}

    @staticmethod
    def _view(row, names: dict[str, str], spaces: dict[str, str], now: datetime) -> dict[str, Any]:
        return {
            "invite_id": row.invite_id, "kind": "email" if row.email else "link", "email": row.email,
            "role_ids": list(row.role_ids or []), "space_org_id": row.space_org_id,
            "space_name": spaces.get(row.space_org_id) if row.space_org_id else None,
            "space_role_ids": list(row.space_role_ids or []), "locale": row.locale, "status": _status(row, now),
            "created_by": row.created_by, "created_by_name": names.get(row.created_by, row.created_by),
            "created_at": row.created_at, "expires_at": row.expires_at, "accepted_at": row.accepted_at,
            "accepted_member_id": row.accepted_principal_id,
            "accepted_member_name": names.get(row.accepted_principal_id) if row.accepted_principal_id else None,
            "email_sent": row.email_id is not None,
        }

    # --- Ghi ---

    def create(self, caller: str, body, idempotency_key: str) -> dict[str, Any]:
        email = normalize_email(body.email) if body.email else None
        payload = {"operation": "invite.create", **body.model_dump(mode="json"), "email": email}
        context, digest = self._manage(caller, payload, space=body.space_org_id is not None)
        root = context.org_id
        role_ids = sorted(set(body.role_ids))
        space_role_ids = sorted(set(body.space_role_ids))
        if body.space_org_id is None and space_role_ids:
            raise ApiError(422, "invalid_configuration", "Role trong space cần chọn space.")
        if body.space_org_id is not None and not space_role_ids:
            raise ApiError(422, "invalid_configuration", "Chọn ít nhất một role trong space.")
        if body.space_org_id is None and not role_ids:
            raise ApiError(422, "invalid_configuration", "Chọn ít nhất một role, hoặc một space và role trong space.")
        base_url = app_base_url() if email else None
        if email and base_url is None:
            raise ApiError(503, "invite_email_unconfigured",
                           "Chưa cấu hình địa chỉ web (CAI_APP_BASE_URL) nên chưa gửi được email mời; dùng lời mời bằng link.")
        if email and _taken_anywhere(self.engine, email):
            raise email_taken()
        now = utcnow()
        token = secrets.token_urlsafe(32)
        invite_id = f"inv_{uuid.uuid4().hex}"
        with self.engine.begin() as conn:
            replay = writes.find_replay(conn, root, caller, "invite.create", idempotency_key, digest)
            if replay is not None:
                return replay | {"accept_path": None}
            template = _template_of(conn, root)
            if template is None:
                raise ApiError(409, "template_not_configured", "Org chưa có Template hiện hành.")
            self._check_roles(template, role_ids)
            space_name = None
            if body.space_org_id is not None:
                space_name = self._check_space(conn, root, body.space_org_id, space_role_ids)
                if set(role_ids) & _space_manager_roles(template):
                    # Spec 087 Q2: người quản lý space không là thành viên space.
                    raise ApiError(422, "invalid_configuration",
                                   "Role quản lý space không đi cùng việc vào một space; bỏ role đó hoặc bỏ space.")
            if email:
                conn.execute(update(org_invites).where(
                    org_invites.c.org_id == root, org_invites.c.email == email, org_invites.c.status == "pending")
                    .values(status="revoked", revoked_at=func.now(), revoked_by=caller))
            pending = conn.execute(select(func.count()).select_from(org_invites).where(
                org_invites.c.org_id == root, org_invites.c.status == "pending",
                org_invites.c.expires_at > now)).scalar_one()
            if pending >= INVITES_PENDING_LIMIT:
                raise ApiError(409, "invite_limit_reached",
                               f"Đã có {INVITES_PENDING_LIMIT} lời mời đang chờ; thu hồi bớt trước khi mời thêm.")
            locale = normalize_locale(body.locale or self._locale(conn, root, caller))
            expires_at = now + timedelta(seconds=INVITE_TTL_SECONDS)
            conn.execute(pg_insert(org_invites).values(
                invite_id=invite_id, org_id=root, token_hash=token_hash(token), email=email, role_ids=role_ids,
                space_org_id=body.space_org_id, space_role_ids=space_role_ids, locale=locale, status="pending",
                created_by=caller, expires_at=expires_at))
            if email:
                org_name = conn.execute(select(orgs.c.name).where(orgs.c.org_id == root)).scalar_one()
                inviter = conn.execute(select(principals.c.display_name).where(
                    principals.c.org_id == root, principals.c.principal_id == caller)).scalar_one_or_none() or caller
                email_id = enqueue_email(conn, org_id=root, to_address=email, template=INVITE_EMAIL_TEMPLATE,
                                         locale=locale, dedupe_key=f"invite:{invite_id}", context={
                                             "inviter_name": inviter,
                                             "org_name": f"{org_name} · {space_name}" if space_name else org_name,
                                             "accept_url": f"{base_url}{accept_path(token)}",
                                             "expires_at": format_expiry(expires_at, locale)})
                conn.execute(update(org_invites).where(org_invites.c.invite_id == invite_id).values(email_id=email_id))
            append_audit(conn, org_id=root, actor_id=caller, event="invite.created", resource_type="invite",
                         resource_id=invite_id, decision="allow", reason_code="email" if email else "link",
                         payload_digest=digest)
            row = conn.execute(select(org_invites).where(org_invites.c.invite_id == invite_id)).one()
            names = self._names(conn, root, [row])
            view = self._view(row, names, {body.space_org_id: space_name} if space_name else {}, now)
            # Sổ chống gửi trùng không giữ token: gửi lại cùng Idempotency-Key trả lời mời, không trả link.
            writes.remember(conn, root, caller, "invite.create", idempotency_key, digest,
                            {"invite": _jsonable(view), "accept_path": None})
        return {"invite": view, "accept_path": accept_path(token)}

    def revoke(self, caller: str, invite_id: str) -> dict[str, Any]:
        """Thu hồi lời mời đang chờ; đã nhận/đã thu hồi → không đổi gì (idempotent theo giá trị)."""
        context, digest = self._manage(caller, {"operation": "invite.revoke", "invite_id": invite_id})
        root = context.org_id
        now = utcnow()
        with self.engine.begin() as conn:
            row = conn.execute(select(org_invites).where(
                org_invites.c.org_id == root, org_invites.c.invite_id == invite_id).with_for_update()).one_or_none()
            if row is None:
                raise NotFound(f"invite:{invite_id}")
            if row.status == "pending":
                conn.execute(update(org_invites).where(org_invites.c.invite_id == invite_id)
                             .values(status="revoked", revoked_at=func.now(), revoked_by=caller))
                append_audit(conn, org_id=root, actor_id=caller, event="invite.revoked", resource_type="invite",
                             resource_id=invite_id, decision="allow", payload_digest=digest)
                row = conn.execute(select(org_invites).where(org_invites.c.invite_id == invite_id)).one()
            names = self._names(conn, root, [row])
            spaces = dict(conn.execute(select(orgs.c.org_id, orgs.c.name).where(orgs.c.parent_org_id == root)).all())
        return self._view(row, names, spaces, now)

    # --- Nội bộ ---

    @staticmethod
    def _locale(conn: Connection, root: str, caller: str) -> str | None:
        return conn.execute(select(user_preferences.c.locale).where(
            user_preferences.c.org_id == root, user_preferences.c.principal_id == caller)).scalar_one_or_none()

    @staticmethod
    def _check_roles(template: Template, role_ids: list[str]) -> None:
        known = {role.role_id for role in template.roles}
        unknown = sorted(set(role_ids) - known)
        if unknown:
            raise ApiError(422, "invalid_configuration", f"Role không có trong Template: {', '.join(unknown)}.")

    @classmethod
    def _check_space(cls, conn: Connection, root: str, space_org_id: str, role_ids: list[str]) -> str:
        name = conn.execute(select(orgs.c.name).where(
            orgs.c.org_id == space_org_id, orgs.c.parent_org_id == root, orgs.c.status == "active")).scalar_one_or_none()
        template = _template_of(conn, space_org_id) if name is not None else None
        if template is None:
            raise NotFound(f"space:{space_org_id}")
        cls._check_roles(template, role_ids)
        return name


def _jsonable(view: dict[str, Any]) -> dict[str, Any]:
    return {key: value.isoformat() if isinstance(value, datetime) else value for key, value in view.items()}


class InviteAcceptance:
    """Phía người được mời (route công khai): xem trước và nhận lời mời bằng tài khoản Google trong cookie `cai_signup`."""

    def __init__(self, services: PlatformServices, *, device: Device | None = None) -> None:
        self.services = services
        self.engine = services.engine
        self._device = device

    def _find(self, token: str):
        if not token or len(token) > 128:
            raise InviteInvalid()
        with system_scope("invite: tìm lời mời theo token trước khi biết org"), self.engine.connect() as conn:
            row = conn.execute(select(org_invites).where(org_invites.c.token_hash == token_hash(token))).one_or_none()
        if row is None or _status(row, utcnow()) != "pending":
            raise InviteInvalid()
        # Spec 110: từ đây request ở trong tenant của lời mời.
        bind_request_org(row.org_id)
        return row

    @staticmethod
    def _ticket(cookie: str | None):
        return read_signup_ticket(session_secret(), cookie, now=utcnow().timestamp())

    def preview(self, token: str, cookie: str | None) -> dict[str, Any]:
        row = self._find(token)
        ticket = self._ticket(cookie)
        with self.engine.connect() as conn:
            org_name = conn.execute(select(orgs.c.name).where(orgs.c.org_id == row.org_id)).scalar_one()
            inviter = conn.execute(select(principals.c.display_name).where(
                principals.c.org_id == row.org_id, principals.c.principal_id == row.created_by)).scalar_one_or_none()
            template = _template_of(conn, row.org_id)
            titles = {role.role_id: role.title for role in template.roles} if template is not None else {}
            space_name, space_titles = None, {}
            if row.space_org_id:
                space_name = conn.execute(select(orgs.c.name).where(orgs.c.org_id == row.space_org_id)).scalar_one_or_none()
                space_template = _template_of(conn, row.space_org_id)
                space_titles = {role.role_id: role.title for role in space_template.roles} if space_template else {}
        email = normalize_email(ticket.email) if ticket is not None else None
        return {
            "org_name": org_name, "inviter_name": inviter or row.created_by,
            "roles": [titles.get(role_id, role_id) for role_id in row.role_ids or []],
            "space_name": space_name, "space_roles": [space_titles.get(role_id, role_id) for role_id in row.space_role_ids or []],
            "email_hint": mask_email(row.email) if row.email else None, "expires_at": row.expires_at,
            "google_email": email,
            "email_matches": None if email is None or row.email is None else email == row.email,
        }

    def accept(self, token: str, cookie: str | None) -> InviteAccepted:
        ticket = self._ticket(cookie)
        if ticket is None:
            raise ticket_invalid()
        row = self._find(token)
        email = normalize_email(ticket.email)
        if row.email is not None and row.email != email:
            raise ApiError(409, "invite_email_mismatch",
                           f"Lời mời này dành cho {mask_email(row.email)}; đăng nhập Google bằng đúng tài khoản đó.")
        if _taken_anywhere(self.engine, email, ticket.sub):
            raise email_taken()
        root = row.org_id
        display_name = (ticket.name or "").strip()[:80] or email.partition("@")[0]
        member_id = self._free_member_id(member_slug(email))
        try:
            with self.engine.begin() as conn:
                lock_org(conn, root)
                current = conn.execute(select(org_invites).where(org_invites.c.invite_id == row.invite_id)
                                       .with_for_update()).one()
                if _status(current, utcnow()) != "pending":
                    raise InviteInvalid()
                root_version = self._join_root(conn, current, member_id, display_name)
                link_google_identity(conn, org_id=root, principal_id=member_id, email=email, sub=ticket.sub,
                                     actor=member_id)
                if current.space_org_id:
                    self._join_space(conn, current, member_id, display_name, root_version)
                conn.execute(update(org_invites).where(org_invites.c.invite_id == current.invite_id).values(
                    status="accepted", accepted_at=func.now(), accepted_principal_id=member_id))
                for org in [root, *([current.space_org_id] if current.space_org_id else [])]:
                    append_audit(conn, org_id=org, actor_id=member_id, event="invite.accepted", resource_type="invite",
                                 resource_id=current.invite_id, decision="allow",
                                 reason_code=f"template_version_{root_version}")
        except IntegrityError:
            # Email/`sub` vừa được liên kết ở chỗ khác giữa lúc kiểm và lúc ghi: transaction đã rollback.
            raise email_taken() from None
        session_token = AuthServices(self.services, device=self._device).new_session(root, member_id)
        return InviteAccepted(org_id=root, member_id=member_id, next=NEXT_PATH, session_token=session_token)

    def _free_member_id(self, slug: str) -> str:
        """`user-<slug>` chưa ai dùng ở bất kỳ tenant nào (người mẫu/`viewer` tìm org theo principal)."""
        with system_scope("invite: định danh người mới chưa dùng ở tenant nào"), self.engine.connect() as conn:
            for n in range(1, 100):
                candidate = f"user-{slug}" if n == 1 else f"user-{slug}-{n}"
                if conn.execute(select(principals.c.principal_id).where(
                        principals.c.principal_id == candidate).limit(1)).first() is None:
                    return candidate
        return f"user-{slug}-{secrets.token_hex(3)}"

    @staticmethod
    def _join_root(conn: Connection, invite, member_id: str, display_name: str) -> int:
        root = invite.org_id
        pin = current_pin(conn, root)
        if pin is None:
            raise invite_outdated()
        template, users, supervisors = load_people_state(conn, root, pin.version)
        if not set(invite.role_ids or []) <= {role.role_id for role in template.roles}:
            raise invite_outdated()
        users[member_id] = Person(principal_id=member_id, display_name=display_name, org_id=root,
                                  role_ids=tuple(invite.role_ids or []))
        people = PeopleFile(people=tuple(users.values()), supervisors=tuple(
            SupervisorAssignment(org_id=root, agent=agent, principal_id=principal)
            for agent, principal in supervisors.items() if principal in users))
        try:
            profiles = bind_people(people, template)
        except TemplateError:
            raise invite_outdated() from None
        return TemplateStore.append_people_version(conn, template, profiles, created_by=member_id,
                                                   note="Nhận lời mời").version

    @staticmethod
    def _join_space(conn: Connection, invite, member_id: str, display_name: str, root_version: int) -> None:
        root, space = invite.org_id, invite.space_org_id
        found = conn.execute(select(orgs.c.org_id).where(
            orgs.c.org_id == space, orgs.c.parent_org_id == root, orgs.c.status == "active")).first()
        if found is None or member_id in space_managers(conn, root, root_version):
            raise invite_outdated()
        lock_org(conn, space)
        pin = current_pin(conn, space)
        if pin is None:
            raise invite_outdated()
        template, users, supervisors = load_people_state(conn, space, pin.version)
        if not set(invite.space_role_ids or []) <= {role.role_id for role in template.roles}:
            raise invite_outdated()
        users[member_id] = Person(principal_id=member_id, display_name=display_name, org_id=space,
                                  role_ids=tuple(invite.space_role_ids))
        profiles, off = bind_space_people(template, users, supervisors)
        TemplateStore.write_space_version(conn, template, profiles, owner_org_id=root, previous_version=pin.version,
                                          disabled_agents=off, created_by=member_id, note="Nhận lời mời")


__all__ = ["INVITE_PATH", "InviteAcceptance", "InviteAccepted", "InviteInvalid", "InviteServices", "accept_path",
           "invite_invalid", "token_hash"]

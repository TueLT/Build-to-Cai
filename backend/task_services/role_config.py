"""Quản trị role + permission của org qua tab Role config (Spec 056).

- **Quyền:** đọc cần `admin.view` trên `org:<org_id>` (như dashboard, có audit); ghi cần `role.manage`
  trên cùng resource (Template mẫu cấp cho `org-admin`). Mọi thao tác qua `PlatformServices.authorize`.
  Ghi chỉ chạy ở `local`/`test`/`demo` như config editor và connector; `production` →
  `demo_configuration_only`.
- **Lưu = Template version mới:** role là dữ liệu Template (ADR 009 §2), `template_versions` bất biến;
  mỗi lần tạo/sửa/xóa ghi một version mới (member + role membership giữ nguyên như version gốc qua
  `TemplateStore.append_edited_version`) rồi mới dịch con trỏ hiện hành. Run đang chạy giữ grant của
  version đã pin. Không có luồng draft/approval — như config editor: validate + version + audit.
- **Validate:** tái dùng `check_template` (matrix action/resource, `tool.execute` bị từ chối theo role,
  `org:` chỉ nhận org của chính Template, `reports_to` là role con người và không có chu trình, `role_id`
  chung namespace với agent). Xóa role bị chặn bằng 409 conflict khi còn tham chiếu (member giữ role,
  supervisor_role, interaction, approval rule, effect, corpus reader, room) hoặc khi role đang cấp
  `role.manage` (tránh tự khóa mình khỏi màn quản trị; gỡ quyền bằng PUT vẫn làm được, có audit).
- **Optimistic concurrency:** body mang `expected_template_version`; lệch version hiện hành → 409 như
  config editor/connector. Ghi bắt buộc `Idempotency-Key` (bảng `idempotency_keys`).
"""

import hashlib
from typing import Any

from sqlalchemy import insert, select

from api.errors import ApiError
from domain.canonical import canonical_json
from governance.auth.actions import Action, ResourceType
from persistence.audit import append_audit
from persistence.schema import idempotency_keys, role_memberships
from pydantic import ValidationError
from runtime_config import demo_features_allowed
from task_services.platform import Conflict, Denied, NotFound
from task_services.template_changes import TemplateChangeServices
from template.errors import TemplateError, TemplateNotConfigured
from template.loader import check_template
from template.model import Permission, Role, Template
from template.repository import current_pin, load_template
from template.store import TemplateStore, lock_org


class RoleConfigServices:
    def __init__(self, services) -> None:
        self.services = services
        self.engine = services.engine

    # --- Quyền ---

    def _view(self, caller: str):
        """Đọc cấu hình role: `admin.view` trên org của chính viewer, như các tab dashboard khác."""
        context = self.services.viewer(caller)
        self.services.authorize(context, Action.ADMIN_VIEW, ResourceType.ADMIN, context.org_id)
        return context

    def _manage(self, caller: str, digest: str):
        """Ghi role: `role.manage` trên org của chính viewer (action effect → bind digest), demo only."""
        context = self.services.viewer(caller)
        if not demo_features_allowed():
            raise Denied("demo_configuration_only")
        self.services.authorize(context, Action.ROLE_MANAGE, ResourceType.ROLE, context.org_id,
                                payload_digest=digest)
        return context

    # --- Đọc ---

    def listing(self, caller: str) -> dict[str, Any]:
        context = self._view(caller)
        org = context.org_id
        with self.engine.connect() as conn:
            pin = current_pin(conn, org)
            if pin is None:
                raise TemplateNotConfigured(org)
            template = load_template(conn, org, pin.version)
        return {
            "org_id": org, "template_version": pin.version, "can_manage": (can_manage := self._can_manage(caller)),
            # Spec 057: không có `role.manage` nhưng có `template.propose` → FE gửi yêu cầu cho admin duyệt.
            "can_propose": not can_manage and TemplateChangeServices(self.services).can_propose(caller),
            "roles": [_role_view(role) for role in template.roles],
        }

    def _can_manage(self, caller: str) -> bool:
        """Probe `role.manage` (decision nào cũng ghi audit); caller chỉ có `admin.view` → False."""
        try:
            self._manage(caller, _digest({"operation": "role.can_manage"}))
        except Denied:
            return False
        return True

    # --- Tạo ---

    def create(self, caller: str, body, idempotency_key: str) -> dict[str, Any]:
        digest = _digest({"operation": "role.create", **body.model_dump(mode="json")})
        context = self._manage(caller, digest)
        org = context.org_id
        with self.engine.begin() as conn:
            lock_org(conn, org)
            replay = self._replay(org, caller, "role.create", idempotency_key, digest, conn=conn)
            if replay is not None:
                return replay
            version = self._check_version(conn, org, body.expected_template_version)
            template = load_template(conn, org, version)
            if _find_role(template, body.role_id) is not None:
                raise Conflict(f"Role '{body.role_id}' đã tồn tại.")
            if any(agent.member_id == body.role_id for agent in template.agents):
                raise Conflict(f"'{body.role_id}' đã là agent; role và agent chung một không gian tên member.")
            role = _role_model(body.role_id, body)
            updated = _validated(_with_roles(template, [*template.roles, role]))
            new_pin = TemplateStore.append_edited_version(conn, updated, base_version=version, created_by=caller)
            response = {"role_id": body.role_id, "template_version": new_pin.version, "digest": new_pin.digest}
            self._remember(conn, org, caller, "role.create", idempotency_key, digest, response)
            self._audit(conn, org, caller, "role.created", body.role_id, new_pin.version, digest)
        return response

    # --- Sửa ---

    def update(self, caller: str, role_id: str, body, idempotency_key: str) -> dict[str, Any]:
        digest = _digest({"operation": "role.update", "role_id": role_id, **body.model_dump(mode="json")})
        context = self._manage(caller, digest)
        org = context.org_id
        with self.engine.begin() as conn:
            lock_org(conn, org)
            replay = self._replay(org, caller, "role.update", idempotency_key, digest, conn=conn)
            if replay is not None:
                return replay
            version = self._check_version(conn, org, body.expected_template_version)
            template = load_template(conn, org, version)
            if _find_role(template, role_id) is None:
                raise NotFound(f"role:{role_id}")
            replaced = _role_model(role_id, body)
            roles = [replaced if role.role_id == role_id else role for role in template.roles]
            updated = _validated(_with_roles(template, roles))
            new_pin = TemplateStore.append_edited_version(conn, updated, base_version=version, created_by=caller)
            response = {"role_id": role_id, "template_version": new_pin.version, "digest": new_pin.digest}
            self._remember(conn, org, caller, "role.update", idempotency_key, digest, response)
            self._audit(conn, org, caller, "role.updated", role_id, new_pin.version, digest)
        return response

    # --- Xóa ---

    def delete(self, caller: str, role_id: str, expected_template_version: int, idempotency_key: str) -> dict[str, Any]:
        digest = _digest({"operation": "role.delete", "role_id": role_id,
                          "expected_template_version": expected_template_version})
        context = self._manage(caller, digest)
        org = context.org_id
        with self.engine.begin() as conn:
            lock_org(conn, org)
            replay = self._replay(org, caller, "role.delete", idempotency_key, digest, conn=conn)
            if replay is not None:
                return replay
            version = self._check_version(conn, org, expected_template_version)
            template = load_template(conn, org, version)
            holders = conn.execute(select(role_memberships.c.principal_id).where(
                role_memberships.c.org_id == org, role_memberships.c.template_version == version,
                role_memberships.c.role_id == role_id)).scalars().all()
            role = _deletable_role(template, role_id, holders)
            updated = _validated(_with_roles(template, [r for r in template.roles if r.role_id != role_id]))
            new_pin = TemplateStore.append_edited_version(conn, updated, base_version=version, created_by=caller)
            response = {"role_id": role_id, "template_version": new_pin.version, "digest": new_pin.digest}
            self._remember(conn, org, caller, "role.delete", idempotency_key, digest, response)
            self._audit(conn, org, caller, "role.deleted", role_id, new_pin.version, digest)
        return response

    # --- Nội bộ (cùng quy ước với connector/config editor) ---

    @staticmethod
    def _check_version(conn, org: str, expected: int) -> int:
        current = current_pin(conn, org)
        if current is None:
            raise Conflict("Org không còn Template hiện hành. Tải lại trước khi lưu.")
        if expected != current.version:
            raise Conflict("Template đã có version mới. Tải lại trước khi lưu để tránh ghi đè.")
        return current.version

    def _replay(self, org, caller, operation, key, digest, *, conn=None):
        k = idempotency_keys.c
        statement = select(idempotency_keys).where(k.org_id == org, k.requester_id == caller,
                                                   k.operation == operation, k.idempotency_key == key)
        if conn is None:
            with self.engine.connect() as own:
                previous = own.execute(statement).one_or_none()
        else:
            previous = conn.execute(statement).one_or_none()
        if previous is None:
            return None
        if previous.payload_digest != digest:
            raise Conflict("Idempotency-Key đã được dùng cho thao tác khác.")
        return previous.result_ref

    @staticmethod
    def _remember(conn, org, caller, operation, key, digest, response):
        conn.execute(insert(idempotency_keys).values(org_id=org, requester_id=caller, operation=operation,
                                                     idempotency_key=key, payload_digest=digest, result_ref=response))

    @staticmethod
    def _audit(conn, org, caller, event, role_id, version, digest):
        append_audit(conn, org_id=org, actor_id=caller, event=event, resource_type="role", resource_id=role_id,
                     decision="allow", reason_code=f"template_version_{version}", payload_digest=digest)


# --- Helper của service ---

def _role_view(role: Role) -> dict[str, Any]:
    return {"role_id": role.role_id, "title": role.title, "responsibilities": role.responsibilities,
            "reports_to": role.reports_to,
            "permissions": [{"action": p.action.value, "resource": p.resource} for p in role.permissions]}


def _role_model(role_id: str, body) -> Role:
    return Role(role_id=role_id, title=body.title, responsibilities=body.responsibilities,
                reports_to=body.reports_to,
                permissions=tuple(Permission(action=p.action, resource=p.resource) for p in body.permissions))


def _find_role(template: Template, role_id: str) -> Role | None:
    return next((role for role in template.roles if role.role_id == role_id), None)


def _with_roles(template: Template, roles: list[Role]) -> Template:
    return Template.model_validate(template.model_dump() | {"roles": [r.model_dump() for r in roles]})


def _validated(template: Template) -> Template:
    """check_template trên nội dung mới; lỗi có đường dẫn trường rõ (như connector/config editor)."""
    try:
        return check_template(template)
    except TemplateError as exc:
        raise ApiError(422, "invalid_configuration", str(exc)) from exc
    except (ValueError, ValidationError) as exc:
        raise ApiError(422, "invalid_configuration", str(exc)) from exc


def _ensure_unreferenced(template: Template, role_id: str) -> None:
    """Tham chiếu role trong Template → 409 có mã ổn định; check_template chỉ là lưới cuối."""
    refs = [f"supervisor_role của agent '{agent.member_id}'" for agent in template.agents
            if agent.supervisor_role == role_id]
    refs += [f"interaction '{rule.rule_id}'" for rule in template.rules.interactions
             if f"role:{role_id}" in (rule.assigner, rule.assignee)]
    refs += [f"approval rule '{rule.kind}'" for rule in template.rules.approval_rules if rule.role == role_id]
    refs += [f"effect '{effect.effect_type}'" for effect in template.effects if effect.recipient_role == role_id]
    refs += [f"corpus '{corpus.corpus_id}'" for corpus in template.corpora if role_id in corpus.readers]
    refs += [f"room '{room.room_id}'" for room in template.rooms if role_id in room.roles]
    if refs:
        raise Conflict(f"Role '{role_id}' còn được tham chiếu bởi: {', '.join(refs)}.")


def _deletable_role(template: Template, role_id: str, holders: list[str]) -> Role:
    """Role xóa được: tồn tại, không cấp `role.manage`, không còn member giữ và không còn tham chiếu."""
    role = _find_role(template, role_id)
    if role is None:
        raise NotFound(f"role:{role_id}")
    if any(p.action is Action.ROLE_MANAGE for p in role.permissions):
        raise Conflict(f"Role '{role_id}' đang cấp role.manage nên không xóa được ở đây; "
                       "gỡ quyền này bằng sửa role trước.")
    if holders:
        raise Conflict(f"Role '{role_id}' còn được gắn cho member: {', '.join(sorted(holders))}. "
                       "Gỡ member khỏi role trước khi xóa.")
    _ensure_unreferenced(template, role_id)
    return role


def _digest(payload) -> str:
    return hashlib.sha256(canonical_json(payload).encode()).hexdigest()

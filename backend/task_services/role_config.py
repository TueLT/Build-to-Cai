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
- **Gán đi kèm lần lưu (Spec 056, chế độ demo):** `people` = tập principal giữ role; `agents` = tập
  agent có `supervisor_role` = role (mỗi agent một role giám sát nên gán là chuyển, gỡ phải kèm
  `agent_moves` chỉ role đích). Principal phải là người (`kind=user`) đang active của org. Gán được
  validate + ghi trong cùng transaction/version với quyền; `None` = không đụng gán hiện có (tương
  thích client cũ). Gỡ người cuối cùng thì role vẫn tồn tại — chỉ là không ai giữ.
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
from persistence.schema import idempotency_keys, principals, role_memberships
from pydantic import ValidationError
from runtime_config import demo_features_allowed
from task_services.platform import Conflict, Denied, NotFound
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
            people_by_role, available_people = self._people(conn, org, pin.version)
        agents_by_role: dict[str, list[dict[str, str]]] = {}
        for agent in template.agents:
            agents_by_role.setdefault(agent.supervisor_role, []).append(
                {"id": agent.member_id, "display_name": agent.display_name})
        return {
            "org_id": org, "template_version": pin.version, "can_manage": self._can_manage(caller),
            "roles": [_role_view(role, people_by_role.get(role.role_id, []), agents_by_role.get(role.role_id, []))
                      for role in template.roles],
            "available_people": available_people,
            "available_agents": [{"id": agent.member_id, "display_name": agent.display_name}
                                 for agent in template.agents],
        }

    @staticmethod
    def _people(conn, org: str, version: int) -> tuple[dict[str, list[dict[str, str]]], list[dict[str, str]]]:
        """Người giữ role theo version (chỉ kind=user) + toàn bộ người active của org để gán."""
        rows = conn.execute(
            select(role_memberships.c.role_id, role_memberships.c.principal_id, principals.c.display_name)
            .join(principals, (principals.c.org_id == role_memberships.c.org_id)
                  & (principals.c.principal_id == role_memberships.c.principal_id))
            .where(role_memberships.c.org_id == org, role_memberships.c.template_version == version,
                   principals.c.kind == "user")
            .order_by(role_memberships.c.role_id, role_memberships.c.principal_id)).all()
        by_role: dict[str, list[dict[str, str]]] = {}
        for row in rows:
            by_role.setdefault(row.role_id, []).append({"id": row.principal_id, "display_name": row.display_name})
        available = [{"id": row.principal_id, "display_name": row.display_name} for row in conn.execute(
            select(principals.c.principal_id, principals.c.display_name)
            .where(principals.c.org_id == org, principals.c.kind == "user", principals.c.status == "active")
            .order_by(principals.c.principal_id)).all()]
        return by_role, available

    def _can_manage(self, caller: str) -> bool:
        """Probe `role.manage` (decision nào cũng ghi audit); caller chỉ có `admin.view` → False."""
        try:
            self._manage(caller, _digest({"operation": "role.can_manage"}))
        except Denied:
            return False
        return True

    def _apply_assignments(self, conn, org: str, template: Template, role_id: str,
                           body) -> tuple[Template, dict[str, set[str]] | None]:
        """Gán người/agent đi kèm lần lưu (Spec 056): kiểm principal, patch `supervisor_role`, tính override.

        Trả (template sau patch, membership_overrides cho version mới); override `None` khi body không
        đụng gán (`people: None`) — version mới copy membership của version gốc như cũ.
        """
        overrides: dict[str, set[str]] | None = None
        if body.people is not None:
            self._check_people(conn, org, body.people)
            overrides = {role_id: set(body.people)}
        if body.agents is not None:
            template = _with_supervisors(template, role_id, set(body.agents), body.agent_moves)
        return template, overrides

    @staticmethod
    def _check_people(conn, org: str, people: list[str]) -> None:
        """Người gán vào role phải là principal `kind=user`, đang active, của đúng org."""
        if not people:
            return
        rows = conn.execute(select(principals.c.principal_id, principals.c.kind, principals.c.status)
                            .where(principals.c.org_id == org,
                                   principals.c.principal_id.in_(people))).all()
        by_id = {row.principal_id: row for row in rows}
        for principal_id in people:
            row = by_id.get(principal_id)
            if row is None:
                raise ApiError(422, "invalid_configuration", f"Không có principal '{principal_id}' trong org.")
            if row.kind != "user":
                raise ApiError(422, "invalid_configuration",
                               f"'{principal_id}' không phải người (kind={row.kind}); role chỉ gán cho người.")
            if row.status != "active":
                raise ApiError(422, "invalid_configuration",
                               f"'{principal_id}' đã bị tắt; chỉ gán người đang active.")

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
            updated, overrides = self._apply_assignments(conn, org, _with_roles(template, [*template.roles, role]),
                                                         body.role_id, body)
            updated = _validated(updated)
            new_pin = TemplateStore.append_edited_version(conn, updated, base_version=version, created_by=caller,
                                                          membership_overrides=overrides)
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
            updated, overrides = self._apply_assignments(conn, org, _with_roles(template, roles), role_id, body)
            updated = _validated(updated)
            new_pin = TemplateStore.append_edited_version(conn, updated, base_version=version, created_by=caller,
                                                          membership_overrides=overrides)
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

def _role_view(role: Role, people: list[dict[str, str]] | None = None,
               agents: list[dict[str, str]] | None = None) -> dict[str, Any]:
    return {"role_id": role.role_id, "title": role.title, "responsibilities": role.responsibilities,
            "reports_to": role.reports_to,
            "permissions": [{"action": p.action.value, "resource": p.resource} for p in role.permissions],
            "people": people or [], "agents": agents or []}


def _with_supervisors(template: Template, role_id: str, agents: set[str], moves: dict[str, str]) -> Template:
    """Đổi `supervisor_role` của agent theo gán mới của role (Spec 056).

    Mỗi agent có đúng một role giám sát nên: agent trong tập mới → chuyển vào role này (rời role cũ);
    agent đang thuộc role này mà bị gỡ → phải có role đích trong `moves`, nếu không 422 (không để
    agent mất người giám sát). `moves` trỏ về role khác, phải tồn tại.
    """
    known = {agent.member_id for agent in template.agents}
    unknown = sorted(agents - known)
    if unknown:
        raise ApiError(422, "invalid_configuration", f"Không có agent: {', '.join(unknown)}.")
    current = {agent.member_id for agent in template.agents if agent.supervisor_role == role_id}
    stray = sorted(set(moves) - (current - agents))
    if stray:
        raise ApiError(422, "invalid_configuration",
                       f"agent_moves chứa agent không bị gỡ khỏi role này: {', '.join(stray)}.")
    for member_id, target in moves.items():
        if target == role_id:
            raise ApiError(422, "invalid_configuration",
                           f"Agent '{member_id}' không chuyển được về chính role '{role_id}'.")
        if _find_role(template, target) is None:
            raise ApiError(422, "invalid_configuration", f"Role đích '{target}' không tồn tại.")
    orphaned = sorted(current - agents)
    missing = [member_id for member_id in orphaned if member_id not in moves]
    if missing:
        raise ApiError(422, "invalid_configuration",
                       f"Agent {', '.join(missing)} bị gỡ khỏi role '{role_id}' nhưng chưa có role giám sát mới; "
                       "chọn role đích khi gỡ.")
    patched = []
    for agent in template.agents:
        if agent.member_id in agents:
            patched.append(agent.model_copy(update={"supervisor_role": role_id}))
        elif agent.member_id in moves:
            patched.append(agent.model_copy(update={"supervisor_role": moves[agent.member_id]}))
        else:
            patched.append(agent)
    return Template.model_validate(template.model_dump() | {"agents": [a.model_dump() for a in patched]})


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

"""Quản trị thành viên của org từ `/members` (Spec 061 §3): thêm, sửa, gỡ người và chỉnh tuyến báo cáo.

- **Quyền:** `role.manage` trên `org:<org_id>` (tiền lệ Spec 057), qua `PlatformServices.authorize`; chỉ `local`/`test`/
  `demo`.
- **Lưu = Template version mới:** người nằm ngoài nội dung Template (`member_profiles`, `role_memberships` theo version),
  nên mỗi lần sửa ghi một version mới với hồ sơ người đã đổi (`TemplateStore.append_people_version`). Validate bằng
  `template.people.bind_people` (role có trong Template, không có vòng báo cáo, người giám sát giữ đúng role).
- **Agent:** chỉ đổi `reports_to` (sửa `agents[].reports_to` của Template, validate bằng `check_template`) và người giám
  sát. Tạo/xóa agent giữ ở Spec 014.
- **Gỡ người:** principal chuyển `disabled` (lịch sử run/audit giữ nguyên); chặn khi là chính caller, đang giám sát
  agent, còn người báo cáo cho họ, hoặc là người cuối giữ role cấp `role.manage`.
"""

from typing import Any

from sqlalchemy import func, select, update

from api.errors import ApiError
from governance.auth.actions import Action, ResourceType
from persistence.orgs import org_tree
from persistence.schema import member_profiles, principals, role_memberships, user_sessions
from task_services import template_writes as writes
from task_services.platform import Conflict, NotFound
from template.errors import TemplateError
from template.model import Template
from template.people import PeopleFile, Person, SupervisorAssignment, bind_people
from template.repository import load_template
from template.store import TemplateStore, lock_org
from persistence.tenancy import system_scope

USER_FIELDS = ("display_name", "role_ids", "reports_to", "availability", "position", "responsibilities")
AGENT_FIELDS = ("reports_to", "supervisor_id")


class MemberAdminServices:
    def __init__(self, services) -> None:
        self.services = services
        self.engine = services.engine

    def _manage(self, caller: str, digest: str):
        context = self.services.viewer(caller)
        self.services.authorize(context, Action.ROLE_MANAGE, ResourceType.ROLE, context.org_id, payload_digest=digest)
        return context

    # --- Thêm ---

    def create(self, caller: str, body, idempotency_key: str) -> dict[str, Any]:
        digest = writes.digest_of({"operation": "member.create", **body.model_dump(mode="json")})
        context = self._manage(caller, digest)
        org = context.org_id
        with self.engine.begin() as conn:
            lock_org(conn, org)
            replay = writes.find_replay(conn, org, caller, "member.create", idempotency_key, digest)
            if replay is not None:
                return replay
            version = writes.check_version(conn, org, body.expected_template_version)
            template, users, supervisors = load_people_state(conn, org, version)
            member_id = body.member_id
            if member_id in users or any(agent.member_id == member_id for agent in template.agents):
                raise Conflict(f"'{member_id}' đã là thành viên của org.")
            reactivate_or_reject(conn, org, member_id, body.display_name)
            users[member_id] = Person(
                principal_id=member_id, display_name=body.display_name, org_id=org, role_ids=tuple(body.role_ids),
                reports_to=body.reports_to, availability=body.availability, position=body.position,
                responsibilities=body.responsibilities)
            response = self._commit(conn, caller, template, users, supervisors, version, "member.create",
                                    "member.created", member_id, idempotency_key, digest)
        return response

    # --- Sửa ---

    def update(self, caller: str, member_id: str, body, idempotency_key: str) -> dict[str, Any]:
        provided = body.model_dump(mode="json", exclude={"expected_template_version"}, exclude_unset=True)
        digest = writes.digest_of({"operation": "member.update", "member_id": member_id,
                                   "expected_template_version": body.expected_template_version, **provided})
        context = self._manage(caller, digest)
        org = context.org_id
        with self.engine.begin() as conn:
            lock_org(conn, org)
            replay = writes.find_replay(conn, org, caller, "member.update", idempotency_key, digest)
            if replay is not None:
                return replay
            version = writes.check_version(conn, org, body.expected_template_version)
            template, users, supervisors = load_people_state(conn, org, version)
            agent_ids = {agent.member_id for agent in template.agents}
            if member_id in users:
                extra = set(provided) - set(USER_FIELDS)
                if extra:
                    raise ApiError(422, "invalid_configuration", f"Người không có trường {sorted(extra)}.")
                users[member_id] = _updated_person(users[member_id], provided)
            elif member_id in agent_ids:
                extra = set(provided) - set(AGENT_FIELDS)
                if extra:
                    raise ApiError(422, "invalid_configuration",
                                   f"Agent chỉ đổi {list(AGENT_FIELDS)}; không có trường {sorted(extra)}.")
                template = _updated_agent(template, supervisors, member_id, provided)
            else:
                raise NotFound(f"member:{member_id}")
            response = self._commit(conn, caller, template, users, supervisors, version, "member.update",
                                    "member.updated", member_id, idempotency_key, digest)
        return response

    # --- Gỡ ---

    def delete(self, caller: str, member_id: str, expected_template_version: int,
               idempotency_key: str) -> dict[str, Any]:
        digest = writes.digest_of({"operation": "member.delete", "member_id": member_id,
                                   "expected_template_version": expected_template_version})
        context = self._manage(caller, digest)
        org = context.org_id
        with self.engine.begin() as conn:
            lock_org(conn, org)
            replay = writes.find_replay(conn, org, caller, "member.delete", idempotency_key, digest)
            if replay is not None:
                return replay
            version = writes.check_version(conn, org, expected_template_version)
            template, users, supervisors = load_people_state(conn, org, version)
            if member_id not in users:
                raise NotFound(f"member:{member_id}")
            ensure_deletable(caller, member_id, users, supervisors)
            del users[member_id]
            response = self._commit(conn, caller, template, users, supervisors, version, "member.delete",
                                    "member.deleted", member_id, idempotency_key, digest)
            conn.execute(update(principals).where(principals.c.principal_id == member_id, principals.c.org_id == org)
                         .values(status="disabled", version=principals.c.version + 1))
            # Spec 113 §7 (AV-10): người bị gỡ mất mọi phiên đăng nhập ở org này ngay; thêm lại không hồi sinh phiên cũ.
            conn.execute(update(user_sessions).where(
                user_sessions.c.org_id == org, user_sessions.c.principal_id == member_id,
                user_sessions.c.revoked_at.is_(None)).values(revoked_at=func.now()))
        # Spec 173 §2: máy đã ghép của người rời org bị thu hồi ngay (helper đóng kết nối và xoá hồ sơ local).
        revoke_member_devices(self.engine, org, member_id, actor_id=caller)
        return response

    # --- Nội bộ ---

    def _commit(self, conn, caller: str, template: Template, users: dict[str, Person],
                supervisors: dict[str, str], base_version: int, operation: str, event: str, member_id: str,
                key: str, digest: str) -> dict[str, Any]:
        org = template.org_id
        ensure_admin_remains(template, users, caller)
        people = PeopleFile(people=tuple(users.values()), supervisors=tuple(
            SupervisorAssignment(org_id=org, agent=agent, principal_id=principal)
            for agent, principal in supervisors.items() if principal in users))
        try:
            profiles = bind_people(people, template)
        except TemplateError as exc:
            raise ApiError(422, "invalid_configuration", str(exc)) from exc
        pin = TemplateStore.append_people_version(conn, template, profiles, created_by=caller)
        response = {"member_id": member_id, "template_version": pin.version, "digest": pin.digest}
        writes.remember(conn, org, caller, operation, key, digest, response)
        writes.audit(conn, org, caller, event, "member", member_id, pin.version, digest)
        return response


# --- Helper ---


def revoke_member_devices(engine, org: str, member_id: str, *, actor_id: str) -> None:
    from computer.devices import ComputerDevices
    from task_services.computer_devices import kick_device

    devices = ComputerDevices(engine)
    for device in devices.devices(org, principal_id=member_id):
        if devices.revoke(org, device.device_id, actor_id=actor_id, reason="member_removed"):
            kick_device(device.device_id)


def load_people_state(conn, org: str, version: int) -> tuple[Template, dict[str, Person], dict[str, str]]:
    """Template + người (kind `user`) + người giám sát từng agent của version `version`."""
    template = load_template(conn, org, version)
    kinds = {row.principal_id: (row.kind, row.display_name) for row in conn.execute(
        select(principals.c.principal_id, principals.c.kind, principals.c.display_name)
        .where(principals.c.org_id == org))}
    roles: dict[str, list[str]] = {}
    for principal_id, role_id in conn.execute(select(role_memberships.c.principal_id, role_memberships.c.role_id).where(
            role_memberships.c.org_id == org, role_memberships.c.template_version == version)):
        roles.setdefault(principal_id, []).append(role_id)
    users: dict[str, Person] = {}
    supervisors: dict[str, str] = {}
    for row in conn.execute(select(member_profiles).where(
            member_profiles.c.org_id == org, member_profiles.c.template_version == version)).mappings():
        kind, display_name = kinds[row["principal_id"]]
        if kind == "agent":
            if row["supervisor_principal_id"]:
                supervisors[row["principal_id"]] = row["supervisor_principal_id"]
            continue
        users[row["principal_id"]] = Person(
            principal_id=row["principal_id"], display_name=display_name, org_id=org,
            role_ids=tuple(sorted(roles.get(row["principal_id"], ()))), reports_to=row["reports_to_principal_id"],
            availability=row["availability"], position=row["position"], responsibilities=row["responsibilities"])
    return template, users, supervisors


def _updated_person(person: Person, provided: dict[str, Any]) -> Person:
    values = person.model_dump() | {key: value for key, value in provided.items() if key in USER_FIELDS}
    if "role_ids" in provided:
        values["role_ids"] = tuple(provided["role_ids"])
    return Person.model_validate(values)


def _updated_agent(template: Template, supervisors: dict[str, str], member_id: str,
                   provided: dict[str, Any]) -> Template:
    """Agent: `supervisor_id` đổi người giám sát (map `supervisors`); `reports_to` sửa nội dung Template."""
    if "supervisor_id" in provided:
        if provided["supervisor_id"] is None:
            raise ApiError(422, "invalid_configuration", "Agent luôn cần một người giám sát.")
        supervisors[member_id] = provided["supervisor_id"]
    if "reports_to" not in provided:
        return template
    agents = [agent.model_dump() | ({"reports_to": provided["reports_to"]} if agent.member_id == member_id else {})
              for agent in template.agents]
    return writes.validated(writes.template_from_dump(template, {"agents": agents}))


def reactivate_or_reject(conn, org: str, member_id: str, display_name: str) -> None:
    """Một người là một `principal_id` trong cây org của mình (org gốc và space, Spec 087 §7): dùng lại principal người
    đã gỡ của chính org; id là người đã ở cây org này (org khác cùng cây) thì thêm được; id của agent trong cây, hoặc id
    chỉ dùng ở cây org khác, là xung đột (admin không kéo được người của tổ chức khác vào org mình)."""
    # Id đã dùng ở tenant khác cũng là xung đột: tra trên mọi tenant (chỉ org và loại), ở kết nối riêng vì phạm vi DB của
    # transaction đang mở đã cố định (Spec 110).
    with system_scope("member: định danh đã dùng ở tenant khác (chỉ org và loại)"), conn.engine.connect() as anywhere:
        rows = anywhere.execute(select(principals.c.org_id, principals.c.kind)
                                .where(principals.c.principal_id == member_id)).all()
    if not rows:
        return
    tree = org_tree(conn, org)
    in_tree = [row for row in rows if row.org_id in tree]
    if not in_tree or any(row.kind != "user" for row in in_tree):
        raise Conflict(f"Định danh '{member_id}' đã được dùng.")
    if any(row.org_id == org for row in rows):
        conn.execute(update(principals).where(principals.c.org_id == org, principals.c.principal_id == member_id)
                     .values(status="active", display_name=display_name, version=principals.c.version + 1))


def ensure_deletable(caller: str, member_id: str, users: dict[str, Person], supervisors: dict[str, str]) -> None:
    if member_id == caller:
        raise Conflict("Không tự gỡ chính mình khỏi org.")
    supervised = sorted(agent for agent, principal in supervisors.items() if principal == member_id)
    if supervised:
        raise Conflict(f"'{member_id}' đang giám sát agent: {', '.join(supervised)}. Đổi người giám sát trước.")
    reporters = sorted(person.principal_id for person in users.values() if person.reports_to == member_id)
    if reporters:
        raise Conflict(f"Còn người báo cáo cho '{member_id}': {', '.join(reporters)}. Chuyển họ sang người khác trước.")


def ensure_admin_remains(template: Template, users: dict[str, Person], caller: str) -> None:
    """Luôn còn người giữ role cấp `role.manage`, và caller không tự khóa mình khỏi màn quản trị."""
    admin_roles = {role.role_id for role in template.roles
                   if any(permission.action is Action.ROLE_MANAGE for permission in role.permissions)}
    if not any(admin_roles & set(person.role_ids) for person in users.values()):
        raise Conflict("Phải còn ít nhất một người giữ role cấp role.manage.")
    me = users.get(caller)
    if me is not None and not admin_roles & set(me.role_ids):
        raise Conflict("Không tự gỡ quyền quản trị của chính mình.")

"""Org con (space) của một org gốc: màn Spaces của admin org cha (Spec 087 §6, giai đoạn 2).

- **Quyền:** `space.manage` trên org của caller, kiểm qua `PlatformServices.authorize` trong context org cha; mỗi thao tác
  bind digest. Chỉ org gốc quản lý space (hai cấp). Route ghi chỉ chạy ở `local`/`test`/`demo`.
- **Admin không đọc nội dung org con:** admin không có principal trong org con, nên mọi route đọc của org con từ chối họ
  (`org_not_member`). Danh sách chỉ có cấu hình (Template, slot, người và role) và số đếm.
- **Hàng rào cứng (Q2):** không thêm vào org con người đang giữ `space.manage` ở org cha.
- **Thành viên org con luôn là thành viên org cha:** chỉ thêm được người `user` active của org cha; tên lấy từ org cha.
- **Mở / nâng / đổi slot / đổi người:** dựng Template từ định nghĩa của org cha (version + giá trị slot) cho org con, ghi
  version mới của org con (`TemplateStore.write_space_version`), audit ở cả hai org. Agent mà không ai trong space giữ
  `supervisor_role` thì tắt trong space (không hồ sơ, không routine); role giám sát có nhiều người thì người có id nhỏ
  nhất giám sát (giữ người đang giám sát nếu còn hợp lệ).
- **Corpus:** làm mới corpus Drive của space là thao tác riêng (`refresh_corpora`), đọc bằng kết nối của org gốc (§8).
  Danh sách kèm trạng thái corpus Drive của bản dựng hiện hành (Spec 093 §1: sẵn sàng/chưa nạp, số tài liệu, lỗi gần
  nhất + gợi ý); không tên file hay nội dung. Corpus chưa nạp tự nạp trong worker (`knowledge.corpus_autoload`).
"""

import re
import unicodedata
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, insert, select, update

from api.errors import ApiError
from governance.auth.actions import Action, ResourceType
from knowledge.drive_corpus import HINTS, WorkspaceDriveLoader, refresh_all
from persistence.audit import append_audit
from persistence.schema import (
    member_profiles, orgs, principals, role_memberships, runs, template_current, template_defs, turn_requests,
)
from task_services import template_writes as writes
from task_services.corpora import EmbedderFactory, drive_statuses, embedder_from_env, status_view
from task_services.member_admin import load_people_state
from task_services.platform import Conflict, Denied, NotFound
from template.definition import SlotError, parse_slots, render_content
from template.errors import TemplateError
from template.loader import check_template, template_from_content
from template.model import Template
from template.people import PeopleFile, Person, SupervisorAssignment, bind_people
from template.repository import current_pin, load_template
from template.store import TemplateStore, lock_org

SPACE_ID_MAX = 63


class SpaceServices:
    def __init__(self, services, *, loader: WorkspaceDriveLoader | None = None,
                 embedder: EmbedderFactory | None = None) -> None:
        self.services = services
        self.engine = services.engine
        self._loader = loader or WorkspaceDriveLoader()
        self._embedder = embedder if embedder is not None else embedder_from_env()

    # --- Quyền ---

    def _manage(self, caller: str, payload: dict[str, Any], *, write: bool) -> tuple[Any, str]:
        context = self.services.viewer(caller)
        if write:
            writes.require_demo_environment()
        with self.engine.connect() as conn:
            parent = conn.execute(select(orgs.c.parent_org_id).where(orgs.c.org_id == context.org_id)).scalar_one_or_none()
        if parent is not None:
            raise Denied("space_requires_root_org")
        digest = writes.digest_of(payload)
        self.services.authorize(context, Action.SPACE_MANAGE, ResourceType.SPACE, context.org_id, payload_digest=digest)
        return context, digest

    # --- Đọc ---

    def overview(self, caller: str) -> dict[str, Any]:
        context, _ = self._manage(caller, {"operation": "space.list"}, write=False)
        root = context.org_id
        with self.engine.connect() as conn:
            rows = conn.execute(select(orgs).where(orgs.c.parent_org_id == root)
                                .order_by(orgs.c.created_at, orgs.c.org_id)).mappings().all()
            ids = [row["org_id"] for row in rows]
            latest = dict(conn.execute(
                select(template_defs.c.template_id, func.max(template_defs.c.version))
                .where(template_defs.c.owner_org_id == root).group_by(template_defs.c.template_id)).all())
            run_stats = {row.org_id: row for row in conn.execute(
                select(runs.c.org_id, func.count().label("count"), func.max(runs.c.updated_at).label("last"))
                .where(runs.c.org_id.in_(ids)).group_by(runs.c.org_id))}
            request_counts = dict(conn.execute(
                select(turn_requests.c.org_id, func.count()).where(turn_requests.c.org_id.in_(ids))
                .group_by(turn_requests.c.org_id)).all())
            items = []
            for row in rows:
                pin = current_pin(conn, row["org_id"])
                members = space_members(conn, row["org_id"], pin.version) if pin is not None else []
                corpora = ([status_view(item) for item in drive_statuses(
                    self.engine, load_template(conn, row["org_id"], pin.version), conn)] if pin is not None else [])
                stats = run_stats.get(row["org_id"])
                items.append({
                    "org_id": row["org_id"], "name": row["name"], "status": row["status"],
                    "template_id": row["template_id"], "version": row["template_version"],
                    "latest_version": latest.get(row["template_id"], row["template_version"]),
                    "template_version": pin.version if pin is not None else None,
                    "slot_values": dict(row["slot_values"] or {}), "members": members,
                    "disabled_agents": disabled_agents(conn, row["org_id"]), "corpora": corpora,
                    "request_count": request_counts.get(row["org_id"], 0),
                    "run_count": stats.count if stats is not None else 0,
                    "last_activity_at": stats.last if stats is not None else None,
                })
            templates = self._template_options(conn, root)
            people = self._people_options(conn, root)
        return {"items": items, "templates": templates, "people": people}

    @staticmethod
    def _template_options(conn, root: str) -> list[dict[str, Any]]:
        rows = conn.execute(select(template_defs.c.template_id, template_defs.c.version, template_defs.c.content)
                            .where(template_defs.c.owner_org_id == root)
                            .order_by(template_defs.c.template_id, template_defs.c.version.desc())).all()
        options: dict[str, dict[str, Any]] = {}
        for row in rows:
            option = options.get(row.template_id)
            if option is None:
                # Version mới nhất quyết định tên, slot và role của lựa chọn.
                content = row.content
                option = options[row.template_id] = {
                    "template_id": row.template_id, "name": content.get("name") or row.template_id,
                    "latest_version": row.version, "versions": [],
                    "slots": [{"name": name, "type": slot.type, "required": slot.required,
                               "description": slot.description}
                              for name, slot in parse_slots(content.get("slots")).items()],
                    "roles": [{"role_id": role["role_id"], "title": role.get("title") or role["role_id"]}
                              for role in content.get("roles", [])],
                }
            option["versions"].append(row.version)
        return list(options.values())

    @staticmethod
    def _people_options(conn, root: str) -> list[dict[str, Any]]:
        pin = current_pin(conn, root)
        managers = space_managers(conn, root, pin.version) if pin is not None else set()
        rows = conn.execute(select(principals.c.principal_id, principals.c.display_name).where(
            principals.c.org_id == root, principals.c.kind == "user", principals.c.status == "active")
            .order_by(principals.c.display_name, principals.c.principal_id)).all()
        return [{"principal_id": row.principal_id, "display_name": row.display_name,
                 "blocked": row.principal_id in managers} for row in rows]

    # --- Ghi ---

    def open(self, caller: str, body, idempotency_key: str) -> dict[str, Any]:
        payload = {"operation": "space.open", **body.model_dump(mode="json")}
        context, digest = self._manage(caller, payload, write=True)
        root = context.org_id
        with self.engine.begin() as conn:
            lock_org(conn, root)
            replay = writes.find_replay(conn, root, caller, "space.open", idempotency_key, digest)
            if replay is not None:
                return replay
            definition, version = self._definition(conn, root, body.template_id, body.version)
            org_id = new_space_id(conn, root, body.name)
            conn.execute(insert(orgs).values(
                org_id=org_id, parent_org_id=root, name=body.name, template_owner_org_id=root,
                template_id=body.template_id, template_version=version, slot_values=dict(body.slot_values),
                created_by=caller))
            lock_org(conn, org_id)
            template = render_space(definition, org_id, dict(body.slot_values))
            users = self._users(conn, root, org_id, [(m.member_id, tuple(m.role_ids)) for m in body.members])
            response = self._write(conn, caller, root, template, users, {}, None, "space.open", "space.opened",
                                   idempotency_key, digest, note=f"Mở space từ {body.template_id}@{version}")
        return response

    def update(self, caller: str, org_id: str, body, idempotency_key: str) -> dict[str, Any]:
        """Đổi tên, trạng thái, version định nghĩa hoặc giá trị slot (đổi một trong hai cái sau → dựng lại)."""
        provided = body.model_dump(mode="json", exclude_unset=True)
        payload = {"operation": "space.update", "org_id": org_id, **provided}
        context, digest = self._manage(caller, payload, write=True)
        root = context.org_id
        with self.engine.begin() as conn:
            lock_org(conn, root)
            replay = writes.find_replay(conn, root, caller, "space.update", idempotency_key, digest)
            if replay is not None:
                return replay
            space = self._space(conn, root, org_id)
            lock_org(conn, org_id)
            base = writes.check_version(conn, org_id, body.expected_template_version)
            changes: dict[str, Any] = {}
            if body.name is not None:
                changes["name"] = body.name
            if body.status is not None:
                changes["status"] = body.status
            render = body.version is not None or body.slot_values is not None
            version = body.version if body.version is not None else space["template_version"]
            values = dict(body.slot_values) if body.slot_values is not None else dict(space["slot_values"] or {})
            if render:
                definition, version = self._definition(conn, root, space["template_id"], version)
                changes |= {"template_version": version, "slot_values": values}
            if changes:
                conn.execute(update(orgs).where(orgs.c.org_id == org_id).values(
                    **changes, version=orgs.c.version + 1, updated_at=func.now()))
            if render:
                template = render_space(definition, org_id, values)
                _, users, supervisors = load_people_state(conn, org_id, base)
                return self._write(conn, caller, root, template, users, supervisors, base, "space.update",
                                   "space.updated", idempotency_key, digest,
                                   note=f"{space['template_id']}@{version}")
            pin = current_pin(conn, org_id)
            response = {"org_id": org_id, "template_version": pin.version, "digest": pin.digest,
                        "disabled_agents": disabled_agents(conn, org_id)}
            self._audit(conn, caller, root, org_id, "space.updated", digest)
            writes.remember(conn, root, caller, "space.update", idempotency_key, digest, response)
        return response

    def put_members(self, caller: str, org_id: str, body, idempotency_key: str) -> dict[str, Any]:
        """Thay toàn bộ người của space (người bị bỏ → principal `disabled`, lịch sử giữ nguyên)."""
        payload = {"operation": "space.members", "org_id": org_id, **body.model_dump(mode="json")}
        context, digest = self._manage(caller, payload, write=True)
        root = context.org_id
        with self.engine.begin() as conn:
            lock_org(conn, root)
            replay = writes.find_replay(conn, root, caller, "space.members", idempotency_key, digest)
            if replay is not None:
                return replay
            self._space(conn, root, org_id)
            lock_org(conn, org_id)
            base = writes.check_version(conn, org_id, body.expected_template_version)
            template, current, supervisors = load_people_state(conn, org_id, base)
            users = self._users(conn, root, org_id, [(m.member_id, tuple(m.role_ids)) for m in body.members],
                                keep=current)
            return self._write(conn, caller, root, template, users, supervisors, base, "space.members",
                               "space.members_changed", idempotency_key, digest, note="Đổi người của space")

    def refresh_corpora(self, caller: str, org_id: str) -> dict[str, Any]:
        """Làm mới corpus Drive của space (§6) bằng kết nối của org gốc (§8). Không gọi mạng khi mở/nâng space (bản dựng
        ghi trong lock org); admin bấm làm mới ở tab Spaces. Chỉ trả tóm tắt, không trả nội dung tài liệu."""
        context, digest = self._manage(caller, {"operation": "space.corpora_refresh", "org_id": org_id}, write=False)
        root = context.org_id
        with self.engine.connect() as conn:
            found = conn.execute(select(orgs.c.org_id).where(orgs.c.org_id == org_id,
                                                              orgs.c.parent_org_id == root)).first()
            pin = current_pin(conn, org_id) if found is not None else None
            if pin is None:
                raise NotFound(f"space:{org_id}")
            template = load_template(conn, org_id, pin.version)
        summaries = refresh_all(self.engine, template, actor=caller, loader=self._loader, embedder=self._embedder)
        with self.engine.begin() as conn:
            self._audit(conn, caller, root, org_id, "space.corpora_refreshed", digest)
        return {"org_id": org_id, "items": [
            {"corpus_id": item["corpus_id"], "ok": item["ok"], "snapshot_id": item.get("snapshot_id"),
             "created": bool(item.get("created")), "documents": item.get("documents"),
             "error_code": item.get("error_code"), "message": item.get("message"),
             "hint": HINTS.get(item.get("error_code") or "")} for item in summaries]}

    # --- Nội bộ ---

    @staticmethod
    def _space(conn, root: str, org_id: str) -> dict[str, Any]:
        row = conn.execute(select(orgs).where(orgs.c.org_id == org_id, orgs.c.parent_org_id == root)
                           .with_for_update()).mappings().one_or_none()
        if row is None:
            raise NotFound(f"space:{org_id}")
        return dict(row)

    @staticmethod
    def _definition(conn, root: str, template_id: str, version: int | None) -> tuple[dict[str, Any], int]:
        query = select(template_defs.c.content, template_defs.c.version).where(
            template_defs.c.owner_org_id == root, template_defs.c.template_id == template_id)
        query = (query.where(template_defs.c.version == version) if version is not None
                 else query.order_by(template_defs.c.version.desc()).limit(1))
        row = conn.execute(query).one_or_none()
        if row is None:
            raise NotFound(f"template:{template_id}@{version or 'latest'}")
        return row.content, row.version

    @staticmethod
    def _users(conn, root: str, org_id: str, members: list[tuple[str, tuple[str, ...]]],
               keep: dict[str, Person] | None = None) -> dict[str, Person]:
        """Người của space từ người active của org cha; giữ vị trí/tuyến báo cáo đang có trong space (`keep`)."""
        ids = [member_id for member_id, _ in members]
        if len(ids) != len(set(ids)):
            raise ApiError(422, "invalid_configuration", "Một người chỉ khai một lần.")
        names = dict(conn.execute(select(principals.c.principal_id, principals.c.display_name).where(
            principals.c.org_id == root, principals.c.principal_id.in_(ids), principals.c.kind == "user",
            principals.c.status == "active")).all())
        missing = [member_id for member_id in ids if member_id not in names]
        if missing:
            raise ApiError(422, "invalid_configuration",
                           f"Chỉ thêm được người của org cha: {', '.join(missing)} không có trong org.")
        pin = current_pin(conn, root)
        blocked = sorted(set(ids) & (space_managers(conn, root, pin.version) if pin is not None else set()))
        if blocked:
            raise Conflict(f"Người quản lý space không là thành viên space: {', '.join(blocked)}.")
        users: dict[str, Person] = {}
        for member_id, role_ids in members:
            previous = (keep or {}).get(member_id)
            reports_to = previous.reports_to if previous is not None and previous.reports_to in ids else None
            users[member_id] = Person(
                principal_id=member_id, display_name=names[member_id], org_id=org_id, role_ids=role_ids,
                reports_to=reports_to, availability=previous.availability if previous is not None else "available",
                position=previous.position if previous is not None else None,
                responsibilities=previous.responsibilities if previous is not None else None)
        return users

    def _write(self, conn, caller: str, root: str, template: Template, users: dict[str, Person],
               supervisors: dict[str, str], base: int | None, operation: str, event: str, key: str, digest: str,
               *, note: str) -> dict[str, Any]:
        profiles, off = bind_space_people(template, users, supervisors)
        pin = TemplateStore.write_space_version(conn, template, profiles, owner_org_id=root, previous_version=base,
                                                disabled_agents=off, created_by=caller, note=note)
        response = {"org_id": template.org_id, "template_version": pin.version, "digest": pin.digest,
                    "disabled_agents": sorted(off)}
        self._audit(conn, caller, root, template.org_id, event, digest)
        writes.remember(conn, root, caller, operation, key, digest, response)
        return response

    @staticmethod
    def _audit(conn, caller: str, root: str, org_id: str, event: str, digest: str) -> None:
        for org in (root, org_id):
            append_audit(conn, org_id=org, actor_id=caller, event=event, resource_type="space", resource_id=org_id,
                         decision="allow", payload_digest=digest)


# --- Helper ---


def render_space(definition: dict[str, Any], org_id: str, slot_values: dict[str, str]) -> Template:
    """Bản dựng của space; thiếu/sai slot → 422 `slot_missing`/`slot_invalid`, Template sai → 422."""
    try:
        return check_template(template_from_content(render_content(definition, org_id, slot_values)))
    except SlotError as exc:
        raise ApiError(422, exc.code, str(exc)) from exc
    except (TemplateError, ValueError, ValidationError) as exc:
        raise ApiError(422, "invalid_configuration", str(exc)) from exc


def bind_space_people(template: Template, users: dict[str, Person],
                      supervisors: dict[str, str]) -> tuple[tuple, set[str]]:
    """Hồ sơ người + agent cho space. Agent không ai giữ `supervisor_role` → tắt (trả trong tập thứ hai); nhiều người
    giữ → người đang giám sát (nếu còn giữ role) hoặc id nhỏ nhất."""
    off: set[str] = set()
    chosen: list[SupervisorAssignment] = []
    for agent in template.agents:
        holders = sorted(pid for pid, person in users.items() if agent.supervisor_role in person.role_ids)
        if not holders:
            off.add(agent.member_id)
            continue
        current = supervisors.get(agent.member_id)
        chosen.append(SupervisorAssignment(org_id=template.org_id, agent=agent.member_id,
                                           principal_id=current if current in holders else holders[0]))
    kept = template.model_copy(update={"agents": tuple(a for a in template.agents if a.member_id not in off)})
    try:
        profiles = bind_people(PeopleFile(people=tuple(users.values()), supervisors=tuple(chosen)), kept)
    except TemplateError as exc:
        raise ApiError(422, "invalid_configuration", str(exc)) from exc
    return profiles, off


def space_members(conn, org_id: str, version: int) -> list[dict[str, Any]]:
    """Người của space ở version `version` (tên, role); không có nội dung nào khác."""
    roles: dict[str, list[str]] = {}
    for principal_id, role_id in conn.execute(select(role_memberships.c.principal_id, role_memberships.c.role_id).where(
            role_memberships.c.org_id == org_id, role_memberships.c.template_version == version)):
        roles.setdefault(principal_id, []).append(role_id)
    rows = conn.execute(
        select(principals.c.principal_id, principals.c.display_name)
        .join(member_profiles, (member_profiles.c.org_id == principals.c.org_id)
              & (member_profiles.c.principal_id == principals.c.principal_id))
        .where(principals.c.org_id == org_id, principals.c.kind == "user", principals.c.status == "active",
               member_profiles.c.template_version == version)
        .order_by(principals.c.display_name, principals.c.principal_id)).all()
    return [{"principal_id": row.principal_id, "display_name": row.display_name,
             "role_ids": sorted(roles.get(row.principal_id, []))} for row in rows]


def disabled_agents(conn, org_id: str) -> list[str]:
    return sorted(conn.execute(select(principals.c.principal_id).where(
        principals.c.org_id == org_id, principals.c.kind == "agent", principals.c.status == "disabled")).scalars())


def space_managers(conn, root: str, version: int) -> set[str]:
    """Người giữ role có `space.manage` ở org cha (hàng rào cứng của Q2)."""
    template = load_template(conn, root, version)
    role_ids = [role.role_id for role in template.roles
                if any(permission.action is Action.SPACE_MANAGE for permission in role.permissions)]
    if not role_ids:
        return set()
    return set(conn.execute(select(role_memberships.c.principal_id).where(
        role_memberships.c.org_id == root, role_memberships.c.template_version == version,
        role_memberships.c.role_id.in_(role_ids))).scalars())


def new_space_id(conn, root: str, name: str) -> str:
    """`<org cha>-<tên không dấu>`; trùng thì thêm `-2`, `-3`…"""
    folded = unicodedata.normalize("NFKD", name.replace("đ", "d").replace("Đ", "D"))
    slug = re.sub(r"[^a-z0-9]+", "-", "".join(c for c in folded if not unicodedata.combining(c)).lower()).strip("-")
    base = f"{root}-{slug or 'space'}"[:SPACE_ID_MAX - 4].rstrip("-")
    taken = set(conn.execute(select(orgs.c.org_id).where(orgs.c.org_id.like(f"{base}%"))).scalars())
    taken |= set(conn.execute(select(template_current.c.org_id).where(
        template_current.c.org_id.like(f"{base}%"))).scalars())
    candidate, n = base, 2
    while candidate in taken:
        candidate, n = f"{base}-{n}", n + 1
    return candidate

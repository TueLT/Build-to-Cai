"""Cấu hình Template trong màn "Template" (Spec 061 §2): sửa nội dung các file của Template, lưu = Template version mới.

- **Quyền:** đọc và ghi cần `role.manage` trên `org:<org_id>` (nội dung gồm instructions của agent; tiền lệ Spec 057 dùng
  `role.manage` cho việc quản người của org). Sửa một agent còn cần `agent.configure` trên agent đó (Spec 014 Q8a). Mọi
  thao tác qua `PlatformServices.authorize`, ở mọi môi trường (Spec 112 §3.8).
- **Phạm vi:** `name`, `description`, `shared_instructions` (AGENTS.md), `agents`, `skills`, `corpora`, `tools`,
  `effects`, `roles`, `rules`, `rooms`, `triggers`, `default_scopes` (Spec 047) và `people` (người + người giám sát từng
  agent). Không đụng `eval/`, `fixtures/`, `tool_manifests`. Đổi `default_scopes` của một connector là sửa phạm vi của mọi
  agent dùng connector đó mà không tự khai, nên cần `agent.configure` trên từng agent ấy.
- **Khóa:** không thêm/bớt agent và không đổi `disabled` (Spec 014); không thêm/bớt binding tool và không đổi
  `connector`/`params` (Spec 016, `connector.manage`). Chỉ `description`, `result`, `source` của tool sửa được.
- **Lưu:** dựng lại Template từ version hiện hành thay các mục gửi lên, `check_template`, rồi ghi version mới trong một
  transaction có `lock_org`. Khi đổi `roles` hoặc `people`, hồ sơ người được dựng lại bằng `bind_people` (role tồn tại,
  không vòng báo cáo, người giám sát giữ đúng role) và ghi cùng version (`TemplateStore.append_people_version`); không thì
  `append_edited_version`. Routine sinh từ `triggers` được đồng bộ.
- **Bộ chọn Template (Spec 087 §5):** đọc và lưu nhận `template_id` (mặc định Template org đang dùng). Org gốc sở hữu được
  Template nó không dùng (Template cho space, thêm bằng `template:seed --definition-only`): màn sửa nhận bản dựng thử (org
  là org sở hữu, mỗi slot một giá trị giả `cai-slot-<tên>`), lưu = version định nghĩa mới (`template_defs`), không ghim,
  không dựng, space đang dùng chỉ đổi khi admin nâng version. `template_version` của Template đó là version định nghĩa. Không
  có mục `people` (người thuộc org); sửa agent chỉ cần `role.manage` vì agent của Template đó không chạy ở org sở hữu.
  `template_update` của trợ lý quản trị tạo và bật/tắt được agent trong định nghĩa đó (Spec 087 §11, 19/10/2026: org gốc chỉ
  chạy Template quản trị, Template làm việc là định nghĩa cho space).
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, insert, select, update

from api.errors import ApiError
from domain.canonical import content_digest
from governance.auth.actions import Action, ResourceType
from persistence.schema import member_profiles, orgs, principals, role_memberships, template_defs, template_versions
from task_services import template_writes as writes
from task_services.agent_lifecycle import with_agent_links
from task_services.member_admin import ensure_admin_remains, load_people_state, reactivate_or_reject
from task_services.platform import Conflict, NotFound
from template.definition import (
    definition_from_rendered, definition_issues, parse_slots, probe_values, render_content,
)
from template.errors import TemplateError, TemplateNotConfigured
from template.loader import load_model_refs, template_content, template_from_content
from template.model import BUILTIN_TOOLS, Template
from template.people import PeopleFile, Person, SupervisorAssignment, bind_people
from template.repository import current_pin
from template.store import (
    TemplateStore, append_definition, latest_definition, lock_org, pinned_definition, store_template_blobs,
)

SCALAR_SECTIONS = ("name", "description", "shared_instructions")
LIST_SECTIONS = ("agents", "skills", "corpora", "tools", "effects", "roles", "rooms", "triggers")
SECTIONS = (*SCALAR_SECTIONS, *LIST_SECTIONS, "rules", "default_scopes", "people")


@dataclass(frozen=True)
class AgentChanges:
    """Agent tạo mới và agent bật/tắt trong một lần lưu của `template_update` (Spec 090 §5). `PUT /admin/template-config`
    không truyền: màn Template vẫn khóa thêm/bớt/tắt agent (Spec 061)."""

    created: tuple[str, ...] = ()
    toggled: tuple[str, ...] = ()


class TemplateConfigServices:
    def __init__(self, services) -> None:
        self.services = services
        self.engine = services.engine

    def _manage(self, caller: str, digest: str):
        """`role.manage` trên org của chính viewer (action effect → bind digest)."""
        context = self.services.viewer(caller)
        self.services.authorize(context, Action.ROLE_MANAGE, ResourceType.ROLE, context.org_id, payload_digest=digest)
        return context

    # --- Đọc ---

    def view(self, caller: str, version: int | None = None, template_id: str | None = None) -> dict[str, Any]:
        """Nội dung Template hiện hành, hoặc của một version cũ (`version`) để nạp vào màn sửa; không ghi gì cả.
        `template_id` khác Template org đang dùng: định nghĩa org sở hữu (Spec 087 §5), `version` là version định nghĩa."""
        context = self._manage(caller, writes.digest_of({"operation": "template_config.read"}))
        org = context.org_id
        with self.engine.connect() as conn:
            pin = current_pin(conn, org)
            if pin is None:
                raise TemplateNotConfigured(org)
            row = conn.execute(select(orgs).where(orgs.c.org_id == org)).mappings().one()
            choices = template_choices(conn, org, row)
            if template_id is not None and template_id != row["template_id"]:
                return self._definition_view(conn, row, template_id, version, choices)
            pinned = pinned_definition(conn, org)
            target = pin.version if version is None else version
            digest = pin.digest if target == pin.version else conn.execute(select(template_versions.c.digest).where(
                template_versions.c.org_id == org, template_versions.c.version == target)).scalar_one_or_none()
            if digest is None:
                raise NotFound(f"template_version:{target}")
            template, users, supervisors = load_people_state(conn, org, target)
            managed_by = managing_org_name(conn, org)
        definition, values = pinned if pinned is not None else ({}, {})
        return {
            "org_id": org, "template_id": template.template_id, "template_version": target, "in_use": True,
            "managed_by": managed_by, "digest": digest,
            "content": content_of(template) | {"people": people_view(context.org_id, users, supervisors)},
            "options": _options(template), "templates": choices, "slots": slot_views(definition, values),
        }

    def _definition_view(self, conn, row, template_id: str, version: int | None,
                         choices: list[dict[str, Any]]) -> dict[str, Any]:
        """Template org gốc sở hữu mà không dùng (Spec 087 §5): bản dựng thử cho org sở hữu, giá trị giả cho slot."""
        org = row["org_id"]
        definition = latest_definition(conn, org, template_id, version) if row["parent_org_id"] is None else None
        if definition is None:
            raise NotFound(f"template:{template_id}" + (f"@{version}" if version is not None else ""))
        template = _probe_template(definition.content, org)
        return {
            "org_id": org, "template_id": template_id, "template_version": definition.version, "in_use": False,
            "managed_by": None, "digest": definition.digest,
            "content": content_of(template) | {"people": people_view(org, {}, {})},
            "options": _options(template), "templates": choices,
            "slots": slot_views(definition.content, probe_values(parse_slots(definition.content.get("slots")))),
        }

    def skill_file(self, caller: str, skill_id: str, path: str, version: int | None = None,
                   template_id: str | None = None) -> dict[str, Any]:
        """Spec 063 §3: một file của thư mục skill (version hiện hành hoặc `version`): text của `references/…`, hoặc byte
        `scripts/`/`assets/` từ kho blob (text UTF-8 thì trả chữ, nhị phân thì `text = None`). `template_id` khác Template
        org đang dùng: skill của định nghĩa org sở hữu (Spec 087 §5; byte ở kho của chính org)."""
        from sqlalchemy.exc import NoResultFound

        from persistence.blobs import BlobNotFound, default_blob_store
        from template.repository import load_template

        context = self._manage(caller, writes.digest_of({"operation": "template_config.read"}))
        org = context.org_id
        with self.engine.connect() as conn:
            pin = current_pin(conn, org)
            if pin is None:
                raise TemplateNotConfigured(org)
            row = conn.execute(select(orgs).where(orgs.c.org_id == org)).mappings().one()
            if template_id is not None and template_id != row["template_id"]:
                definition = latest_definition(conn, org, template_id, version) if row["parent_org_id"] is None else None
                if definition is None:
                    raise NotFound(f"template:{template_id}")
                template = _probe_template(definition.content, org)
            else:
                try:
                    template = load_template(conn, org, version or pin.version)
                except NoResultFound as exc:
                    raise NotFound(f"template_version:{version}") from exc
        skill = next((item for item in template.skills if item.skill_id == skill_id), None)
        if skill is None:
            raise NotFound(f"skill:{skill_id}")
        if path in skill.references:
            text = skill.references[path]
            return {"skill_id": skill_id, "path": path, "size": len(text.encode()), **_cut_text(text)}
        entry = next((item for item in skill.files if item.path == path), None)
        if entry is None:
            raise NotFound(f"skill_file:{skill_id}/{path}")
        try:
            content = default_blob_store().get(org, entry.sha256)
        except BlobNotFound as exc:
            raise NotFound(f"skill_file:{skill_id}/{path}") from exc
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            return {"skill_id": skill_id, "path": path, "size": entry.size, "text": None, "truncated": False}
        return {"skill_id": skill_id, "path": path, "size": entry.size, **_cut_text(text)}

    # --- Ghi ---

    def save(self, caller: str, body, idempotency_key: str, agents: AgentChanges | None = None, *,
             unlocked_skill_files: frozenset[str] = frozenset(),
             after_write: Callable[[Any, dict[str, Any]], None] | None = None) -> dict[str, Any]:
        """Lưu các mục gửi lên thành một version. `agents` (chỉ `template_update`, Spec 090 §5): tạo agent và bật/tắt agent
        trong cùng transaction, như màn Agents (Spec 014): `agent.create`, không tăng quyền, principal của agent, người
        giám sát là caller; bật/tắt cần `agent.configure`. Lỗi bất kỳ → không ghi gì.

        Spec 160 (nhập skill): `unlocked_skill_files` là các skill được đổi file `scripts/`/`assets/` trong lần lưu này
        (byte caller đã đưa vào kho blob của org trước); `after_write(conn, response)` ghi thêm audit trong cùng
        transaction."""
        agents = agents or AgentChanges()
        sections = {name: value for name, value in body.model_dump(
            mode="json", exclude={"expected_template_version", "note", "template_id"}, exclude_unset=True).items()
            if value is not None}
        note = (body.note or "").strip() or None
        template_id = getattr(body, "template_id", None)
        payload = {"operation": "template_config.save", "sections": sections, "note": note,
                   "expected_template_version": body.expected_template_version}
        if template_id is not None:
            payload["template_id"] = template_id
        if agents.created or agents.toggled:
            payload["agents"] = {"created": list(agents.created), "toggled": list(agents.toggled)}
        digest = writes.digest_of(payload)
        context = self._manage(caller, digest)
        org = context.org_id
        people_in = sections.pop("people", None)
        grant = self._creation_grant(context, agents)
        with self.engine.begin() as conn:
            lock_org(conn, org)
            replay = writes.find_replay(conn, org, caller, "template_config.save", idempotency_key, digest)
            if replay is not None:
                return replay
            pinned_id = conn.execute(select(orgs.c.template_id).where(orgs.c.org_id == org)).scalar_one_or_none()
            if template_id is not None and template_id != pinned_id:
                response = self._save_definition(conn, org, caller, template_id, body.expected_template_version,
                                                 sections, people_in, note, agents, unlocked_skill_files)
                writes.remember(conn, org, caller, "template_config.save", idempotency_key, digest, response)
                writes.audit(conn, org, caller, "template_definition.saved", "template", template_id,
                             response["template_version"], digest)
                if after_write is not None:
                    after_write(conn, response)
                return response
            version = writes.check_version(conn, org, body.expected_template_version)
            base, users, supervisors = load_people_state(conn, org, version)
            new_users, new_supervisors = (users, supervisors) if people_in is None else parse_people(org, people_in)
            updated = writes.template_from_dump(base, sections)
            created = [agent for agent in updated.agents if agent.member_id in agents.created]
            for member in created:
                updated = with_agent_links(updated, member)
            if created:
                sections = {**sections, "roles": [role.model_dump(mode="json") for role in updated.roles],
                            "agents": [agent.model_dump(mode="json") for agent in updated.agents]}
                new_supervisors = {**new_supervisors, **{member.member_id: caller for member in created}}
            changed = [name for name in sections if _section(updated, name) != _section(base, name)]
            people_changed = new_users != users or new_supervisors != supervisors
            if people_changed:
                changed.append("people")
            if not changed:
                raise ApiError(422, "no_changes", "Không có thay đổi nào so với Template hiện hành.")
            _guard_locked(base, updated, agents, unlocked_skill_files)
            updated = writes.validated(updated)
            if created:
                self._check_creations(conn, context, base, created, grant, version, digest)
            changed_agents = _changed_agent_ids(base, updated)
            for agent_id in sorted(set(changed_agents) | set(_default_scope_agents(base, updated))):
                self.services.authorize(context, Action.AGENT_CONFIGURE, ResourceType.AGENT, agent_id,
                                        payload_digest=digest)
            if people_changed or "roles" in changed:
                pin = self._write_with_people(conn, caller, updated, users, new_users, new_supervisors, note)
            else:
                _check_supervisor_roles(conn, org, version, base, updated, changed_agents)
                pin = TemplateStore.append_edited_version(conn, updated, base_version=version, created_by=caller,
                                                          note=note)
                if "triggers" in changed:
                    TemplateStore.sync_routines_for_version(conn, updated, pin.version)
            response = {"template_version": pin.version, "digest": pin.digest, "changed_sections": changed}
            if created or agents.toggled:
                response |= {"agents_created": [member.member_id for member in created],
                             "agents_toggled": [{"agent_id": agent.member_id, "disabled": agent.disabled}
                                                for agent in updated.agents if agent.member_id in agents.toggled]}
            writes.remember(conn, org, caller, "template_config.save", idempotency_key, digest, response)
            writes.audit(conn, org, caller, "template_config.saved", "template", org, pin.version, digest)
            for item in response.get("agents_created", []):
                writes.audit(conn, org, caller, "agent.created", "agent", item, pin.version, digest)
            for item in response.get("agents_toggled", []):
                writes.audit(conn, org, caller, "agent.disabled" if item["disabled"] else "agent.enabled", "agent",
                             item["agent_id"], pin.version, digest)
            if after_write is not None:
                after_write(conn, response)
        return response

    @staticmethod
    def _save_definition(conn, org: str, caller: str, template_id: str, expected: int, sections: dict[str, Any],
                         people_in: dict[str, Any] | None, note: str | None,
                         agents: AgentChanges | None = None,
                         unlocked_skill_files: frozenset[str] = frozenset()) -> dict[str, Any]:
        """Version định nghĩa mới của Template org gốc sở hữu mà không dùng (Spec 087 §5); caller đã `lock_org`. Không
        ghim, không dựng: space đang dùng Template này chỉ đổi khi admin nâng version ở tab Spaces.

        `agents` (`template_update`, Spec 087 §11 sửa 19/10/2026): tạo và bật/tắt agent trong định nghĩa, kèm phần platform tự
        thêm như màn Agents (`with_agent_links`). Không có principal hay người giám sát ở org sở hữu (agent chạy ở space,
        người giám sát lấy từ người của space khi mở/nâng), và không kiểm "không tăng quyền" (Spec 014): người giữ
        `role.manage` trên org sở hữu đã sửa được mọi role của định nghĩa này. Id agent không được trùng người hay agent
        của org sở hữu (người của space là người của org gốc)."""
        agents = agents or AgentChanges()
        parent = conn.execute(select(orgs.c.parent_org_id).where(orgs.c.org_id == org)).scalar_one_or_none()
        latest = latest_definition(conn, org, template_id) if parent is None else None
        if latest is None:
            raise NotFound(f"template:{template_id}")
        if people_in is not None:
            raise ApiError(422, "invalid_configuration",
                           "Template org không dùng không có người: người thuộc org, sửa ở Template org đang dùng.")
        if expected != latest.version:
            raise Conflict("Template đã có version mới. Tải lại trước khi lưu để tránh ghi đè.")
        probes = probe_values(parse_slots(latest.content.get("slots")))
        base = _probe_template(latest.content, org)
        updated = writes.template_from_dump(base, sections)
        created = [agent for agent in updated.agents if agent.member_id in agents.created]
        for member in created:
            updated = with_agent_links(updated, member)
        if created:
            sections = {**sections, "roles": [role.model_dump(mode="json") for role in updated.roles],
                        "agents": [agent.model_dump(mode="json") for agent in updated.agents]}
            taken = conn.execute(select(principals.c.principal_id).where(
                principals.c.org_id == org, principals.c.principal_id.in_(list(agents.created)))).scalars().first()
            if taken is not None:
                raise Conflict(f"Id '{taken}' đã là người hoặc agent của org; chọn member_id khác.")
        changed = [name for name in sections if _section(updated, name) != _section(base, name)]
        if not changed:
            raise ApiError(422, "no_changes", "Không có thay đổi nào so với Template hiện hành.")
        _guard_locked(base, updated, agents, unlocked_skill_files)
        updated = writes.validated(updated)
        content = template_content(updated)
        body = definition_from_rendered(content, slots=parse_slots(latest.content.get("slots")), slot_values=probes)
        issues = definition_issues(body)
        if issues or content_digest(render_content(body, org, probes)) != content_digest(content):
            raise ApiError(422, "invalid_configuration", str(TemplateError(issues)) if issues else
                           "Bản dựng không khớp định nghĩa và giá trị giả của slot.")
        store_template_blobs(updated)
        version, digest, _ = append_definition(conn, org, updated, body, created_by=caller, note=note)
        response = {"template_version": version, "digest": digest, "changed_sections": changed}
        if created or agents.toggled:
            response |= {"agents_created": [member.member_id for member in created],
                         "agents_toggled": [{"agent_id": agent.member_id, "disabled": agent.disabled}
                                            for agent in updated.agents if agent.member_id in agents.toggled]}
        return response

    def _creation_grant(self, context, agents: AgentChanges) -> dict[str, Any] | None:
        """Thứ caller được gắn cho agent mới (Spec 014), tính trên Template hiện hành trước transaction như màn Agents."""
        if not agents.created:
            return None
        from task_services.agent_lifecycle import AgentLifecycleServices

        lifecycle = AgentLifecycleServices(self.services)
        pin, template = lifecycle._current(context.org_id)
        return {"version": pin.version, **lifecycle._grantable(context, template, pin.version)}

    def _check_creations(self, conn, context, base: Template, created, grant, version: int, digest: str) -> None:
        """Agent mới như tạo ở màn Agents (Spec 014): `agent.create`, không tăng quyền, id chưa dùng; tạo principal."""
        from task_services.agent_lifecycle import AgentLifecycleServices

        if grant is None or grant["version"] != version:
            raise Conflict("Template đã đổi. Tải lại trước khi tạo agent.")
        self.services.authorize(context, Action.AGENT_CREATE, ResourceType.AGENT, context.org_id, payload_digest=digest)
        lifecycle = AgentLifecycleServices(self.services)
        for member in created:
            lifecycle._check_no_escalation(member, base, grant)
            if conn.execute(select(principals.c.principal_id).where(
                    principals.c.org_id == context.org_id, principals.c.principal_id == member.member_id)).first():
                raise Conflict(f"member_id '{member.member_id}' đã tồn tại.")
            conn.execute(insert(principals).values(principal_id=member.member_id, org_id=context.org_id, kind="agent",
                                                   display_name=member.display_name))

    def delete_agent(self, caller: str, agent_id: str, expected_template_version: int,
                     idempotency_key: str) -> dict[str, Any]:
        """Xóa hẳn một agent đã tắt và không còn được tham chiếu (Spec 014 + 059 §2): version mới, audit `agent.deleted`.

        Xóa là thao tác riêng, khác với tắt (`POST /agents/{id}/status`) vẫn giữ agent trong Template. Không xóa được
        khi còn tham chiếu từ agent khác, phòng, tương tác hay lịch chạy; phải gỡ các tham chiếu đó trước.
        """
        digest = writes.digest_of({"operation": "template_config.delete_agent", "agent_id": agent_id,
                                   "expected_template_version": expected_template_version})
        context = self._manage(caller, digest)
        org = context.org_id
        with self.engine.begin() as conn:
            lock_org(conn, org)
            replay = writes.find_replay(conn, org, caller, "template_config.delete_agent", idempotency_key, digest)
            if replay is not None:
                return replay
            version = writes.check_version(conn, org, expected_template_version)
            base, users, supervisors = load_people_state(conn, org, version)
            agent = next((a for a in base.agents if a.member_id == agent_id), None)
            if agent is None:
                raise NotFound(f"agent:{agent_id}")
            if not agent.disabled:
                raise Conflict("Tắt agent trước khi xóa (bấm Tắt agent).")
            # Quyền ghi đã kiểm ở `_manage` (role.manage trên org). Không kiểm agent.configure theo agent: gỡ các
            # quyền trỏ tới agent này là bước bắt buộc trước khi xóa, nên không thể phụ thuộc vào quyền đó.
            refs = agent_references(base, agent_id, users)
            if refs:
                raise Conflict(f"Agent '{agent_id}' còn được tham chiếu: {', '.join(refs)}. Gỡ các tham chiếu trước.")
            updated = writes.template_from_dump(base, {"agents": [a.model_dump() for a in base.agents if a.member_id != agent_id]})
            updated = writes.validated(updated)
            supervisors = {k: v for k, v in supervisors.items() if k != agent_id}
            pin = self._write_with_people(conn, caller, updated, users, users, supervisors, None)
            response = {"agent_id": agent_id, "template_version": pin.version, "digest": pin.digest}
            writes.remember(conn, org, caller, "template_config.delete_agent", idempotency_key, digest, response)
            writes.audit(conn, org, caller, "agent.deleted", "agent", agent_id, pin.version, digest)
        return response

    @staticmethod
    def _write_with_people(conn, caller: str, updated: Template, users: dict[str, Person],
                           new_users: dict[str, Person], supervisors: dict[str, str], note: str | None):
        """Version mới khi đổi role hoặc người: hồ sơ dựng lại bằng `bind_people`, người bị gỡ chuyển `disabled`."""
        org = updated.org_id
        removed = sorted(set(users) - set(new_users))
        if caller in removed:
            raise Conflict("Không tự gỡ chính mình khỏi org.")
        ensure_admin_remains(updated, new_users, caller)
        for person in new_users.values():
            if person.principal_id not in users:
                reactivate_or_reject(conn, org, person.principal_id, person.display_name)
        people = PeopleFile(people=tuple(new_users.values()), supervisors=tuple(
            SupervisorAssignment(org_id=org, agent=agent, principal_id=principal) for agent, principal in supervisors.items()))
        try:
            profiles = bind_people(people, updated)
        except TemplateError as exc:
            raise ApiError(422, "invalid_configuration", str(exc)) from exc
        pin = TemplateStore.append_people_version(conn, updated, profiles, created_by=caller, note=note)
        if removed:
            conn.execute(update(principals).where(principals.c.org_id == org, principals.c.principal_id.in_(removed))
                         .values(status="disabled", version=principals.c.version + 1))
        return pin


# --- Helper ---

# Spec 063 §3: trần ký tự trả về khi xem một file của skill ở màn Template.
SKILL_FILE_VIEW_MAX_CHARS = 200_000


def _cut_text(text: str) -> dict[str, Any]:
    return {"text": text[:SKILL_FILE_VIEW_MAX_CHARS], "truncated": len(text) > SKILL_FILE_VIEW_MAX_CHARS}



def content_of(template: Template) -> dict[str, Any]:
    """Nội dung sửa được của Template, đúng hình dạng file YAML (`template.model`), dạng JSON (chưa gồm `people`)."""
    dump = template.model_dump(mode="json")
    content: dict[str, Any] = {name: dump.get(name, "") for name in SCALAR_SECTIONS}
    content |= {name: dump.get(name, []) for name in LIST_SECTIONS}
    content["rules"] = dump["rules"]
    content["default_scopes"] = dump.get("default_scopes", {})
    return content


def people_view(org: str, users: dict[str, Person], supervisors: dict[str, str]) -> dict[str, Any]:
    return {
        "people": [person.model_dump(mode="json") for _, person in sorted(users.items())],
        "supervisors": [{"org_id": org, "agent": agent, "principal_id": principal}
                        for agent, principal in sorted(supervisors.items())],
    }


def parse_people(org: str, data: dict[str, Any]) -> tuple[dict[str, Person], dict[str, str]]:
    """Người + người giám sát từ wire; `org_id` luôn là org của caller (không nhận org khác)."""
    extra = set(data) - {"people", "supervisors"}
    if extra:
        raise ApiError(422, "invalid_configuration", f"people không có trường {sorted(extra)}.")
    users: dict[str, Person] = {}
    for index, item in enumerate(data.get("people") or []):
        if item.get("org_id", org) != org:
            raise ApiError(422, "invalid_configuration", f"people[{index}].org_id phải là org hiện tại.")
        try:
            person = Person.model_validate({**item, "org_id": org})
        except (ValueError, ValidationError) as exc:
            raise ApiError(422, "invalid_configuration", f"people[{index}]: {exc}") from exc
        if not person.display_name.strip():
            raise ApiError(422, "invalid_configuration", f"people[{index}].display_name không được để trống.")
        if person.principal_id in users:
            raise ApiError(422, "invalid_configuration", f"principal_id '{person.principal_id}' bị trùng.")
        users[person.principal_id] = person
    supervisors: dict[str, str] = {}
    for index, item in enumerate(data.get("supervisors") or []):
        try:
            assignment = SupervisorAssignment.model_validate({**item, "org_id": org})
        except (ValueError, ValidationError) as exc:
            raise ApiError(422, "invalid_configuration", f"supervisors[{index}]: {exc}") from exc
        if assignment.agent in supervisors:
            raise ApiError(422, "invalid_configuration", f"agent '{assignment.agent}' đã được chỉ định người giám sát.")
        supervisors[assignment.agent] = assignment.principal_id
    return users, supervisors


def agent_references(template: Template, agent_id: str, users: dict[str, Person]) -> list[str]:
    """Các nơi khác trong Template còn trỏ tới agent: delegates, báo cáo, tương tác, phòng, lịch chạy, người."""
    refs: list[str] = []
    for other in template.agents:
        if other.member_id == agent_id:
            continue
        if agent_id in other.delegates:
            refs.append(f"giao việc của '{other.member_id}'")
        if other.reports_to == agent_id:
            refs.append(f"báo cáo của '{other.member_id}'")
        if other.interaction and agent_id in other.interaction.participants:
            refs.append(f"tranh luận của '{other.member_id}'")
    for room in template.rooms:
        if agent_id in room.agents or room.lead == agent_id:
            refs.append(f"phòng '{room.id}'")
    for rule in template.rules.interactions:
        if f"agent:{agent_id}" in (rule.assigner, rule.assignee):
            refs.append(f"tương tác '{rule.rule_id}'")
    for trigger in template.triggers:
        if trigger.target == agent_id:
            refs.append(f"lịch '{trigger.trigger_id}'")
    for person in users.values():
        if person.reports_to == agent_id:
            refs.append(f"người '{person.principal_id}'")
    for role in template.roles:
        if any(item.resource == f"agent:{agent_id}" for item in role.permissions):
            refs.append(f"quyền của vai trò '{role.role_id}'")
    return refs


def _section(template: Template, name: str) -> Any:
    return content_of(template)[name]


def _guard_locked(base: Template, updated: Template, agents: "AgentChanges | None" = None,
                  unlocked_skill_files: frozenset[str] = frozenset()) -> None:
    """Agent và kết nối tool không đổi ở đây (Spec 014, Spec 016): chỉ sửa nội dung. `agents` (chỉ `template_update`,
    Spec 090 §5): agent được tạo và được bật/tắt trong cùng lần lưu; không bao giờ bớt agent. `unlocked_skill_files`
    (Spec 160): skill được nhập trong lần lưu này đổi được file `scripts/`/`assets/`."""
    agents = agents or AgentChanges()
    base_agents = {agent.member_id: agent for agent in base.agents}
    new_agents = {agent.member_id: agent for agent in updated.agents}
    if base_agents.keys() - new_agents.keys() or new_agents.keys() - base_agents.keys() != set(agents.created):
        raise ApiError(422, "agent_set_locked",
                       "Không thêm/bớt agent ở đây. Dùng màn Agents để tạo agent hoặc bật/tắt agent.")
    for member_id, agent in new_agents.items():
        if member_id in base_agents and agent.disabled != base_agents[member_id].disabled \
                and member_id not in agents.toggled:
            raise ApiError(422, "agent_set_locked",
                           f"Không bật/tắt agent '{member_id}' ở đây. Dùng màn Agents để bật/tắt agent.")
    base_tools = {tool.tool_id: (tool.connector, tool.params) for tool in base.tools}
    new_tools = {tool.tool_id: (tool.connector, tool.params) for tool in updated.tools}
    if base_tools != new_tools or len(updated.tools) != len(base.tools):
        raise ApiError(422, "tool_binding_locked",
                       "Không thêm/bớt tool hay đổi kết nối của tool ở đây. Dùng tab Kết nối (MCP) để quản lý kết nối.")
    # Spec 063 §3 (C1): `scripts/`/`assets/` của skill nằm trong kho blob, chỉ đổi bằng seed lại từ thư mục Template; ở
    # đây sửa được SKILL.md và file text (`references/…`).
    base_files = {skill.skill_id: skill.files for skill in base.skills}
    for skill in updated.skills:
        if skill.skill_id not in unlocked_skill_files and skill.files != base_files.get(skill.skill_id, ()):
            raise ApiError(422, "skill_files_locked",
                           f"Không đổi file scripts/, assets/ của skill '{skill.skill_id}' ở đây: sửa trong thư mục "
                           "Template rồi seed lại.")


def _changed_agent_ids(base: Template, updated: Template) -> list[str]:
    previous = {agent.member_id: agent for agent in base.agents}
    return sorted(agent.member_id for agent in updated.agents
                  if agent.member_id in previous and agent != previous[agent.member_id])


def _default_scope_agents(base: Template, updated: Template) -> list[str]:
    """Spec 047: agent mà phạm vi hiệu lực đổi theo `default_scopes` — dùng tool của connector có mặc định đổi và không
    tự khai `connector_scopes` cho connector đó."""
    from template.validate import agent_connectors

    connectors = {connector for connector in set(base.default_scopes) | set(updated.default_scopes)
                  if base.default_scopes.get(connector) != updated.default_scopes.get(connector)}
    return sorted(agent.member_id for agent in updated.agents
                  if (agent_connectors(updated, agent) & connectors) - set(agent.connector_scopes))


def _check_supervisor_roles(conn, org: str, version: int, base: Template, updated: Template,
                            changed_agents: list[str]) -> None:
    """Đổi `supervisor_role` của agent thì người giám sát hiện tại phải giữ role mới (như `bind_people`)."""
    previous = {agent.member_id: agent for agent in base.agents}
    for agent in updated.agents:
        if agent.member_id not in changed_agents or agent.supervisor_role == previous[agent.member_id].supervisor_role:
            continue
        supervisor = conn.execute(select(member_profiles.c.supervisor_principal_id).where(
            member_profiles.c.org_id == org, member_profiles.c.template_version == version,
            member_profiles.c.principal_id == agent.member_id)).scalar_one_or_none()
        holds = supervisor is not None and conn.execute(select(role_memberships.c.role_id).where(
            role_memberships.c.org_id == org, role_memberships.c.template_version == version,
            role_memberships.c.principal_id == supervisor,
            role_memberships.c.role_id == agent.supervisor_role)).first() is not None
        if not holds:
            raise Conflict(f"Người giám sát '{supervisor}' của agent '{agent.member_id}' không giữ role "
                           f"'{agent.supervisor_role}'. Đổi người giám sát ở Thành viên trước.")


def _options(template: Template) -> dict[str, Any]:
    return {"model_refs": sorted(load_model_refs()), "builtin_tools": sorted(BUILTIN_TOOLS),
            "roles": [{"role_id": role.role_id, "title": role.title} for role in template.roles]}


def _probe_template(definition: dict[str, Any], org: str) -> Template:
    """Bản dựng thử của một định nghĩa cho org sở hữu: `org:self` → org, mỗi slot một giá trị giả `cai-slot-<tên>`."""
    return template_from_content(render_content(definition, org, probe_values(parse_slots(definition.get("slots")))))


def slot_views(definition: dict[str, Any], values: dict[str, str]) -> list[dict[str, Any]]:
    """Slot của định nghĩa + giá trị đang hiện ở chỗ dùng slot trong màn sửa (giá trị của org, hoặc giá trị giả)."""
    return [{"name": name, "type": slot.type, "required": slot.required, "description": slot.description,
             "value": values.get(name)} for name, slot in sorted(parse_slots(definition.get("slots")).items())]


def template_choices(conn, org: str, row) -> list[dict[str, Any]]:
    """Bộ chọn Template (Spec 087 §5): Template org đang dùng, rồi các định nghĩa org gốc sở hữu mà không dùng; kèm số
    space đang hoạt động ghim từng Template. Space chỉ có Template của chính nó (định nghĩa thuộc org cha)."""
    pinned = row["template_id"]
    if row["parent_org_id"] is not None:
        name = conn.execute(select(template_defs.c.content["name"].astext).where(
            template_defs.c.owner_org_id == row["template_owner_org_id"], template_defs.c.template_id == pinned,
            template_defs.c.version == row["template_version"])).scalar_one_or_none()
        return [{"template_id": pinned, "name": name or pinned, "in_use": True, "spaces": 0}]
    names: dict[str, str] = {}
    for template_id, name in conn.execute(
            select(template_defs.c.template_id, template_defs.c.content["name"].astext)
            .where(template_defs.c.owner_org_id == org)
            .order_by(template_defs.c.template_id, template_defs.c.version.desc())):
        names.setdefault(template_id, name or template_id)
    spaces = dict(conn.execute(select(orgs.c.template_id, func.count()).where(
        orgs.c.parent_org_id == org, orgs.c.status == "active").group_by(orgs.c.template_id)).all())
    order = sorted(names, key=lambda item: (item != pinned, names[item].lower(), item))
    return [{"template_id": item, "name": names[item], "in_use": item == pinned, "spaces": spaces.get(item, 0)}
            for item in order]


def managing_org_name(conn, org: str) -> str | None:
    """Tên org cha khi `org` là space (Spec 087 §5): Template do org cha quản lý, editor chỉ đọc."""
    parent = conn.execute(select(orgs.c.parent_org_id).where(orgs.c.org_id == org)).scalar_one_or_none()
    if parent is None:
        return None
    return conn.execute(select(orgs.c.name).where(orgs.c.org_id == parent)).scalar_one_or_none() or parent

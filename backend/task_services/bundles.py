"""Xuất và nhập skill, Template và space bằng gói `cai-bundle` (ADR 030; Spec 160, Spec 161).

- **Quyền:** xuất/nhập skill và Template cần `role.manage` trên org (như màn Template, `TemplateConfigServices._manage`);
  nhập Template có binding tool `mcp` cần thêm `connector.manage` (Spec 016). Xuất space cần `space.manage` ở org gốc
  (`SpaceServices._manage`). Mọi lần kiểm bind digest của thao tác; chỉ `local`/`test`/`demo` như màn Template.
- **Nhập luôn qua xem trước:** `preview_*` đọc gói, validate như seed và trả thay đổi; `apply_*` nhận lại đúng file kèm
  `expected_bundle_digest` (lệch → `409 bundle_changed`) và version gốc mong đợi, kiểm lại mọi thứ trong transaction.
- **Skill** (Spec 160): lưu bằng đúng `TemplateConfigServices.save` (một version, khóa `skill_files_locked` chỉ mở cho
  skill đang nhập; byte `scripts/`/`assets/` vào kho blob của org trước). Gắn agent là sửa agent (quyền như màn Template).
- **Template / space** (Spec 161): nhập thành định nghĩa org gốc sở hữu (`append_definition`, như `template:seed
  --definition-only`): Template mới, version mới, hoặc không đổi. Template org đang chạy không bị ghi đè (`409
  template_in_use`); đổi `template_id` để nhập thành bản sao. Id agent không được trùng id người của org.
"""

import difflib
import os
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select

from api.errors import ApiError
from governance.auth.actions import Action, ResourceType
from persistence.blobs import BlobNotFound, default_blob_store
from persistence.schema import orgs, principals
from task_services import template_writes as writes
from task_services.platform import Conflict, NotFound
from template.bundle import (
    KIND_SKILLS, KIND_SPACE, KIND_TEMPLATE, SPACE_FILE, Bundle, BundleError, ImportedSkill, definition_bundle_files,
    definition_meta, is_slug, load_bundle_definition, read_bundle, read_skills, read_upload, skill_bundle_files,
    space_manifest, write_bundle,
)
from template.definition import parse_slots, probe_values, render_content
from template.errors import Issue, TemplateError
from template.loader import (
    TemplateDefinition, check_template, definition_files, dump_yaml, skill_entry_text, template_from_content,
)
from template.model import Skill, Template
from template.store import append_definition, latest_definition, lock_org, store_template_blobs

DIFF_MAX_LINES = 400
NOTE_MAX_CHARS = 500


def _issue_views(issues) -> list[dict[str, str]]:
    return [{"file": issue.file, "path": issue.path, "message": issue.message} for issue in issues]


def _diff(before: str | None, after: str | None, path: str) -> str:
    old = [] if before is None else before.splitlines()
    new = [] if after is None else after.splitlines()
    lines = list(difflib.unified_diff(old, new, fromfile=f"{path} (trước)", tofile=f"{path} (sau)", n=3, lineterm=""))
    if len(lines) > DIFF_MAX_LINES:
        lines = lines[:DIFF_MAX_LINES] + [f"… (còn {len(lines) - DIFF_MAX_LINES} dòng)"]
    return "\n".join(lines)


def _bundle_error(exc: BundleError) -> ApiError:
    return ApiError(exc.status, exc.code, str(exc))


def _note(text: str | None, default: str) -> str:
    value = (text or "").strip() or default
    return value if len(value) <= NOTE_MAX_CHARS else value[: NOTE_MAX_CHARS - 1] + "…"


def _probe(content: dict[str, Any], org: str) -> Template:
    return template_from_content(render_content(content, org, probe_values(parse_slots(content.get("slots")))))


def _connectors(template: Template) -> list[dict[str, Any]]:
    """Connector MCP mà Template cần: `server_ref`, có trong deployment không, số tool."""
    from integrations.mcp_directory import DirectoryError, load_directory

    groups: dict[str, int] = {}
    for tool in template.tools:
        if tool.connector == "mcp":
            ref = str(tool.params.get("server_ref"))
            groups[ref] = groups.get(ref, 0) + 1
    try:
        directory = load_directory()
    except DirectoryError:
        directory = None
    items = []
    for ref, count in sorted(groups.items()):
        if ref.startswith("directory:"):
            available = directory is not None and directory.get(ref.removeprefix("directory:")) is not None
        else:
            available = bool(os.environ.get(ref.removeprefix("env:")))
        items.append({"server_ref": ref, "available": available, "tools": count})
    return items


def _summary(template: Template, definition: TemplateDefinition) -> dict[str, Any]:
    return {
        "agents": [{"agent_id": agent.member_id, "name": agent.display_name, "disabled": agent.disabled}
                   for agent in template.agents],
        "skills": [skill.skill_id for skill in template.skills],
        "roles": [role.role_id for role in template.roles],
        "slots": [{"name": name, "type": slot.type, "required": slot.required, "description": slot.description}
                  for name, slot in sorted(definition.slots.items())],
        "connectors": _connectors(template),
        "corpora": len(template.corpora), "artifacts": len(template.artifacts), "triggers": len(template.triggers),
        "has_scripts": any(item.path.startswith("scripts/") for skill in template.skills for item in skill.files),
    }


def _definition_texts(definition: TemplateDefinition) -> dict[str, str | None]:
    """Path → text (file byte: `sha256:<digest>` để so khác/giống mà không đọc byte)."""
    return {item.path: item.text if item.text is not None else f"sha256:{item.sha256}"
            for item in definition_files(definition)}


@dataclass
class TemplatePlan:
    """Kế hoạch lưu một định nghĩa Template vào org gốc. `digest`: thứ người dùng gửi lại khi áp (digest file gói, hoặc
    digest định nghĩa khi thêm từ thư viện, Spec 162); `kind`: `template` | `space`."""

    digest: str
    kind: str
    template_id: str
    source_template_id: str | None
    definition: TemplateDefinition | None
    mode: str  # new | new_version | unchanged | in_use | invalid
    issues: list[Issue] = field(default_factory=list)
    current_version: int | None = None
    files: list[dict[str, Any]] = field(default_factory=list)
    summary: dict[str, Any] | None = None
    space: dict[str, Any] | None = None
    name_hint: str | None = None

    @property
    def needs_connector_manage(self) -> bool:
        return self.definition is not None and any(tool.get("connector") == "mcp"
                                                   for tool in self.definition.content.get("tools", []))

    def view(self) -> dict[str, Any]:
        content = self.definition.content if self.definition is not None else {}
        return {
            "bundle_digest": self.digest, "kind": self.kind,
            "template_id": self.template_id, "source_template_id": self.source_template_id,
            "name": content.get("name") or self.name_hint or self.template_id,
            "description": content.get("description") or "",
            "mode": self.mode, "current_version": self.current_version,
            "next_version": (self.current_version or 0) + 1 if self.mode in ("new", "new_version") else None,
            "summary": self.summary, "files": self.files, "issues": _issue_views(self.issues),
            "needs_connector_manage": self.needs_connector_manage, "space": self.space,
        }


class BundleServices:
    def __init__(self, services) -> None:
        self.services = services
        self.engine = services.engine

    def _manage(self, caller: str, payload: dict[str, Any]):
        from task_services.template_config import TemplateConfigServices

        return TemplateConfigServices(self.services)._manage(caller, writes.digest_of(payload))

    def check_import(self, caller: str) -> None:
        """`role.manage` trước khi đọc body tải lên (route nhập); service kiểm lại kèm digest của gói."""
        self._manage(caller, {"operation": "bundle.import"})

    def _replay(self, org: str, caller: str, operation: str, key: str, digest: str) -> dict[str, Any] | None:
        """Lệnh áp gửi lại (cùng Idempotency-Key, cùng nội dung) trả đúng kết quả cũ, kể cả khi gói giờ đã "không đổi"."""
        with self.engine.connect() as conn:
            return writes.find_replay(conn, org, caller, operation, key, digest)

    def _root(self, conn, org: str) -> dict[str, Any]:
        row = conn.execute(select(orgs).where(orgs.c.org_id == org)).mappings().one_or_none()
        if row is None or row["template_id"] is None:
            raise NotFound(f"template_org:{org}")
        if row["parent_org_id"] is not None:
            raise ApiError(409, "template_managed_by_parent",
                           "Template của space do org cha quản lý; nhập ở org cha.")
        return dict(row)

    # --- Xuất ---

    def export_template(self, caller: str, template_id: str | None = None,
                        version: int | None = None) -> tuple[str, bytes]:
        """Gói `template`: định nghĩa org đang ghim (mặc định) hoặc định nghĩa org sở hữu (`version` mặc định mới nhất)."""
        payload = {"operation": "template.export", "template_id": template_id, "version": version}
        context = self._manage(caller, payload)
        org = context.org_id
        with self.engine.begin() as conn:
            row = conn.execute(select(orgs).where(orgs.c.org_id == org)).mappings().one_or_none()
            if row is None or row["template_id"] is None:
                raise NotFound(f"template_org:{org}")
            running = template_id is None or template_id == row["template_id"]
            target = row["template_id"] if running else template_id
            if running:
                owner = row["template_owner_org_id"]
                wanted = version if version is not None else row["template_version"]
            else:
                if row["parent_org_id"] is not None:
                    raise NotFound(f"template:{template_id}")
                owner, wanted = org, version
            definition_row = latest_definition(conn, owner, target, wanted)
            if definition_row is None:
                raise NotFound(f"template:{target}" + (f"@{wanted}" if wanted is not None else ""))
            definition = TemplateDefinition(definition_row.content)
            files = definition_bundle_files(definition, self._blob_reader(org, owner))
            data = write_bundle(KIND_TEMPLATE, files, definition_meta(definition, definition_row.version))
            writes.audit(conn, org, caller, "template.exported", "template", target, definition_row.version,
                         writes.digest_of(payload))
        return f"{target}-v{definition_row.version}.zip", data

    @staticmethod
    def _blob_reader(org: str, owner: str | None):
        store = default_blob_store()

        def read(digest: str) -> bytes:
            for candidate in dict.fromkeys(item for item in (org, owner) if item):
                try:
                    return store.get(candidate, digest)
                except BlobNotFound:
                    continue
            raise ApiError(409, "blob_missing", "Thiếu nội dung file của skill/artifact trong kho; seed lại Template.")
        return read

    def export_skills(self, caller: str, skill_ids: list[str], template_id: str | None = None) -> tuple[str, bytes]:
        payload = {"operation": "skill.export", "skill_ids": sorted(skill_ids), "template_id": template_id}
        context = self._manage(caller, payload)
        org = context.org_id
        with self.engine.begin() as conn:
            state = self._skill_state(conn, org, template_id, allow_space=True)
            by_id = {skill.skill_id: skill for skill in state.base.skills}
            missing = [item for item in skill_ids if item not in by_id]
            if missing or not skill_ids:
                raise NotFound(f"skill:{missing[0] if missing else ''}")
            skills = [by_id[item] for item in dict.fromkeys(skill_ids)]
            files = skill_bundle_files(skills, self._blob_reader(org, None))
            meta = {"template": {"template_id": state.base.template_id, "name": state.base.name},
                    "skills": [skill.skill_id for skill in skills]}
            data = write_bundle(KIND_SKILLS, files, meta)
            digest = writes.digest_of(payload)
            for skill in skills:
                writes.audit(conn, org, caller, "skill.exported", "skill", skill.skill_id, state.version, digest)
        name = skills[0].skill_id if len(skills) == 1 else f"{state.base.template_id}-skills"
        return f"{name}.zip", data

    def export_space(self, caller: str, space_id: str, *, include_slot_values: bool = False,
                     include_people: bool = False) -> tuple[str, bytes]:
        """Gói `space` (Spec 161 Quyết định 8): định nghĩa ở version space ghim + `space.yaml`; giá trị slot và người chỉ
        khi chọn (người: id, tên, role; không email)."""
        from task_services.spaces import SpaceServices, space_members
        from template.repository import current_pin

        payload = {"operation": "space.export", "space": space_id, "slot_values": include_slot_values,
                   "people": include_people}
        context, digest = SpaceServices(self.services)._manage(caller, payload, write=False)
        root = context.org_id
        with self.engine.begin() as conn:
            row = conn.execute(select(orgs).where(orgs.c.org_id == space_id)).mappings().one_or_none()
            if row is None or row["parent_org_id"] != root or row["template_id"] is None:
                raise NotFound(f"space:{space_id}")
            definition_row = latest_definition(conn, row["template_owner_org_id"], row["template_id"],
                                               row["template_version"])
            if definition_row is None:
                raise NotFound(f"template:{row['template_id']}@{row['template_version']}")
            definition = TemplateDefinition(definition_row.content)
            files = definition_bundle_files(definition, self._blob_reader(root, row["template_owner_org_id"]))
            space: dict[str, Any] = {"name": row["name"], "template_id": row["template_id"],
                                     "template_version": row["template_version"]}
            if include_slot_values:
                space["slot_values"] = dict(row["slot_values"] or {})
            if include_people:
                pin = current_pin(conn, space_id)
                space["members"] = space_members(conn, space_id, pin.version) if pin is not None else []
            files[SPACE_FILE] = dump_yaml(space).encode("utf-8")
            data = write_bundle(KIND_SPACE, files, definition_meta(definition, definition_row.version)
                                | {"space": {"name": row["name"]}})
            writes.audit(conn, root, caller, "space.exported", "space", space_id, row["template_version"], digest)
        return f"{space_id}.zip", data

    # --- Nhập Template / space ---

    def _plan_template(self, org: str, bundle: Bundle, as_template_id: str | None) -> TemplatePlan:
        if bundle.kind not in (KIND_TEMPLATE, KIND_SPACE):
            raise ApiError(422, "bundle_kind_mismatch", "Đây là gói skill; nhập ở mục Kỹ năng của màn Template."
                           if bundle.kind in (None, KIND_SKILLS) else "Gói không phải Template hay space.")
        if as_template_id is not None and not is_slug(as_template_id.replace("_", "-")):
            raise ApiError(422, "invalid_template_id", "Id Template chỉ gồm chữ thường, số, gạch nối, gạch dưới.")
        meta = bundle.manifest.get("template") if isinstance(bundle.manifest.get("template"), dict) else {}
        source = meta.get("template_id") if isinstance(meta.get("template_id"), str) else None
        name = meta.get("name") if isinstance(meta.get("name"), str) else None
        kind = bundle.kind or KIND_TEMPLATE
        try:
            definition = load_bundle_definition(bundle, template_id=as_template_id)
        except BundleError as exc:
            raise _bundle_error(exc) from exc
        except TemplateError as exc:
            return TemplatePlan(bundle.digest, kind, as_template_id or source or "", source, None, "invalid",
                                list(exc.issues), name_hint=name)
        return self.plan_definition(org, definition, digest=bundle.digest, kind=kind, source_template_id=source,
                                    name_hint=name, space_bundle=bundle if bundle.kind == KIND_SPACE else None)

    def plan_definition(self, org: str, definition: TemplateDefinition, *, digest: str, kind: str = KIND_TEMPLATE,
                        source_template_id: str | None = None, name_hint: str | None = None,
                        space_bundle: Bundle | None = None) -> TemplatePlan:
        """So định nghĩa đã đọc + validate với các định nghĩa org gốc giữ: mới, version mới (kèm diff), không đổi, hoặc
        đúng Template org đang chạy (`in_use`); id agent trùng id người của org → `invalid`."""
        template_id = definition.template_id
        template = _probe(definition.content, org)
        plan = TemplatePlan(digest, kind, template_id, source_template_id, definition, "new",
                            summary=_summary(template, definition), name_hint=name_hint)
        with self.engine.connect() as conn:
            row = self._root(conn, org)
            latest = latest_definition(conn, org, template_id)
            users = set(conn.execute(select(principals.c.principal_id).where(
                principals.c.org_id == org, principals.c.kind == "user")).scalars())
            if space_bundle is not None:
                plan.space = self._space_prefill(conn, org, space_bundle)
        plan.issues += [Issue(f"agents/{agent.member_id}.yaml", "member_id",
                              f"agent_id_taken: id '{agent.member_id}' đã là người của org; đổi id agent trong gói")
                        for agent in template.agents if agent.member_id in users]
        if latest is not None:
            plan.current_version = latest.version
        if row["template_id"] == template_id:
            plan.mode = "in_use"
        elif latest is not None and latest.digest == definition.digest:
            plan.mode = "unchanged"
        elif latest is not None:
            plan.mode = "new_version"
            before = _definition_texts(TemplateDefinition(latest.content))
            after = _definition_texts(definition)
            for path in [*before, *(item for item in after if item not in before)]:
                old, new = before.get(path), after.get(path)
                if old == new:
                    continue
                change = "add" if old is None else "remove" if new is None else "update"
                binary = (old or "").startswith("sha256:") or (new or "").startswith("sha256:")
                plan.files.append({"path": path, "change": change,
                                   "diff": "" if binary else _diff(old, new, path)})
        if plan.issues:
            plan.mode = "invalid" if plan.mode != "in_use" else plan.mode
        return plan

    def _space_prefill(self, conn, org: str, bundle: Bundle) -> dict[str, Any]:
        from task_services.spaces import space_managers
        from template.repository import current_pin

        try:
            data = space_manifest(bundle)
        except BundleError as exc:
            raise _bundle_error(exc) from exc
        pin = current_pin(conn, org)
        managers = space_managers(conn, org, pin.version) if pin is not None else set()
        active = dict(conn.execute(select(principals.c.principal_id, principals.c.display_name).where(
            principals.c.org_id == org, principals.c.kind == "user", principals.c.status == "active")).all())
        members = []
        for member in data["members"]:
            principal = member["principal_id"]
            match = "space_manager" if principal in managers else "ok" if principal in active else "not_in_org"
            members.append({**member, "display_name": active.get(principal) or member["display_name"], "match": match})
        return {"name": data["name"], "slot_values": data["slot_values"], "members": members}

    def preview_template(self, caller: str, data: bytes, as_template_id: str | None = None) -> dict[str, Any]:
        try:
            bundle = read_bundle(data)
        except BundleError as exc:
            raise _bundle_error(exc) from exc
        context = self._manage(caller, {"operation": "template.import_preview", "bundle": bundle.digest})
        return self._plan_template(context.org_id, bundle, as_template_id).view()

    def apply_template(self, caller: str, data: bytes, options: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        try:
            bundle = read_bundle(data)
        except BundleError as exc:
            raise _bundle_error(exc) from exc
        as_template_id = options.get("as_template_id") or None
        payload = {"operation": "template.import", "bundle": bundle.digest, "as_template_id": as_template_id,
                   "expected_version": options.get("expected_version"), "note": options.get("note")}
        digest = writes.digest_of(payload)
        context = self._manage(caller, payload)
        org = context.org_id
        if options.get("expected_bundle_digest") != bundle.digest:
            raise ApiError(409, "bundle_changed", "File khác bản đã xem trước; xem trước lại.")
        replay = self._replay(org, caller, "template.import", idempotency_key, digest)
        if replay is not None:
            return replay
        plan = self._plan_template(org, bundle, as_template_id)
        note = _note(options.get("note"), f"Nhập từ gói {plan.source_template_id or plan.template_id}")
        return self.apply_plan(context, caller, plan, expected_version=options.get("expected_version"),
                               idempotency_key=idempotency_key, digest=digest, operation="template.import",
                               note=note, source=f"bundle:{bundle.digest[:16]}", audit_event="template.imported")

    def apply_plan(self, context, caller: str, plan: TemplatePlan, *, expected_version: int | None,
                   idempotency_key: str, digest: str, operation: str, note: str, source: str,
                   audit_event: str) -> dict[str, Any]:
        """Lưu định nghĩa của `plan` thành version mới của org gốc (đã kiểm `role.manage`); kiểm lại trong transaction."""
        org = context.org_id
        if plan.mode == "in_use":
            raise ApiError(409, "template_in_use", f"Org đang chạy Template '{plan.template_id}'; nhập thành bản sao với id "
                                                   "khác, hoặc sửa Template ở màn Template.")
        if plan.issues or plan.definition is None:
            raise ApiError(422, "invalid_configuration", str(TemplateError(plan.issues)))
        if plan.mode == "unchanged":
            raise ApiError(422, "no_changes", f"Template '{plan.template_id}' đã có đúng nội dung này "
                                              f"(v{plan.current_version}).")
        if plan.needs_connector_manage:
            self.services.authorize(context, Action.CONNECTOR_MANAGE, ResourceType.CONNECTOR, org, payload_digest=digest)
        definition = plan.definition
        template = _probe(definition.content, org).with_skill_blobs(dict(definition.blobs))
        with self.engine.begin() as conn:
            lock_org(conn, org)
            replay = writes.find_replay(conn, org, caller, operation, idempotency_key, digest)
            if replay is not None:
                return replay
            row = self._root(conn, org)
            if row["template_id"] == plan.template_id:
                raise ApiError(409, "template_in_use", "Org vừa chuyển sang dùng Template này; xem trước lại.")
            latest = latest_definition(conn, org, plan.template_id)
            if (latest.version if latest is not None else None) != expected_version:
                raise Conflict("Template đã có version mới từ lúc xem trước; xem trước lại.")
            store_template_blobs(template)
            version, definition_digest, _ = append_definition(conn, org, template, definition.content,
                                                              created_by=caller, note=note, source=source)
            response = {"template_id": plan.template_id, "name": definition.content.get("name") or plan.template_id,
                        "version": version, "created": latest is None, "digest": definition_digest,
                        "space": plan.space}
            writes.remember(conn, org, caller, operation, idempotency_key, digest, response)
            writes.audit(conn, org, caller, audit_event, "template", plan.template_id, version, digest)
        return response

    # --- Nhập skill ---

    def _skill_state(self, conn, org: str, template_id: str | None, *, allow_space: bool = False):
        from task_services.template_update import UpdateError, _load_state

        parent = conn.execute(select(orgs.c.parent_org_id).where(orgs.c.org_id == org)).scalar_one_or_none()
        if parent is not None and not allow_space:
            raise ApiError(409, "template_managed_by_parent", "Template của space do org cha quản lý; nhập ở org cha.")
        try:
            return _load_state(conn, org, template_id if parent is None else None)
        except UpdateError as exc:
            raise NotFound(f"template:{template_id or org}") from exc

    @staticmethod
    def _skill_issues(base: Template, skill: Skill, base_issues: set[Issue]) -> list[Issue]:
        skills = [item for item in base.skills if item.skill_id != skill.skill_id] + [skill]
        try:
            check_template(base.model_copy(update={"skills": tuple(skills)}))
        except TemplateError as exc:
            return [issue for issue in exc.issues if issue not in base_issues]
        except (ValueError, ValidationError) as exc:
            return [Issue(f"skills/{skill.skill_id}/SKILL.md", "", str(exc))]
        return []

    @staticmethod
    def _base_issues(base: Template) -> set[Issue]:
        try:
            check_template(base)
        except TemplateError as exc:
            return set(exc.issues)
        return set()

    def _skill_entry(self, item: ImportedSkill, base: Template, base_issues: set[Issue]) -> dict[str, Any]:
        skill = item.skill
        existing = {entry.skill_id: entry for entry in base.skills}
        entry: dict[str, Any] = {
            "source_id": item.source_id, "skill_id": item.skill_id, "notes": item.notes,
            "name": skill.name if skill is not None else item.source_id,
            "description": skill.description if skill is not None else "",
            "required_tools": list(skill.required_tools) if skill is not None else [],
            "files": [{"path": path, "size": size} for path, size in skill.file_list()] if skill is not None else [],
            "has_scripts": skill is not None and any(f.path.startswith("scripts/") for f in skill.files),
            "bound_agents": [agent.member_id for agent in base.agents if item.skill_id in agent.skills],
            "status": "invalid", "issues": _issue_views(item.issues), "diff": "",
        }
        if skill is None or item.issues:
            return entry
        issues = self._skill_issues(base, skill, base_issues)
        if issues:
            entry["issues"] = _issue_views(issues)
            return entry
        current = existing.get(skill.skill_id)
        if current is None:
            entry["status"] = "new"
        elif current.model_dump(mode="json") == skill.model_dump(mode="json"):
            entry["status"] = "unchanged"
        else:
            entry["status"] = "conflict"
            path = f"skills/{skill.skill_id}/SKILL.md"
            entry["diff"] = _diff(skill_entry_text(current), skill_entry_text(skill), path)
        return entry

    def _read_skill_upload(self, data: bytes, filename: str | None) -> tuple[Bundle, list[ImportedSkill], list[str]]:
        try:
            bundle = read_upload(data, filename)
            skills, leftover = read_skills(bundle)
        except BundleError as exc:
            raise _bundle_error(exc) from exc
        return bundle, skills, leftover

    def preview_skills(self, caller: str, data: bytes, filename: str | None,
                       template_id: str | None = None) -> dict[str, Any]:
        bundle, skills, leftover = self._read_skill_upload(data, filename)
        context = self._manage(caller, {"operation": "skill.import_preview", "bundle": bundle.digest,
                                        "template_id": template_id})
        org = context.org_id
        with self.engine.connect() as conn:
            state = self._skill_state(conn, org, template_id)
        base = state.base
        base_issues = self._base_issues(base)
        return {
            "bundle_digest": bundle.digest, "template_id": state.template_id or base.template_id,
            "template_name": base.name, "template_version": state.version,
            "skills": [self._skill_entry(item, base, base_issues) for item in skills],
            "ignored_files": leftover[:50],
            "agents": [{"agent_id": agent.member_id, "name": agent.display_name, "disabled": agent.disabled,
                        "tools": list(agent.tools)} for agent in base.agents],
        }

    def apply_skills(self, caller: str, data: bytes, filename: str | None, options: dict[str, Any],
                     idempotency_key: str) -> dict[str, Any]:
        from api.schemas.template_config import SaveTemplateConfigCommand
        from task_services.template_config import TemplateConfigServices

        bundle, skills, _ = self._read_skill_upload(data, filename)
        if options.get("expected_bundle_digest") != bundle.digest:
            raise ApiError(409, "bundle_changed", "File khác bản đã xem trước; xem trước lại.")
        template_id = options.get("template_id") or None
        choices = options.get("skills") or []
        payload = {"operation": "skill.import", "bundle": bundle.digest, "template_id": template_id,
                   "skills": choices, "expected_template_version": options.get("expected_template_version")}
        context = self._manage(caller, payload)
        org = context.org_id
        audit_digest = writes.digest_of(payload)
        replay = self._replay(org, caller, "skill.import", idempotency_key, audit_digest)
        if replay is not None:
            return replay
        imported = {item.source_id: item for item in skills}
        with self.engine.connect() as conn:
            state = self._skill_state(conn, org, template_id)
        base = state.base
        base_issues = self._base_issues(base)
        current = [skill.model_dump(mode="json") for skill in base.skills]
        ids = [skill.skill_id for skill in base.skills]
        agents = {agent.member_id: agent.model_dump(mode="json") for agent in base.agents}
        agents_changed = False
        chosen: list[tuple[str, ImportedSkill]] = []
        for choice in choices:
            if not isinstance(choice, dict):
                raise ApiError(422, "invalid_options", "Mỗi lựa chọn skill phải là object.")
            item = imported.get(str(choice.get("source_id")))
            action = choice.get("action")
            if item is None or action not in ("add", "overwrite", "rename", "skip"):
                raise ApiError(422, "invalid_options", f"Lựa chọn không hợp lệ cho skill {choice.get('source_id')!r}.")
            if action == "skip":
                continue
            if item.skill is None or item.issues:
                raise ApiError(422, "invalid_configuration", f"Skill {item.source_id} có lỗi; bỏ qua hoặc sửa file.")
            target = str(choice.get("skill_id") or "") if action == "rename" else item.skill.skill_id
            if not is_slug(target):
                raise ApiError(422, "invalid_options", f"Id skill '{target}' không hợp lệ (chữ thường, số, gạch nối).")
            exists = target in ids
            if action in ("add", "rename") and exists:
                raise Conflict(f"Skill '{target}' đã có trong Template; chọn ghi đè hoặc đổi tên.")
            if action == "overwrite" and not exists:
                raise ApiError(422, "invalid_options", f"Skill '{target}' chưa có để ghi đè; chọn thêm.")
            if any(target == other for other, _ in chosen):
                raise ApiError(422, "invalid_options", f"Hai skill cùng id '{target}'.")
            skill = item.skill.model_copy(update={"skill_id": target})
            issues = self._skill_issues(base, skill, base_issues)
            if issues:
                raise ApiError(422, "invalid_configuration", str(TemplateError(issues)))
            dumped = skill.model_dump(mode="json")
            if exists:
                current[ids.index(target)] = dumped
            else:
                current.append(dumped)
                ids.append(target)
            for agent_id in choice.get("bind_agents") or []:
                agent = agents.get(str(agent_id))
                if agent is None:
                    raise ApiError(422, "invalid_options", f"Agent '{agent_id}' không có trong Template.")
                if target not in agent.get("skills", []):
                    agent["skills"] = [*agent.get("skills", []), target]
                    agents_changed = True
            chosen.append((target, item))
        if not chosen:
            raise ApiError(422, "no_changes", "Chưa chọn skill nào để nhập.")
        store = default_blob_store()
        for _, item in chosen:
            for content in item.blobs.values():
                store.put(org, content)
        sections: dict[str, Any] = {"skills": current}
        if agents_changed:
            sections["agents"] = list(agents.values())
        names = ", ".join(target for target, _ in chosen)
        try:
            body = SaveTemplateConfigCommand.model_validate({
                "expected_template_version": options.get("expected_template_version"),
                "note": _note(options.get("note"), f"Nhập skill: {names}"),
                **({"template_id": state.template_id} if state.template_id else {}), **sections})
        except ValidationError as exc:
            raise ApiError(422, "invalid_options", str(exc)) from exc
        targets = [target for target, _ in chosen]

        def audit(conn, response: dict[str, Any]) -> None:
            for target in targets:
                writes.audit(conn, org, caller, "skill.imported", "skill", target, response["template_version"],
                             audit_digest)
            writes.remember(conn, org, caller, "skill.import", idempotency_key, audit_digest,
                            {**response, "skills": targets})

        receipt = TemplateConfigServices(self.services).save(
            caller, body, idempotency_key, unlocked_skill_files=frozenset(targets), after_write=audit)
        return {**receipt, "skills": targets}

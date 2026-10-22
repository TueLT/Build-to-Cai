"""Lưu Template vào DB: version bất biến, con trỏ hiện hành, principal và member profile.

Sau lần seed đầu, DB là nguồn sự thật (ADR 009 §2): seed lại cho org đã có Template bị từ chối
trừ khi chủ động `force_new_version`, để thay đổi từ UI không bị ghi đè âm thầm. Mỗi lần seed là
một transaction; lock theo org tránh hai lệnh seed (hoặc seed và config editor) cấp trùng version.

Seed còn đồng bộ phần runtime suy ra từ Template (Spec 009 §6):

- principal agent của version mới luôn `active`; agent bị bỏ khỏi version mới bị `disabled`;
- mỗi trigger trong `triggers.yaml` thành một routine, creator là người giám sát agent đích
  (quyết định 24/09); trigger bị bỏ thì routine bị tắt, không xóa lịch sử occurrence;
- mỗi corpus trong `corpora.yaml` thành một row `corpora` của đúng version (Spec 009 §7); corpus nguồn Drive
  (`workspace_drive`, Spec 032) có dòng `corpus_states` (`pending` tới khi nạp được — lệnh seed thử nạp ngay sau khi
  ghi version, lỗi không làm seed thất bại).

Config editor (Spec 007) sửa agent bằng `append_edited_version`: version mới, member/role giữ
nguyên như version gốc, profile agent cập nhật theo nội dung mới.

Spec 087 §2–§5: mỗi lần ghi version cũng ghi định nghĩa mà version đó dựng từ (`template_defs` của org sở hữu, bản ghi
`orgs` ghim định nghĩa + giá trị slot). Seed dùng định nghĩa đọc từ thư mục; đường sửa (config editor, Role config, tạo
agent, `template_update`…) chuyển bản dựng ngược về định nghĩa theo slot của định nghĩa đang ghim. Định nghĩa trùng digest
version mới nhất thì dùng lại version đó. Org con không sửa được định nghĩa (`TemplateManagedByParent`). Org gốc còn sở
hữu được định nghĩa nó không dùng (Template cho space, §5): `add_definition` (CLI `--definition-only`) và màn Template
(`template_id`) ghi `template_defs` mà không ghim, không dựng.

Spec 063 §3 (C1) + Spec 068 §2: mọi lần ghi version (`_insert_version`) đưa byte `scripts/`/`assets/` của skill và file thẻ
`artifacts/` vào kho blob của org (blob trước, dòng DB sau — như Spec 064) và ghi `template_blobs` để GC giữ các blob đó. Template dựng từ DB (màn Template)
không mang byte: digest phải đã có trong kho, thiếu thì từ chối (seed lại từ thư mục Template).
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import Connection, Engine, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from agents.snapshot import TemplatePin
from domain.canonical import content_digest
from knowledge.corpora import write_corpora
from knowledge.drive_corpus import CorpusSnapshotStore
from persistence.blobs import BlobStore, default_blob_store
from persistence.outbox import append_event
from persistence.schema import (
    conversations, member_profiles, orgs, principals, role_memberships, routines, template_blobs, template_current,
    template_def_blobs, template_defs, template_versions,
)
from template.definition import definition_digest, definition_from_rendered, parse_slots, render_content, unfilled_slots
from template.errors import Issue, TemplateError
from template.loader import (
    TemplateDefinition, check_template, export_definition_dir, template_content, template_from_content,
)
from template.model import Template
from template.people import MemberProfile

# routine_id của routine sinh từ trigger: tất định theo org + trigger để seed lại cập nhật đúng row.
ROUTINE_ID_PREFIX = "routine_tpl_"


class TemplateAlreadySeeded(RuntimeError):
    pass


class PrincipalConflict(RuntimeError):
    """Trong một org, một principal_id chỉ có một kind (Spec 087 §7: cùng id có thể ở nhiều org — người ở org gốc và
    space, agent cùng id ở các org dựng từ một Template)."""


class NoCurrentTemplate(LookupError):
    pass


class TemplateManagedByParent(RuntimeError):
    """Org con không sửa định nghĩa Template: định nghĩa thuộc org cha (Spec 087 §5, `409 template_managed_by_parent`)."""

    def __init__(self, org_id: str, parent_org_id: str) -> None:
        self.org_id = org_id
        self.parent_org_id = parent_org_id
        super().__init__(f"Template của org {org_id} do org {parent_org_id} quản lý")


@dataclass(frozen=True)
class SeedResult:
    org_id: str
    template_id: str
    version: int
    digest: str
    members: int


@dataclass(frozen=True)
class StoredTemplate:
    org_id: str
    version: int
    digest: str
    template: Template


def _agent_supervisors(profiles: tuple[MemberProfile, ...]) -> dict[str, str | None]:
    return {p.principal_id: p.supervisor_principal_id for p in profiles if p.kind == "agent"}


def routine_id_for(org_id: str, trigger_id: str) -> str:
    return f"{ROUTINE_ID_PREFIX}{org_id}__{trigger_id}"


def lock_org(conn: Connection, org_id: str) -> None:
    """Serialize mọi thao tác tạo version Template của một org trong transaction hiện tại."""
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"template:{org_id}"})


def store_template_blobs(template: Template, store: BlobStore | None = None) -> set[str]:
    """Spec 063 §3 / Spec 068 §2: byte file skill và file thẻ của Template vào kho blob của org; trả mọi digest version tham
    chiếu. Byte loader đã đọc được `put` (trùng nội dung thì chỉ làm mới mtime); digest không có byte phải đã nằm trong
    kho."""
    store = store or default_blob_store()
    digests = template.blob_digests()
    missing = []
    for digest in sorted(digests):
        content = template.skill_blob(digest)
        if content is not None:
            store.put(template.org_id, content)
        elif not store.touch(template.org_id, digest):
            missing.append(digest)
    if missing:
        paths = [f"skills/{skill.skill_id}/{item.path}" for skill in template.skills for item in skill.files
                 if item.sha256 in missing]
        paths += [artifact.file.path for artifact in template.artifacts if artifact.file.sha256 in missing]
        raise TemplateError([Issue(path, "", "thiếu nội dung file trong kho blob; seed lại Template từ thư mục")
                             for path in paths])
    return digests


def _pinned_definition(conn: Connection, org: dict) -> dict | None:
    if org["template_id"] is None:
        return None
    return conn.execute(select(template_defs.c.content).where(
        template_defs.c.owner_org_id == org["template_owner_org_id"], template_defs.c.template_id == org["template_id"],
        template_defs.c.version == org["template_version"])).scalar_one()


def pinned_definition(conn: Connection, org_id: str) -> tuple[dict, dict[str, str]] | None:
    """(Định nghĩa org đang ghim, giá trị slot của org); None khi org chưa có Template (Spec 090: cây file)."""
    org = conn.execute(select(orgs).where(orgs.c.org_id == org_id)).mappings().one_or_none()
    if org is None or org["template_id"] is None:
        return None
    return _pinned_definition(conn, org), dict(org["slot_values"] or {})


def record_definition(conn: Connection, template: Template, content: dict, *, created_by: str, note: str | None,
                       definition: TemplateDefinition | None, slot_values: dict[str, str] | None,
                       source: str | None = None) -> None:
    """Ghi định nghĩa mà bản dựng `content` dựng từ và cho org ghim nó (Spec 087 §2, §5); caller đã `lock_org`.

    `definition` (seed): định nghĩa đọc từ thư mục, giá trị slot là `slot_values`. Không có (đường sửa): bản dựng chuyển
    ngược về định nghĩa theo slot + giá trị slot của định nghĩa org đang ghim (cùng template_id).
    """
    org_id = template.org_id
    org = conn.execute(select(orgs).where(orgs.c.org_id == org_id).with_for_update()).mappings().one_or_none()
    if org is None:
        conn.execute(insert(orgs).values(org_id=org_id, name=template.name, created_by=created_by))
        org = {"parent_org_id": None, "template_owner_org_id": None, "template_id": None, "template_version": None,
               "slot_values": {}}
    if org["parent_org_id"] is not None:
        raise TemplateManagedByParent(org_id, org["parent_org_id"])
    if definition is not None:
        values = dict(slot_values or {})
        body = definition.content
    else:
        pinned = _pinned_definition(conn, org) if org["template_id"] == template.template_id else None
        values = dict(org["slot_values"] or {}) if pinned is not None else {}
        missing = unfilled_slots(pinned, values) if pinned is not None else []
        if missing:
            # Slot tùy chọn chưa điền không chuyển ngược được: sửa lúc này sẽ làm mất `slot:` khỏi định nghĩa.
            raise TemplateError([Issue("template.yaml", f"slots.{name}", "org chưa điền slot này; điền trước khi sửa "
                                                                          "Template") for name in missing])
        body = definition_from_rendered(content, slots=parse_slots((pinned or {}).get("slots")), slot_values=values)
    if content_digest(render_content(body, org_id, values)) != content_digest(content):
        raise TemplateError([Issue("template.yaml", "", "bản dựng không khớp định nghĩa và giá trị slot của org")])
    version, _, _ = append_definition(conn, org_id, template, body, created_by=created_by, note=note, source=source)
    pin = (org_id, template.template_id, version, values)
    if pin != (org["template_owner_org_id"], org["template_id"], org["template_version"], dict(org["slot_values"] or {})):
        conn.execute(update(orgs).where(orgs.c.org_id == org_id).values(
            template_owner_org_id=org_id, template_id=template.template_id, template_version=version,
            slot_values=values, version=orgs.c.version + 1, updated_at=func.now()))


def latest_definition(conn: Connection, owner_org_id: str, template_id: str, version: int | None = None):
    """Dòng `template_defs` (version, content, digest) ở `version`, hoặc version mới nhất; None khi không có."""
    query = select(template_defs.c.version, template_defs.c.content, template_defs.c.digest).where(
        template_defs.c.owner_org_id == owner_org_id, template_defs.c.template_id == template_id)
    query = (query.where(template_defs.c.version == version) if version is not None
             else query.order_by(template_defs.c.version.desc()).limit(1))
    return conn.execute(query).one_or_none()


def append_definition(conn: Connection, owner_org_id: str, template: Template, body: dict, *, created_by: str,
                      note: str | None, source: str | None = None) -> tuple[int, str, bool]:
    """Version định nghĩa mới của `template.template_id` (org sở hữu `owner_org_id`); cùng digest version mới nhất thì dùng
    lại version đó. Byte skill/artifact phải đã ở kho blob của org sở hữu. Trả (version, digest, có tạo mới).
    `source`: nguồn của version (Spec 162, `template_defs.source`)."""
    digest = definition_digest(body)
    latest = latest_definition(conn, owner_org_id, template.template_id)
    if latest is not None and latest.digest == digest:
        return latest.version, digest, False
    version = (latest.version if latest is not None else 0) + 1
    conn.execute(insert(template_defs).values(
        owner_org_id=owner_org_id, template_id=template.template_id, version=version, content=body, digest=digest,
        created_by=created_by, note=note, source=source))
    blob_digests = sorted(template.blob_digests())
    if blob_digests:
        conn.execute(insert(template_def_blobs), [
            {"owner_org_id": owner_org_id, "template_id": template.template_id, "version": version, "digest": item}
            for item in blob_digests])
    return version, digest, True


class TemplateInUse(RuntimeError):
    """Thêm định nghĩa không ghim (Spec 087 §5) cho đúng Template org đang dùng: phải seed lại để org dựng theo."""


@dataclass(frozen=True)
class DefinitionResult:
    org_id: str
    template_id: str
    version: int
    digest: str
    created: bool


def copy_owner_blobs(template: Template, owner_org_id: str, store: BlobStore | None = None) -> None:
    """Spec 087 §4: bản dựng của org con lấy byte skill/artifact từ kho blob của org sở hữu định nghĩa; chép sang kho của
    org con (trùng nội dung thì chỉ làm mới mtime). Dedup giữa các kho để sau."""
    store = store or default_blob_store()
    for digest in sorted(template.blob_digests()):
        if not store.touch(template.org_id, digest):
            store.put(template.org_id, store.get(owner_org_id, digest))


def _insert_version(conn: Connection, template: Template, *, created_by: str, note: str | None = None,
                    definition: TemplateDefinition | None = None,
                    slot_values: dict[str, str] | None = None, record: bool = True,
                    source: str | None = None) -> tuple[int, str]:
    """`record=False`: bản dựng của org con (Spec 087 §6) — org con không ghi định nghĩa, caller đã ghim `orgs`."""
    org_id = template.org_id
    content = template_content(template)
    digest = content_digest(content)
    if record:
        record_definition(conn, template, content, created_by=created_by, note=note, definition=definition,
                           slot_values=slot_values, source=source)
    blob_digests = store_template_blobs(template)
    version = (conn.execute(
        select(func.max(template_versions.c.version)).where(template_versions.c.org_id == org_id)
    ).scalar_one() or 0) + 1
    conn.execute(insert(template_versions).values(
        org_id=org_id, version=version, template_id=template.template_id,
        content=content, digest=digest, created_by=created_by, change_note=note,
    ))
    if blob_digests:
        conn.execute(insert(template_blobs), [{"org_id": org_id, "digest": item, "template_version": version}
                                              for item in sorted(blob_digests)])
    conn.execute(
        pg_insert(template_current).values(org_id=org_id, version=version)
        .on_conflict_do_update(index_elements=["org_id"], set_={"version": version, "updated_at": func.now()})
    )
    # Registry corpus theo version (Spec 009 §7): ingest đọc cấu hình từ đây.
    write_corpora(conn, template, version)
    # Corpus nguồn Drive (Spec 032 §1): có trạng thái `pending` tới khi nạp được (seed không cần Google kết nối sẵn).
    CorpusSnapshotStore.ensure_states(conn, template)
    return version, digest


class TemplateStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def seed(
        self,
        template: Template,
        profiles: tuple[MemberProfile, ...],
        *,
        created_by: str,
        force_new_version: bool = False,
        definition: TemplateDefinition | None = None,
        slot_values: dict[str, str] | None = None,
        in_transaction: Callable[[Connection], None] | None = None,
        source: str | None = None,
    ) -> SeedResult:
        """`template` là bản dựng cho org (Spec 087 §4). `definition` + `slot_values`: định nghĩa đọc từ thư mục và giá
        trị slot đã dựng ra `template` (CLI); không có thì định nghĩa suy từ bản dựng (không slot). `in_transaction`: ghi
        thêm trong cùng transaction sau khi đủ principal (Spec 098: liên kết Google của admin tự đăng ký). `source`:
        nguồn của định nghĩa (Spec 162, `template_defs.source`; tự đăng ký từ mục danh mục)."""
        org_id = template.org_id
        with self._engine.begin() as conn:
            lock_org(conn, org_id)
            current = conn.execute(
                select(template_current.c.version).where(template_current.c.org_id == org_id)
            ).scalar_one_or_none()
            if current is not None and not force_new_version:
                raise TemplateAlreadySeeded(
                    f"Org {org_id} đã có Template (version {current}); DB là nguồn sự thật. "
                    "Dùng --force-new-version nếu chủ động tạo version mới."
                )
            version, digest = _insert_version(conn, template, created_by=created_by, definition=definition,
                                              slot_values=slot_values, source=source)
            for profile in profiles:
                self._ensure_principal(conn, org_id, profile)
            self._write_profiles(conn, org_id, version, profiles)
            if current is not None:
                self._disable_dropped_agents(conn, org_id, current, {agent.member_id for agent in template.agents})
            self._sync_routines(conn, template, _agent_supervisors(profiles))
            if in_transaction is not None:
                in_transaction(conn)
        return SeedResult(org_id, template.template_id, version, digest, len(profiles))

    @staticmethod
    def _write_profiles(conn, org_id: str, version: int, profiles: tuple[MemberProfile, ...]) -> None:
        # Profile tham chiếu principal khác (reports_to/supervisor) nên ghi sau khi đủ principal.
        if profiles:
            conn.execute(insert(member_profiles), [
                {
                    "org_id": org_id, "template_version": version, "principal_id": p.principal_id,
                    "position": p.position, "responsibilities": p.responsibilities,
                    "reports_to_principal_id": p.reports_to_principal_id,
                    "supervisor_principal_id": p.supervisor_principal_id, "availability": p.availability,
                }
                for p in profiles
            ])
        memberships = [
            {"org_id": org_id, "template_version": version, "principal_id": p.principal_id, "role_id": role_id}
            for p in profiles for role_id in p.role_ids
        ]
        if memberships:
            conn.execute(insert(role_memberships), memberships)

    @staticmethod
    def _ensure_principal(conn, org_id: str, profile: MemberProfile) -> None:
        row = conn.execute(
            select(principals.c.kind, principals.c.display_name, principals.c.status)
            .where(principals.c.org_id == org_id, principals.c.principal_id == profile.principal_id)
        ).one_or_none()
        if row is None:
            conn.execute(insert(principals).values(
                principal_id=profile.principal_id, org_id=org_id, kind=profile.kind, display_name=profile.display_name,
            ))
            return
        if row.kind != profile.kind:
            raise PrincipalConflict(
                f"principal '{profile.principal_id}' của org {org_id} là {row.kind}; không gắn được với kind {profile.kind}"
            )
        changes = {}
        if row.display_name != profile.display_name:
            changes["display_name"] = profile.display_name
        # Agent có trong version mới thì phải chạy được; trạng thái người do quản trị danh tính quyết.
        if profile.kind == "agent" and row.status != "active":
            changes["status"] = "active"
        if changes:
            conn.execute(
                update(principals).where(principals.c.org_id == org_id, principals.c.principal_id == profile.principal_id)
                .values(**changes, version=principals.c.version + 1)
            )

    @staticmethod
    def _disable_dropped_agents(conn, org_id: str, previous_version: int, keep: set[str]) -> None:
        previous = set(conn.execute(
            select(member_profiles.c.principal_id)
            .join(principals, (principals.c.org_id == member_profiles.c.org_id)
                  & (principals.c.principal_id == member_profiles.c.principal_id))
            .where(member_profiles.c.org_id == org_id, member_profiles.c.template_version == previous_version,
                   principals.c.kind == "agent")
        ).scalars())
        dropped = sorted(previous - keep)
        if dropped:
            conn.execute(
                update(principals)
                .where(principals.c.org_id == org_id, principals.c.principal_id.in_(dropped),
                       principals.c.status == "active")
                .values(status="disabled", version=principals.c.version + 1)
            )

    @staticmethod
    def _sync_routines(conn, template: Template, supervisors: dict[str, str | None]) -> None:
        """Trigger → routine; creator là người giám sát agent đích (quyền creator kiểm lúc chạy).

        Spec 165 (RT-6): routine mới từ Template bắt đầu TẮT (người dùng xem rồi bật), và đồng bộ không bao giờ tự bật lại
        routine đã tắt. Trigger bị bỏ khỏi Template thì routine bị tắt (không xóa).
        """
        from domain.routine_schedule import Schedule

        org_id = template.org_id
        existing = {
            row["routine_id"]: row
            for row in conn.execute(
                select(routines).where(
                    routines.c.org_id == org_id,
                    routines.c.routine_id.startswith(routine_id_for(org_id, ""), autoescape=True),
                ).with_for_update()
            ).mappings().all()
        }
        now = datetime.now(UTC)

        def conversation(creator: str, agent_id: str) -> str:
            conversation_id = f"conv_{uuid4().hex}"
            conn.execute(insert(conversations).values(
                conversation_id=conversation_id, org_id=org_id, created_by=creator, target_agent_id=agent_id))
            return conversation_id

        def changed(row) -> None:
            append_event(conn, org_id=org_id, aggregate_type="routine", aggregate_id=row["routine_id"],
                         aggregate_version=row["version"], event_type="routine.changed",
                         payload={"routine_id": row["routine_id"], "version": row["version"]},
                         audience={"user_ids": [row["creator_id"]]}, correlation_id=uuid4().hex)

        for trigger in template.triggers:
            routine_id = routine_id_for(org_id, trigger.trigger_id)
            values = {"creator_id": supervisors[trigger.target], "agent_id": trigger.target,
                      "task_content": trigger.task_content, "schedule": trigger.schedule, "timezone": trigger.timezone}
            row = existing.pop(routine_id, None)
            if row is None:
                row = conn.execute(insert(routines).values(
                    routine_id=routine_id, org_id=org_id, enabled=False, next_scheduled_at=None,
                    conversation_id=conversation(values["creator_id"], trigger.target), **values,
                ).returning(routines)).mappings().one()
                changed(row)
                continue
            changes = {key: value for key, value in values.items() if row[key] != value}
            if not changes:
                continue
            if {"creator_id", "agent_id"} & changes.keys():
                # Conversation thuộc creator + agent cũ; routine đổi chủ thì mở conversation mới.
                changes["conversation_id"] = conversation(values["creator_id"], trigger.target)
            if row["enabled"] and {"schedule", "timezone"} & changes.keys():
                upcoming = Schedule.from_row({**row, **changes}).next_after(now)
                changes["next_scheduled_at"] = upcoming
                if upcoming is None:
                    changes.update(enabled=False, completed_at=now)
            row = conn.execute(update(routines).where(routines.c.routine_id == routine_id).values(
                **changes, version=row["version"] + 1, updated_at=now).returning(routines)).mappings().one()
            changed(row)
        for routine_id, row in existing.items():
            if row["enabled"]:
                row = conn.execute(update(routines).where(routines.c.routine_id == routine_id).values(
                    enabled=False, next_scheduled_at=None, version=row["version"] + 1, updated_at=now,
                ).returning(routines)).mappings().one()
                changed(row)

    @staticmethod
    def append_edited_version(conn: Connection, template: Template, *, base_version: int, created_by: str,
                              added_agents: dict[str, str] | None = None, note: str | None = None) -> TemplatePin:
        """Version mới từ config editor; caller đã `lock_org` và validate Template trong cùng transaction.

        Member và role giữ như version gốc (sửa agent không đổi người); profile agent lấy lại vị trí,
        trách nhiệm, tuyến báo cáo từ nội dung mới. Người giám sát giữ nguyên.

        `added_agents` (Spec 014, tạo agent): member_id → principal người giám sát của agent mới. Caller
        đã tạo principal agent; ở đây chỉ thêm profile theo nội dung Template mới.
        """
        org_id = template.org_id
        version, digest = _insert_version(conn, template, created_by=created_by, note=note)
        agents = {agent.member_id: agent for agent in template.agents}
        for member_id, supervisor in (added_agents or {}).items():
            agent = agents[member_id]
            conn.execute(insert(member_profiles).values(
                org_id=org_id, template_version=version, principal_id=member_id, position=agent.position,
                responsibilities=agent.responsibilities, reports_to_principal_id=agent.reports_to,
                supervisor_principal_id=supervisor, availability="available"))
        rows = conn.execute(select(member_profiles).where(
            member_profiles.c.org_id == org_id, member_profiles.c.template_version == base_version)).mappings().all()
        copied = []
        for row in rows:
            item = {key: row[key] for key in (
                "principal_id", "position", "responsibilities", "reports_to_principal_id",
                "supervisor_principal_id", "availability")}
            agent = agents.get(row["principal_id"])
            if agent is not None:
                item |= {"position": agent.position, "responsibilities": agent.responsibilities,
                         "reports_to_principal_id": agent.reports_to}
            copied.append(item | {"org_id": org_id, "template_version": version})
        if copied:
            conn.execute(insert(member_profiles), copied)
        roles = conn.execute(select(role_memberships.c.principal_id, role_memberships.c.role_id).where(
            role_memberships.c.org_id == org_id, role_memberships.c.template_version == base_version)).all()
        if roles:
            conn.execute(insert(role_memberships), [
                {"org_id": org_id, "template_version": version, "principal_id": principal_id, "role_id": role_id}
                for principal_id, role_id in roles
            ])
        for agent in template.agents:
            conn.execute(
                update(principals)
                .where(principals.c.org_id == org_id, principals.c.principal_id == agent.member_id,
                       principals.c.display_name != agent.display_name)
                .values(display_name=agent.display_name, version=principals.c.version + 1)
            )
        return TemplatePin(org_id=org_id, version=version, digest=digest)

    @classmethod
    def append_people_version(cls, conn: Connection, template: Template, profiles: tuple[MemberProfile, ...], *,
                              created_by: str, note: str | None = None) -> TemplatePin:
        """Version mới khi admin đổi người hoặc nội dung Template kèm hồ sơ người (Spec 061).

        `profiles` là hồ sơ đầy đủ của mọi member (người và agent) cho version mới, đã validate bằng `bind_people`;
        caller đã `lock_org`. Principal người được tạo/đồng bộ tên; principal agent giữ nguyên (không bật lại agent
        đã tắt). Routine sinh từ trigger được đồng bộ lại vì người giám sát có thể đổi.
        """
        org_id = template.org_id
        parent = conn.execute(select(orgs.c.parent_org_id).where(orgs.c.org_id == org_id)).scalar_one_or_none()
        if parent is not None:
            # Spec 087 §6: người của space chỉ đổi ở màn Spaces của org cha (giữ hàng rào Q2).
            raise TemplateManagedByParent(org_id, parent)
        version, digest = _insert_version(conn, template, created_by=created_by, note=note)
        for profile in profiles:
            if profile.kind == "user":
                cls._ensure_principal(conn, org_id, profile)
        cls._write_profiles(conn, org_id, version, profiles)
        for agent in template.agents:
            conn.execute(
                update(principals)
                .where(principals.c.org_id == org_id, principals.c.principal_id == agent.member_id,
                       principals.c.display_name != agent.display_name)
                .values(display_name=agent.display_name, version=principals.c.version + 1)
            )
        cls._sync_routines(conn, template, _agent_supervisors(profiles))
        return TemplatePin(org_id=org_id, version=version, digest=digest)

    @classmethod
    def sync_routines_for_version(cls, conn: Connection, template: Template, version: int) -> None:
        """Đồng bộ routine từ `triggers` của version vừa ghi bằng người giám sát lưu trong DB (Spec 061 §2)."""
        rows = conn.execute(select(member_profiles.c.principal_id, member_profiles.c.supervisor_principal_id).where(
            member_profiles.c.org_id == template.org_id, member_profiles.c.template_version == version)).all()
        agent_ids = {agent.member_id for agent in template.agents}
        cls._sync_routines(conn, template, {row.principal_id: row.supervisor_principal_id for row in rows
                                            if row.principal_id in agent_ids})

    @classmethod
    def render_org(cls, conn: Connection, org_id: str, *, created_by: str, note: str | None = None) -> TemplatePin:
        """Dựng lại Template hiện hành của org gốc từ định nghĩa nó ghim + giá trị slot (Spec 087 §4); caller đã `lock_org`.

        Cùng nội dung với version hiện hành thì không ghi gì (idempotent, so trên nội dung trước khi qua model). Khác thì
        ghi version mới như đường sửa: member và role giữ như version hiện hành. Org con (mở, nâng version) thuộc giai
        đoạn 2.
        """
        org = conn.execute(select(orgs).where(orgs.c.org_id == org_id)).mappings().one_or_none()
        current = conn.execute(
            select(template_versions.c.version, template_versions.c.digest)
            .join(template_current, (template_current.c.org_id == template_versions.c.org_id)
                  & (template_current.c.version == template_versions.c.version))
            .where(template_current.c.org_id == org_id)
        ).one_or_none()
        if org is None or org["template_id"] is None or current is None:
            raise NoCurrentTemplate(f"Org {org_id} chưa có Template")
        if org["parent_org_id"] is not None:
            raise NotImplementedError("dựng Template cho org con thuộc giai đoạn 2 (Spec 087 §13)")
        content = render_content(_pinned_definition(conn, org), org_id, dict(org["slot_values"] or {}))
        if content_digest(content) == current.digest:
            return TemplatePin(org_id=org_id, version=current.version, digest=current.digest)
        template = check_template(template_from_content(content))
        return cls.append_edited_version(conn, template, base_version=current.version, created_by=created_by, note=note)

    @classmethod
    def write_space_version(cls, conn: Connection, template: Template, profiles: tuple[MemberProfile, ...], *,
                            owner_org_id: str, previous_version: int | None, disabled_agents: set[str],
                            created_by: str, note: str | None = None) -> TemplatePin:
        """Version của org con (space, Spec 087 §6) dựng từ định nghĩa của org cha; caller đã `lock_org` org con và ghim
        định nghĩa + giá trị slot trong `orgs`.

        `profiles`: hồ sơ đầy đủ (người và agent được giám sát) của version mới, đã validate bằng `bind_people`. Agent
        trong `disabled_agents` (không ai trong space giữ `supervisor_role`) có principal `disabled`, không có hồ sơ và
        routine. Người không còn trong `profiles` bị `disabled` (lịch sử giữ nguyên).
        """
        org_id = template.org_id
        copy_owner_blobs(template, owner_org_id)
        version, digest = _insert_version(conn, template, created_by=created_by, note=note, record=False)
        for profile in profiles:
            cls._ensure_principal(conn, org_id, profile)
        agents = {agent.member_id: agent for agent in template.agents}
        for agent_id in sorted(disabled_agents):
            agent = agents[agent_id]
            profile = MemberProfile(principal_id=agent_id, kind="agent", display_name=agent.display_name, position="",
                                    responsibilities="", reports_to_principal_id=None, supervisor_principal_id=None,
                                    availability="available", role_ids=())
            cls._ensure_principal(conn, org_id, profile)
        if disabled_agents:
            conn.execute(update(principals).where(
                principals.c.org_id == org_id, principals.c.principal_id.in_(sorted(disabled_agents)),
                principals.c.status == "active").values(status="disabled", version=principals.c.version + 1))
        cls._write_profiles(conn, org_id, version, profiles)
        if previous_version is not None:
            cls._disable_dropped_agents(conn, org_id, previous_version, {p.principal_id for p in profiles
                                                                          if p.kind == "agent"})
        users = sorted(p.principal_id for p in profiles if p.kind == "user")
        conn.execute(update(principals).where(
            principals.c.org_id == org_id, principals.c.kind == "user", principals.c.principal_id.not_in(users),
            principals.c.status == "active").values(status="disabled", version=principals.c.version + 1))
        supervised = _agent_supervisors(profiles)
        cls._sync_routines(conn, template.model_copy(update={"triggers": tuple(
            trigger for trigger in template.triggers if trigger.target in supervised)}), supervised)
        return TemplatePin(org_id=org_id, version=version, digest=digest)

    def add_definition(self, template: Template, definition: TemplateDefinition, *, created_by: str,
                       note: str | None = None) -> DefinitionResult:
        """Thêm định nghĩa mà org gốc `template.org_id` sở hữu nhưng không dùng (Spec 087 §5: Template cho space): ghi
        `template_defs` (và byte vào kho blob của org), không ghim, không dựng. `template` là bản dựng thử của
        `definition` cho org (giá trị giả cho slot) để có byte skill/artifact."""
        org_id = template.org_id
        with self._engine.begin() as conn:
            lock_org(conn, org_id)
            org = conn.execute(select(orgs).where(orgs.c.org_id == org_id)).mappings().one_or_none()
            if org is None or org["template_id"] is None:
                raise NoCurrentTemplate(f"Org {org_id} chưa có Template; seed Template org dùng trước")
            if org["parent_org_id"] is not None:
                raise TemplateManagedByParent(org_id, org["parent_org_id"])
            if org["template_id"] == template.template_id:
                raise TemplateInUse(f"Org {org_id} đang dùng Template {template.template_id}; seed lại với "
                                    "--force-new-version để org dựng theo định nghĩa mới")
            store_template_blobs(template)
            version, digest, created = append_definition(conn, org_id, template, definition.content,
                                                         created_by=created_by, note=note)
        return DefinitionResult(org_id, template.template_id, version, digest, created)

    def current_definition(self, org_id: str, template_id: str | None = None) -> TemplateDefinition:
        """Định nghĩa org đang ghim (Spec 087 §11: export); `template_id` khác Template đang ghim: version mới nhất của
        định nghĩa org sở hữu."""
        with self._engine.connect() as conn:
            org = conn.execute(select(orgs).where(orgs.c.org_id == org_id)).mappings().one_or_none()
            if org is None or org["template_id"] is None:
                raise NoCurrentTemplate(f"Org {org_id} chưa có Template")
            if template_id is None or template_id == org["template_id"]:
                return TemplateDefinition(_pinned_definition(conn, org))
            row = latest_definition(conn, org_id, template_id)
            if row is None:
                raise NoCurrentTemplate(f"Org {org_id} không sở hữu Template {template_id}")
            return TemplateDefinition(row.content)

    def current(self, org_id: str) -> StoredTemplate:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(template_versions.c.version, template_versions.c.digest, template_versions.c.content)
                .join(template_current, (template_current.c.org_id == template_versions.c.org_id)
                      & (template_current.c.version == template_versions.c.version))
                .where(template_current.c.org_id == org_id)
            ).one_or_none()
        if row is None:
            raise NoCurrentTemplate(f"Org {org_id} chưa có Template")
        return StoredTemplate(org_id, row.version, row.digest, template_from_content(row.content))

    def export(self, org_id: str, directory: Path, template_id: str | None = None) -> StoredTemplate:
        """Ghi định nghĩa org đang ghim (hoặc định nghĩa `template_id` org sở hữu) ra thư mục (định dạng 3, Spec 087
        §11); byte lấy từ kho của org sở hữu."""
        stored = self.current(org_id)
        definition = self.current_definition(org_id, template_id)
        with self._engine.connect() as conn:
            owner = conn.execute(select(orgs.c.template_owner_org_id).where(orgs.c.org_id == org_id)).scalar_one()
        if definition.template_id != stored.template.template_id:
            owner = org_id
        store = default_blob_store()
        export_definition_dir(definition, directory, blob=lambda digest: store.get(owner, digest))
        return stored

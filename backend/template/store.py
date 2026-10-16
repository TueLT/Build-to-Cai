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

Spec 063 §3 (C1) + Spec 068 §2: mọi lần ghi version (`_insert_version`) đưa byte `scripts/`/`assets/` của skill và file thẻ
`artifacts/` vào kho blob của org (blob trước, dòng DB sau — như Spec 064) và ghi `template_blobs` để GC giữ các blob đó. Template dựng từ DB (màn Template)
không mang byte: digest phải đã có trong kho, thiếu thì từ chối (seed lại từ thư mục Template).
"""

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
    conversations, member_profiles, principals, role_memberships, routines, template_blobs, template_current,
    template_versions,
)
from template.errors import Issue, TemplateError
from template.loader import export_template_dir, template_content, template_from_content
from template.model import Template
from template.people import MemberProfile

# routine_id của routine sinh từ trigger: tất định theo org + trigger để seed lại cập nhật đúng row.
ROUTINE_ID_PREFIX = "routine_tpl_"


class TemplateAlreadySeeded(RuntimeError):
    pass


class PrincipalConflict(RuntimeError):
    """principal_id là danh tính toàn cục; không nhận principal của org khác hoặc khác kind."""


class NoCurrentTemplate(LookupError):
    pass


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


def _insert_version(conn: Connection, template: Template, *, created_by: str, note: str | None = None) -> tuple[int, str]:
    org_id = template.org_id
    content = template_content(template)
    digest = content_digest(content)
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
    ) -> SeedResult:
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
            version, digest = _insert_version(conn, template, created_by=created_by)
            for profile in profiles:
                self._ensure_principal(conn, org_id, profile)
            self._write_profiles(conn, org_id, version, profiles)
            if current is not None:
                self._disable_dropped_agents(conn, org_id, current, {agent.member_id for agent in template.agents})
            self._sync_routines(conn, template, _agent_supervisors(profiles))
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
            select(principals.c.org_id, principals.c.kind, principals.c.display_name, principals.c.status)
            .where(principals.c.principal_id == profile.principal_id)
        ).one_or_none()
        if row is None:
            conn.execute(insert(principals).values(
                principal_id=profile.principal_id, org_id=org_id, kind=profile.kind, display_name=profile.display_name,
            ))
            return
        if row.org_id != org_id or row.kind != profile.kind:
            raise PrincipalConflict(
                f"principal '{profile.principal_id}' đã tồn tại (org {row.org_id}, kind {row.kind}); "
                f"không gắn được vào org {org_id} với kind {profile.kind}"
            )
        changes = {}
        if row.display_name != profile.display_name:
            changes["display_name"] = profile.display_name
        # Agent có trong version mới thì phải chạy được; trạng thái người do quản trị danh tính quyết.
        if profile.kind == "agent" and row.status != "active":
            changes["status"] = "active"
        if changes:
            conn.execute(
                update(principals).where(principals.c.principal_id == profile.principal_id)
                .values(**changes, version=principals.c.version + 1)
            )

    @staticmethod
    def _disable_dropped_agents(conn, org_id: str, previous_version: int, keep: set[str]) -> None:
        previous = set(conn.execute(
            select(member_profiles.c.principal_id)
            .join(principals, principals.c.principal_id == member_profiles.c.principal_id)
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
        """Trigger → routine; creator là người giám sát agent đích (quyền creator kiểm lúc chạy)."""
        from task_services.routines import next_daily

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
                    routine_id=routine_id, org_id=org_id, enabled=True,
                    conversation_id=conversation(values["creator_id"], trigger.target),
                    next_scheduled_at=next_daily(trigger.schedule, trigger.timezone, now), **values,
                ).returning(routines)).mappings().one()
                changed(row)
                continue
            changes = {key: value for key, value in values.items() if row[key] != value}
            if not row["enabled"]:
                changes["enabled"] = True
            if not changes:
                continue
            if {"creator_id", "agent_id"} & changes.keys():
                # Conversation thuộc creator + agent cũ; routine đổi chủ thì mở conversation mới.
                changes["conversation_id"] = conversation(values["creator_id"], trigger.target)
            if {"schedule", "timezone", "enabled"} & changes.keys():
                changes["next_scheduled_at"] = next_daily(trigger.schedule, trigger.timezone, now)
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

    def export(self, org_id: str, directory: Path) -> StoredTemplate:
        stored = self.current(org_id)
        store = default_blob_store()
        export_template_dir(stored.template, directory, blob=lambda digest: store.get(org_id, digest))
        return stored

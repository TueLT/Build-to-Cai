"""Lưu Template vào DB: version bất biến, con trỏ hiện hành, principal và member profile.

Sau lần seed đầu, DB là nguồn sự thật (ADR 009 §2): seed lại cho org đã có Template bị từ chối
trừ khi chủ động `force_new_version`, để thay đổi từ UI không bị ghi đè âm thầm. Mỗi lần seed là
một transaction; lock theo org tránh hai lệnh seed cấp trùng số version.
"""

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Engine, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from domain.canonical import content_digest
from persistence.schema import member_profiles, principals, role_memberships, template_current, template_versions
from template.loader import export_template_dir, template_content, template_from_content
from template.model import Template
from template.people import MemberProfile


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
        content = template_content(template)
        digest = content_digest(content)
        with self._engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"template:{org_id}"})
            current = conn.execute(
                select(template_current.c.version).where(template_current.c.org_id == org_id)
            ).scalar_one_or_none()
            if current is not None and not force_new_version:
                raise TemplateAlreadySeeded(
                    f"Org {org_id} đã có Template (version {current}); DB là nguồn sự thật. "
                    "Dùng --force-new-version nếu chủ động tạo version mới."
                )
            version = (conn.execute(
                select(func.max(template_versions.c.version)).where(template_versions.c.org_id == org_id)
            ).scalar_one() or 0) + 1
            conn.execute(insert(template_versions).values(
                org_id=org_id, version=version, template_id=template.template_id,
                content=content, digest=digest, created_by=created_by,
            ))
            conn.execute(
                pg_insert(template_current).values(org_id=org_id, version=version)
                .on_conflict_do_update(index_elements=["org_id"], set_={"version": version, "updated_at": func.now()})
            )
            for profile in profiles:
                self._ensure_principal(conn, org_id, profile)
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
        return SeedResult(org_id, template.template_id, version, digest, len(profiles))

    @staticmethod
    def _ensure_principal(conn, org_id: str, profile: MemberProfile) -> None:
        row = conn.execute(
            select(principals.c.org_id, principals.c.kind, principals.c.display_name)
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
        if row.display_name != profile.display_name:
            conn.execute(
                update(principals).where(principals.c.principal_id == profile.principal_id)
                .values(display_name=profile.display_name, version=principals.c.version + 1)
            )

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
        export_template_dir(stored.template, directory)
        return stored

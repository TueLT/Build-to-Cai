"""Đọc Template version hiện hành cho runtime, policy và context (Spec 009 §1, §2, §4).

Quy tắc chuyển tiếp (tới Phase F): org CÓ `template_current` dùng đường Template; org chưa có
giữ nguyên đường file (configs/agents, configs/policies, agent_config_bundles).
"""

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Engine, func, select

from agents.snapshot import TemplatePin
from governance.auth.policy import PolicyDocument
from governance.auth.repository import FilePolicyRepository, PolicyNotFound
from persistence.schema import (
    agent_config_revisions, member_profiles, principals, role_memberships, template_current, template_versions,
)
from template.loader import template_from_content
from template.model import Template
from template.policy import Member, build_template_policy, source_digest
from template.runtime import TemplateAgentRegistry


def current_pin(conn, org_id: str) -> TemplatePin | None:
    """Version hiện hành + digest; None nghĩa là org legacy."""
    row = conn.execute(
        select(template_versions.c.version, template_versions.c.digest)
        .join(template_current, (template_current.c.org_id == template_versions.c.org_id)
              & (template_current.c.version == template_versions.c.version))
        .where(template_current.c.org_id == org_id)
    ).one_or_none()
    return None if row is None else TemplatePin(org_id=org_id, version=row.version, digest=row.digest)


def load_template(conn, org_id: str, version: int) -> Template:
    content = conn.execute(select(template_versions.c.content).where(
        template_versions.c.org_id == org_id, template_versions.c.version == version)).scalar_one()
    return template_from_content(content)


def load_members(conn, org_id: str, version: int) -> list[Member]:
    rows = conn.execute(
        select(member_profiles.c.principal_id, principals.c.kind, member_profiles.c.supervisor_principal_id)
        .join(principals, principals.c.principal_id == member_profiles.c.principal_id)
        .where(member_profiles.c.org_id == org_id, member_profiles.c.template_version == version)
    ).all()
    roles: dict[str, list[str]] = {}
    for principal_id, role_id in conn.execute(
        select(role_memberships.c.principal_id, role_memberships.c.role_id).where(
            role_memberships.c.org_id == org_id, role_memberships.c.template_version == version)
    ).all():
        roles.setdefault(principal_id, []).append(role_id)
    return [
        Member(row.principal_id, row.kind, tuple(sorted(roles.get(row.principal_id, ()))), row.supervisor_principal_id)
        for row in rows
    ]


def agent_revisions(conn, org_id: str) -> dict[str, int]:
    return dict(conn.execute(
        select(agent_config_revisions.c.agent_id, func.max(agent_config_revisions.c.revision))
        .where(agent_config_revisions.c.org_id == org_id).group_by(agent_config_revisions.c.agent_id)
    ).all())


def load_template_registry(engine: Engine, org_id: str, *, models_file: Path) -> TemplateAgentRegistry | None:
    """Registry từ Template version hiện hành; None khi org chưa có Template."""
    with engine.connect() as conn:
        pin = current_pin(conn, org_id)
        if pin is None:
            return None
        template = load_template(conn, org_id, pin.version)
        active = set(conn.execute(select(principals.c.principal_id).where(
            principals.c.org_id == org_id, principals.c.kind == "agent", principals.c.status == "active")).scalars())
        revisions = agent_revisions(conn, org_id)
    return TemplateAgentRegistry(template, pin, models_file, revisions=revisions, active_agent_ids=active)


@dataclass(frozen=True)
class DirectoryEntry:
    """Trường danh bạ (Spec 009 §2): ai trong org cũng đọc được; không có instructions/model/tools."""

    principal_id: str
    kind: str
    display_name: str
    position: str
    responsibilities: str
    role_ids: tuple[str, ...]
    reports_to: str | None
    availability: str


def load_directory_entries(conn, org_id: str, version: int, principal_ids: set[str]) -> dict[str, DirectoryEntry]:
    if not principal_ids:
        return {}
    rows = conn.execute(
        select(member_profiles, principals.c.kind, principals.c.display_name)
        .join(principals, principals.c.principal_id == member_profiles.c.principal_id)
        .where(member_profiles.c.org_id == org_id, member_profiles.c.template_version == version,
               member_profiles.c.principal_id.in_(sorted(principal_ids)), principals.c.org_id == org_id)
    ).all()
    roles: dict[str, list[str]] = {}
    for principal_id, role_id in conn.execute(
        select(role_memberships.c.principal_id, role_memberships.c.role_id).where(
            role_memberships.c.org_id == org_id, role_memberships.c.template_version == version,
            role_memberships.c.principal_id.in_(sorted(principal_ids)))
    ).all():
        roles.setdefault(principal_id, []).append(role_id)
    return {
        row.principal_id: DirectoryEntry(
            principal_id=row.principal_id, kind=row.kind, display_name=row.display_name,
            position=row.position, responsibilities=row.responsibilities,
            role_ids=tuple(sorted(roles.get(row.principal_id, ()))),
            reports_to=row.reports_to_principal_id, availability=row.availability,
        )
        for row in rows
    }


class TemplatePolicyRepository:
    """PolicyRepository: org Template → policy sinh từ version hiện hành + member; org khác → fallback.

    Mỗi lần gọi đọc lại version hiện hành và member (quyền đổi phải có hiệu lực ngay, run không
    pin quyền); chỉ cache Template đã parse theo (org, version) vì version bất biến.
    """

    def __init__(self, engine: Engine, fallback: FilePolicyRepository | None = None) -> None:
        self._engine = engine
        self._fallback = fallback
        self._templates: dict[tuple[str, int], Template] = {}
        self._policies: dict[str, tuple[str, PolicyDocument]] = {}

    def is_template_org(self, org_id: str) -> bool:
        with self._engine.connect() as conn:
            return current_pin(conn, org_id) is not None

    def current_policy(self, org_id: str) -> PolicyDocument:
        with self._engine.connect() as conn:
            pin = current_pin(conn, org_id)
            if pin is None:
                if self._fallback is None:
                    raise PolicyNotFound(f"không có policy cho org {org_id}")
                return self._fallback.current_policy(org_id)
            members = load_members(conn, org_id, pin.version)
            key = source_digest(pin.digest, members)
            cached = self._policies.get(org_id)
            if cached is not None and cached[0] == key:
                return cached[1]
            template = self._templates.get((org_id, pin.version))
            if template is None:
                template = load_template(conn, org_id, pin.version)
                self._templates[(org_id, pin.version)] = template
        policy = build_template_policy(template, template_digest=pin.digest, members=members)
        self._policies[org_id] = (key, policy)
        return policy

    def get_policy(self, org_id: str, policy_version: str) -> PolicyDocument | None:
        """Như FilePolicyRepository: chỉ tra được version hiện hành."""
        current = self.current_policy(org_id)
        return current if current.policy_version == policy_version else None


def policy_repository(engine: Engine, policy_dir: Path) -> TemplatePolicyRepository:
    """Repository dùng chung cho API/worker/routine theo quy tắc chuyển tiếp."""
    return TemplatePolicyRepository(engine, FilePolicyRepository(policy_dir))

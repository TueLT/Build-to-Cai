"""People file theo môi trường: gắn người vào role của Template lúc chạy (Spec 009 §2, S3, S7).

Template chỉ khai role; người (demo tổng hợp) của local nằm ở `configs/environments/local/people-green-sm.yaml`
(test: `backend/tests/fixtures/people/people.yaml`), môi trường thật dùng file ngoài git. Một file có thể chứa nhiều org; seed chỉ lấy người của org
đang seed. `principal_id` là danh tính toàn cục (bảng `principals`), nên phải duy nhất trong file.

Người giám sát agent (S3): nếu `supervisor_role` chỉ có một người thì người đó giám sát; nếu có
nhiều người thì bắt buộc khai trong `supervisors`, thiếu là lỗi.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from template.errors import Issue, TemplateError, field_path, pydantic_issues
from template.loader import read_yaml
from template.model import Slug, Template

Availability = Literal["available", "unavailable"]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Person(_Model):
    principal_id: Slug
    display_name: str
    org_id: Slug
    role_ids: tuple[Slug, ...] = ()
    reports_to: Slug | None = None
    availability: Availability = "available"
    # Mặc định lấy title/responsibilities của role đầu tiên.
    position: str | None = None
    responsibilities: str | None = None


class SupervisorAssignment(_Model):
    org_id: Slug
    agent: Slug
    principal_id: Slug


class PeopleFile(_Model):
    people: tuple[Person, ...] = ()
    supervisors: tuple[SupervisorAssignment, ...] = ()


@dataclass(frozen=True)
class MemberProfile:
    """Profile chung cho người và agent, ghi vào `member_profiles` theo version Template."""

    principal_id: str
    kind: Literal["user", "agent"]
    display_name: str
    position: str
    responsibilities: str
    reports_to_principal_id: str | None
    supervisor_principal_id: str | None
    availability: Availability
    role_ids: tuple[str, ...]


def load_people_file(path: Path) -> PeopleFile:
    label = Path(path).name
    data, issues = read_yaml(Path(path), label)
    if issues:
        raise TemplateError(issues)
    try:
        people = PeopleFile.model_validate({} if data is None else data)
    except ValidationError as exc:
        raise TemplateError(pydantic_issues(label, exc)) from None
    seen: set[str] = set()
    duplicates = []
    for i, person in enumerate(people.people):
        if person.principal_id in seen:
            duplicates.append(Issue(label, field_path(("people", i, "principal_id")), f"principal_id '{person.principal_id}' trùng"))
        seen.add(person.principal_id)
    if duplicates:
        raise TemplateError(duplicates)
    return people


def bind_people(people: PeopleFile, template: Template, *, label: str = "people.yaml") -> tuple[MemberProfile, ...]:
    """Validate người của org theo Template, trả profile cho cả người và agent."""
    org = template.org_id
    roles = {role.role_id: role for role in template.roles}
    agents = {agent.member_id: agent for agent in template.agents}
    indexed = [(i, p) for i, p in enumerate(people.people) if p.org_id == org]
    in_org = {p.principal_id: p for _, p in indexed}
    issues: list[Issue] = []

    for i, person in indexed:
        loc = ("people", i)
        if person.principal_id in agents:
            issues.append(Issue(label, field_path((*loc, "principal_id")), f"'{person.principal_id}' đã là agent member của Template"))
        for j, role_id in enumerate(person.role_ids):
            if role_id not in roles:
                issues.append(Issue(label, field_path((*loc, "role_ids", j)), f"role '{role_id}' không có trong Template {template.template_id}"))
        if person.reports_to is not None:
            if person.reports_to in agents:
                issues.append(Issue(label, field_path((*loc, "reports_to")), f"con người không báo cáo cho agent '{person.reports_to}'"))
            elif person.reports_to not in in_org:
                issues.append(Issue(label, field_path((*loc, "reports_to")), f"người '{person.reports_to}' không có trong org {org}"))

    # Vòng báo cáo giữa người.
    for i, person in indexed:
        path, node = [person.principal_id], person.reports_to
        while node in in_org and node not in path:
            path.append(node)
            node = in_org[node].reports_to
        if node == person.principal_id and person.principal_id == min(path):
            issues.append(Issue(label, field_path(("people", i, "reports_to")), f"vòng báo cáo: {' → '.join([*path, node])}"))

    explicit: dict[str, str] = {}
    for i, item in enumerate(people.supervisors):
        if item.org_id != org:
            continue
        loc = ("supervisors", i)
        agent = agents.get(item.agent)
        if agent is None:
            issues.append(Issue(label, field_path((*loc, "agent")), f"agent '{item.agent}' không có trong Template {template.template_id}"))
            continue
        if item.agent in explicit:
            issues.append(Issue(label, field_path((*loc, "agent")), f"agent '{item.agent}' đã được chỉ định người giám sát"))
            continue
        person = in_org.get(item.principal_id)
        if person is None or agent.supervisor_role not in person.role_ids:
            issues.append(Issue(label, field_path((*loc, "principal_id")),
                                f"'{item.principal_id}' không giữ role '{agent.supervisor_role}' trong org {org}"))
            continue
        explicit[item.agent] = item.principal_id

    supervisors: dict[str, str] = {}
    for agent in template.agents:
        if agent.member_id in explicit:
            supervisors[agent.member_id] = explicit[agent.member_id]
            continue
        candidates = sorted(p.principal_id for p in in_org.values() if agent.supervisor_role in p.role_ids)
        if len(candidates) == 1:
            supervisors[agent.member_id] = candidates[0]
        elif not candidates:
            issues.append(Issue(label, "supervisors", f"agent '{agent.member_id}': role '{agent.supervisor_role}' chưa có người nào trong org {org}"))
        else:
            issues.append(Issue(label, "supervisors", f"agent '{agent.member_id}': role '{agent.supervisor_role}' có {len(candidates)} người "
                                                      f"({', '.join(candidates)}); cần chỉ định rõ trong supervisors"))
    if issues:
        raise TemplateError(issues)

    profiles = []
    for _, person in indexed:
        first = roles[person.role_ids[0]] if person.role_ids else None
        profiles.append(MemberProfile(
            principal_id=person.principal_id, kind="user", display_name=person.display_name,
            position=person.position if person.position is not None else (first.title if first else ""),
            responsibilities=person.responsibilities if person.responsibilities is not None else (first.responsibilities if first else ""),
            reports_to_principal_id=person.reports_to, supervisor_principal_id=None,
            availability=person.availability, role_ids=person.role_ids,
        ))
    for agent in template.agents:
        profiles.append(MemberProfile(
            principal_id=agent.member_id, kind="agent", display_name=agent.display_name,
            position=agent.position, responsibilities=agent.responsibilities,
            reports_to_principal_id=agent.reports_to, supervisor_principal_id=supervisors[agent.member_id],
            availability="available", role_ids=(),
        ))
    return tuple(profiles)

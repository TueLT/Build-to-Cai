"""Quy tắc duyệt trên PostgreSQL (Spec 167 §1, §7): đọc quy tắc áp được cho một effect và thiết lập của tổ chức.

Quy tắc áp cho effect của một run = quy tắc của tổ chức (`owner_id` NULL) + quy tắc của requester. Tổ chức tắt
`members_can_allow` thì quy tắc Tự cho phép của thành viên bị bỏ qua (vẫn lưu); Hỏi trước của thành viên luôn áp.
"""

from sqlalchemy import or_, select

from persistence.schema import approval_rules, org_approval_settings
from template.approval_rules import Rule


def members_can_allow(conn, org_id: str) -> bool:
    value = conn.execute(select(org_approval_settings.c.members_can_allow).where(
        org_approval_settings.c.org_id == org_id)).scalar_one_or_none()
    return True if value is None else bool(value)


def rule_of(row) -> Rule:
    return Rule(rule_id=row.rule_id, behavior=row.behavior, text=row.text,
                owner="org" if row.owner_id is None else "requester", agent_id=row.agent_id, action=row.action,
                connector_id=row.connector_id)


def applicable_rules(conn, org_id: str, requester_id: str) -> tuple[Rule, ...]:
    """Quy tắc của tổ chức trước, rồi của requester; thứ tự tạo trong mỗi nhóm."""
    allowed = members_can_allow(conn, org_id)
    rows = conn.execute(select(approval_rules).where(
        approval_rules.c.org_id == org_id,
        or_(approval_rules.c.owner_id.is_(None), approval_rules.c.owner_id == requester_id),
    ).order_by(approval_rules.c.owner_id.is_not(None), approval_rules.c.created_at, approval_rules.c.rule_id)).all()
    return tuple(rule_of(row) for row in rows
                 if row.owner_id is None or allowed or row.behavior != "allow_auto")

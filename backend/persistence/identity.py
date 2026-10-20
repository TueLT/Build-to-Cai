"""ContextResolver trên PostgreSQL (Spec 005 §2).

Resolver chỉ dựng context từ record hiện hành: identity đã xác minh, run, execution scope.
Không nhận org/agent/scope do client khai. Mỗi lần dequeue/resume/đọc lại phải gọi lại resolver
vì quyền và scope có thể đã đổi.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import Connection, Engine, exists, insert, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from governance.auth.actions import Action
from governance.auth.context import ExecutionContext, ExecutionScope, ScopeEntry
from persistence.schema import (
    execution_scopes, orgs, principals, role_memberships, runs, scope_entries, template_current,
)


class UnknownPrincipal(LookupError):
    """Danh tính không có trong org hoặc đã bị disable."""


class NotOrgMember(LookupError):
    """Request chọn một org (header `X-CAI-Org`) mà người dùng không là thành viên active (Spec 087 §7)."""

    def __init__(self, verified_user_id: str, org_id: str) -> None:
        super().__init__(f"{verified_user_id} không thuộc org {org_id}")
        self.org_id = org_id


@dataclass(frozen=True)
class OrgMembership:
    org_id: str
    name: str | None
    parent_org_id: str | None
    holds_role: bool


def user_memberships(conn: Connection, principal_id: str) -> list[OrgMembership]:
    """Org người dùng là thành viên active (Spec 087 §7), org gốc trước rồi theo thời gian vào; space bị tắt bị bỏ.

    `holds_role`: người giữ ít nhất một role ở version Template hiện hành của org đó. Org gốc chỉ giữ Template và quản trị
    (Spec 087 §11, 19/10/2026): người làm việc trong space là thành viên org gốc (đăng nhập, kết nối Google) nhưng không
    giữ role ở đó."""
    holds = exists().where(
        role_memberships.c.org_id == principals.c.org_id, role_memberships.c.principal_id == principals.c.principal_id,
        role_memberships.c.template_version == template_current.c.version)
    rows = conn.execute(
        select(principals.c.org_id, orgs.c.name, orgs.c.parent_org_id, holds.label("holds_role"))
        .outerjoin(orgs, orgs.c.org_id == principals.c.org_id)
        .outerjoin(template_current, template_current.c.org_id == principals.c.org_id)
        .where(
            principals.c.principal_id == principal_id,
            principals.c.kind == "user",
            principals.c.status == "active",
            # Space bị tắt (Spec 087 §6) không chọn được; org không có dòng `orgs` vẫn dùng được.
            or_(orgs.c.status.is_(None), orgs.c.status == "active"),
        )
        .order_by(orgs.c.parent_org_id.is_not(None), principals.c.created_at, principals.c.org_id)
    ).all()
    return [OrgMembership(row.org_id, row.name, row.parent_org_id, bool(row.holds_role)) for row in rows]


def working_orgs(memberships: list[OrgMembership]) -> list[OrgMembership]:
    """Org hiện ở bộ chuyển org và org mặc định (phần tử đầu): các org người đó giữ role; không giữ role ở đâu thì mọi
    org. Người chỉ có role ở space không thấy org gốc (chỉ là nơi admin giữ Template), và vào thẳng space của mình."""
    with_role = [item for item in memberships if item.holds_role]
    return with_role or memberships


class PgContextResolver:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def resolve_scope(self, org_id: str, scope_ref: str) -> ExecutionScope | None:
        with self._engine.connect() as conn:
            scope = conn.execute(
                select(execution_scopes).where(
                    execution_scopes.c.org_id == org_id, execution_scopes.c.scope_ref == scope_ref
                )
            ).one_or_none()
            if scope is None:
                return None
            entries = conn.execute(
                select(scope_entries.c.action, scope_entries.c.resource_type, scope_entries.c.resource_id).where(
                    scope_entries.c.org_id == org_id, scope_entries.c.scope_ref == scope_ref
                )
            ).all()
        return ExecutionScope(
            scope_ref=scope.scope_ref,
            org_id=scope.org_id,
            initiator_user_id=scope.initiator_user_id,
            agent_id=scope.agent_id,
            parent_scope_ref=scope.parent_scope_ref,
            entries=frozenset(
                ScopeEntry(action=row.action, resource_type=row.resource_type, resource_id=row.resource_id)
                for row in entries
            ),
        )

    def resolve_run_context(self, org_id: str, run_id: str) -> ExecutionContext | None:
        with self._engine.connect() as conn:
            run = conn.execute(select(runs).where(runs.c.org_id == org_id, runs.c.run_id == run_id)).one_or_none()
            if run is None:
                return None
            chain = self._actor_chain(conn, org_id, run)
        return ExecutionContext(
            context_id=f"ctx_{uuid.uuid4().hex}",
            org_id=org_id,
            initiator_user_id=run.initiator_id,
            actor_agent_id=run.agent_id,
            actor_chain=chain,
            run_id=run.run_id,
            task_id=run.task_id,
            conversation_id=run.conversation_id,
            config_version=run.config_version,
            execution_scope_ref=run.execution_scope_ref,
        )

    def resolve_viewer_context(self, org_id: str, verified_user_id: str) -> ExecutionContext | None:
        """Human đọc resource: không giả run/task/scope (Spec 005 §2)."""
        with self._engine.connect() as conn:
            row = conn.execute(
                select(principals.c.principal_id).where(
                    principals.c.org_id == org_id,
                    principals.c.principal_id == verified_user_id,
                    principals.c.kind == "user",
                    principals.c.status == "active",
                )
            ).one_or_none()
        if row is None:
            return None
        return ExecutionContext(
            context_id=f"ctx_{uuid.uuid4().hex}", org_id=org_id, initiator_user_id=verified_user_id
        )

    def org_of_user(self, verified_user_id: str, requested_org: str | None = None) -> str:
        """Org của request lấy từ record principal (Spec 087 §7): người có thể là thành viên nhiều org (org gốc và space).

        `requested_org` (header `X-CAI-Org`) chỉ chọn trong các org người đó là thành viên active, không cấp gì thêm;
        org khác → `NotOrgMember`. Không chọn → org đầu tiên người đó giữ role (org gốc trước; chỉ có role ở space thì
        space, `working_orgs`)."""
        with self._engine.connect() as conn:
            memberships = user_memberships(conn, verified_user_id)
        if not memberships:
            raise UnknownPrincipal(verified_user_id)
        if requested_org is None:
            return working_orgs(memberships)[0].org_id
        if requested_org not in {item.org_id for item in memberships}:
            raise NotOrgMember(verified_user_id, requested_org)
        return requested_org

    @staticmethod
    def _actor_chain(conn, org_id: str, run) -> tuple[str, ...]:
        """Chuỗi agent từ run gốc tới run hiện tại; dùng cho điều kiện 'chỉ qua coordinator'."""
        chain: list[str] = []
        current = run
        seen: set[str] = set()
        while current is not None and current.run_id not in seen:
            seen.add(current.run_id)
            chain.append(current.agent_id)
            if current.parent_run_id is None:
                break
            current = conn.execute(
                select(runs).where(runs.c.org_id == org_id, runs.c.run_id == current.parent_run_id)
            ).one_or_none()
        return tuple(reversed(chain))


class PgIdentityStore:
    """Ghi principal và execution scope; dùng cho setup demo và worker tạo scope cho child run."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def ensure_principal(
        self, *, org_id: str, principal_id: str, kind: str, display_name: str, external_ref: str | None = None
    ) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                pg_insert(principals)
                .values(
                    principal_id=principal_id,
                    org_id=org_id,
                    kind=kind,
                    display_name=display_name,
                    external_ref=external_ref,
                )
                .on_conflict_do_nothing(index_elements=["org_id", "principal_id"])
            )

    def create_scope(
        self,
        *,
        org_id: str,
        initiator_user_id: str,
        entries: Iterable[tuple[Action | str, str, str]],
        agent_id: str | None = None,
        parent_scope_ref: str | None = None,
        scope_ref: str | None = None,
    ) -> str:
        scope_ref = scope_ref or f"scope_{uuid.uuid4().hex}"
        rows = [
            {
                "scope_ref": scope_ref,
                "org_id": org_id,
                "action": str(action),
                "resource_type": resource_type,
                "resource_id": resource_id,
            }
            for action, resource_type, resource_id in entries
        ]
        with self._engine.begin() as conn:
            conn.execute(
                insert(execution_scopes).values(
                    scope_ref=scope_ref,
                    org_id=org_id,
                    initiator_user_id=initiator_user_id,
                    agent_id=agent_id,
                    parent_scope_ref=parent_scope_ref,
                )
            )
            if rows:
                conn.execute(insert(scope_entries), rows)
        return scope_ref


class ScopeGuard:
    """Kiểm một (action, resource) có nằm trong execution scope của run hay không.

    Dùng cho adapter tool: scope đã là giao quyền requester ∩ agent, nên adapter không cần
    dựng lại context. Đây là kiểm tra tối thiểu ở tầng tool, không thay enforcement của evaluator.
    """

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def permits(self, scope_ref: str, action: str, resource_type: str, resource_id: str) -> bool:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(scope_entries.c.scope_ref).where(
                    scope_entries.c.scope_ref == scope_ref,
                    scope_entries.c.action == action,
                    scope_entries.c.resource_type == resource_type,
                    scope_entries.c.resource_id == resource_id,
                )
            ).first()
        return row is not None

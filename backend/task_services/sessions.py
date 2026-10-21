"""Phiên đăng nhập của chính người gọi (Spec 112 §3, hợp đồng Spec 140 §9): liệt kê, đăng xuất một phiên, đăng xuất mọi
phiên khác.

Chỉ phiên của chính mình: đọc qua `identity.read`, thu hồi qua `identity.link` trên principal của caller (owner rule S2,
như `/auth/me` và đăng xuất). Phiên nằm ở org gốc của người đó (nơi ghi tài khoản Google, Spec 087 §7), nên tra theo org
gốc của org đang chọn. Phiên của người khác, đã thu hồi hay hết hạn đều là `session_not_found` (không dò được ID).
Người mẫu (dev identity) không có dòng phiên.
"""

from datetime import timedelta
from typing import Any

from sqlalchemy import func, select, update

from domain.canonical import content_digest
from governance.auth.actions import Action, ResourceType
from persistence.audit import append_audit
from persistence.orgs import root_org
from persistence.schema import user_sessions
from runtime_config import session_idle_seconds
from task_services.platform import NotFound, PlatformServices


class NoCurrentSession(Exception):
    """Đăng xuất mọi phiên khác khi request không đi bằng phiên đăng nhập (người mẫu)."""


def _live(idle_seconds: int):
    """Điều kiện phiên còn hiệu lực: chưa thu hồi, chưa hết hạn tuyệt đối, chưa quá hạn không dùng."""
    return (user_sessions.c.revoked_at.is_(None), user_sessions.c.expires_at > func.now(),
            user_sessions.c.last_seen_at > func.now() - timedelta(seconds=idle_seconds))


class SessionServices:
    def __init__(self, services: PlatformServices) -> None:
        self.services = services
        self.engine = services.engine

    def _self(self, caller: str, action: Action, digest: str | None = None):
        context = self.services.viewer(caller)
        self.services.authorize(context, action, ResourceType.IDENTITY, context.initiator_user_id,
                                payload_digest=digest)
        return context

    def listing(self, caller: str, current_session_id: str | None) -> dict[str, Any]:
        context = self._self(caller, Action.IDENTITY_READ)
        idle = session_idle_seconds()
        with self.engine.connect() as conn:
            org = root_org(conn, context.org_id)
            rows = conn.execute(
                select(user_sessions.c.session_id, user_sessions.c.auth_method, user_sessions.c.created_at,
                       user_sessions.c.last_seen_at, user_sessions.c.expires_at, user_sessions.c.user_agent,
                       user_sessions.c.ip_hint)
                .where(user_sessions.c.org_id == org, user_sessions.c.principal_id == context.initiator_user_id,
                       *_live(idle))
                .order_by(user_sessions.c.last_seen_at.desc(), user_sessions.c.session_id)
            ).mappings().all()
        return {"items": [{**row, "current": row["session_id"] == current_session_id} for row in rows],
                "idle_timeout_seconds": idle}

    def revoke(self, caller: str, session_id: str, current_session_id: str | None) -> bool:
        """Thu hồi một phiên của chính mình; True = đó là phiên hiện tại (route xóa cookie)."""
        digest = content_digest({"operation": "auth.session_revoke", "session_id": session_id, "requester": caller})
        context = self._self(caller, Action.IDENTITY_LINK, digest)
        current = session_id == current_session_id
        with self.engine.begin() as conn:
            org = root_org(conn, context.org_id)
            revoked = conn.execute(
                update(user_sessions)
                .where(user_sessions.c.session_id == session_id, user_sessions.c.org_id == org,
                       user_sessions.c.principal_id == context.initiator_user_id, *_live(session_idle_seconds()))
                .values(revoked_at=func.now())
            ).rowcount
            if not revoked:
                raise NotFound(f"session:{session_id}")
            append_audit(conn, org_id=org, actor_id=context.initiator_user_id, event="auth.session_revoked",
                         resource_type="session", resource_id=session_id, decision="allow",
                         reason_code="current" if current else "self", payload_digest=digest)
        return current

    def revoke_others(self, caller: str, current_session_id: str | None) -> int:
        digest = content_digest({"operation": "auth.sessions_revoke_others", "keep": current_session_id,
                                 "requester": caller})
        # Kiểm quyền trước (org được chọn phải là của chính người gọi), rồi mới xét có phiên hiện tại hay không.
        context = self._self(caller, Action.IDENTITY_LINK, digest)
        if current_session_id is None:
            raise NoCurrentSession()
        with self.engine.begin() as conn:
            org = root_org(conn, context.org_id)
            revoked = conn.execute(
                update(user_sessions)
                .where(user_sessions.c.org_id == org, user_sessions.c.principal_id == context.initiator_user_id,
                       user_sessions.c.session_id != current_session_id, *_live(session_idle_seconds()))
                .values(revoked_at=func.now())
            ).rowcount
            append_audit(conn, org_id=org, actor_id=context.initiator_user_id, event="auth.sessions_revoked_others",
                         resource_type="session", resource_id=current_session_id, decision="allow",
                         reason_code=str(revoked), payload_digest=digest)
        return revoked

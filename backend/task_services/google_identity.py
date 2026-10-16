"""Liên kết tài khoản Google ↔ người trong org (Spec 057 §2, Q2, Q3, Q10).

- Quyền: `role.manage` trên `org:<org_id>` (người quản lý role/người của org; không thêm action mới), qua
  `PlatformServices.authorize` có audit, bind digest (email, người). Chạy ở mọi môi trường (production chỉ có đăng nhập
  Google nên admin phải nhập được email).
- Chỉ người (principal `user` active) của chính org; agent/người lạ → 404. Chỉ ở org gốc: trong space → 409
  `template_managed_by_parent` (Spec 087 §7, email Google ghi ở org gốc).
- **Đặt email** (`PUT`): lowercase; email đang thuộc người khác (unique toàn cục) → 409 `google_email_taken`. Đổi email →
  bỏ `sub` đã lưu và thu hồi phiên Google đang mở của người đó (tài khoản cũ không còn khớp). Cùng email → không đổi gì.
  Audit `identity.google_linked`.
- **Gỡ** (`DELETE`): xóa liên kết và thu hồi mọi phiên Google đang mở của người đó; chưa có liên kết → không đổi gì.
  Audit `identity.google_unlinked`.
- Không ghi email thật vào repo: email do admin nhập lúc chạy (DB).

Header `Idempotency-Key` bắt buộc như mọi mutation nhưng không cần sổ khóa: đặt/gỡ theo giá trị là idempotent.
"""

from typing import Any

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError

from api.errors import ApiError
from domain.canonical import content_digest
from governance.auth.actions import Action, ResourceType
from persistence.audit import append_audit
from persistence.google_identities import normalize_email, revoke_sessions
from persistence.schema import google_identities, orgs, principals
from task_services.members import MemberServices
from task_services.platform import NotFound, PlatformServices
from template.store import TemplateManagedByParent


def email_taken() -> ApiError:
    return ApiError(409, "google_email_taken", "Email Google này đã được gán cho một người khác.")


class GoogleIdentityServices:
    def __init__(self, services: PlatformServices) -> None:
        self.services = services
        self.engine = services.engine

    def _manage(self, caller: str, operation: str, member_id: str, email: str | None = None):
        context = self.services.viewer(caller)
        digest = content_digest({"operation": operation, "member_id": member_id, "email": email})
        self.services.authorize(context, Action.ROLE_MANAGE, ResourceType.ROLE, context.org_id, payload_digest=digest)
        with self.engine.connect() as conn:
            parent = conn.execute(select(orgs.c.parent_org_id).where(orgs.c.org_id == context.org_id)).scalar_one_or_none()
        if parent is not None:
            # Spec 087 §7: email Google chỉ ghi ở org gốc (một người một dòng cho mọi space).
            raise TemplateManagedByParent(context.org_id, parent)
        return context, digest

    @staticmethod
    def _require_person(conn, org_id: str, member_id: str) -> None:
        found = conn.execute(select(principals.c.principal_id).where(
            principals.c.org_id == org_id, principals.c.principal_id == member_id, principals.c.kind == "user",
            principals.c.status == "active")).scalar_one_or_none()
        if found is None:
            raise NotFound(member_id)

    def link(self, caller: str, member_id: str, email: str) -> dict[str, Any]:
        address = normalize_email(email)
        context, digest = self._manage(caller, "identity.google_link", member_id, address)
        org = context.org_id
        try:
            with self.engine.begin() as conn:
                self._require_person(conn, org, member_id)
                current = conn.execute(select(google_identities).where(
                    google_identities.c.org_id == org, google_identities.c.principal_id == member_id)
                    .with_for_update()).one_or_none()
                if current is not None and current.email == address:
                    return MemberServices(self.services).get(caller, member_id)
                owner = conn.execute(select(google_identities.c.principal_id).where(
                    google_identities.c.email == address)).scalar_one_or_none()
                if owner is not None:
                    raise email_taken()
                if current is None:
                    conn.execute(insert(google_identities).values(
                        org_id=org, principal_id=member_id, email=address, updated_by=caller))
                    reason = "email_set"
                else:
                    conn.execute(update(google_identities).where(
                        google_identities.c.org_id == org, google_identities.c.principal_id == member_id)
                        .values(email=address, sub=None, version=current.version + 1, linked_at=func.now(),
                                updated_at=func.now(), updated_by=caller))
                    revoke_sessions(conn, org, member_id)
                    reason = "email_changed"
                append_audit(conn, org_id=org, actor_id=caller, event="identity.google_linked",
                             resource_type="identity", resource_id=member_id, decision="allow", reason_code=reason,
                             payload_digest=digest)
        except IntegrityError:
            # Hai admin gán cùng email song song: unique toàn cục chặn ở DB.
            raise email_taken() from None
        return MemberServices(self.services).get(caller, member_id)

    def unlink(self, caller: str, member_id: str) -> dict[str, Any]:
        context, digest = self._manage(caller, "identity.google_unlink", member_id)
        org = context.org_id
        with self.engine.begin() as conn:
            self._require_person(conn, org, member_id)
            removed = conn.execute(delete(google_identities).where(
                google_identities.c.org_id == org, google_identities.c.principal_id == member_id)).rowcount
            if removed:
                revoked = revoke_sessions(conn, org, member_id)
                append_audit(conn, org_id=org, actor_id=caller, event="identity.google_unlinked",
                             resource_type="identity", resource_id=member_id, decision="allow",
                             reason_code=f"sessions_revoked_{revoked}", payload_digest=digest)
        return MemberServices(self.services).get(caller, member_id)

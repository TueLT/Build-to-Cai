"""Tài khoản Google của người trong org và phiên đăng nhập (Spec 057 §1, §2): đọc/ghi bảng `google_identities`,
`user_sessions`. Hàm thuần SQL trên connection của caller (caller lo authorize + audit).

- Email lưu lowercase; so khớp không phân biệt hoa thường. `sub` NULL tới lần đăng nhập đầu.
- "Mời được" (Q12) = người active của org có email Google đã nhập (`google_identities`), dù đã đăng nhập lần nào chưa:
  Google gửi lời mời theo email.
- Spec 087 §7: email Google chỉ ghi ở org gốc; space đọc email của người mình qua org gốc.
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime

from sqlalchemy import Connection, func, select, update

from persistence.orgs import root_org
from persistence.schema import google_identities, principals, user_sessions
from runtime_config import public_preview_demo_enabled


@dataclass(frozen=True)
class GoogleIdentity:
    org_id: str
    principal_id: str
    email: str
    sub: str | None
    linked_at: datetime
    version: int

    @property
    def linked(self) -> bool:
        """Đã đăng nhập bằng Google ít nhất một lần (đã lưu `sub`)."""
        return self.sub is not None


@dataclass(frozen=True)
class Invitee:
    """Người của org mời họp được: principal active có email Google đã nhập."""

    principal_id: str
    display_name: str
    email: str


def normalize_email(value: str) -> str:
    return value.strip().lower()


def _identity(row) -> GoogleIdentity:
    return GoogleIdentity(org_id=row.org_id, principal_id=row.principal_id, email=row.email, sub=row.sub,
                          linked_at=row.linked_at, version=row.version)


def _demo_address(principal_id: str) -> str:
    return f"{principal_id}@demo.example.test"


def identities_of(conn: Connection, org_id: str, principal_ids: Iterable[str] | None = None) -> dict[str, GoogleIdentity]:
    """Tài khoản Google theo principal của org (None = mọi người); space đọc ở org gốc."""
    query = select(google_identities).where(google_identities.c.org_id == root_org(conn, org_id))
    if principal_ids is not None:
        query = query.where(google_identities.c.principal_id.in_(list(principal_ids)))
    identities = {row.principal_id: _identity(row) for row in conn.execute(query)}
    if public_preview_demo_enabled():
        return {person: replace(identity, email=_demo_address(person), sub=None) for person, identity in identities.items()}
    return identities


def invitees(conn: Connection, org_id: str) -> dict[str, Invitee]:
    """email (lowercase) → người active của org có email Google đã nhập (Q12); email của space nằm ở org gốc."""
    rows = conn.execute(
        select(google_identities.c.principal_id, google_identities.c.email, principals.c.display_name)
        .join(principals, (principals.c.org_id == org_id)
              & (principals.c.principal_id == google_identities.c.principal_id))
        .where(google_identities.c.org_id == root_org(conn, org_id), principals.c.status == "active",
               principals.c.kind == "user")
    ).all()
    demo = public_preview_demo_enabled()
    invitees = (Invitee(principal_id=row.principal_id, display_name=row.display_name,
                        email=_demo_address(row.principal_id) if demo else row.email) for row in rows)
    return {invitee.email: invitee for invitee in invitees}


def by_sub(conn: Connection, sub: str) -> GoogleIdentity | None:
    row = conn.execute(select(google_identities).where(google_identities.c.sub == sub)).one_or_none()
    return _identity(row) if row is not None else None


def by_email(conn: Connection, email: str) -> GoogleIdentity | None:
    row = conn.execute(select(google_identities)
                       .where(google_identities.c.email == normalize_email(email))).one_or_none()
    return _identity(row) if row is not None else None


def store_sub(conn: Connection, identity: GoogleIdentity, sub: str) -> bool:
    """Lưu `sub` ở lần đăng nhập đầu (chỉ khi dòng chưa có `sub` và email chưa đổi); False = dòng đã đổi song song."""
    result = conn.execute(
        update(google_identities)
        .where(google_identities.c.org_id == identity.org_id,
               google_identities.c.principal_id == identity.principal_id,
               google_identities.c.version == identity.version, google_identities.c.sub.is_(None))
        .values(sub=sub, version=identity.version + 1, updated_at=func.now()))
    return result.rowcount == 1


def revoke_sessions(conn: Connection, org_id: str, principal_id: str) -> int:
    """Thu hồi mọi phiên đang mở của một người (gỡ liên kết Google); trả số phiên bị thu hồi."""
    result = conn.execute(
        update(user_sessions)
        .where(user_sessions.c.org_id == org_id, user_sessions.c.principal_id == principal_id,
               user_sessions.c.revoked_at.is_(None))
        .values(revoked_at=func.now()))
    return result.rowcount or 0

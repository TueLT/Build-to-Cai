"""Liên kết định danh ngoài của principal và code liên kết một lần (ADR 012, Spec 024).

- Binding `(channel, external_id)` ↔ `(org_id, principal_id)`: unique toàn cục theo cặp — một tài
  khoản Telegram chỉ liên kết được một account = một org (D9); mỗi principal giữ một binding mỗi
  kênh, liên kết mới thay thế binding cũ của chính mình.
- Code liên kết: chỉ lưu SHA-256 hash của code chuẩn hóa (uppercase, bỏ khoảng trắng và gạch);
  TTL ngắn; tiêu thụ và ghi binding trong **cùng một transaction** (`redeem_link_code`) nên code
  chỉ bị tiêu thụ khi liên kết thực sự thành công — xung đột khiến code còn dùng lại được.

Không lưu token hay nội dung tin nhắn; bot token nằm ở env của gateway process.
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Engine, delete, func, select, update
from sqlalchemy.exc import IntegrityError

from persistence.schema import channel_identities, identity_link_codes

# Bảng chữ không ký tự dễ lẫn (0/O, 1/I/L); 8 ký tự chia hai nhóm cho dễ đọc lại từ Telegram.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8


class IdentityTaken(Exception):
    """`external_id` đã được liên kết với một principal khác trong cùng kênh."""


def normalize_code(raw: str) -> str:
    """Chuẩn hóa code người dùng gõ lại từ Telegram: uppercase, bỏ khoảng trắng và gạch."""
    return raw.strip().upper().replace(" ", "").replace("-", "")


def code_digest(raw: str) -> str:
    return hashlib.sha256(normalize_code(raw).encode("utf-8")).hexdigest()


def _new_code() -> str:
    body = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
    return f"{body[:4]}-{body[4:]}"


class PgChannelIdentityStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    # --- Code liên kết một lần ---

    def create_link_code(self, *, org_id: str, principal_id: str, ttl_seconds: int) -> tuple[str, datetime]:
        """Tạo code mới cho principal; dọn code cũ hạn lẫn theo cách rẻ nhất (DELETE theo mốc)."""
        code = _new_code()
        expires_at = datetime.now(UTC) + timedelta(seconds=ttl_seconds)
        with self._engine.begin() as conn:
            conn.execute(
                delete(identity_link_codes).where(
                    identity_link_codes.c.principal_id == principal_id,
                    identity_link_codes.c.org_id == org_id,
                )
            )
            conn.execute(delete(identity_link_codes).where(identity_link_codes.c.expires_at < func.now()))
            conn.execute(identity_link_codes.insert().values(
                code_hash=code_digest(code), org_id=org_id, principal_id=principal_id, expires_at=expires_at,
            ))
        return code, expires_at

    def peek_link_code(self, *, code: str) -> tuple[str, str] | None:
        """Tra chủ code còn hạn và chưa dùng, KHÔNG tiêu thụ — để authorize dưới context chủ code
        trước khi ghi binding; việc tiêu thụ xảy ra trong `redeem_link_code`."""
        with self._engine.connect() as conn:
            row = conn.execute(
                select(identity_link_codes.c.org_id, identity_link_codes.c.principal_id).where(
                    identity_link_codes.c.code_hash == code_digest(code),
                    identity_link_codes.c.consumed_at.is_(None),
                    identity_link_codes.c.expires_at > func.now(),
                )
            ).first()
        return None if row is None else (row.org_id, row.principal_id)

    def redeem_link_code(self, *, code: str, channel: str, external_id: str,
                         display_name: str) -> tuple[str, str] | None:
        """Tiêu thụ code và ghi binding trong CÙNG transaction.

        Trả (org_id, principal_id) của chủ code; None nếu code đã bị tiêu thụ/hết hạn (kể cả ở
        lần xác nhận song song). `external_id` đang thuộc principal khác → `IdentityTaken` làm
        rollback toàn bộ — code KHÔNG bị tiêu thụ, dùng lại được sau khi gỡ liên kết cũ."""
        try:
            with self._engine.begin() as conn:
                row = conn.execute(
                    update(identity_link_codes)
                    .where(
                        identity_link_codes.c.code_hash == code_digest(code),
                        identity_link_codes.c.consumed_at.is_(None),
                        identity_link_codes.c.expires_at > func.now(),
                    )
                    .values(consumed_at=func.now())
                    .returning(identity_link_codes.c.org_id, identity_link_codes.c.principal_id)
                ).first()
                if row is None:
                    return None
                taken = conn.execute(
                    select(channel_identities.c.principal_id).where(
                        channel_identities.c.channel == channel,
                        channel_identities.c.external_id == external_id,
                    )
                ).first()
                if taken is not None and taken.principal_id != row.principal_id:
                    raise IdentityTaken(external_id)
                conn.execute(delete(channel_identities).where(
                    channel_identities.c.channel == channel,
                    channel_identities.c.org_id == row.org_id,
                    channel_identities.c.principal_id == row.principal_id,
                ))
                conn.execute(channel_identities.insert().values(
                    channel=channel, external_id=external_id, org_id=row.org_id,
                    principal_id=row.principal_id, display_name=display_name,
                ))
                return row.org_id, row.principal_id
        except IntegrityError:
            # Hai confirm đua nhau cùng external_id: ràng buộc unique chặn, rollback giữ code.
            raise IdentityTaken(external_id) from None

    # --- Binding ---

    def unbind(self, *, channel: str, org_id: str, principal_id: str) -> bool:
        with self._engine.begin() as conn:
            result = conn.execute(delete(channel_identities).where(
                channel_identities.c.channel == channel,
                channel_identities.c.org_id == org_id,
                channel_identities.c.principal_id == principal_id,
            ))
        return result.rowcount > 0

    def bindings_of_principal(self, *, org_id: str, principal_id: str) -> list[Any]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(channel_identities).where(
                    channel_identities.c.org_id == org_id,
                    channel_identities.c.principal_id == principal_id,
                ).order_by(channel_identities.c.channel)
            ).all()
        return list(rows)

    def resolve(self, *, channel: str, external_id: str, org_id: str) -> Any:
        """Binding trong phạm vi một org; gateway chỉ tra trong org của mình (ADR 012 D4)."""
        with self._engine.connect() as conn:
            return conn.execute(
                select(channel_identities).where(
                    channel_identities.c.channel == channel,
                    channel_identities.c.external_id == external_id,
                    channel_identities.c.org_id == org_id,
                )
            ).one_or_none()

    def resolve_global(self, *, channel: str, external_id: str) -> Any:
        """Binding bất kể org — chỉ dùng để GỠ liên kết: sở hữu tài khoản kênh là bằng chứng kiểm
        soát tài khoản platform đang giữ binding, bất kể binding thuộc org nào (Spec 024)."""
        with self._engine.connect() as conn:
            return conn.execute(
                select(channel_identities).where(
                    channel_identities.c.channel == channel,
                    channel_identities.c.external_id == external_id,
                )
            ).one_or_none()

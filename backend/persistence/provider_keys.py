"""Khóa API riêng của org (BYOK, Spec 121 §2–§4): đọc/ghi `org_provider_keys`, giải mã cho worker.

Khóa thuộc org gốc; space dùng khóa của org gốc (`root_org`). Bản rõ chỉ xuất hiện trong bộ nhớ của API lúc lưu (để kiểm
với provider) và của worker lúc gọi model; không bao giờ ghi log, trả API hay lưu ở đâu khác.
"""

import hashlib
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Connection, Engine

from governance.crypto import CryptoError, CryptoUnavailable, Envelope, Sealed
from persistence.orgs import root_org
from persistence.schema import org_provider_keys

logger = logging.getLogger(__name__)

BYOK_PROVIDERS = ("openai", "anthropic")
CACHE_SECONDS = 60.0


def key_purpose(provider: str) -> str:
    return f"provider-key:{provider}"


def key_fingerprint(api_key: str) -> str:
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:12]


@dataclass(frozen=True)
class StoredKey:
    provider: str
    last4: str
    fingerprint: str
    status: str
    validated_at: datetime
    last_error: str | None
    updated_by: str
    updated_at: datetime


@dataclass(frozen=True)
class Credential:
    """Khóa đã giải mã của một org cho một provider. `credential_id` (có vân tay: thay khóa = mạch mới) là id của circuit
    breaker; `limiter_key` (không có vân tay, vì bảng bucket không lưu gì suy ra từ khóa) là id của bucket TPM."""

    provider: str
    credential_id: str
    fingerprint: str
    limiter_key: str
    api_key: str = field(repr=False)


def _stored(row) -> StoredKey:
    return StoredKey(provider=row.provider, last4=row.key_last4, fingerprint=row.key_fingerprint, status=row.status,
                     validated_at=row.validated_at, last_error=row.last_error, updated_by=row.updated_by,
                     updated_at=row.updated_at)


def list_keys(conn: Connection, org_id: str) -> dict[str, StoredKey]:
    rows = conn.execute(select(org_provider_keys).where(org_provider_keys.c.org_id == org_id)).all()
    return {row.provider: _stored(row) for row in rows}


def save_key(conn: Connection, org_id: str, provider: str, api_key: str, *, envelope: Envelope, actor: str,
             validated_at: datetime) -> StoredKey:
    sealed = envelope.seal(api_key.encode("utf-8"), org_id=org_id, purpose=key_purpose(provider))
    values = dict(ciphertext=sealed.ciphertext, wrapped_key=sealed.wrapped_key, kms_key_id=sealed.key_id,
                  key_last4=api_key[-4:], key_fingerprint=key_fingerprint(api_key), status="active",
                  validated_at=validated_at, last_error=None, updated_by=actor, updated_at=validated_at)
    row = conn.execute(insert(org_provider_keys).values(org_id=org_id, provider=provider, **values)
                       .on_conflict_do_update(index_elements=[org_provider_keys.c.org_id, org_provider_keys.c.provider],
                                              set_=values).returning(org_provider_keys)).one()
    return _stored(row)


def delete_key(conn: Connection, org_id: str, provider: str) -> bool:
    return conn.execute(delete(org_provider_keys).where(org_provider_keys.c.org_id == org_id,
                                                        org_provider_keys.c.provider == provider)).rowcount > 0


def mark_invalid(conn: Connection, org_id: str, provider: str, fingerprint: str, reason: str) -> bool:
    """Chỉ đổi dòng còn đúng khóa đó (admin vừa thay khóa mới thì giữ nguyên)."""
    return conn.execute(update(org_provider_keys).where(
        org_provider_keys.c.org_id == org_id, org_provider_keys.c.provider == provider,
        org_provider_keys.c.key_fingerprint == fingerprint, org_provider_keys.c.status == "active",
    ).values(status="invalid", last_error=reason[:200])).rowcount > 0


class ProviderKeyring:
    """Worker: khóa của org gốc theo provider, giải mã và cache ngắn (thay/gỡ khóa có hiệu lực sau tối đa `ttl` giây).

    `credentials(org_id)` trả provider → `Credential`, hoặc `None` khi org đã đặt khóa cho provider đó nhưng khóa không
    dùng được (trạng thái `invalid`, không giải mã được, deployment chưa có khóa chủ): provider đó không khả dụng cho org,
    worker không dùng khóa deployment thay (fail closed, chi phí không đổ sang platform). Provider vắng mặt = org chưa đặt
    khóa, dùng khóa deployment như thường."""

    def __init__(self, engine: Engine, envelope: Callable[[], Envelope], *, ttl: float = CACHE_SECONDS,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._engine = engine
        self._envelope_factory = envelope
        self._envelope: Envelope | None = None
        self._ttl = ttl
        self._clock = clock
        self._cache: dict[str, tuple[float, str, dict[str, Credential | None]]] = {}
        self._lock = threading.Lock()

    def _open(self, root: str, row) -> Credential | None:
        if row.status != "active":
            return None
        try:
            if self._envelope is None:
                self._envelope = self._envelope_factory()
            plain = self._envelope.open(Sealed(row.ciphertext, row.wrapped_key, row.kms_key_id), org_id=root,
                                        purpose=key_purpose(row.provider))
        except (CryptoUnavailable, CryptoError) as exc:
            logger.error("org %s: không giải mã được khóa %s (%s); provider tắt cho org", root, row.provider,
                         type(exc).__name__)
            return None
        return Credential(provider=row.provider, credential_id=f"byok:{root}:{row.key_fingerprint}",
                          fingerprint=row.key_fingerprint, limiter_key=f"byok:{root}:{row.provider}",
                          api_key=plain.decode("utf-8"))

    def credentials(self, org_id: str) -> dict[str, Credential | None]:
        now = self._clock()
        with self._lock:
            cached = self._cache.get(org_id)
        if cached is not None and cached[0] > now:
            return dict(cached[2])
        with self._engine.connect() as conn:
            root = root_org(conn, org_id)
            rows = conn.execute(select(org_provider_keys).where(org_provider_keys.c.org_id == root)).all()
        found = {row.provider: self._open(root, row) for row in rows}
        with self._lock:
            self._cache[org_id] = (now + self._ttl, root, found)
        return dict(found)

    def mark_invalid(self, org_id: str, credential: Credential, reason: str) -> None:
        """Provider từ chối khóa lúc chạy (401/403…): ghi trạng thái cho admin thấy, bỏ cache của org."""
        with self._lock:
            cached = self._cache.pop(org_id, None)
        try:
            with self._engine.begin() as conn:
                root = cached[1] if cached is not None else root_org(conn, org_id)
                if mark_invalid(conn, root, credential.provider, credential.fingerprint, reason):
                    logger.warning("org %s: provider %s từ chối khóa riêng (%s)", root, credential.provider, reason)
        except Exception:  # ghi trạng thái lỗi không được làm hỏng lượt model
            logger.warning("không ghi được trạng thái khóa riêng của org %s", org_id, exc_info=True)

"""Khóa API riêng của org (BYOK, Spec 121 §3): xem, lưu (kiểm với provider trước), gỡ; model nào org gọi được.

- Khóa thuộc org gốc (Spec 087 §8, như tài khoản connector): mọi space dùng khóa của org gốc. Chỉ quản trị ở org gốc:
  gọi từ space → 403 `provider_keys_root_only`. Quyền `connector.manage` trên `org:<org_id>` (admin), mọi môi trường.
- Lưu: khóa được kiểm bằng một lời gọi miễn phí (`models.list`, timeout 10 s, không retry) trước khi ghi. 401/403 → 422
  `provider_key_invalid`; lỗi khác (mạng, 429, 5xx) → 502 `provider_key_unverified`, không lưu gì. Đạt → mã hóa phong
  bì (`governance.crypto`, khóa chủ KMS) và ghi. API chỉ trả 4 ký tự cuối, không bao giờ trả lại khóa; khóa không qua
  schema Pydantic có ràng buộc (lỗi validate của FastAPI in lại input).
- Mỗi org tối đa `CHECKS_PER_HOUR` lần kiểm khóa mỗi giờ (429 `provider_key_rate_limited`), để route không thành công cụ
  thử khóa lấy cắp.
- Audit `org.provider_key.saved` / `org.provider_key.rejected` / `org.provider_key.removed`: provider + 4 ký tự cuối.
- `unavailable_models`: model của catalog mà org chưa gọi được (khóa riêng hỏng, provider chưa có khóa), cho ô chọn model.
"""

import hashlib
import json
import os
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, insert, select
from sqlalchemy.engine import Connection, Engine

from api.errors import ApiError
from domain.canonical import canonical_json
from governance.auth.actions import Action, ResourceType
from governance.crypto import CryptoUnavailable, Envelope, envelope_from_env
from harness.runtime.provider_errors import classify
from persistence.audit import append_audit
from persistence.orgs import root_org
from persistence.provider_keys import BYOK_PROVIDERS, StoredKey, delete_key, list_keys, save_key
from persistence.schema import audit_events, idempotency_keys
from task_services.platform import Conflict, Denied, NotFound

VALIDATE_TIMEOUT_SECONDS = 10.0
CHECKS_PER_HOUR = 10
MIN_KEY_LENGTH = 20
MAX_KEY_LENGTH = 512
PROVIDER_LABELS = {"openai": "OpenAI", "anthropic": "Anthropic"}
DEPLOYMENT_KEY_ENV = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
# Provider trực tiếp chỉ khả dụng khi key tương ứng thực sự có trong environment; deployment có thể chỉ dùng
# endpoint OpenAI-compatible như OpenRouter.
CHECK_EVENTS = ("org.provider_key.saved", "org.provider_key.rejected")


class KeyRejected(Exception):
    """Provider từ chối khóa (401/403)."""


class KeyUnverified(Exception):
    """Không kiểm được khóa (mạng, 429, 5xx): không kết luận được, không lưu."""


Validator = Callable[[str, str], None]


def validate_with_provider(provider: str, api_key: str) -> None:
    """Lời gọi miễn phí liệt kê model của provider bằng khóa đó; SDK đọc `OPENAI_BASE_URL`/`ANTHROPIC_BASE_URL` như
    worker (E2E trỏ provider giả)."""
    try:
        if provider == "openai":
            from openai import OpenAI

            OpenAI(api_key=api_key, max_retries=0, timeout=VALIDATE_TIMEOUT_SECONDS).models.list()
        else:
            from anthropic import Anthropic

            Anthropic(api_key=api_key, max_retries=0, timeout=VALIDATE_TIMEOUT_SECONDS).models.list(limit=1)
    except Exception as exc:
        error = classify(exc)
        if error.status in (401, 403):
            raise KeyRejected(error.describe()) from None
        raise KeyUnverified(error.describe()) from None


def _digest(values: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_json(dict(values)).encode("utf-8")).hexdigest()


def deployment_key_available(provider: str, env: Mapping[str, str] | None = None) -> bool:
    env = os.environ if env is None else env
    return bool(str(env.get(DEPLOYMENT_KEY_ENV.get(provider, ""), "")).strip())


def unavailable_models(conn: Connection, org_id: str, models: Mapping[str, Mapping[str, Any]],
                       endpoints: Mapping[str, Mapping[str, Any]] | None = None,
                       env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Mục catalog → lý do org chưa gọi được (`provider_key_invalid`: khóa riêng của org bị provider từ chối;
    `provider_not_configured`: deployment không có khóa và org chưa đặt khóa). Model gọi được thì vắng mặt."""
    env = os.environ if env is None else env
    endpoints = endpoints or {}
    keys = list_keys(conn, root_org(conn, org_id))
    out: dict[str, str] = {}
    for ref, entry in models.items():
        provider = str(entry.get("provider") or "openai")
        if provider in BYOK_PROVIDERS:
            stored = keys.get(provider)
            if stored is not None:
                if stored.status != "active":
                    out[ref] = "provider_key_invalid"
            elif not deployment_key_available(provider, env):
                out[ref] = "provider_not_configured"
            continue
        endpoint = endpoints.get(str(entry.get("endpoint") or ""))
        key_env = (endpoint or {}).get("api_key_env")
        if endpoint is None or (key_env and not str(env.get(key_env, "")).strip()):
            out[ref] = "provider_not_configured"
    return out


def catalog_unavailable(engine: Engine, org_id: str, config_dir: Path, refs: Iterable[str]) -> dict[str, str]:
    """`unavailable_models` cho các mục `refs` của `models.json` (ô chọn model của form agent và Cài đặt)."""
    catalog = json.loads((Path(config_dir) / "models.json").read_text(encoding="utf-8"))
    models = {ref: catalog["models"][ref] for ref in refs if ref in catalog["models"]}
    with engine.connect() as conn:
        return unavailable_models(conn, org_id, models, catalog.get("endpoints"))


class ProviderKeyServices:
    def __init__(self, services, *, validator: Validator | None = None,
                 envelope: Callable[[], Envelope] | None = None, clock: Callable[[], datetime] | None = None,
                 env: Mapping[str, str] | None = None):
        self.services = services
        self.engine = services.engine
        self._validate = validator or validate_with_provider
        self._envelope = envelope or envelope_from_env
        self._clock = clock or (lambda: datetime.now(UTC))
        self._env = env

    # --- Quyền ---

    def _manage(self, caller: str, payload: Mapping[str, Any]):
        """`connector.manage` trên org gốc của caller; digest bind org + thao tác (+ vân tay khóa khi lưu)."""
        context = self.services.viewer(caller)
        with self.engine.connect() as conn:
            root = root_org(conn, context.org_id)
        if root != context.org_id:
            raise Denied("provider_keys_root_only")
        digest = _digest({"org_id": context.org_id, **payload})
        self.services.authorize(context, Action.CONNECTOR_MANAGE, ResourceType.CONNECTOR, context.org_id,
                                payload_digest=digest)
        return context, digest

    @staticmethod
    def _provider(provider: str) -> str:
        if provider not in BYOK_PROVIDERS:
            raise NotFound(provider)
        return provider

    # --- View ---

    def _item(self, provider: str, stored: StoredKey | None) -> dict[str, Any]:
        base = dict(provider=provider, label=PROVIDER_LABELS[provider],
                    platform_key=deployment_key_available(provider, self._env))
        if stored is None:
            return base | dict(configured=False, status="not_configured", last4=None, validated_at=None,
                               last_error=None, updated_by=None, updated_at=None)
        return base | dict(configured=True, status=stored.status, last4=stored.last4, validated_at=stored.validated_at,
                           last_error=stored.last_error, updated_by=stored.updated_by, updated_at=stored.updated_at)

    def _view(self, conn: Connection, org_id: str) -> dict[str, Any]:
        keys = list_keys(conn, org_id)
        return {"items": [self._item(provider, keys.get(provider)) for provider in BYOK_PROVIDERS]}

    def can_list(self, caller: str) -> bool:
        """Probe có audit cho `GET /me/access` (Spec 140 PR 8b): cùng kiểm quyền với `listing`."""
        try:
            self._manage(caller, {"operation": "provider_key.list"})
        except Denied:
            return False
        return True

    def listing(self, caller: str) -> dict[str, Any]:
        context, _ = self._manage(caller, {"operation": "provider_key.list"})
        with self.engine.connect() as conn:
            return self._view(conn, context.org_id)

    # --- Idempotency ---

    @staticmethod
    def _replayed(conn: Connection, org: str, caller: str, operation: str, key: str, digest: str) -> bool:
        k = idempotency_keys.c
        previous = conn.execute(select(k.payload_digest).where(
            k.org_id == org, k.requester_id == caller, k.operation == operation,
            k.idempotency_key == key)).scalar_one_or_none()
        if previous is None:
            return False
        if previous != digest:
            raise Conflict("Idempotency-Key đã được dùng cho thao tác khác.")
        return True

    @staticmethod
    def _remember(conn: Connection, org: str, caller: str, operation: str, key: str, digest: str,
                  provider: str) -> None:
        conn.execute(insert(idempotency_keys).values(org_id=org, requester_id=caller, operation=operation,
                                                     idempotency_key=key, payload_digest=digest,
                                                     result_ref={"provider": provider}))

    def _check_budget(self, conn: Connection, org: str) -> None:
        since = self._clock() - timedelta(hours=1)
        count = conn.execute(select(func.count()).select_from(audit_events).where(
            audit_events.c.org_id == org, audit_events.c.event.in_(CHECK_EVENTS),
            audit_events.c.created_at >= since)).scalar_one()
        if count >= CHECKS_PER_HOUR:
            raise ApiError(429, "provider_key_rate_limited",
                           f"Đã kiểm {CHECKS_PER_HOUR} khóa trong một giờ qua; thử lại sau.", retryable=True)

    # --- Lưu / gỡ ---

    def save(self, caller: str, provider: str, api_key: Any, idempotency_key: str) -> dict[str, Any]:
        provider = self._provider(provider)
        key = api_key.strip() if isinstance(api_key, str) else ""
        operation = f"provider_key.save:{provider}"
        fingerprint = hashlib.sha256(key.encode("utf-8")).hexdigest()
        context, digest = self._manage(caller, {"operation": operation, "key": fingerprint})
        if not MIN_KEY_LENGTH <= len(key) <= MAX_KEY_LENGTH or any(char.isspace() for char in key):
            raise ApiError(422, "provider_key_malformed",
                           f"Khóa API phải dài {MIN_KEY_LENGTH}–{MAX_KEY_LENGTH} ký tự và không có khoảng trắng.")
        org = context.org_id
        with self.engine.connect() as conn:
            if self._replayed(conn, org, caller, operation, idempotency_key, digest):
                return self._view(conn, org)
            self._check_budget(conn, org)
        try:
            envelope = self._envelope()
        except CryptoUnavailable:
            raise ApiError(503, "provider_keys_unavailable",
                           "Deployment chưa cấu hình khóa mã hóa (CAI_KMS_KEY_ID hoặc CAI_LOCAL_ENVELOPE_KEY).",
                           retryable=False) from None
        try:
            self._validate(provider, key)
        except KeyRejected as rejected:
            with self.engine.begin() as conn:
                append_audit(conn, org_id=org, actor_id=caller, event="org.provider_key.rejected",
                             resource_type="org", resource_id=org, decision="deny",
                             reason_code=f"{provider}:…{key[-4:]}", payload_digest=digest)
            raise ApiError(422, "provider_key_invalid",
                           f"{PROVIDER_LABELS[provider]} từ chối khóa này ({rejected}).") from None
        except KeyUnverified as unverified:
            raise ApiError(502, "provider_key_unverified",
                           f"Chưa kiểm được khóa với {PROVIDER_LABELS[provider]} ({unverified}); khóa chưa được lưu.",
                           retryable=True) from None
        now = self._clock()
        with self.engine.begin() as conn:
            if self._replayed(conn, org, caller, operation, idempotency_key, digest):
                return self._view(conn, org)
            stored = save_key(conn, org, provider, key, envelope=envelope, actor=caller, validated_at=now)
            append_audit(conn, org_id=org, actor_id=caller, event="org.provider_key.saved", resource_type="org",
                         resource_id=org, decision="allow", reason_code=f"{provider}:…{stored.last4}",
                         payload_digest=digest)
            self._remember(conn, org, caller, operation, idempotency_key, digest, provider)
            return self._view(conn, org)

    def remove(self, caller: str, provider: str, idempotency_key: str) -> dict[str, Any]:
        provider = self._provider(provider)
        operation = f"provider_key.remove:{provider}"
        context, digest = self._manage(caller, {"operation": operation})
        org = context.org_id
        with self.engine.begin() as conn:
            if self._replayed(conn, org, caller, operation, idempotency_key, digest):
                return self._view(conn, org)
            stored = list_keys(conn, org).get(provider)
            if stored is None or not delete_key(conn, org, provider):
                raise NotFound(provider)
            append_audit(conn, org_id=org, actor_id=caller, event="org.provider_key.removed", resource_type="org",
                         resource_id=org, decision="allow", reason_code=f"{provider}:…{stored.last4}",
                         payload_digest=digest)
            self._remember(conn, org, caller, operation, idempotency_key, digest, provider)
            return self._view(conn, org)

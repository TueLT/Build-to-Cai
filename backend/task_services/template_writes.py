"""Helper dùng chung cho các service ghi Template version từ `/admin/` (Spec 061).

Cùng quy ước với `role_config` (Spec 056): ghi chỉ chạy ở `local`/`test`/`demo`, `expected_template_version` chống ghi
đè, `Idempotency-Key` replay cùng receipt, validate bằng `check_template` và audit trong cùng transaction.
"""

import hashlib
from typing import Any

from pydantic import ValidationError
from sqlalchemy import insert, select

from api.errors import ApiError
from domain.canonical import canonical_json
from persistence.audit import append_audit
from persistence.schema import idempotency_keys
from runtime_config import demo_features_allowed
from task_services.platform import Conflict, Denied
from template.errors import TemplateError
from template.loader import check_template
from template.model import Template
from template.repository import current_pin


def digest_of(payload: Any) -> str:
    return hashlib.sha256(canonical_json(payload).encode()).hexdigest()


def require_demo_environment() -> None:
    if not demo_features_allowed():
        raise Denied("demo_configuration_only")


def check_version(conn, org: str, expected: int) -> int:
    current = current_pin(conn, org)
    if current is None:
        raise Conflict("Org không còn Template hiện hành. Tải lại trước khi lưu.")
    if expected != current.version:
        raise Conflict("Template đã có version mới. Tải lại trước khi lưu để tránh ghi đè.")
    return current.version


def find_replay(conn, org: str, caller: str, operation: str, key: str, digest: str) -> dict[str, Any] | None:
    k = idempotency_keys.c
    previous = conn.execute(select(idempotency_keys).where(
        k.org_id == org, k.requester_id == caller, k.operation == operation, k.idempotency_key == key)).one_or_none()
    if previous is None:
        return None
    if previous.payload_digest != digest:
        raise Conflict("Idempotency-Key đã được dùng cho thao tác khác.")
    return previous.result_ref


def remember(conn, org: str, caller: str, operation: str, key: str, digest: str, response: dict[str, Any]) -> None:
    conn.execute(insert(idempotency_keys).values(
        org_id=org, requester_id=caller, operation=operation, idempotency_key=key, payload_digest=digest,
        result_ref=response))


def audit(conn, org: str, caller: str, event: str, resource_type: str, resource_id: str, version: int,
          digest: str) -> None:
    append_audit(conn, org_id=org, actor_id=caller, event=event, resource_type=resource_type,
                 resource_id=resource_id, decision="allow", reason_code=f"template_version_{version}",
                 payload_digest=digest)


def validated(template: Template) -> Template:
    """`check_template` trên nội dung mới; lỗi có đường dẫn trường rõ (422 `invalid_configuration`)."""
    try:
        return check_template(template)
    except (TemplateError, ValueError, ValidationError) as exc:
        raise ApiError(422, "invalid_configuration", str(exc)) from exc


def template_from_dump(base: Template, changes: dict[str, Any]) -> Template:
    """Template mới = nội dung hiện hành thay các mục `changes`; sai hình dạng → 422 như validate."""
    try:
        return Template.model_validate(base.model_dump() | changes)
    except (ValueError, ValidationError) as exc:
        raise ApiError(422, "invalid_configuration", str(exc)) from exc

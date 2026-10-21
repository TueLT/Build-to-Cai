"""Góp ý trong app (Spec 140 §7, D12; check E6): người dùng gửi lời nhắn cho admin, admin đọc ở Quản trị › Góp ý.

- **Gửi:** owner rule S2 `feedback.submit` trên principal của chính mình (ai cũng gửi được, có audit). Loại `bug` | `idea` |
  `other`, nội dung 1..4000 ký tự; web gửi kèm đường dẫn trang và phiên bản, server lấy user agent (rút gọn) từ header.
  Idempotency-Key qua `idempotency_keys` (cùng key + payload → kết quả cũ, khác payload → 409). Tối đa `DAILY_LIMIT` góp
  ý mỗi người trong 24 giờ (429 `feedback_rate_limited`). Audit `feedback.submitted` (reason = loại).
- **Space:** như ticket (Spec 087 §9), góp ý gửi trong space lưu ở org gốc với `source_org_id` = space; audit ghi ở cả hai
  org. Dữ liệu ở lại trong deployment, không gửi ra dịch vụ ngoài (PDPL).
- **Đọc:** `admin.view` của org đang làm việc; admin org gốc thấy góp ý của org gốc và mọi space, admin của một space chỉ
  thấy góp ý của space đó. Mới nhất trước theo `created_seq`, phân trang cursor.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, insert, select, text

from api.errors import ApiError
from governance.auth.actions import Action, ResourceType
from persistence.audit import append_audit
from persistence.orgs import org_tree, root_org
from persistence.schema import feedback, idempotency_keys, orgs, principals
from task_services.pagination import InvalidCursor, Page, decode_cursor, encode_cursor, resolve_limit
from task_services.platform import Conflict

DAILY_LIMIT = 20
USER_AGENT_MAX = 300
SUBMIT_OPERATION = "feedback.submit"
PAGE_KIND = "admin_feedback"


def _digest(payload: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class FeedbackServices:
    def __init__(self, platform: Any) -> None:
        self._platform = platform
        self._engine = platform.engine

    def submit(self, caller: str, *, category: str, message: str, page_path: str | None = None,
               app_version: str | None = None, user_agent: str | None = None,
               idempotency_key: str | None = None) -> dict[str, Any]:
        context = self._platform.viewer(caller)
        principal = context.initiator_user_id
        self._platform.authorize(context, Action.FEEDBACK_SUBMIT, ResourceType.FEEDBACK, principal)
        message = (message or "").strip()
        if not message:
            raise ApiError(422, "invalid_feedback", "Nội dung góp ý trống.")
        request = {"category": category, "message": message, "page_path": page_path, "app_version": app_version}
        with self._engine.begin() as conn:
            store = root_org(conn, context.org_id)
            source = context.org_id if store != context.org_id else None
            # Khóa theo người gửi: đếm giới hạn ngày và replay Idempotency-Key không chạy song song với lần gửi khác.
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                         {"key": f"{store}:{principal}:{SUBMIT_OPERATION}"})
            replayed = self._replay(conn, store, principal, idempotency_key, request)
            if replayed is not None:
                return replayed
            since = datetime.now(UTC) - timedelta(days=1)
            sent = conn.execute(select(func.count()).select_from(feedback).where(
                feedback.c.org_id == store, feedback.c.principal_id == principal,
                feedback.c.created_at >= since)).scalar_one()
            if sent >= DAILY_LIMIT:
                raise ApiError(429, "feedback_rate_limited",
                               f"Mỗi người gửi tối đa {DAILY_LIMIT} góp ý mỗi ngày; thử lại sau.")
            feedback_id = f"fbk_{uuid.uuid4().hex}"
            created_at = conn.execute(insert(feedback).values(
                feedback_id=feedback_id, org_id=store, source_org_id=source, principal_id=principal,
                category=category, message=message, page_path=page_path or None, app_version=app_version or None,
                user_agent=(user_agent or "")[:USER_AGENT_MAX] or None,
            ).returning(feedback.c.created_at)).scalar_one()
            for audit_org in (store, source) if source else (store,):
                append_audit(conn, org_id=audit_org, actor_id=principal, event="feedback.submitted",
                             resource_type="feedback", resource_id=feedback_id, decision="allow", reason_code=category)
            receipt = {"feedback_id": feedback_id, "created_at": created_at}
            if idempotency_key is not None:
                conn.execute(insert(idempotency_keys).values(
                    org_id=store, requester_id=principal, operation=SUBMIT_OPERATION, idempotency_key=idempotency_key,
                    payload_digest=_digest(request), result_ref={"feedback_id": feedback_id}))
        return receipt

    @staticmethod
    def _replay(conn, store: str, principal: str, key: str | None, request: dict[str, Any]) -> dict[str, Any] | None:
        if key is None:
            return None
        row = conn.execute(select(idempotency_keys.c.payload_digest, idempotency_keys.c.result_ref).where(
            idempotency_keys.c.org_id == store, idempotency_keys.c.requester_id == principal,
            idempotency_keys.c.operation == SUBMIT_OPERATION, idempotency_keys.c.idempotency_key == key)).one_or_none()
        if row is None:
            return None
        if row.payload_digest != _digest(request):
            raise Conflict("Idempotency-Key đã dùng với payload khác")
        feedback_id = row.result_ref["feedback_id"]
        created_at = conn.execute(select(feedback.c.created_at).where(
            feedback.c.org_id == store, feedback.c.feedback_id == feedback_id)).scalar_one()
        return {"feedback_id": feedback_id, "created_at": created_at}

    def listing(self, caller: str, *, cursor: str | None = None, limit: int | None = None) -> Page:
        context = self._platform.viewer(caller)
        self._platform.authorize(context, Action.ADMIN_VIEW, ResourceType.ADMIN, context.org_id)
        limit = resolve_limit(limit)
        key = decode_cursor(PAGE_KIND, cursor)
        with self._engine.connect() as conn:
            store = root_org(conn, context.org_id)
            query = select(feedback).where(feedback.c.org_id == store)
            if store != context.org_id:
                query = query.where(feedback.c.source_org_id == context.org_id)
            if key:
                boundary = key.get("sequence")
                if set(key) != {"sequence"} or not isinstance(boundary, int) or isinstance(boundary, bool):
                    raise InvalidCursor(PAGE_KIND)
                query = query.where(feedback.c.created_seq < boundary)
            rows = conn.execute(query.order_by(feedback.c.created_seq.desc()).limit(limit + 1)).all()
            next_cursor = None
            if len(rows) > limit:
                rows = rows[:limit]
                next_cursor = encode_cursor(PAGE_KIND, {"sequence": rows[-1].created_seq})
            names = self._names(conn, store, {row.principal_id for row in rows})
            spaces = {row.org_id: row.name or row.org_id for row in conn.execute(
                select(orgs.c.org_id, orgs.c.name).where(
                    orgs.c.org_id.in_(sorted({row.source_org_id for row in rows if row.source_org_id}))))}
        return Page(items=[{
            "feedback_id": row.feedback_id, "category": row.category, "message": row.message,
            "page_path": row.page_path, "app_version": row.app_version, "user_agent": row.user_agent,
            "author_id": row.principal_id, "author_name": names.get(row.principal_id, row.principal_id),
            "space_id": row.source_org_id, "space_name": spaces.get(row.source_org_id) if row.source_org_id else None,
            "created_at": row.created_at,
        } for row in rows], next_cursor=next_cursor)

    @staticmethod
    def _names(conn, store: str, ids: set[str]) -> dict[str, str]:
        """Tên người gửi trong cây org (người gửi trong space là principal của space); dòng của org gốc được ưu tiên."""
        if not ids:
            return {}
        rows = conn.execute(select(principals.c.org_id, principals.c.principal_id, principals.c.display_name).where(
            principals.c.org_id.in_(sorted(org_tree(conn, store))), principals.c.principal_id.in_(sorted(ids)))).all()
        names: dict[str, str] = {}
        for row in sorted(rows, key=lambda item: item.org_id == store):
            names[row.principal_id] = row.display_name or row.principal_id
        return names

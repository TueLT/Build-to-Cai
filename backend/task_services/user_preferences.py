"""Preference của người dùng (Spec 054 §1): chế độ duyệt `auto` | `plan_first` của chính mình; Spec 057 Q14: cho đồng
nghiệp xem lúc rảnh/bận (`calendar_freebusy_shared`, mặc định bật, chỉ chính người dùng bật/tắt — admin không bật/tắt hộ).

- Đọc/ghi qua owner rule S2 (`preference.read`/`preference.write` trên resource = principal của chính mình) — route nào
  cũng có một decision được audit; không có route đọc/ghi preference của người khác.
- Lưu: `expected_version` chống ghi đè (lệch → 409); Idempotency-Key qua bảng `idempotency_keys` (cùng key + cùng
  payload trả kết quả cũ, khác payload → 409); audit `preference.updated`.
- Chế độ chỉ áp cho request kế tiếp (pin lúc tạo request); không đổi request đang chạy, không tự duyệt phiếu đang chờ.
"""
from sqlalchemy import insert, select

from domain.canonical import content_digest
from governance.auth.actions import Action, ResourceType
from persistence.audit import append_audit
from persistence.schema import idempotency_keys
from persistence.user_preferences import UserPreferences, load_preferences, org_auto_mode_disabled, save_preferences
from task_services.platform import Conflict, PlatformServices

UPDATE_OPERATION = "preference.update"


class UserPreferenceServices:
    def __init__(self, services: PlatformServices):
        self.services = services
        self.engine = services.engine

    @staticmethod
    def _view(prefs: UserPreferences, org_disabled: bool) -> dict:
        return {"approval_mode": prefs.approval_mode,
                "effective_approval_mode": "plan_first" if org_disabled else prefs.approval_mode,
                "org_auto_mode_disabled": org_disabled, "calendar_freebusy_shared": prefs.calendar_freebusy_shared,
                "version": prefs.version, "updated_at": prefs.updated_at}

    def get(self, caller: str) -> dict:
        context = self.services.viewer(caller)
        self.services.authorize(context, Action.PREFERENCE_READ, ResourceType.PREFERENCE, context.initiator_user_id)
        with self.engine.connect() as conn:
            prefs = load_preferences(conn, context.org_id, context.initiator_user_id)
            return self._view(prefs, org_auto_mode_disabled(conn, context.org_id))

    def save(self, caller: str, *, approval_mode: str, expected_version: int, idempotency_key: str,
             calendar_freebusy_shared: bool | None = None) -> dict:
        context = self.services.viewer(caller)
        org, principal = context.org_id, context.initiator_user_id
        fields = {"operation": UPDATE_OPERATION, "approval_mode": approval_mode,
                  "expected_version": expected_version, "requester": caller}
        if calendar_freebusy_shared is not None:
            # Chỉ có trong digest khi được gửi: digest của lời gọi chỉ đổi chế độ duyệt giữ nguyên như trước.
            fields["calendar_freebusy_shared"] = calendar_freebusy_shared
        digest = content_digest(fields)
        self.services.authorize(context, Action.PREFERENCE_WRITE, ResourceType.PREFERENCE, principal,
                                payload_digest=digest)
        with self.engine.begin() as conn:
            current = load_preferences(conn, org, principal, lock=True)
            previous = conn.execute(select(idempotency_keys.c.payload_digest).where(
                idempotency_keys.c.org_id == org, idempotency_keys.c.requester_id == principal,
                idempotency_keys.c.operation == UPDATE_OPERATION,
                idempotency_keys.c.idempotency_key == idempotency_key)).scalar_one_or_none()
            if previous is not None:
                if previous != digest:
                    raise Conflict("Idempotency-Key đã được dùng cho thiết lập khác.")
                return self._view(current, org_auto_mode_disabled(conn, org))
            if expected_version != current.version:
                raise Conflict("Thiết lập đã được sửa ở nơi khác. Tải lại trước khi lưu để tránh ghi đè.")
            saved = save_preferences(conn, org, principal, approval_mode=approval_mode, current=current,
                                     calendar_freebusy_shared=calendar_freebusy_shared)
            conn.execute(insert(idempotency_keys).values(
                org_id=org, requester_id=principal, operation=UPDATE_OPERATION, idempotency_key=idempotency_key,
                payload_digest=digest, result_ref={"version": saved.version}))
            append_audit(conn, org_id=org, actor_id=caller, event="preference.updated", resource_type="preference",
                         resource_id=principal, decision="allow", reason_code=f"approval_mode_{approval_mode}",
                         payload_digest=digest)
            if calendar_freebusy_shared is not None and calendar_freebusy_shared != current.calendar_freebusy_shared:
                state = "true" if calendar_freebusy_shared else "false"
                append_audit(conn, org_id=org, actor_id=caller, event="preference.updated",
                             resource_type="preference", resource_id=principal, decision="allow",
                             reason_code=f"calendar_freebusy_shared_{state}", payload_digest=digest)
            return self._view(saved, org_auto_mode_disabled(conn, org))

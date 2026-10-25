"""Kênh thông báo ngoài app của chính người dùng (Spec 168): agent tắt thông báo, hiện diện, thiết bị nhận web push.

- Đọc/ghi qua owner rule S2 (`preference.read`/`preference.write` trên resource = principal của mình), như agent ẩn khỏi
  thanh bên: route nào cũng có một decision được audit; không có route cho dữ liệu của người khác.
- Agent tắt thông báo: lưu đè cả danh sách (tối đa 200, không trùng); chỉ tắt push và email từ agent đó, chuông trong app
  vẫn có (nguyên tắc sản phẩm 2). Không kiểm `agent.execute`: tắt thông báo của agent không dùng được nữa vô hại.
- Thiết bị push: endpoint phải https và host trong `CAI_PUSH_ALLOWED_HOSTS`, khóa thiết bị đúng dạng (`notify.push`);
  audit `push.subscribed`/`push.unsubscribed`. API không trả endpoint hay khóa của thiết bị.
"""
from typing import Any

from api.errors import ApiError
from api.schemas.configuration import MAX_MUTED_AGENTS
from domain.canonical import content_digest
from governance.auth.actions import Action, ResourceType
from notify.push import InvalidEndpoint, check_device_keys, check_endpoint
from persistence.audit import append_audit
from persistence.notification_channels import (
    delete_push_device, muted_agent_ids, push_devices, replace_muted, save_push_device, set_presence,
)
from runtime_config import deployment_environment, push_allowed_hosts, web_push_settings
from task_services.platform import NotFound, PlatformServices

_DEVICE_FIELDS = ("subscription_id", "label", "created_at", "last_sent_at", "last_error")


def _device_view(row: dict[str, Any]) -> dict[str, Any]:
    return {key: row[key] for key in _DEVICE_FIELDS}


class NotificationChannelServices:
    def __init__(self, services: PlatformServices):
        self.services = services
        self.engine = services.engine

    def _own(self, caller: str, action: Action, digest: dict | None = None):
        context = self.services.viewer(caller)
        self.services.authorize(context, action, ResourceType.PREFERENCE, context.initiator_user_id,
                                payload_digest=content_digest({**digest, "requester": caller}) if digest else None)
        return context

    # --- agent tắt thông báo (§6) ---

    def muted_agents(self, caller: str) -> dict:
        context = self._own(caller, Action.PREFERENCE_READ)
        with self.engine.connect() as conn:
            agent_ids = muted_agent_ids(conn, context.org_id, context.initiator_user_id)
        return {"agent_ids": agent_ids, "max_muted": MAX_MUTED_AGENTS}

    def save_muted_agents(self, caller: str, agent_ids: list[str]) -> dict:
        """Lưu đè danh sách agent tắt thông báo (đã qua validate schema: tối đa MAX_MUTED_AGENTS, không trùng)."""
        context = self._own(caller, Action.PREFERENCE_WRITE,
                            {"operation": "agent_notification_mutes.replace", "agent_ids": agent_ids})
        with self.engine.begin() as conn:
            replace_muted(conn, context.org_id, context.initiator_user_id, agent_ids)
            stored = muted_agent_ids(conn, context.org_id, context.initiator_user_id)
        return {"agent_ids": stored, "max_muted": MAX_MUTED_AGENTS}

    # --- hiện diện (§2) ---

    def presence(self, caller: str, *, device_id: str, active: bool) -> None:
        context = self._own(caller, Action.PREFERENCE_WRITE,
                            {"operation": "presence.set", "device_id": device_id, "active": active})
        with self.engine.begin() as conn:
            set_presence(conn, context.org_id, context.initiator_user_id, device_id, active=active)

    # --- thiết bị nhận web push (§4) ---

    def push_config(self, caller: str) -> dict:
        self._own(caller, Action.PREFERENCE_READ)
        settings = web_push_settings()
        return {"enabled": settings is not None, "public_key": settings.public_key if settings else None}

    def push_devices(self, caller: str) -> list[dict]:
        context = self._own(caller, Action.PREFERENCE_READ)
        with self.engine.connect() as conn:
            return [_device_view(row) for row in push_devices(conn, context.org_id, context.initiator_user_id)]

    def subscribe(self, caller: str, *, endpoint: str, p256dh: str, auth: str, label: str) -> dict:
        # Digest không chứa endpoint/khóa (capability của thiết bị) mà chứa digest của chúng.
        context = self._own(caller, Action.PREFERENCE_WRITE, {"operation": "push.subscribe",
                                                               "device": content_digest({"endpoint": endpoint}),
                                                               "label": label})
        if web_push_settings() is None:
            raise ApiError(409, "push_disabled", "Web push chưa bật trên hệ thống này.")
        try:
            endpoint = check_endpoint(endpoint, push_allowed_hosts(), environment=deployment_environment())
            check_device_keys(p256dh, auth)
        except InvalidEndpoint as error:
            raise ApiError(422, "push_endpoint_invalid", str(error)) from None
        with self.engine.begin() as conn:
            row = save_push_device(conn, context.org_id, context.initiator_user_id, endpoint=endpoint, p256dh=p256dh,
                                   auth=auth, label=label)
            append_audit(conn, org_id=context.org_id, actor_id=caller, event="push.subscribed",
                         resource_type="push_subscription", resource_id=row["subscription_id"], decision="allow")
        return _device_view(row)

    def unsubscribe(self, caller: str, subscription_id: str) -> None:
        context = self._own(caller, Action.PREFERENCE_WRITE,
                            {"operation": "push.unsubscribe", "subscription_id": subscription_id})
        with self.engine.begin() as conn:
            if not delete_push_device(conn, context.org_id, context.initiator_user_id, subscription_id):
                raise NotFound(subscription_id)
            append_audit(conn, org_id=context.org_id, actor_id=caller, event="push.unsubscribed",
                         resource_type="push_subscription", resource_id=subscription_id, decision="allow")

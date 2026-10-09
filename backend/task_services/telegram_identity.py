"""Liên kết tài khoản platform với định danh Telegram (ADR 012, Spec 027).

- Self-service: mọi principal tự tạo code, xem và gỡ liên kết của chính mình qua owner rule S2
  (`identity.read`/`identity.link` trên resource = principal của mình; Template không khai action này).
- Xác nhận code: gateway gọi sau khi user `/start <code>` trong DM. Code một lần là bằng chứng
  người dùng kiểm soát cả hai phía tài khoản, nên authorize chạy dưới **context của chủ code**
  (audit ghi đúng chủ tài khoản), không phải của gateway.
- Resolve binding cho gateway: yêu cầu `admin.view` trên org của caller (principal gateway riêng,
  khai trong people file của org); chỉ tra trong org đó, không thấy → 404 che tồn tại.
- Gỡ binding cho gateway (lệnh `/unlink`): tra binding toàn cục và authorize dưới context của
  principal đang giữ binding — sở hữu tài khoản kênh là bằng chứng kiểm soát tài khoản đó, kể cả
  khi binding thuộc org khác (một bot một org, ADR 012 D9).
"""

from typing import Any

from domain.canonical import content_digest
from governance.auth.actions import Action, ResourceType
from persistence.audit import append_audit
from persistence.channel_identities import IdentityTaken, PgChannelIdentityStore
from runtime_config import positive_number
from task_services.platform import Conflict, NotFound, PlatformServices

LINK_CODE_TTL_ENV = "CAI_IDENTITY_LINK_CODE_TTL_SECONDS"
LINK_CODE_TTL_DEFAULT = 600


def link_code_ttl_seconds() -> int:
    return positive_number(LINK_CODE_TTL_ENV, integer=True, default=LINK_CODE_TTL_DEFAULT)


class TelegramIdentityServices:
    def __init__(self, services: PlatformServices, *, store: PgChannelIdentityStore | None = None):
        self.services = services
        self.engine = services.engine
        self.store = store or PgChannelIdentityStore(services.engine)

    # --- Self-service của chính viewer ---

    def _self(self, caller: str, action: Action, digest: str):
        context = self.services.viewer(caller)
        self.services.authorize(context, action, ResourceType.IDENTITY, context.initiator_user_id,
                                payload_digest=digest)
        return context

    def create_code(self, caller: str) -> dict[str, Any]:
        """Tạo code liên kết một lần cho chính mình; `identity.link` là action effect nên bind digest."""
        context = self._self(caller, Action.IDENTITY_LINK, content_digest({"operation": "identity.link_code", "requester": caller}))
        code, expires_at = self.store.create_link_code(
            org_id=context.org_id, principal_id=context.initiator_user_id,
            ttl_seconds=link_code_ttl_seconds())
        return {"code": code, "expires_at": expires_at}

    def status(self, caller: str) -> dict[str, Any]:
        context = self._self(caller, Action.IDENTITY_READ, content_digest({"operation": "identity.status", "requester": caller}))
        items = [{
            "channel": row.channel, "external_id": row.external_id,
            "display_name": row.display_name, "linked_at": row.created_at,
        } for row in self.store.bindings_of_principal(org_id=context.org_id, principal_id=context.initiator_user_id)]
        return {"items": items}

    def unlink(self, caller: str, channel: str) -> dict[str, Any]:
        """Gỡ liên kết của chính mình; idempotent (chưa liên kết → vẫn 200, không đổi gì)."""
        context = self._self(caller, Action.IDENTITY_LINK, content_digest({"operation": "identity.unlink", "channel": channel, "requester": caller}))
        removed = self.store.unbind(channel=channel, org_id=context.org_id, principal_id=context.initiator_user_id)
        with self.engine.begin() as conn:
            append_audit(conn, org_id=context.org_id, actor_id=context.initiator_user_id,
                         event="identity.unlinked", resource_type="identity",
                         resource_id=context.initiator_user_id, decision="allow")
        return {"channel": channel, "unlinked": removed}

    # --- Xác nhận code (gateway gọi) và resolve binding (gateway tra) ---

    def confirm(self, caller: str, command: dict[str, Any]) -> dict[str, Any]:
        # Caller phải là principal tồn tại (401 đã chặn thiếu header); quyền quyết định nằm ở code.
        self.services.viewer(caller)
        owner_ref = self.store.peek_link_code(code=command["code"])
        if owner_ref is None:
            raise NotFound(command["code"])  # sai/hết hạn/đã dùng: che tồn tại, không lộ lý do
        org_id, principal_id = owner_ref
        owner = self.services.resolver.resolve_viewer_context(org_id, principal_id)
        if owner is None:
            raise NotFound(command["code"])  # chủ code đã bị disable sau khi tạo code
        digest = content_digest({
            "operation": "identity.link",
            "channel": command["channel"], "external_id": command["external_id"],
            "display_name": command["display_name"], "requester": principal_id,
        })
        self.services.authorize(owner, Action.IDENTITY_LINK, ResourceType.IDENTITY, principal_id,
                                payload_digest=digest)
        try:
            redeemed = self.store.redeem_link_code(code=command["code"], channel=command["channel"],
                                                   external_id=command["external_id"],
                                                   display_name=command["display_name"])
        except IdentityTaken as exc:
            # Code không bị tiêu thụ (rollback cùng transaction): gỡ liên kết cũ rồi dùng lại được.
            raise Conflict(
                "Định danh này đã được liên kết với một tài khoản khác; gỡ liên kết ở tài khoản đó trước.") from exc
        if redeemed is None:
            raise NotFound(command["code"])  # code vừa bị tiêu thụ bởi một lần xác nhận song song
        org_id, principal_id = redeemed
        with self.engine.begin() as conn:
            append_audit(conn, org_id=org_id, actor_id=principal_id, event="identity.linked",
                         resource_type="identity", resource_id=principal_id, decision="allow")
        return {"channel": command["channel"], "external_id": command["external_id"],
                "principal_id": principal_id, "org_id": org_id}

    def gateway_unlink(self, caller: str, channel: str, external_id: str) -> dict[str, Any]:
        """Gateway gỡ binding của một external id (lệnh `/unlink`) — kể cả binding ở org khác.

        Binding là unique toàn cục (một tài khoản kênh = một account = một org, ADR 012 D9) nên
        bot của org này không nhìn thấy binding do org khác giữ; nếu chỉ tra trong org thì user
        bị kẹt (`/start` báo 409, `/unlink` báo chưa liên kết). Sở hữu tài khoản kênh là bằng
        chứng kiểm soát tài khoản platform đang giữ binding (cùng nền tảng với confirm D3), nên
        authorize chạy dưới context của principal đang giữ binding; caller chỉ cần là principal
        hệ thống của gateway. Chủ binding bị disable → không dựng được context → 404 che."""
        self.services.viewer(caller)
        row = self.store.resolve_global(channel=channel, external_id=external_id)
        if row is None:
            raise NotFound(external_id)
        owner = self.services.resolver.resolve_viewer_context(row.org_id, row.principal_id)
        if owner is None:
            raise NotFound(external_id)
        digest = content_digest({"operation": "identity.unlink", "channel": channel,
                                 "external_id": external_id, "requester": row.principal_id})
        self.services.authorize(owner, Action.IDENTITY_LINK, ResourceType.IDENTITY,
                                row.principal_id, payload_digest=digest)
        self.store.unbind(channel=channel, org_id=row.org_id, principal_id=row.principal_id)
        with self.engine.begin() as conn:
            append_audit(conn, org_id=row.org_id, actor_id=row.principal_id,
                         event="identity.unlinked", resource_type="identity",
                         resource_id=row.principal_id, decision="allow")
        return {"channel": channel, "external_id": external_id,
                "principal_id": row.principal_id, "org_id": row.org_id}

    def resolve(self, caller: str, channel: str, external_id: str) -> dict[str, Any]:
        context = self.services.viewer(caller)
        self.services.authorize(context, Action.ADMIN_VIEW, ResourceType.ADMIN, context.org_id)
        row = self.store.resolve(channel=channel, external_id=external_id, org_id=context.org_id)
        if row is None:
            raise NotFound(external_id)
        return {"channel": row.channel, "external_id": row.external_id,
                "principal_id": row.principal_id, "org_id": row.org_id,
                "display_name": row.display_name}

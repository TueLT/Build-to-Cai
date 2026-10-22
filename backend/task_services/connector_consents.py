"""Đồng ý cho agent dùng tài khoản riêng (Spec 164 §1, §4, §7): route `/api/v1/connectors/my/consents`.

- Owner rule S2 như tài khoản cá nhân (Spec 032): `identity.read` / `identity.link` trên principal của chính caller; không ai
  đồng ý hay thu hồi hộ người khác (admin cũng không).
- Connector phải là mục `user_oauth` của danh mục; agent (nếu có) phải có trong Template hiện hành của org; `once` cần một
  hội thoại caller là thành viên (cùng chỗ thẻ "Cho phép" hiện).
- Tạo có Idempotency-Key (`idempotency_keys`); `always` trùng trả dòng có sẵn. Audit `connector.consent_granted` /
  `connector.consent_revoked`.
"""
from typing import Any

from sqlalchemy import insert, select

from api.errors import ApiError
from domain.canonical import content_digest
from governance.auth.actions import Action
from persistence import connector_consents as consents
from persistence.audit import append_audit
from persistence.schema import idempotency_keys
from task_services.connectors import ConnectorServices
from task_services.platform import Conflict, NotFound

GRANT_OPERATION = "connector.consent_grant"
_FIELDS = ("consent_id", "connector_id", "agent_id", "scope", "conversation_id", "expires_at", "created_at")


def _view(row: dict[str, Any], names: dict[str, str], connector_names: dict[str, str]) -> dict[str, Any]:
    return {**{key: row[key] for key in _FIELDS}, "used": row["request_id"] is not None,
            "agent_name": names.get(row["agent_id"]) if row["agent_id"] else None,
            "connector_name": connector_names.get(row["connector_id"], row["connector_id"])}


class ConnectorConsentServices:
    def __init__(self, services):
        self.services = services
        self.engine = services.engine
        self.connectors = ConnectorServices(services)

    def _names(self, org_id: str) -> tuple[dict[str, str], dict[str, str]]:
        _, template = self.connectors._current(org_id)
        agents = {agent.member_id: agent.display_name for agent in template.agents}
        directory = self.connectors._directory()
        return agents, {entry.connector_id: entry.name for entry in directory.connectors}

    def listing(self, caller: str, conversation_id: str | None = None) -> dict[str, Any]:
        """Đồng ý `always` của caller; có `conversation_id` thì thêm đồng ý `once` trong hội thoại đó (thẻ đã trả lời thì
        không vẽ lại sau khi tải lại trang, kể cả khi lượt sau đã dùng nó)."""
        context = self.connectors._self(caller, Action.IDENTITY_READ, content_digest(
            {"operation": "connector.consents", "conversation_id": conversation_id}))
        org, principal = context.org_id, context.initiator_user_id
        if conversation_id is not None:
            self._member_conversation(org, principal, conversation_id)
        agents, connectors = self._names(org)
        with self.engine.connect() as conn:
            rows = consents.standing(conn, org_id=org, principal_id=principal)
            once = [] if conversation_id is None else consents.once_in_conversation(
                conn, org_id=org, principal_id=principal, conversation_id=conversation_id)
        return {"items": [_view(row, agents, connectors) for row in rows],
                "once": [_view(row, agents, connectors) for row in once]}

    def grant(self, caller: str, connector_id: str, body: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        agent_id, scope, conversation_id = body.get("agent_id"), body["scope"], body.get("conversation_id")
        digest = {"operation": GRANT_OPERATION, "connector_id": connector_id, "agent_id": agent_id, "scope": scope,
                  "conversation_id": conversation_id}
        context = self.connectors._self(caller, Action.IDENTITY_LINK, content_digest(digest))
        org, principal = context.org_id, context.initiator_user_id
        self.connectors._oauth_entry(connector_id, personal=True)
        agents, connectors = self._names(org)
        if agent_id is not None and agent_id not in agents:
            raise ApiError(422, "consent_agent_unknown", f"Agent '{agent_id}' không có trong Template hiện hành.")
        if scope == "once":
            if agent_id is None or conversation_id is None:
                raise ApiError(422, "consent_once_needs_conversation",
                               "Cho phép một lần cần agent và hội thoại của thẻ.")
            self._member_conversation(org, principal, conversation_id)
        with self.engine.begin() as conn:
            previous = conn.execute(select(idempotency_keys.c.payload_digest, idempotency_keys.c.result_ref).where(
                idempotency_keys.c.org_id == org, idempotency_keys.c.requester_id == principal,
                idempotency_keys.c.operation == GRANT_OPERATION,
                idempotency_keys.c.idempotency_key == idempotency_key)).one_or_none()
            if previous is not None:
                if previous.payload_digest != content_digest(digest):
                    raise Conflict("Idempotency-Key đã được dùng cho đồng ý khác.")
                row = conn.execute(select(consents.connector_consents).where(
                    consents.connector_consents.c.consent_id == previous.result_ref["consent_id"])).mappings().first()
                if row is None:
                    raise NotFound(previous.result_ref["consent_id"])
                return _view(dict(row), agents, connectors)
            row, created = consents.grant(conn, org_id=org, principal_id=principal, connector_id=connector_id,
                                          agent_id=agent_id, scope=scope, conversation_id=conversation_id)
            if created:
                append_audit(conn, org_id=org, actor_id=caller, event="connector.consent_granted",
                             resource_type="connector", resource_id=connector_id, decision="allow", subject_id=principal,
                             reason_code=f"{scope}_{'agent' if agent_id else 'all'}",
                             payload_digest=content_digest({"agent_id": agent_id, "conversation_id": conversation_id}))
            conn.execute(insert(idempotency_keys).values(
                org_id=org, requester_id=principal, operation=GRANT_OPERATION, idempotency_key=idempotency_key,
                payload_digest=content_digest(digest), result_ref={"consent_id": row["consent_id"]}))
        return _view(row, agents, connectors)

    def revoke(self, caller: str, consent_id: str | None = None) -> int:
        """Số đồng ý đã xóa; một đồng ý không có (hoặc của người khác) → NotFound."""
        context = self.connectors._self(caller, Action.IDENTITY_LINK, content_digest(
            {"operation": "connector.consent_revoke", "consent_id": consent_id}))
        with self.engine.begin() as conn:
            removed = consents.revoke(conn, org_id=context.org_id, principal_id=context.initiator_user_id,
                                      consent_id=consent_id)
            if consent_id is not None and not removed:
                raise NotFound(consent_id)
            for row in removed:
                append_audit(conn, org_id=context.org_id, actor_id=caller, event="connector.consent_revoked",
                             resource_type="connector", resource_id=row["connector_id"], decision="allow",
                             subject_id=context.initiator_user_id,
                             reason_code=f"{row['scope']}_{'agent' if row['agent_id'] else 'all'}",
                             payload_digest=content_digest({"consent_id": row["consent_id"], "agent_id": row["agent_id"]}))
        return len(removed)

    def _member_conversation(self, org_id: str, principal_id: str, conversation_id: str) -> None:
        try:
            conversation = self.services._conversation(org_id, conversation_id)
        except NotFound:
            raise NotFound(conversation_id) from None
        if not self.services._is_conversation_member(org_id, principal_id, conversation):
            raise NotFound(conversation_id)

"""Yêu cầu sửa Template gửi admin duyệt (Spec 057).

- **Mô hình:** yêu cầu là proposal `template.change` trên một run nền tảng (`agent_id = platform:template-change`,
  không request/conversation), dùng chung bảng `proposals`/`decisions` và route `POST /approvals/{id}/decisions` như
  mọi phiếu duyệt trong hội thoại. Khác duy nhất: người duyệt là admin (người có quyền ghi của thao tác) thay cho
  requester, nên `approver_ref` = `template-admins:<org_id>` và route decision kiểm gate của thao tác (§1).
- **Quyền gửi:** `template.propose` trên `org:<org_id>` + gate đọc của mục sửa. Người đã có quyền ghi lưu trực tiếp
  (409 `template_change_direct_save`).
- **Duyệt không cấp quyền:** worker áp bằng đúng service ghi trực tiếp, caller = người duyệt, `Idempotency-Key` =
  `tcr:<proposal_id>:r<revision>` (áp lại sau khi worker chết giữa chừng replay đúng receipt, không thêm version).
- Về sau agent đề xuất `template.change` trên chính run của hội thoại; bước áp ở đây giữ nguyên, chỉ thêm resume graph
  (Spec 057 §8).
"""

import hashlib
import json
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import and_, insert, select, update

from api.errors import ApiError
from api.schemas.configuration import CreateAgentCommand, CreateConfigurationRevisionCommand, SetAgentStatusCommand
from api.schemas.connectors import DisableConnectorCommand, EnableConnectorCommand
from api.schemas.role_config import CreateRoleCommand, DeleteRoleCommand, UpdateRoleCommand
from domain.approval import TEMPLATE_CHANGE_ACTION, ProposalStatus
from domain.canonical import canonical_json, proposal_content_digest
from governance.auth.actions import Action, ResourceType
from persistence.audit import append_audit
from persistence.schema import decisions, execution_scopes, idempotency_keys, principals, proposals, runs
from runtime_config import demo_features_allowed, positive_number
from task_services.platform import Conflict, Denied, NotFound
from template.errors import TemplateNotConfigured
from template.repository import current_pin, load_template

logger = logging.getLogger(__name__)

# Run nền tảng của yêu cầu gửi từ màn hình: không có agent/graph; worker áp thay đổi rồi đóng run (§5).
TEMPLATE_CHANGE_AGENT = "platform:template-change"
APPROVER_PREFIX = "template-admins:"
LIST_LIMIT = 100
_SUBMIT_OPERATION = "template_change.request"

Operation = Literal["role.create", "role.update", "role.delete", "agent.configure", "agent.create",
                    "agent.set_status", "connector.enable", "connector.disable"]


def approver_ref(org_id: str) -> str:
    return f"{APPROVER_PREFIX}{org_id}"


def is_template_change(action: str) -> bool:
    return action == TEMPLATE_CHANGE_ACTION


# --- Thao tác (Spec 057 §2) ---


def _roles():
    from task_services.role_config import RoleConfigServices
    return RoleConfigServices


def _agent_config():
    from task_services.agent_configuration import AgentConfigurationServices
    return AgentConfigurationServices


def _lifecycle():
    from task_services.agent_lifecycle import AgentLifecycleServices
    return AgentLifecycleServices


def _connectors():
    from task_services.connectors import ConnectorServices
    return ConnectorServices


@dataclass(frozen=True)
class OperationSpec:
    """Một thao tác sửa Template: schema `body` (đúng command của route ghi trực tiếp), gate của admin, gate đọc của người
    gửi, cách kiểm `target` lúc gửi và service áp."""

    command: type[BaseModel]
    kind: Literal["role", "agent", "connector"]
    gate: tuple[Action, ResourceType, Literal["org", "target"]]
    title: str
    # `exists`: target phải có trong Template hiện hành; `new`: target lấy từ body (tạo mới); None: kiểm lúc áp.
    target_rule: Literal["exists", "new"] | None
    apply: Callable[[Any, str, str, Any, str], dict[str, Any]]
    read: tuple[Action, ResourceType, Literal["org", "target"]] | None = None
    new_target_field: str | None = None


_ROLE_GATE = (Action.ROLE_MANAGE, ResourceType.ROLE, "org")
_ROLE_READ = (Action.ADMIN_VIEW, ResourceType.ADMIN, "org")
_AGENT_GATE = (Action.AGENT_CONFIGURE, ResourceType.AGENT, "target")
_AGENT_READ = (Action.AGENT_READ, ResourceType.AGENT, "target")
_CONNECTOR_GATE = (Action.CONNECTOR_MANAGE, ResourceType.CONNECTOR, "org")

OPERATIONS: dict[str, OperationSpec] = {
    "role.create": OperationSpec(
        CreateRoleCommand, "role", _ROLE_GATE, "Tạo role {target}", "new",
        lambda s, caller, target, body, key: _roles()(s).create(caller, body, key),
        read=_ROLE_READ, new_target_field="role_id"),
    "role.update": OperationSpec(
        UpdateRoleCommand, "role", _ROLE_GATE, "Sửa role {target}", "exists",
        lambda s, caller, target, body, key: _roles()(s).update(caller, target, body, key), read=_ROLE_READ),
    "role.delete": OperationSpec(
        DeleteRoleCommand, "role", _ROLE_GATE, "Xóa role {target}", "exists",
        lambda s, caller, target, body, key: _roles()(s).delete(caller, target, body.expected_template_version, key),
        read=_ROLE_READ),
    "agent.configure": OperationSpec(
        CreateConfigurationRevisionCommand, "agent", _AGENT_GATE, "Sửa cấu hình agent {target}", "exists",
        lambda s, caller, target, body, key: _agent_config()(s).save(caller, target, body, key), read=_AGENT_READ),
    "agent.create": OperationSpec(
        CreateAgentCommand, "agent", (Action.AGENT_CREATE, ResourceType.AGENT, "org"), "Tạo agent {target}", "new",
        lambda s, caller, target, body, key: _lifecycle()(s).create(caller, body, key), new_target_field="member_id"),
    "agent.set_status": OperationSpec(
        SetAgentStatusCommand, "agent", _AGENT_GATE, "Bật/tắt agent {target}", "exists",
        lambda s, caller, target, body, key: _lifecycle()(s).set_status(caller, target, body, key), read=_AGENT_READ),
    "connector.enable": OperationSpec(
        EnableConnectorCommand, "connector", _CONNECTOR_GATE, "Bật connector {target}", None,
        lambda s, caller, target, body, key: _connectors()(s).enable(caller, target, body, key)),
    "connector.disable": OperationSpec(
        DisableConnectorCommand, "connector", _CONNECTOR_GATE, "Tắt connector {target}", None,
        lambda s, caller, target, body, key: _connectors()(s).disable(caller, target, body, key)),
}


class Gate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    action: Action
    resource_type: ResourceType
    resource_id: str


class TemplateChangePayload(BaseModel):
    """Payload của proposal `template.change` (thuộc digest, bất biến theo revision)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str
    summary: str = Field(default="", max_length=2000)
    operation: Operation
    target: str = Field(min_length=1, max_length=63)
    body: dict[str, Any]
    base_template_version: int = Field(ge=1)
    gate: Gate


def _gate(spec: OperationSpec, org_id: str, target: str) -> Gate:
    action, resource_type, scope = spec.gate
    return Gate(action=action, resource_type=resource_type, resource_id=org_id if scope == "org" else target)


def _digest(payload: Any) -> str:
    return hashlib.sha256(canonical_json(payload).encode()).hexdigest()


def _approval_ttl() -> timedelta:
    # Cùng cấu hình với proposal của harness (T08, bắt buộc, không có giá trị mặc định).
    return timedelta(hours=positive_number("CAI_APPROVAL_TTL_HOURS"))


def _command(spec: OperationSpec, body: dict[str, Any]) -> BaseModel:
    try:
        return spec.command.model_validate(body)
    except ValidationError as exc:
        raise ApiError(422, "invalid_configuration", str(exc)) from exc


def _status(proposal_status: str, run_status: str, output: dict | None, failure: dict | None) -> str:
    """Trạng thái yêu cầu suy ra từ proposal + run (Spec 057 §3)."""
    if run_status == "succeeded":
        return "applied"
    if run_status == "cancelled":
        return "rejected"
    if run_status == "failed":
        return "expired" if (failure or {}).get("code") == "approval_expired" else "failed"
    if proposal_status == ProposalStatus.APPROVED.value:
        return "approved"
    if proposal_status in {ProposalStatus.REJECTED.value, ProposalStatus.SUPERSEDED.value}:
        return "rejected"
    return "pending"


class TemplateChangeServices:
    def __init__(self, services) -> None:
        self.services = services
        self.engine = services.engine

    # --- Quyền ---

    def _probe(self, context, action: Action, resource_type: ResourceType, resource_id: str,
               digest: str | None = None) -> bool:
        """Probe có audit (như `can_manage` của Spec 056); action effect cần digest nên dùng digest probe."""
        try:
            self.services.authorize(context, action, resource_type, resource_id,
                                    payload_digest=digest or _digest({"operation": f"{action.value}.probe"}))
        except Denied:
            return False
        return True

    def can_propose(self, caller: str) -> bool:
        context = self.services.viewer(caller)
        return demo_features_allowed() and self._probe(context, Action.TEMPLATE_PROPOSE, ResourceType.TEMPLATE,
                                                       context.org_id)

    def holds_gate(self, context, gate: Gate, digest: str | None = None) -> bool:
        return self._probe(context, gate.action, gate.resource_type, gate.resource_id, digest)

    # --- Gửi yêu cầu ---

    def submit(self, caller: str, operation: str, target: str | None, body: dict[str, Any], summary: str,
               idempotency_key: str) -> dict[str, Any]:
        context = self.services.viewer(caller)
        if not demo_features_allowed():
            raise Denied("demo_configuration_only")
        org = context.org_id
        spec = OPERATIONS.get(operation)
        if spec is None:
            raise ApiError(422, "invalid_configuration", f"Thao tác '{operation}' không được hỗ trợ.")
        command = _command(spec, body)
        normalized = command.model_dump(mode="json", exclude_unset=True)
        if spec.new_target_field is not None:
            derived = getattr(command, spec.new_target_field)
            if target not in (None, "", derived):
                raise ApiError(422, "invalid_configuration", f"target phải trùng {spec.new_target_field} trong body.")
            target = derived
        if not target:
            raise ApiError(422, "invalid_configuration", "Thiếu target của thao tác.")
        request_digest = _digest({"operation": operation, "target": target, "body": normalized, "summary": summary})
        gate = _gate(spec, org, target)
        if self.holds_gate(context, gate):
            raise ApiError(409, "template_change_direct_save",
                           "Bạn có quyền sửa trực tiếp nên không cần gửi yêu cầu duyệt.")
        self.services.authorize(context, Action.TEMPLATE_PROPOSE, ResourceType.TEMPLATE, org,
                                payload_digest=request_digest)
        if spec.read is not None:
            action, resource_type, scope = spec.read
            self.services.authorize(context, action, resource_type, org if scope == "org" else target)
        replay = self._replay(org, caller, idempotency_key, request_digest)
        if replay is not None:
            return replay
        with self.engine.begin() as conn:
            pin = current_pin(conn, org)
            if pin is None:
                raise TemplateNotConfigured(org)
            template = load_template(conn, org, pin.version)
            self._check_target(spec, template, target)
            replay = self._replay(org, caller, idempotency_key, request_digest, conn=conn)
            if replay is not None:
                return replay
            payload = TemplateChangePayload(
                title=spec.title.format(target=target), summary=summary.strip(), operation=operation, target=target,
                body=normalized, base_template_version=pin.version, gate=gate,
            ).model_dump(mode="json")
            suffix = uuid.uuid4().hex
            proposal_id, run_id, scope_ref = f"tcr_{suffix}", f"run_tcr_{suffix}", f"scope_tcr_{suffix}"
            recipient = f"{spec.kind}:{target}"
            digest = proposal_content_digest(action=TEMPLATE_CHANGE_ACTION, recipient_ref=recipient,
                                             canonical_payload=payload)
            proposal = {"proposal_id": proposal_id, "revision": 1, "run_id": run_id, "action": TEMPLATE_CHANGE_ACTION,
                        "recipient_ref": recipient, "payload": payload}
            conn.execute(insert(execution_scopes).values(scope_ref=scope_ref, org_id=org, initiator_user_id=caller))
            conn.execute(insert(runs).values(
                run_id=run_id, org_id=org, initiator_id=caller, agent_id=TEMPLATE_CHANGE_AGENT,
                execution_scope_ref=scope_ref, objective=payload["title"], status="waiting_human",
                wait_reason="approval", wait_id=proposal_id, wait_revision=1, proposal=proposal))
            # Cùng dạng dòng với `PgApprovalStore.create_proposal` (digest, payload_ref, hạn duyệt), trong cùng transaction
            # với run. Không notification vì người duyệt là nhóm admin chứ không phải một principal (Spec 057 §9).
            conn.execute(insert(proposals).values(
                proposal_id=proposal_id, revision=1, org_id=org, run_id=run_id, action=TEMPLATE_CHANGE_ACTION,
                recipient_ref=recipient, approver_ref=approver_ref(org), payload_ref=f"{proposal_id}/r1",
                payload=payload, content_digest=digest, expires_at=datetime.now(UTC) + _approval_ttl()))
            response = {"proposal_id": proposal_id, "run_id": run_id, "status": "pending", "title": payload["title"]}
            conn.execute(insert(idempotency_keys).values(
                org_id=org, requester_id=caller, operation=_SUBMIT_OPERATION, idempotency_key=idempotency_key,
                payload_digest=request_digest, result_ref=response))
            append_audit(conn, org_id=org, actor_id=caller, event="template_change.requested",
                         resource_type="approval", resource_id=proposal_id, decision="allow", run_id=run_id,
                         reason_code=operation, payload_digest=digest)
        return response

    @staticmethod
    def _check_target(spec: OperationSpec, template, target: str) -> None:
        if spec.target_rule is None:
            return
        if spec.kind == "role":
            exists = any(role.role_id == target for role in template.roles)
        else:
            exists = any(agent.member_id == target for agent in template.agents)
        if spec.target_rule == "exists" and not exists:
            raise NotFound(f"{spec.kind}:{target}")
        if spec.target_rule == "new" and exists:
            raise Conflict(f"'{target}' đã tồn tại trong Template.")

    def _replay(self, org, caller, key, digest, *, conn=None):
        k = idempotency_keys.c
        statement = select(idempotency_keys).where(k.org_id == org, k.requester_id == caller,
                                                   k.operation == _SUBMIT_OPERATION, k.idempotency_key == key)
        if conn is None:
            with self.engine.connect() as own:
                previous = own.execute(statement).one_or_none()
        else:
            previous = conn.execute(statement).one_or_none()
        if previous is None:
            return None
        if previous.payload_digest != digest:
            raise Conflict("Idempotency-Key đã được dùng cho yêu cầu khác.")
        return previous.result_ref

    # --- Danh sách ---

    def listing(self, caller: str, status: str | None = None) -> dict[str, Any]:
        """`admin.view` → mọi yêu cầu của org; chỉ `template.propose` → yêu cầu của chính mình; không có → 403."""
        context = self.services.viewer(caller)
        org = context.org_id
        if self._probe(context, Action.ADMIN_VIEW, ResourceType.ADMIN, org):
            own_only = False
        else:
            self.services.authorize(context, Action.TEMPLATE_PROPOSE, ResourceType.TEMPLATE, org,
                                    payload_digest=_digest({"operation": "template_change.list"}))
            own_only = True
        statement = (
            select(proposals, runs.c.initiator_id, runs.c.status.label("run_status"), runs.c.output,
                   runs.c.failure, runs.c.updated_at.label("run_updated_at"),
                   principals.c.display_name.label("initiator_name"))
            .select_from(proposals.join(runs, and_(runs.c.org_id == proposals.c.org_id,
                                                   runs.c.run_id == proposals.c.run_id))
                         .outerjoin(principals, and_(principals.c.org_id == runs.c.org_id,
                                                     principals.c.principal_id == runs.c.initiator_id)))
            .where(proposals.c.org_id == org, proposals.c.action == TEMPLATE_CHANGE_ACTION)
            .order_by(proposals.c.created_seq.desc())
            .limit(5 * LIST_LIMIT)
        )
        if own_only:
            statement = statement.where(runs.c.initiator_id == caller)
        with self.engine.connect() as conn:
            rows = conn.execute(statement).all()
            decided = {(row.proposal_id, row.revision): row for row in conn.execute(
                select(decisions).where(decisions.c.org_id == org,
                                        decisions.c.proposal_id.in_([row.proposal_id for row in rows])))}
        gates: dict[Gate, bool] = {}
        items = []
        for row in rows:
            item_status = _status(row.status, row.run_status, row.output, row.failure)
            if status and item_status != status:
                continue
            payload = row.payload
            gate = Gate.model_validate(payload["gate"])
            can_decide = False
            if item_status == "pending" and row.initiator_id != caller and demo_features_allowed():
                if gate not in gates:
                    gates[gate] = self.holds_gate(context, gate)
                can_decide = gates[gate]
            decision = decided.get((row.proposal_id, row.revision))
            items.append({
                "proposal_id": row.proposal_id, "revision": row.revision, "expected_version": row.version,
                "run_id": row.run_id, "status": item_status, "title": payload["title"], "summary": payload["summary"],
                "operation": payload["operation"], "target": payload["target"], "body": payload["body"],
                "base_template_version": payload["base_template_version"],
                "gate_action": payload["gate"]["action"],
                "requester_id": row.initiator_id, "requester_name": row.initiator_name,
                "created_at": row.created_at, "expires_at": row.expires_at, "updated_at": row.run_updated_at,
                "decision": None if decision is None else {
                    "actor_id": decision.actor_id, "choice": decision.choice, "comment": decision.comment,
                    "created_at": decision.created_at},
                "result": _result(row.output, row.failure),
                "can_decide": can_decide,
            })
            if len(items) >= LIST_LIMIT:
                break
        return {"items": items, "can_propose": own_only or self.can_propose(caller)}

    # --- Phiếu duyệt (route approval chung) ---

    def authorize_view(self, context, verified_user_id: str, proposal: dict[str, Any], initiator_id: str) -> None:
        """`GET /approvals/{id}` của phiếu `template.change`: người gửi (owner rule `approval.read`) hoặc người giữ gate."""
        if verified_user_id == initiator_id:
            self.services.authorize(context, Action.APPROVAL_READ, ResourceType.APPROVAL, initiator_id)
            return
        gate = Gate.model_validate(proposal["payload"]["gate"])
        self.services.authorize(context, gate.action, gate.resource_type, gate.resource_id,
                                payload_digest=proposal["content_digest"])

    def authorize_decision(self, context, verified_user_id: str, proposal, plan: dict[str, Any] | None) -> None:
        """Decision trên phiếu `template.change` (Spec 057 §1): demo only, không tự duyệt, không kèm bản sửa, người
        quyết định phải giữ gate của thao tác (bind digest của proposal, có audit)."""
        if not demo_features_allowed():
            raise Denied("demo_configuration_only")
        with self.engine.connect() as conn:
            row = conn.execute(select(runs.c.initiator_id, proposals.c.payload).select_from(
                proposals.join(runs, and_(runs.c.org_id == proposals.c.org_id, runs.c.run_id == proposals.c.run_id)))
                .where(proposals.c.org_id == context.org_id, proposals.c.proposal_id == proposal.proposal_id,
                       proposals.c.revision == proposal.revision)).one()
        if row.initiator_id == verified_user_id:
            self.services.audit_membership_denial(context, "template_change_self_approval", resource_type="approval",
                                                  resource_id=proposal.proposal_id)
            raise Denied("template_change_self_approval")
        if plan is not None:
            raise ApiError(422, "invalid_decision", "Phiếu sửa Template không nhận bản sửa kèm quyết định.")
        gate = Gate.model_validate(row.payload["gate"])
        self.services.authorize(context, gate.action, gate.resource_type, gate.resource_id,
                                payload_digest=proposal.content_digest)

    # --- Worker: áp thay đổi đã duyệt (§5) ---

    def apply_decided(self, org_id: str | None = None) -> list[dict[str, Any]]:
        """Run nền tảng đang chờ duyệt mà proposal đúng wait đã có decision: approve → áp bằng quyền người duyệt; reject /
        revise → đóng run. Lỗi bất ngờ của một yêu cầu chỉ log, run giữ nguyên để lượt sau thử lại."""
        statement = (
            select(runs.c.run_id, runs.c.org_id, runs.c.initiator_id, proposals.c.proposal_id, proposals.c.revision,
                   proposals.c.payload, proposals.c.content_digest, decisions.c.actor_id, decisions.c.choice,
                   decisions.c.comment)
            .select_from(runs.join(proposals, and_(proposals.c.org_id == runs.c.org_id,
                                                   proposals.c.run_id == runs.c.run_id,
                                                   proposals.c.proposal_id == runs.c.wait_id,
                                                   proposals.c.revision == runs.c.wait_revision))
                         .join(decisions, and_(decisions.c.org_id == proposals.c.org_id,
                                               decisions.c.proposal_id == proposals.c.proposal_id,
                                               decisions.c.revision == proposals.c.revision)))
            .where(runs.c.agent_id == TEMPLATE_CHANGE_AGENT, runs.c.status == "waiting_human",
                   runs.c.wait_reason == "approval", proposals.c.action == TEMPLATE_CHANGE_ACTION)
            .order_by(decisions.c.created_seq)
        )
        if org_id is not None:
            statement = statement.where(runs.c.org_id == org_id)
        with self.engine.connect() as conn:
            rows = conn.execute(statement).all()
        results = []
        for row in rows:
            try:
                results.append(self._apply_one(row))
            except Exception:
                logger.exception("áp yêu cầu sửa Template %s lỗi; thử lại ở lượt sau", row.proposal_id)
        return [result for result in results if result is not None]

    def _apply_one(self, row) -> dict[str, Any] | None:
        payload = TemplateChangePayload.model_validate(row.payload)
        if row.choice != "approve":
            output = {"outcome": "rejected", "choice": row.choice, "comment": row.comment}
            return self._finish(row, "cancelled", output=output, failure=None, event=None)
        spec = OPERATIONS[payload.operation]
        command = spec.command.model_validate(payload.body)
        key = f"tcr:{row.proposal_id}:r{row.revision}"
        try:
            receipt = spec.apply(self.services, row.actor_id, payload.target, command, key)
        except Conflict as exc:
            message = str(exc)
            code = "template_changed" if ("version mới" in message or "đã được sửa" in message) else "conflict"
            return self._failed(row, code, message)
        except Denied as exc:
            return self._failed(row, "permission_denied", f"Người duyệt không còn quyền áp thay đổi ({exc.reason_code}).")
        except (NotFound, TemplateNotConfigured) as exc:
            return self._failed(row, "not_found", f"Không còn đối tượng để sửa ({exc}).")
        except ApiError as exc:
            code = "invalid_configuration" if exc.status_code == 422 else exc.code
            return self._failed(row, code, exc.message)
        receipt = receipt if isinstance(receipt, dict) else dict(receipt)
        version = receipt.get("template_version")
        if version is None:
            with self.engine.connect() as conn:
                pin = current_pin(conn, row.org_id)
            version = pin.version if pin is not None else None
        output = {"outcome": "applied", "template_version": version, "receipt": _json_safe(receipt)}
        return self._finish(row, "succeeded", output=output, failure=None, event="template_change.applied",
                            reason=f"template_version_{version}")

    def _failed(self, row, code: str, message: str) -> dict[str, Any] | None:
        return self._finish(row, "failed", output=None, failure={"code": code, "message": message},
                            event="template_change.failed", reason=code)

    def _finish(self, row, status: str, *, output, failure, event: str | None, reason: str | None = None):
        """CAS `waiting_human` → kết thúc; worker khác đã đóng run thì bỏ qua (áp lại là replay idempotent)."""
        with self.engine.begin() as conn:
            closed = conn.execute(
                update(runs).where(runs.c.org_id == row.org_id, runs.c.run_id == row.run_id,
                                   runs.c.status == "waiting_human", runs.c.wait_id == row.proposal_id,
                                   runs.c.wait_revision == row.revision)
                .values(status=status, wait_reason=None, wait_id=None, wait_revision=None, output=output,
                        failure=failure, last_decision={"choice": row.choice, "comment": row.comment},
                        version=runs.c.version + 1, updated_at=datetime.now(UTC))
                .returning(runs.c.run_id)).one_or_none()
            if closed is None:
                return None
            if event is not None:
                append_audit(conn, org_id=row.org_id, actor_id=row.actor_id, event=event, resource_type="approval",
                             resource_id=row.proposal_id, decision="allow" if status == "succeeded" else "failed",
                             run_id=row.run_id, reason_code=reason, payload_digest=row.content_digest,
                             subject_id=row.initiator_id)
        return {"proposal_id": row.proposal_id, "run_id": row.run_id, "status": status}


def _result(output: dict | None, failure: dict | None) -> dict[str, Any] | None:
    if failure:
        return {"code": failure.get("code"), "message": failure.get("message"), "template_version": None}
    if output and output.get("outcome") == "applied":
        return {"code": None, "message": None, "template_version": output.get("template_version")}
    return None


def _json_safe(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))

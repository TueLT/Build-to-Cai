"""Interface cho phần cần persistence/identity; framework chỉ phụ thuộc Protocol, chưa có DB."""

from collections.abc import Callable
from typing import Any, Protocol

from governance.approvals.records import ProposalRecord
from governance.auth.actions import Action
from governance.auth.context import ExecutionContext, ExecutionScope, ResourceRef
from governance.auth.decision import Decision
from governance.auth.policy import PolicyDocument

# Hàm digest canonical payload theo Spec 004; được inject, governance không tự serialize.
PayloadDigest = Callable[[Any], str]


class ScopeLookup(Protocol):
    def resolve_scope(self, org_id: str, scope_ref: str) -> ExecutionScope | None:
        """Trả scope hiện hành hoặc None khi không resolve được; None luôn dẫn tới deny."""
        ...


class Authorizer(Protocol):
    def authorize(
        self,
        context: ExecutionContext,
        action: Action | str,
        resource: ResourceRef,
        payload_digest: str | None = None,
    ) -> Decision:
        """Một action/resource mỗi lần; không raise, lỗi phải thành deny."""
        ...


class ContextResolver(ScopeLookup, Protocol):
    """Dựng context từ identity đã xác minh và durable records; không tin input client.

    Mỗi lần dequeue/resume/đọc lại phải resolve lại context hiện hành; pin config không pin quyền.
    Routine dùng creator hiện hành làm initiator, không có system authority độc lập.
    """

    def resolve_run_context(self, org_id: str, run_id: str) -> ExecutionContext | None:
        """Context agent execution từ run record (initiator, agent, execution_scope_ref)."""
        ...

    def resolve_viewer_context(self, org_id: str, verified_user_id: str) -> ExecutionContext | None:
        """Context human không run/task, dùng cho GET và recipient check."""
        ...


class PolicyRepository(Protocol):
    """Lưu policy document có version; không cho sửa tại chỗ một version đã phát hành."""

    def current_policy(self, org_id: str) -> PolicyDocument:
        """Policy hiện hành; lỗi đọc phải raise để caller deny, không trả policy rỗng thay thế."""
        ...

    def get_policy(self, org_id: str, policy_version: str) -> PolicyDocument | None:
        """Tra đúng version để audit/giải thích decision cũ."""
        ...


class ApprovalStore(Protocol):
    """Lưu proposal/decision; decision append-only, expected_version ngăn race."""

    def get_proposal(self, org_id: str, proposal_id: str, revision: int) -> ProposalRecord | None:
        ...

    def load_approved_payload(self, org_id: str, payload_ref: str) -> Any:
        """Payload immutable đã approve; gate recompute digest từ đây, không dùng summary."""
        ...

    def append_decision(
        self,
        org_id: str,
        proposal_id: str,
        revision: int,
        actor_id: str,
        choice: str,
        expected_version: int,
        comment: str | None = None,
    ) -> ProposalRecord:
        """Ghi human decision; version lệch phải raise conflict, không overwrite."""
        ...


class AuditSink(Protocol):
    """Bằng chứng an toàn: không raw data/credential, không expose matched_policy ra FE.

    Effect: evidence + pending intent phải durable cùng transaction trước effect; method raise
    thì caller KHÔNG được thực hiện effect. Read-path audit failure semantics còn mở (T08).
    """

    def record_effect_intent(
        self,
        context: ExecutionContext,
        action: Action,
        resource: ResourceRef,
        decision: Decision,
        payload_digest: str,
    ) -> None:
        ...

    def record_read(
        self,
        context: ExecutionContext,
        action: Action,
        resource: ResourceRef,
        decision: Decision,
    ) -> None:
        ...

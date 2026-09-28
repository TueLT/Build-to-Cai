"""SSE wire event (Spec 004 §5).

Wire envelope bỏ `org_id` so với internal envelope. Payload chỉ mang ref/identity
để FE đọc lại view; không mang raw checkpoint/source/policy data.
"""

from typing import Annotated, Literal, get_args

from pydantic import Field, model_validator

from api.schemas.common import (
    ContractModel,
    OpaqueId,
    Revision,
    Sequence,
    UtcDatetime,
    Version,
)
from api.schemas.enums import RunStatus, WaitReason


class WireEventBase(ContractModel):
    """Envelope chung; có đúng một trong aggregate_version hoặc sequence."""

    event_id: OpaqueId
    schema_version: str = Field(min_length=1)
    aggregate_type: str = Field(min_length=1)
    aggregate_id: OpaqueId
    aggregate_version: Version | None = None
    sequence: Sequence | None = None
    occurred_at: UtcDatetime
    correlation_id: OpaqueId
    causation_id: OpaqueId | None = None

    @model_validator(mode="after")
    def _version_xor_sequence(self) -> "WireEventBase":
        if (self.aggregate_version is None) == (self.sequence is None):
            raise ValueError("cần đúng một trong aggregate_version hoặc sequence")
        return self


class RequestStatusChangedPayload(ContractModel):
    request_id: OpaqueId
    version: Version
    conversation_id: OpaqueId
    run_id: OpaqueId | None = None


class RunStatusChangedPayload(ContractModel):
    run_id: OpaqueId
    version: Version
    status: RunStatus
    wait_reason: WaitReason | None = None


class AssignmentCompletedPayload(ContractModel):
    """Assignment có kết quả; human task (Spec 009 §3) không có child run mà có task_id."""

    assignment_id: OpaqueId
    child_run_id: OpaqueId | None = None
    parent_run_id: OpaqueId
    task_id: OpaqueId | None = None
    assignee_kind: Literal["agent", "user"] = "agent"


class ApprovalPayload(ContractModel):
    proposal_id: OpaqueId
    revision: Revision


class EffectStatusChangedPayload(ContractModel):
    effect_id: OpaqueId
    proposal_id: OpaqueId
    proposal_revision: Revision
    version: Version


class MessageCreatedPayload(ContractModel):
    conversation_id: OpaqueId
    message_id: OpaqueId
    sequence: Sequence


class TaskPayload(ContractModel):
    task_id: OpaqueId
    version: Version


class NotificationCreatedPayload(ContractModel):
    notification_id: OpaqueId
    sequence: Sequence


class RoutinePayload(ContractModel):
    """Cấu hình routine đổi (tạo/sửa, seed Template); FE đọc lại RoutineView theo quyền."""

    routine_id: OpaqueId
    version: Version


class RequestStatusChangedEvent(WireEventBase):
    event_type: Literal["request.status_changed"]
    payload: RequestStatusChangedPayload


class RunStatusChangedEvent(WireEventBase):
    event_type: Literal["run.status_changed"]
    payload: RunStatusChangedPayload


class AssignmentCompletedEvent(WireEventBase):
    event_type: Literal["assignment.completed"]
    payload: AssignmentCompletedPayload


class ApprovalRequestedEvent(WireEventBase):
    event_type: Literal["approval.requested"]
    payload: ApprovalPayload


class ApprovalDecidedEvent(WireEventBase):
    event_type: Literal["approval.decided"]
    payload: ApprovalPayload


class EffectStatusChangedEvent(WireEventBase):
    event_type: Literal["effect.status_changed"]
    payload: EffectStatusChangedPayload


class MessageCreatedEvent(WireEventBase):
    event_type: Literal["message.created"]
    payload: MessageCreatedPayload


class TaskCreatedEvent(WireEventBase):
    event_type: Literal["task.created"]
    payload: TaskPayload


class TaskStatusChangedEvent(WireEventBase):
    event_type: Literal["task.status_changed"]
    payload: TaskPayload


class NotificationCreatedEvent(WireEventBase):
    event_type: Literal["notification.created"]
    payload: NotificationCreatedPayload


class RoutineChangedEvent(WireEventBase):
    event_type: Literal["routine.changed"]
    payload: RoutinePayload


class StreamReadyFrame(ContractModel):
    """Control frame: server xác nhận subscription ready ở cursor hợp lệ."""

    frame_type: Literal["ready"]
    cursor: OpaqueId


class StreamResetRequiredFrame(ContractModel):
    """Control frame: cursor unknown/expired hoặc quyền đổi; FE bootstrap lại."""

    frame_type: Literal["reset_required"]


class MessageDeltaFrame(ContractModel):
    """Frame tạm (Spec 020): đoạn chữ câu trả lời cuối đang sinh của run gốc trong conversation.

    Không có `id`/cursor, không lưu outbox, không replay theo `Last-Event-ID`. `stream_id` đổi theo từng
    lượt model (lượt sửa mở stream mới); `seq` tăng dần trong một stream. `done=true` kết thúc stream:
    `final=false` nghĩa là bỏ phần tạm. Tin nhắn hoàn chỉnh (`message.created`) luôn thay thế phần tạm.
    """

    conversation_id: OpaqueId
    run_id: OpaqueId
    stream_id: OpaqueId
    seq: Sequence
    delta: str
    done: bool = False
    final: bool | None = None


EVENT_MODELS: dict[str, type[WireEventBase]] = {
    get_args(model.model_fields["event_type"].annotation)[0]: model
    for model in (
        RequestStatusChangedEvent,
        RunStatusChangedEvent,
        AssignmentCompletedEvent,
        ApprovalRequestedEvent,
        ApprovalDecidedEvent,
        EffectStatusChangedEvent,
        MessageCreatedEvent,
        TaskCreatedEvent,
        TaskStatusChangedEvent,
        NotificationCreatedEvent,
        RoutineChangedEvent,
    )
}

CONTROL_FRAME_MODELS: dict[str, type[ContractModel]] = {
    "ready": StreamReadyFrame,
    "reset_required": StreamResetRequiredFrame,
}

# Frame tạm, không qua outbox (Spec 020).
EPHEMERAL_FRAME_MODELS: dict[str, type[ContractModel]] = {
    "message.delta": MessageDeltaFrame,
}

WireEvent = Annotated[
    RequestStatusChangedEvent
    | RunStatusChangedEvent
    | AssignmentCompletedEvent
    | ApprovalRequestedEvent
    | ApprovalDecidedEvent
    | EffectStatusChangedEvent
    | MessageCreatedEvent
    | TaskCreatedEvent
    | TaskStatusChangedEvent
    | NotificationCreatedEvent
    | RoutineChangedEvent,
    Field(discriminator="event_type"),
]

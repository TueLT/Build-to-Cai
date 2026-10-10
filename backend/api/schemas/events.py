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


# --- Dòng hoạt động của run (Spec 025) ---
# Aggregate là một dòng `run_steps` (`aggregate_type = run_step`, `aggregate_id = step_id`, version tăng mỗi lần đổi).
# Payload chỉ mang ref và dữ liệu rút gọn (args tool tối đa ~200 ký tự, không có kết quả tool, không có tóm tắt suy
# nghĩ); web đọc lại `GET /runs/{run_id}/activity` theo quyền đọc run.

StepOutcomeKind = Literal["tool_call", "delegate", "ask", "effect", "final", "failed"]
ToolCallStatus = Literal["running", "ok", "warning", "error", "denied", "waiting"]


class RunStepPayloadBase(ContractModel):
    step_id: OpaqueId
    # Run gốc của cây: client theo dõi một hội thoại nhận cả bước của run con.
    root_run_id: OpaqueId


class RunStepStartedPayload(RunStepPayloadBase):
    run_id: OpaqueId
    agent_id: OpaqueId
    step_no: Annotated[int, Field(ge=1)]
    # Lượt model đã dùng của cả cây (tính cả lượt này) / trần của cây (Spec 015).
    tree_steps_used: Annotated[int, Field(ge=0)]
    tree_budget: Annotated[int, Field(ge=1)] | None = None
    # Spec 036: token cả cây đã dùng trước bước này / trần token của cây (None khi không có).
    tree_tokens_used: Annotated[int, Field(ge=0)] | None = None
    tree_token_budget: Annotated[int, Field(ge=1)] | None = None
    # Bước này có xin tóm tắt suy nghĩ không (`CAI_REASONING_SUMMARY` khác `off`).
    reasoning: bool = False


class RunStepFinishedPayload(RunStepPayloadBase):
    run_id: OpaqueId
    agent_id: OpaqueId
    step_no: Annotated[int, Field(ge=1)]
    outcome_kind: StepOutcomeKind
    duration_ms: Annotated[int, Field(ge=0)]
    # `step_id` khi bước có tóm tắt suy nghĩ đã lưu (đọc qua GET activity), None khi không có.
    reasoning_summary_ref: OpaqueId | None = None


class ToolCallStartedPayload(RunStepPayloadBase):
    run_id: OpaqueId
    agent_id: OpaqueId
    step_no: Annotated[int, Field(ge=0)]
    tool_id: str
    args_preview: str
    # Spec 054 §3: câu ngắn "đang làm gì" của lời gọi cho dòng "{tên}: {việc}" (chỉ hiển thị, không vào context/evidence);
    # nay platform dựng từ tên tool + args, None với dòng ghi trước spec.
    activity_label: Annotated[str, Field(max_length=80)] | None = None


class ToolCallFinishedPayload(ToolCallStartedPayload):
    status: ToolCallStatus
    quality_flag: str | None = None
    business_status: str | None = None
    result_chars: Annotated[int, Field(ge=0)] | None = None
    duration_ms: Annotated[int, Field(ge=0)]


class SandboxExecPayload(RunStepPayloadBase):
    run_id: OpaqueId
    agent_id: OpaqueId
    call_id: OpaqueId
    code_line: str
    status: Literal["ok", "error"]
    duration_ms: Annotated[int, Field(ge=0)] | None = None


class AssignmentDispatchedPayload(RunStepPayloadBase):
    parent_run_id: OpaqueId
    assignment_id: OpaqueId
    child_run_id: OpaqueId
    target_agent_id: OpaqueId
    objective_preview: str


class RunPlanUpdatedPayload(ContractModel):
    """Spec 054 §3: kế hoạch của run được ghi, tự áp dụng (chế độ `auto`) hoặc đổi trạng thái — kế hoạch tự áp dụng
    không đổi trạng thái run nên `run.status_changed` không đủ. Chỉ ID; web đọc lại `GET /runs/{run_id}/plan`."""

    run_id: OpaqueId
    root_run_id: OpaqueId
    revision: Annotated[int, Field(ge=0)]
    status: Literal["proposed", "revising", "approved", "rejected", "not_approved"]
    approval: Literal["human", "not_required", "auto"] | None = None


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


class RunStepStartedEvent(WireEventBase):
    event_type: Literal["run.step_started"]
    payload: RunStepStartedPayload


class RunStepFinishedEvent(WireEventBase):
    event_type: Literal["run.step_finished"]
    payload: RunStepFinishedPayload


class ToolCallStartedEvent(WireEventBase):
    event_type: Literal["tool.call_started"]
    payload: ToolCallStartedPayload


class ToolCallFinishedEvent(WireEventBase):
    event_type: Literal["tool.call_finished"]
    payload: ToolCallFinishedPayload


class SandboxExecEvent(WireEventBase):
    event_type: Literal["sandbox.exec"]
    payload: SandboxExecPayload


class AssignmentDispatchedEvent(WireEventBase):
    event_type: Literal["assignment.dispatched"]
    payload: AssignmentDispatchedPayload


class RunPlanUpdatedEvent(WireEventBase):
    event_type: Literal["run.plan_updated"]
    payload: RunPlanUpdatedPayload


class StreamReadyFrame(ContractModel):
    """Control frame: server xác nhận subscription ready ở cursor hợp lệ."""

    frame_type: Literal["ready"]
    cursor: OpaqueId


class StreamResetRequiredFrame(ContractModel):
    """Control frame: cursor unknown/expired hoặc quyền đổi; FE bootstrap lại."""

    frame_type: Literal["reset_required"]


class MessageDeltaFrame(ContractModel):
    """Frame tạm (Spec 021): đoạn chữ câu trả lời cuối đang sinh của run gốc trong conversation.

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


class ConversationTypingFrame(ContractModel):
    """Frame tạm (Spec 060): `user_id` đang (`typing=true`) hoặc thôi (`false`) nhập tin trong conversation.

    Không có `id`/cursor, không lưu outbox, không replay; chỉ tới thành viên khác của conversation (không gửi lại cho
    chính người nhập). FE tự hết hạn chỉ báo nếu không nhận được nhịp mới, vì frame có thể bị mất.
    """

    conversation_id: OpaqueId
    user_id: OpaqueId
    typing: bool


class PlanDraftingFrame(ContractModel):
    """Frame tạm (Spec 062 §3): run gốc `run_id` đang soạn kế hoạch (`propose_plan` đang sinh); `steps` là tên các bước
    đã sinh xong theo thứ tự (rỗng khi vừa bắt đầu). Như `message.delta`: không có `id`/cursor, không lưu, không replay;
    mất frame thì web chờ kế hoạch thật (`run.plan_updated`)."""

    conversation_id: OpaqueId
    run_id: OpaqueId
    steps: list[str] = []


class RunReasoningDeltaFrame(ContractModel):
    """Frame tạm (Spec 025): đoạn tóm tắt suy nghĩ đang sinh của bước `step_no` của `run_id` (run gốc hoặc con).

    Như `message.delta`: không có `id`/cursor, không lưu outbox, không replay. `stream_id` đổi theo từng lượt model;
    `seq` tăng dần trong một stream; `done=true` kết thúc stream. Bản đầy đủ lưu theo bước và đọc qua GET activity.
    Tóm tắt suy nghĩ của agent có thể không khớp hoàn toàn hành động.
    """

    conversation_id: OpaqueId
    run_id: OpaqueId
    root_run_id: OpaqueId
    step_no: Annotated[int, Field(ge=1)]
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
        RunStepStartedEvent,
        RunStepFinishedEvent,
        ToolCallStartedEvent,
        ToolCallFinishedEvent,
        SandboxExecEvent,
        AssignmentDispatchedEvent,
        RunPlanUpdatedEvent,
    )
}

CONTROL_FRAME_MODELS: dict[str, type[ContractModel]] = {
    "ready": StreamReadyFrame,
    "reset_required": StreamResetRequiredFrame,
}

# Frame tạm, không qua outbox (Spec 021).
EPHEMERAL_FRAME_MODELS: dict[str, type[ContractModel]] = {
    "message.delta": MessageDeltaFrame,
    "run.reasoning_delta": RunReasoningDeltaFrame,
    "conversation.typing": ConversationTypingFrame,
    "plan.drafting": PlanDraftingFrame,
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
    | RoutineChangedEvent
    | RunStepStartedEvent
    | RunStepFinishedEvent
    | ToolCallStartedEvent
    | ToolCallFinishedEvent
    | SandboxExecEvent
    | AssignmentDispatchedEvent
    | RunPlanUpdatedEvent,
    Field(discriminator="event_type"),
]

"""Kiểu dữ liệu có cấu trúc giữa Runtime, Coordination và các port.

Field theo contract logic Spec 003/004/006 (v0.2). Đây chưa phải schema API/DDL
đã chốt; canonical serializer, digest và enum lỗi còn mở (Spec 004 §1).
"""

from datetime import date, datetime
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- Nguồn, số liệu và evidence (Spec 006 §2) ---


class SourceRef(_Model):
    source_id: str
    connection_ref: str
    # "google" thêm theo ADR 008 (Project Lead duyệt 21/09): Google thay SharePoint làm demo source.
    provider: Literal["sharepoint", "google", "fixture"]
    locator: str | dict[str, str]
    source_version: str
    content_hash: str
    citation_ref: str
    synthetic: bool
    access_ref: str


class MetricQuery(_Model):
    metric_id: str
    window_start: date
    window_end: date
    region_ids: list[str]
    baseline_ref: str | None = None


class MetricWindow(_Model):
    start: date
    end: date


class MetricsResult(_Model):
    status: Literal["ok", "no_data", "denied", "error"]
    metric_id: str
    window: MetricWindow
    region_ids: list[str]
    value: float | None = None
    baseline_value: float | None = None
    delta: float | None = None
    unit: str
    formula_ref: str
    source_refs: list[SourceRef] = []
    row_refs: list[str] = []
    limitations: list[str] = []


class KnowledgeQuery(_Model):
    query: str
    corpus_refs: list[str] = Field(min_length=1)
    filter_refs: list[str] = []


class Evidence(_Model):
    evidence_id: str
    source_ref: SourceRef
    passage_locator: str
    excerpt: str
    retrieved_at: datetime


class KnowledgeResult(_Model):
    # Provenance của retrieval; adapter ghi, model không tự khai capability.
    corpus_refs: list[str] = []
    status: Literal["ok", "no_evidence", "denied", "error"]
    query_id: str
    index_generation: str | None = None
    evidence: list[Evidence] = []
    limitations: list[str] = []


# --- Report và nội dung effect (Spec 006 §5, Spec 009 §5) ---


class Observation(_Model):
    """Điều quan sát được; bắt buộc trỏ tới source đã trả về từ nhánh con."""

    statement: str
    source_refs: list[str]
    metric_id: str | None = None
    formula_ref: str | None = None


class Hypothesis(_Model):
    """Giả thuyết: ghi cơ sở và phần cần xác minh, không phải ground truth."""

    statement: str
    basis: str
    needs_verification: str
    source_refs: list[str] = []


class Report(_Model):
    observations: list[Observation] = []
    hypotheses: list[Hypothesis] = []
    limitations: list[str] = []
    recommended_action: str | None = None
    source_refs: list[str] = []


# Giá trị field riêng của effect: scalar JSON, validate theo `payload_schema` của Template.
EffectFieldValue = str | int | float | bool


class EffectPayload(_Model):
    """Nội dung effect "gửi task/notification tới role" (Spec 009 §5).

    Phần chung của platform: title/summary của task, claim kèm nguồn (checks.py kiểm cite) và
    việc cần làm. `fields` là field riêng của effect type; nội dung task
    `{title, summary, **fields}` được validate theo `payload_schema` trong `effects.yaml`.
    Người nhận nằm ở `recipient_ref` của proposal, không nằm trong payload.
    """

    title: str
    summary: str
    observations: list[Observation] = []
    hypotheses: list[Hypothesis] = []
    limitations: list[str] = []
    requested_followup: str = ""
    source_refs: list[str] = []
    fields: dict[str, EffectFieldValue] = {}


# effect_type theo catalog của Template (`effects.yaml`); validate ở harness, không bằng Literal.
EffectTypeRef = Annotated[str, Field(min_length=1, max_length=64)]


class ProposalDraft(_Model):
    """Nội dung model đề xuất; revision/ID do harness gán, không do model khai."""

    action: EffectTypeRef
    recipient_ref: str
    payload: EffectPayload


class Proposal(_Model):
    proposal_id: str
    run_id: str
    revision: int
    action: EffectTypeRef
    recipient_ref: str
    # Ứng viên người nhận platform đã giải từ role lúc đề xuất (Spec 009 §4); rỗng với org legacy.
    candidates: list[str] = []
    payload: EffectPayload


class DecisionInput(_Model):
    choice: Literal["approve", "reject", "revise"]
    proposal_revision: int
    comment: str | None = None

    @model_validator(mode="after")
    def _revise_needs_feedback(self) -> "DecisionInput":
        if self.choice == "revise" and not self.comment:
            raise ValueError("revise cần feedback trong comment")
        return self


class EffectRequest(_Model):
    """Dữ liệu cho command áp dụng effect (Spec 004 §4, Spec 009 §5)."""

    effect_key: str
    effect_type: EffectTypeRef
    proposal_id: str
    proposal_revision: int
    run_id: str
    source_task_id: str | None
    recipient_ref: str
    payload: EffectPayload


class EffectReceipt(_Model):
    effect_key: str
    # DB giữ cột `effects.handoff_id` (S6); code/API gọi là effect_id.
    effect_id: str
    status: Literal["pending", "waiting_access", "succeeded", "failed"]
    task_ref: str | None = None


# --- Runtime outcome (Spec 004 §4: outcome_kind) ---


class DelegationRequest(_Model):
    delegation_key: str
    target_agent_id: str
    objective: str
    input_refs: list[str] = []
    allowed_scope_ref: str


class ToolRequestOutcome(_Model):
    outcome_kind: Literal["tool_request"] = "tool_request"
    tool: Literal["read_metrics", "retrieve_evidence"]
    metric_query: MetricQuery | None = None
    knowledge_query: KnowledgeQuery | None = None

    @model_validator(mode="after")
    def _query_matches_tool(self) -> "ToolRequestOutcome":
        if self.tool == "read_metrics" and (self.metric_query is None or self.knowledge_query):
            raise ValueError("read_metrics cần đúng metric_query")
        if self.tool == "retrieve_evidence" and (self.knowledge_query is None or self.metric_query):
            raise ValueError("retrieve_evidence cần đúng knowledge_query")
        return self


class DelegateOutcome(_Model):
    outcome_kind: Literal["delegate"] = "delegate"
    assignments: list[DelegationRequest] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_keys(self) -> "DelegateOutcome":
        keys = [a.delegation_key for a in self.assignments]
        if len(keys) != len(set(keys)):
            raise ValueError("delegation_key trùng trong cùng outcome")
        return self


class HumanRequestOutcome(_Model):
    outcome_kind: Literal["human_request"] = "human_request"
    wait_reason: Literal["approval", "access", "input"]
    question: str | None = None
    report: Report | None = None
    proposal: ProposalDraft | None = None

    @model_validator(mode="after")
    def _approval_needs_proposal(self) -> "HumanRequestOutcome":
        if self.wait_reason == "input" and not (self.question or "").strip():
            raise ValueError("wait_reason=input cần câu hỏi")
        if self.wait_reason == "approval" and self.proposal is None:
            raise ValueError("wait_reason=approval cần proposal")
        return self


class FinalOutcome(_Model):
    outcome_kind: Literal["final"] = "final"
    # Chỉ trusted adapter thêm nguồn; không nằm trong schema output của OpenAI.
    source_refs: list[SourceRef] = []
    summary: str | None = None
    report: Report | None = None


class FailureOutcome(_Model):
    outcome_kind: Literal["failure"] = "failure"
    code: str
    message: str


Outcome = Annotated[
    Union[ToolRequestOutcome, DelegateOutcome, HumanRequestOutcome, FinalOutcome, FailureOutcome],
    Field(discriminator="outcome_kind"),
]
OUTCOME_ADAPTER: TypeAdapter[Outcome] = TypeAdapter(Outcome)


class FailureInfo(_Model):
    code: str
    message: str


class ChildResult(_Model):
    """Kết quả một nhánh con, keyed theo assignment_id khi trả về parent."""

    assignment_id: str
    delegation_key: str
    child_run_id: str
    agent_id: str
    status: Literal["succeeded", "failed", "support_requested"]
    summary: str | None = None
    metrics_results: list[MetricsResult] = []
    knowledge_results: list[KnowledgeResult] = []
    support_request: list[DelegationRequest] = []
    failure: FailureInfo | None = None


class HistoryMessage(_Model):
    author_ref: str
    text: str
    source_refs: list[SourceRef] = []


class MemberCard(_Model):
    """Profile danh bạ của member liên quan tới flow (Spec 009 §2).

    Chỉ trường danh bạ mọi member của org đều đọc được; không có instructions/model/tools của
    agent. Đây là dữ liệu tham khảo, không phải quyền hay chỉ dẫn.
    """

    principal_id: str
    kind: Literal["user", "agent"]
    display_name: str
    position: str
    responsibilities: str = ""
    role_ids: list[str] = []
    reports_to: str | None = None
    availability: Literal["available", "unavailable"]
    relations: list[Literal["requester", "approver", "delegate", "effect_candidate"]]


class EffectOption(_Model):
    """Effect mà agent được bind trong Template, kèm ứng viên người nhận đã giải từ role.

    Agent chỉ chọn `recipient_ref` trong `candidates`; 0 hoặc từ 2 ứng viên trở lên thì hỏi
    requester (ADR 009 §3). Dữ liệu tham khảo, không cấp quyền.
    """

    effect_type: str
    description: str = ""
    recipient_role: str
    payload_schema: dict[str, Any]
    candidates: list[MemberCard] = []


class ModelContext(_Model):
    """Context giới hạn cho một lượt model; không mang toàn transcript."""

    run_id: str
    agent_id: str
    phase: Literal["plan", "synthesize", "revise", "repair", "act"]
    objective: str
    input_refs: list[str] = []
    scope_ref: str
    history: list[HistoryMessage] = []
    child_results: dict[str, ChildResult] = {}
    metrics_results: list[MetricsResult] = []
    knowledge_results: list[KnowledgeResult] = []
    proposal: Proposal | None = None
    feedback: str | None = None
    # Chỉ org dùng Template; Context Builder (MemberContextModel) thêm trước model call.
    members: list[MemberCard] = []
    # Chỉ org dùng Template và agent có effect được bind (Spec 009 §5).
    effects: list[EffectOption] = []

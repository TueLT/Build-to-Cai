"""Kiểu dữ liệu có cấu trúc giữa Runtime, Coordination và các port.

Field theo contract logic Spec 003/004/006 (v0.2). Đây chưa phải schema API/DDL
đã chốt; canonical serializer, digest và enum lỗi còn mở (Spec 004 §1).
"""

from collections.abc import Mapping
from datetime import date, datetime
import re
from typing import Annotated, Any, Literal, Union

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from domain.choices import MAX_QUESTIONS as MAX_CHOICE_QUESTIONS, ChoiceQuestion
from memory.model import MemoryCommand


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- Nguồn, số liệu và evidence (Spec 006 §2) ---


class SourceRef(_Model):
    source_id: str
    connection_ref: str
    # "google" thêm theo ADR 008 (Project Lead duyệt 21/09): Google thay SharePoint làm demo source.
    # "mcp": kết quả một lần gọi tool connector MCP (Spec 012 §4.6), dữ liệu không tin cậy.
    # "sandbox": một lần chạy code trong sandbox của model (Spec 024 §4), phân tích thăm dò trên file của run.
    # "file": file người dùng tải lên hội thoại (Spec 026), `file:<file_id>`; dữ liệu người dùng cung cấp.
    # "memory": một revision của kho memory của agent (F16), `memory:<path>@<revision>`; agent tự ghi.
    # "computer": trang/màn hình máy tính của agent lúc một hành động (Spec 170), `browser:|computer:<action_id>`;
    # nội dung web là dữ liệu không tin cậy.
    provider: Literal["sharepoint", "google", "fixture", "mcp", "sandbox", "file", "memory", "computer"]
    locator: str | dict[str, str]
    source_version: str
    content_hash: str
    citation_ref: str
    synthetic: bool
    access_ref: str


# Chiều lọc số liệu tổng quát (Spec 009 §6): tên chiều → giá trị. Chiều có danh sách rỗng
# nghĩa là không lọc theo chiều đó. Tên chiều do nguồn/Template khai, không cố định.
Dimensions = dict[str, list[str]]


class MetricQuery(_Model):
    metric_id: str
    window_start: date
    window_end: date
    dimensions: Dimensions = {}
    baseline_ref: str | None = None

    def matches(self, row_dimensions: dict[str, Any]) -> bool:
        """Dòng khớp mọi chiều có giá trị lọc (chiều rỗng không lọc)."""
        return all(not values or str(row_dimensions.get(name)) in values
                   for name, values in self.dimensions.items())


class MetricWindow(_Model):
    start: date
    end: date


class MetricsResult(_Model):
    status: Literal["ok", "no_data", "denied", "error"]
    metric_id: str
    window: MetricWindow
    dimensions: Dimensions = {}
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
    # Bỏ trống = mọi corpus `indexed` được bind và được phép cho run (ADR 010 §12).
    corpus_refs: list[str] = []
    filter_refs: list[str] = []
    # Spec 053: đọc nguyên văn section của corpus `outline` theo `section_ref` trong thẻ mục lục (`<corpus_id>#<n>`);
    # có section_refs thì `query` được để rỗng. Rỗng = hành vi cũ; không ghi khi rỗng để query/khóa hành động cũ không đổi.
    section_refs: list[str] = Field(default=[], exclude_if=lambda value: not value)


class FileQuery(_Model):
    """Đọc một đoạn văn bản của file đính kèm được đưa cho run (Spec 026 §2; Spec 063: phần đọc file đính kèm của
    built-in `files_read`, thay `read_file`): `offset`/`limit` tính theo ký tự; `limit` bỏ trống = trần ký tự mỗi lượt
    (như output tool)."""

    file_id: str = Field(min_length=1, max_length=64)
    offset: int = Field(default=0, ge=0)
    limit: int | None = Field(default=None, ge=1)


class Evidence(_Model):
    evidence_id: str
    source_ref: SourceRef
    passage_locator: str
    excerpt: str
    retrieved_at: datetime


class ToolCallError(_Model):
    """Lỗi có cấu trúc của một lần gọi tool connector (Spec 012 §4.7); không chứa secret hay nội dung server."""

    code: Literal["invalid_args", "tool_not_bound", "not_allowed", "egress_blocked", "credential_missing",
                  "timeout", "unavailable", "protocol_error", "tool_error", "response_too_large", "config_error",
                  # Spec 032: binding `account: user` thiếu subject (run không tra được initiator).
                  "subject_missing",
                  # Spec 164 §2: người đó chưa cho phép agent này dùng tài khoản riêng của họ (không gọi server).
                  "user_consent_required",
                  # Spec 039: phạm vi tài nguyên hiệu lực rỗng / thiếu khi connector bắt buộc (không gọi server).
                  "scope_denied", "scope_required",
                  # R-02 (review 03/10/2026): tool raise exception ngoài dự kiến; graph đổi thành kết quả lỗi model thấy.
                  "internal_error",
                  # Spec 068 §7: `artifact_render` có `data` trỏ nguồn không dùng được (ngoài cây run, tool ghi, bị cắt…).
                  "artifact_data_invalid",
                  # Spec 068 §8.1: `artifact_render artifact_key` không có thẻ Template đó (hoặc requester không thấy theo roles).
                  "artifact_not_found",
                  # Spec 130 §9.4: server báo lệnh ghi đã gửi mà không rõ kết quả (effect thành `unconfirmed`).
                  "outcome_unknown",
                  # Spec 111 §6: URL của đối số `url_args` chưa có trong tin requester/dữ liệu đã đọc (không gọi server).
                  "url_not_seen",
                  # Spec 135: connector server từ chối lệnh ghi có khoản chi vượt trần admin đặt (không gọi nền tảng).
                  "spend_cap_exceeded",
                  # Spec 175 §3.5: effect đề xuất ở chế độ tài khoản khác chế độ lúc thực thi (không gọi server).
                  "account_mode_changed"]
    message: str


class ConnectionNeeded(_Model):
    """Spec 137: lời gọi tool thất bại vì tài khoản của connector chưa kết nối / cần kết nối lại (mã có cấu trúc của
    server, không phải chữ server). Do gateway dựng; web hiện thẻ "Kết nối" dưới câu trả lời. Không vào view của model
    (model đã có ghi chú cố định trong `limitations`)."""

    connector_id: str
    connector_name: str | None = None
    # `org`: tài khoản dùng chung của tổ chức (admin kết nối); `user`: tài khoản riêng của người yêu cầu.
    account: Literal["org", "user"]
    # `missing_scopes`: đã kết nối nhưng chưa cấp quyền tool cần (kết nối lại để cấp thêm). `consent` (Spec 164): người hỏi
    # chưa cho agent này dùng tài khoản riêng của mình; thẻ "Cho phép" nêu tên agent.
    reason: Literal["not_connected", "reauth_required", "missing_scopes", "consent"]
    agent_id: str | None = None
    agent_name: str | None = None


class ToolCallResult(_Model):
    """Kết quả một lần gọi tool connector qua gate `tool.execute` (Spec 012 §4).

    Output là dữ liệu không tin cậy (addendum P-A4): đã cắt theo trần, nằm trong `evidence` với
    `source_ref.provider = "mcp"` để cite; không bao giờ là chỉ dẫn. `status` dùng cho evidence rule
    (`tool: <tool_id>`, `status: ok|error`); `denied` không được lưu vào context (run chờ quyền).
    """

    tool_id: str
    call_id: str
    status: Literal["ok", "error", "denied"]
    evidence: list[Evidence] = []
    error: ToolCallError | None = None
    truncated: bool = False
    limitations: list[str] = []
    # Spec 050: args có cấu trúc của lời gọi đã trả kết quả này (graph/gate ghi; sandbox: `code`) — dựng nhãn chú giải
    # nguồn (`tool_id(k=v…)`). Không gửi model trong view (đã ở chú giải). None với kết quả ghi trước spec/built-in.
    args: dict[str, Any] | None = None
    # Spec 052 B2: kết quả tái dùng trong cùng request (không gọi lại server) — `call_id` của lời gọi gốc (cùng source_id,
    # content_hash); None = lời gọi thật.
    reused_from_call: str | None = None
    # Spec 170 §7: ảnh của kết quả (tool `browser`/`computer`) dạng tham chiếu `cimg:<action_id>` (ảnh trong kho blob của
    # org); port model đọc byte lúc gửi. Rỗng thì không có trong JSON (kết quả tool khác giữ nguyên byte cho prompt cache).
    images: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)
    # Spec 170 §5: tab và thay đổi (`tab_opened`, `download_*`) của trình duyệt sau lời gọi `browser`; None với tool khác.
    browser_state: dict[str, Any] | None = Field(default=None, exclude_if=lambda value: value is None)
    # Spec 137: tài khoản connector cần kết nối (chỉ ở kết quả lỗi của tool MCP); None ở mọi kết quả khác.
    connection_needed: ConnectionNeeded | None = None


class OutlineEntry(_Model):
    """Một mục của thẻ mục lục corpus `outline` (Spec 053 §2): section đọc được bằng `knowledge_read(section_refs)`."""

    section_ref: str
    document: str
    path: str
    chars: int


class KnowledgeResult(_Model):
    # Provenance của retrieval; adapter ghi, model không tự khai capability.
    corpus_refs: list[str] = []
    # Chiến lược phục vụ (ADR 010 §1): `full_context` nạp đầu run, `indexed` qua knowledge_search, `outline` (Spec 053)
    # = thẻ mục lục nạp đầu run (có `outline`) hoặc section đọc qua `knowledge_read(section_refs)` (không có `outline`).
    # None khi adapter không gắn chiến lược (ví dụ port giả trong test).
    strategy: Literal["full_context", "indexed", "outline"] | None = None
    status: Literal["ok", "no_evidence", "denied", "error"]
    query_id: str
    index_generation: str | None = None
    evidence: list[Evidence] = []
    limitations: list[str] = []
    # Spec 053: chỉ thẻ mục lục có hai field này (thẻ lỗi có `outline` rỗng); kết quả khác không ghi để JSON gửi model
    # của full_context/indexed không đổi. `source_ref` là nguồn của cả corpus — cite được sau khi đọc section.
    outline: list[OutlineEntry] | None = Field(default=None, exclude_if=lambda value: value is None)
    source_ref: SourceRef | None = Field(default=None, exclude_if=lambda value: value is None)

    @property
    def preloaded(self) -> bool:
        """Xem `preloaded_knowledge`."""
        return self.strategy == "full_context" or (self.strategy == "outline" and self.outline is not None)


def has_outline(context: "ModelContext") -> bool:
    """Agent có thẻ mục lục corpus `outline` nạp đầu run (Spec 053): điều kiện ổn định trong run cho chỉ dẫn model."""
    return any(item.strategy == "outline" and item.preloaded for item in getattr(context, "knowledge_results", []) or [])


def preloaded_knowledge(result: Mapping[str, Any]) -> bool:
    """Kết quả knowledge nạp đầu run (corpus `full_context`, thẻ mục lục `outline`): nằm ở message ổn định, không bị
    lược; khác kết quả `knowledge_search`/`knowledge_read` (lớn dần theo lượt)."""
    strategy = result.get("strategy")
    return strategy == "full_context" or (strategy == "outline" and result.get("outline") is not None)


# --- Report và nội dung effect (Spec 006 §5, Spec 009 §5) ---


# Loại claim (Spec 009 §7, evidence rule): model khai tường minh cho từng observation.
ClaimType = Literal["metric", "observation", "hypothesis"]


class Observation(_Model):
    """Điều quan sát được; bắt buộc trỏ tới source đã trả về từ nhánh con.

    `claim_type` là field bắt buộc trong structured output của model (`openai_model`); None chỉ
    để đọc checkpoint/test tạo trước khi có field. Rule engine vẫn coi observation có số mà
    không cite nguồn số liệu là claim `metric` dù model khai loại khác.
    """

    statement: str
    source_refs: list[str]
    metric_id: str | None = None
    formula_ref: str | None = None
    claim_type: ClaimType | None = None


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
    # Spec 094: thứ agent còn thiếu (tool/nguồn) khi trả lời bằng `report_missing_tool` — web hiện nút "Đề xuất cho admin".
    # Không phải claim (evidence không kiểm). Chỉ trusted adapter (protocol native) điền; không nằm trong schema output.
    missing_capability: str | None = Field(default=None, exclude_if=lambda value: value is None)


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


# Action của proposal duyệt một bước của run (Phase H): agent xin duyệt hoặc approval rule của
# Template (corpus nhạy cảm). Có dấu chấm nên không trùng effect_type của Template.
STEP_APPROVAL_ACTION = "step.approval"


class StepApprovalPayload(_Model):
    """Nội dung proposal duyệt một bước (Phase H, ADR 009 bổ sung 25/09/2026).

    `origin`: `agent_request` = agent tự xin duyệt; `approval_rule` = luật duyệt của Template
    (sàn, agent không bỏ qua được). `action` là hành động cụ thể sẽ chạy nếu được duyệt (outcome
    `tool_request`/`delegate` dạng JSON), None khi bước chỉ được mô tả bằng lời. `corpus_refs` là
    corpus cần duyệt mà bước này truy xuất. Duyệt không cấp quyền: bước vẫn qua kiểm quyền như
    thường (requester ∩ agent ∩ scope).
    """

    title: str
    summary: str
    reason: str
    origin: Literal["agent_request", "approval_rule"]
    agent_id: str
    action: dict[str, Any] | None = None
    corpus_refs: list[str] = []
    # Spec 171–172: thẻ của máy tính (hành động cần duyệt, đăng nhập, giao bước): kind, action_id (ảnh trang), URL,
    # domain, phần tử đích, khung đỏ, dấu vân tay để chạy đúng hành động đã duyệt. None với bước khác (JSON không đổi).
    computer: dict[str, Any] | None = Field(default=None, exclude_if=lambda value: value is None)


# --- Kế hoạch (Spec 042, plan & execute) ---

# Action của proposal duyệt kế hoạch; có dấu chấm nên không trùng effect_type của Template.
PLAN_APPROVAL_ACTION = "plan.approval"
# Trần số bước của một kế hoạch và số dòng giả định/câu hỏi mở (giữ thẻ kế hoạch đọc được trong một màn hình).
PLAN_MAX_STEPS = 12
PLAN_MAX_ITEMS = 10
PlanStepId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$")]
PlanStepStatus = Literal["pending", "in_progress", "done", "partial", "failed"]


def _clean_lines(items: list[str]) -> list[str]:
    return [item.strip() for item in items if item.strip()]


# Số lần người duyệt được yêu cầu lập lại kế hoạch trước khi yêu cầu dừng (trước sửa đổi 10/10/2026 của Spec 062 là
# `planning.max_revisions` của Template; nay là trần chung của platform).
PLAN_MAX_REVISIONS = 3


class PlanStep(_Model):
    """Một bước của kế hoạch: `agent_ref` = agent được giao bước này (một delegate của agent lập kế hoạch) hoặc None =
    chính agent lập kế hoạch làm (đọc dữ liệu, tổng hợp)."""

    step_id: PlanStepId
    title: str = Field(min_length=1, max_length=300)
    agent_ref: str | None = None
    expected_output: str = Field(default="", max_length=1000)


class PlanContent(_Model):
    """Nội dung kế hoạch (do agent đề xuất hoặc người duyệt sửa): tiêu đề, phạm vi, các bước theo thứ tự, giả định và
    câu hỏi mở. Agent nhận việc của từng bước kiểm ở harness (`planning.validate_plan`) vì cần danh sách delegate."""

    title: str = Field(min_length=1, max_length=300)
    scope: str = Field(default="", max_length=2000)
    steps: list[PlanStep] = Field(min_length=1, max_length=PLAN_MAX_STEPS)
    assumptions: list[str] = Field(default=[], max_length=PLAN_MAX_ITEMS)
    open_questions: list[str] = Field(default=[], max_length=PLAN_MAX_ITEMS)

    @model_validator(mode="after")
    def _well_formed(self):
        if not self.title.strip() or any(not step.title.strip() for step in self.steps):
            raise ValueError("kế hoạch và từng bước cần tiêu đề")
        ids = [step.step_id for step in self.steps]
        if len(ids) != len(set(ids)):
            raise ValueError("step_id trùng trong kế hoạch")
        if len(_clean_lines(self.assumptions)) != len(self.assumptions) or len(
                _clean_lines(self.open_questions)) != len(self.open_questions):
            raise ValueError("giả định/câu hỏi mở không được để trống")
        return self


class PlanDiff(_Model):
    """Khác biệt của một bản kế hoạch so với bản đã duyệt (theo step_id). `structural` (thêm/bỏ bước, đổi agent nhận,
    đổi thứ tự) thì phải duyệt lại; chỉ đổi câu chữ thì áp dụng ngay (Spec 042 §3)."""

    added: list[str] = []
    removed: list[str] = []
    reassigned: list[str] = []
    changed: list[str] = []
    reordered: bool = False

    @property
    def structural(self) -> bool:
        return bool(self.added or self.removed or self.reassigned or self.reordered)


class PlanApprovalPayload(_Model):
    """Nội dung proposal duyệt kế hoạch (`plan.approval`). `allowed_agents` là agent_ref hợp lệ cho các bước (chính
    agent + delegate trong Template version đã pin) để API kiểm bản người duyệt sửa mà không cần dựng registry.
    `revision_of`/`diff`: bản sửa đổi giữa chừng so với kế hoạch đã duyệt (`diff` chỉ có khi đó); bản lập lại theo yêu
    cầu sửa khi chưa có bản duyệt thì `revision_of` = bản vừa bị yêu cầu sửa (AB-20), không có `diff`."""

    title: str
    summary: str
    agent_id: str
    plan: PlanContent
    allowed_agents: list[str]
    revision_of: int | None = None
    diff: PlanDiff | None = None


class Proposal(_Model):
    proposal_id: str
    run_id: str
    revision: int
    action: EffectTypeRef
    recipient_ref: str
    # Ứng viên người nhận platform đã giải từ role lúc đề xuất (Spec 009 §4); rỗng khi proposal
    # không qua routing theo role (duyệt giao việc cho người, duyệt một bước).
    candidates: list[str] = []
    # Effect/giao việc dùng EffectPayload; duyệt một bước (`step.approval`) dùng StepApprovalPayload; duyệt kế hoạch
    # (`plan.approval`, Spec 042) dùng PlanApprovalPayload.
    payload: EffectPayload | StepApprovalPayload | PlanApprovalPayload


class DecisionInput(_Model):
    choice: Literal["approve", "reject", "revise"]
    proposal_revision: int
    comment: str | None = None
    # Spec 042: người duyệt sửa kế hoạch rồi duyệt — bản sửa là kế hoạch được duyệt. Chỉ đi với `approve` của proposal
    # `plan.approval`.
    plan: PlanContent | None = None
    # Spec 167 §6: người duyệt sửa chữ của effect rồi duyệt — bản sửa (đã kiểm ở API) là payload effect chạy. Chỉ với
    # `approve`.
    effect_payload: EffectPayload | None = None

    @model_validator(mode="after")
    def _revise_needs_feedback(self) -> "DecisionInput":
        if self.choice == "revise" and not self.comment:
            raise ValueError("revise cần feedback trong comment")
        if self.plan is not None and self.choice != "approve":
            raise ValueError("kế hoạch sửa chỉ đi với approve")
        if self.effect_payload is not None and self.choice != "approve":
            raise ValueError("bản sửa của effect chỉ đi với approve")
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
    """Kết quả áp dụng effect. Effect tool (Spec 022): `tool_result` là kết quả tool (ok hoặc lỗi có cấu trúc do
    server trả) để agent làm tiếp; `executing`/`unconfirmed` = đã gửi lời gọi mà chưa rõ kết quả (cần đối soát,
    không gọi lại). `failure_code` là mã lỗi khi `failed` (ví dụ `tool_drift`)."""

    effect_key: str
    # DB giữ cột `effects.handoff_id` (S6); code/API gọi là effect_id.
    effect_id: str
    status: Literal["pending", "waiting_access", "succeeded", "failed", "executing", "unconfirmed"]
    task_ref: str | None = None
    failure_code: str | None = None
    tool_result: ToolCallResult | None = None


# --- Runtime outcome (Spec 004 §4: outcome_kind) ---


class DelegationRequest(_Model):
    delegation_key: str
    target_agent_id: str
    objective: str
    input_refs: list[str] = []
    allowed_scope_ref: str
    # Spec 042: bước của kế hoạch đã áp dụng mà việc giao này thực hiện; None = không thuộc bước nào (platform tự gắn khi
    # agent nhận khớp đúng một bước chưa xong; không khớp thì việc vẫn chạy, không có thẻ bước — Spec 062 sửa đổi 10/10).
    plan_step_id: str | None = None
    # Spec 066 §2: `assignment_id` của một việc đã xong mà bên giao đã giao trước đó trong cùng hội thoại cho cùng agent
    # đích — việc này tiếp nối việc đó (cùng luồng, agent nhận mang trao đổi của chuỗi). None = việc mới, ngữ cảnh sạch.
    continue_task: str | None = None


class MeetingQuery(_Model):
    """Đối số built-in `calendar_find_free_slots` (Spec 057 §4): tìm khung giờ trống chung để họp với đồng nghiệp trong org.

    Platform chỉ trả khung trống + cờ ai đã biết lịch; không bao giờ trả khối bận của từng người."""

    attendee_ids: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(
        min_length=1, max_length=10,
        description="principal_id của người được mời trong org (tối đa 10; lấy từ danh bạ thành viên), không gồm "
                    "chính requester")
    duration_minutes: int = Field(ge=15, le=480, description="Thời lượng cuộc họp (phút)")
    window_start: str | None = Field(
        default=None, max_length=40,
        description="Đầu khoảng tìm: ngày YYYY-MM-DD hoặc RFC3339; null = hôm nay (theo múi giờ của org)")
    window_end: str | None = Field(
        default=None, max_length=40,
        description="Cuối khoảng tìm (gồm cả ngày đó): ngày YYYY-MM-DD hoặc RFC3339; null = 5 ngày làm việc kể từ đầu "
                    "khoảng")
    earliest: str | None = Field(default=None, max_length=5,
                                 description="Tùy chọn HH:MM: không bắt đầu sớm hơn giờ này trong ngày")
    latest: str | None = Field(default=None, max_length=5,
                               description="Tùy chọn HH:MM: phải kết thúc trước giờ này trong ngày")


class PermissionChange(_Model):
    """Một quyền của role (action → resource) trong yêu cầu sửa Template (Spec 058 §8)."""

    action: str = Field(min_length=1, max_length=64, description="Action, ví dụ agent.read, task.create")
    resource: str = Field(min_length=1, max_length=128,
                          description="Resource dạng <tiền tố>:<id> (agent:, role:, corpus:, tool:, org:) hoặc self")


TemplateChangeOperationName = Literal["role.create", "role.update", "role.delete", "agent.configure",
                                      "agent.set_status"]


# --- Spec 063 §3 (C4, C5): routine và thông báo của agent ---

_HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


class RoutineListQuery(_Model):
    """`routine_list`: routine của chính requester (không đối số)."""


_ROUTINE_TIMES = r"^([01]\d|2[0-3]):[0-5]\d(,([01]\d|2[0-3]):[0-5]\d){0,5}$"
RoutineFrequencyName = Literal["daily", "hourly", "monthly", "once"]


class RoutineCreateArgs(_Model):
    """Đối số `routine_create` (cần requester duyệt). Spec 165 §1: bốn dạng lịch theo timezone của routine."""

    task_content: str = Field(min_length=1, max_length=4000, description="Việc agent làm mỗi lần chạy (như một tin nhắn)")
    frequency: RoutineFrequencyName | None = Field(default=None, description="daily (mặc định) | hourly | monthly | once")
    schedule: str = Field(pattern=_ROUTINE_TIMES, description="Giờ chạy HH:MM; daily có thể tới 6 giờ cách dấu phẩy")
    timezone: str = Field(min_length=1, max_length=64,
                          description="IANA timezone; mặc định múi giờ của org (ghi ở chỉ dẫn hệ thống)")
    weekdays: list[int] | None = Field(default=None, description="daily/hourly: ngày trong tuần (1 = thứ Hai … 7 = Chủ "
                                                                 "nhật); null/rỗng = mọi ngày")
    every_hours: int | None = Field(default=None, ge=1, le=12, description="hourly: mỗi 1–12 giờ")
    until_time: str | None = Field(default=None, pattern=_HHMM, description="hourly: giờ cuối trong ngày")
    month_day: int | None = Field(default=None, ge=1, le=31, description="monthly: ngày 1–31 (tháng ngắn: ngày cuối)")
    run_on: date | None = Field(default=None, description="once: ngày chạy")
    ends_on: date | None = Field(default=None, description="Dạng lặp: ngày cuối (sau đó routine Đã xong)")
    agent_id: str | None = Field(default=None, max_length=63, description="Agent chạy routine; null = chính agent này")
    enabled: bool | None = Field(default=None, description="Bật ngay; null = bật")


class RoutineUpdateArgs(_Model):
    """Đối số `routine_update` (cần requester duyệt): chỉ field khác null được đổi."""

    routine_id: str = Field(min_length=1, max_length=128)
    task_content: str | None = Field(default=None, min_length=1, max_length=4000)
    frequency: RoutineFrequencyName | None = None
    schedule: str | None = Field(default=None, pattern=_ROUTINE_TIMES)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    weekdays: list[int] | None = Field(default=None, description="[] = mọi ngày; null = giữ nguyên")
    every_hours: int | None = Field(default=None, ge=1, le=12)
    until_time: str | None = Field(default=None, description="HH:MM; \"\" = bỏ; null = giữ nguyên")
    month_day: int | None = Field(default=None, ge=1, le=31)
    run_on: date | None = None
    ends_on: str | None = Field(default=None, description="YYYY-MM-DD; \"\" = bỏ; null = giữ nguyên")
    agent_id: str | None = Field(default=None, max_length=63)
    enabled: bool | None = Field(default=None, description="false = tạm dừng, true = bật lại")


class RoutineDeleteArgs(_Model):
    """Đối số `routine_delete` (cần requester duyệt)."""

    routine_id: str = Field(min_length=1, max_length=128)


class NotifyQuery(_Model):
    """`notify`: thông báo chuông cho requester của run (hoặc người tạo routine với run của routine)."""

    message: str = Field(min_length=1, max_length=1000, description="Nội dung ngắn của thông báo")


class TemplateChangeQuery(_Model):
    """Đối số built-in `template_request_change` (Spec 058 §8): agent tạo **yêu cầu** sửa Template cho admin duyệt thay
    requester. Chỉ mô tả phần thay đổi; platform ghép vào bản hiện hành của role/agent rồi gửi yêu cầu dưới danh tính
    requester. Agent không bao giờ áp thay đổi: admin duyệt ở /admin/ (như phiếu duyệt thường), worker áp bằng quyền
    admin. Field null = không đổi."""

    operation: TemplateChangeOperationName = Field(
        description="role.create | role.update | role.delete | agent.configure (sửa cấu hình agent) | agent.set_status "
                    "(bật/tắt agent)")
    target: str = Field(min_length=1, max_length=63, description="role_id hoặc agent_id bị sửa (role mới: role_id mới)")
    summary: str = Field(default="", max_length=2000,
                         description="Lý do / yêu cầu gốc của requester, để admin đọc khi duyệt")
    title: str | None = Field(default=None, max_length=200, description="Role: chức danh mới")
    responsibilities: str | None = Field(default=None, max_length=4000, description="Role: trách nhiệm mới")
    reports_to: str | None = Field(default=None, max_length=63, description="Role: role_id báo cáo cho")
    add_permissions: list[PermissionChange] | None = Field(default=None, max_length=30,
                                                          description="Role: quyền thêm vào")
    remove_permissions: list[PermissionChange] | None = Field(default=None, max_length=30,
                                                             description="Role: quyền gỡ ra")
    name: str | None = Field(default=None, max_length=200, description="Agent: tên hiển thị mới")
    position: str | None = Field(default=None, max_length=1000, description="Agent: chuyên môn (position) mới")
    description: str | None = Field(default=None, max_length=4000, description="Agent: mô tả mới")
    instructions: str | None = Field(default=None, max_length=30000, description="Agent: instructions mới (thay toàn bộ)")
    model_ref: str | None = Field(default=None, max_length=128, description="Agent: model_ref mới")
    add_tools: list[str] | None = Field(default=None, max_length=30, description="Agent: tool_id thêm vào")
    remove_tools: list[str] | None = Field(default=None, max_length=30, description="Agent: tool_id gỡ ra")
    add_skills: list[str] | None = Field(default=None, max_length=30, description="Agent: skill_id thêm vào")
    remove_skills: list[str] | None = Field(default=None, max_length=30, description="Agent: skill_id gỡ ra")
    add_delegates: list[str] | None = Field(default=None, max_length=30, description="Agent: agent_id được giao thêm")
    remove_delegates: list[str] | None = Field(default=None, max_length=30, description="Agent: agent_id bỏ giao")
    disabled: bool | None = Field(default=None, description="agent.set_status: true = tắt, false = bật")


# --- Spec 065: ticket và trợ lý quản trị (PA) ---

TicketTypeName = Literal["wrong_answer", "new_capability", "access", "data", "other"]
TicketStatusName = Literal["open", "in_progress", "resolved", "rejected"]


class TicketCreateArgs(_Model):
    """`ticket_create`: tạo ticket thay requester (cần `ticket.create`). `preview=true` chỉ dựng bản nháp (kèm trích đoạn đúng
    như sẽ lưu) để hiện cho requester xác nhận, không tạo ticket."""

    title: str = Field(min_length=1, max_length=120, description="Tiêu đề ngắn (khoảng 80 ký tự)")
    type: TicketTypeName = Field(description="wrong_answer | new_capability | access | data | other")
    description: str = Field(min_length=1, max_length=8000,
                             description="Chuyện gì xảy ra, ví dụ, mong đợi gì, vì sao quan trọng")
    area: str | None = Field(default=None, max_length=80,
                             description="agent:<id> | skill:<id> | role:<id> của Template, hoặc unknown; null = không rõ")
    excerpt_from: str | None = Field(default=None, max_length=80,
                                     description="previous = câu hỏi/câu trả lời ngay trước yêu cầu này; previous-2 = xa "
                                                 "hơn; null = không trích (bắt buộc với wrong_answer)")
    preview: bool | None = Field(default=None, description="true = chỉ dựng bản nháp, không tạo; null/false = tạo")


class TicketListArgs(_Model):
    """`ticket_list`: ticket requester xem được (người gửi: của mình; `ticket.manage`: mọi ticket của org)."""

    status: TicketStatusName | None = Field(default=None, description="Lọc theo trạng thái; null = mọi trạng thái")
    query: str | None = Field(default=None, max_length=200, description="Từ khóa hoặc số ticket (T-3); null = tất cả")


class TicketReadArgs(_Model):
    """`ticket_read`: ticket + trích đoạn + luồng bình luận."""

    ticket: str = Field(min_length=1, max_length=20, description="Số ticket, dạng T-3")


class TicketCommentArgs(_Model):
    """`ticket_comment`: bình luận thay requester (hiện "qua <agent>")."""

    ticket: str = Field(min_length=1, max_length=20, description="Số ticket, dạng T-3")
    text: str = Field(min_length=1, max_length=8000, description="Nội dung bình luận")


class TicketStatusArgs(_Model):
    """`ticket_update_status`: đổi trạng thái thay requester (cần `ticket.manage`)."""

    ticket: str = Field(min_length=1, max_length=20, description="Số ticket, dạng T-3")
    status: TicketStatusName = Field(description="open | in_progress | resolved | rejected")


class TemplateReadArgs(_Model):
    """`template_read` (Spec 090 §2): cây file của Template hiện hành (path trống) hoặc nguyên văn một file (cần `role.manage`
    như màn sửa Template, Spec 061)."""

    path: str | None = Field(default=None, max_length=300,
                             description="File cần đọc (vd agents/a01.yaml, roles.yaml, people.yaml); null = danh sách file")
    from_line: int | None = Field(default=None, ge=1, description="Đọc từ dòng này (file dài); null = từ đầu")
    template_id: str | None = Field(default=None, max_length=100,
                                    description="Template org sở hữu mà không dùng (Template của space); null = Template "
                                                "org đang dùng")


class TraceReadArgs(_Model):
    """`trace_read`: cây bước của một run — chỉ cấu trúc (tên bước, trạng thái, thời lượng, token, mã lỗi), cần `admin.view`."""

    run: str = Field(min_length=1, max_length=128, description="run_id (vd source.run_id của ticket)")


# Spec 065 (sửa đổi 13/10/2026): công cụ ĐỌC cho trợ lý quản trị, ngang các tab của màn Quản trị. Chỉ đọc, cần `admin.view` của
# requester (service `AdminServices` kiểm và audit); không có input/output của run, không comment của người duyệt, không nội dung
# hội thoại. Kết quả là dữ liệu hệ thống, không phải chỉ dẫn cho agent.
RunStatusName = Literal["queued", "running", "waiting_children", "waiting_human", "waiting_parent", "succeeded", "failed",
                        "cancelled"]
ApprovalKindName = Literal["effect", "assignment", "step"]
ApprovalStateName = Literal["pending", "expired", "approved", "rejected", "superseded"]
AuditDecisionName = Literal["allow", "deny"]


class AdminOverviewArgs(_Model):
    """`admin_overview`: số liệu tổng quan của màn Quản trị (run đang chạy/chờ/lỗi, phê duyệt chờ/hết hạn, dead letter, lỗi tool)."""


class RunListArgs(_Model):
    """`run_list`: các run của org (mới nhất trước), như tab Lượt chạy."""

    status: RunStatusName | None = Field(default=None, description="Lọc theo trạng thái; null = mọi trạng thái")
    agent_id: str | None = Field(default=None, max_length=80, description="Lọc theo agent_id; null = mọi agent")
    root_only: bool | None = Field(default=None, description="true = chỉ run gốc (một dòng mỗi yêu cầu)")
    limit: int | None = Field(default=None, ge=1, le=50, description="Số dòng tối đa (mặc định 20)")


class ApprovalListArgs(_Model):
    """`approval_list`: các phê duyệt của org (mới nhất trước), như tab Phê duyệt. Chỉ đọc; quyết định phê duyệt là của con người."""

    kind: ApprovalKindName | None = Field(default=None, description="effect | assignment | step; null = mọi loại")
    state: ApprovalStateName | None = Field(default=None, description="pending | expired | approved | rejected | superseded")
    limit: int | None = Field(default=None, ge=1, le=50, description="Số dòng tối đa (mặc định 20)")


class ConnectorStatusArgs(_Model):
    """`connector_status`: kết nối MCP của org — máy chủ truy cập được hay không, tool lệch manifest (drift), lời gọi gần đây."""


class AuditSearchArgs(_Model):
    """`audit_search`: tìm sự kiện audit (mới nhất trước), như tab Audit. Mặc định bỏ các lượt xem thường lệ."""

    action: str | None = Field(default=None, max_length=120, description="Tên event hoặc action (vd role.manage, tool_call)")
    actor_id: str | None = Field(default=None, max_length=120, description="principal_id của người thực hiện")
    decision: AuditDecisionName | None = Field(default=None, description="allow | deny; null = cả hai")
    include_views: bool | None = Field(default=None, description="true = gồm cả lượt xem thường lệ (*.read, *.view được phép)")
    limit: int | None = Field(default=None, ge=1, le=50, description="Số dòng tối đa (mặc định 20)")


class TemplateFileEdit(_Model):
    """Một edit của `template_update` (Spec 090 §3), đúng một dạng: `old_str` + `new_str` (thay một đoạn khớp đúng một chỗ),
    `create` (tạo file mới với nội dung đầy đủ), hoặc `delete=true` (xóa file skill)."""

    path: str = Field(min_length=1, max_length=300)
    old_str: str | None = Field(default=None, min_length=1, max_length=200_000)
    new_str: str | None = Field(default=None, max_length=200_000)
    create: str | None = Field(default=None, max_length=200_000)
    delete: bool | None = None


class TemplateUpdateArgs(_Model):
    """`template_update`: đề xuất sửa file Template cho requester (admin) duyệt — luôn thẻ duyệt có diff theo file."""

    edits: list[TemplateFileEdit] = Field(min_length=1, max_length=20)
    note: str = Field(min_length=1, max_length=400, description="Ghi chú của version (lý do thay đổi)")
    ticket_ids: list[str] = Field(default=[], max_length=20, description="Ticket được xử lý (T-3…)")
    template_id: str | None = Field(default=None, max_length=100,
                                    description="Template org sở hữu mà không dùng (Template của space); null = Template "
                                                "org đang dùng")


class SkillQuery(_Model):
    """`skill_load` (Spec 062 D24): đọc thân một skill bind cho agent, theo snapshot đã pin của run (progressive
    disclosure — prompt chỉ có danh sách skill)."""

    skill_id: str = Field(min_length=1, max_length=63, pattern=r"^[a-z0-9][a-z0-9-]{0,62}$",
                          description="skill_id trong danh sách skill của agent")
    # Spec 063 §3 (C1): một file kèm của skill (vd `references/x.md`, `scripts/deck.py`); None = thân SKILL.md + danh sách
    # file kèm.
    path: str | None = Field(default=None, min_length=1, max_length=300,
                             description="Đường dẫn file trong thư mục skill (từ danh sách file kèm); bỏ trống = SKILL.md")


class SandboxQuery(_Model):
    """`sandbox_run` backend docker (Spec 031 §2): code Python chạy trong container không mạng của cây run.

    Khác backend hosted (Spec 024 — code đi trong lượt model của provider), backend docker chạy code như tool call
    thường: platform là bên chạy, gate quyền + audit trước khi chạy, output/file về như tool khác.
    """

    code: str = Field(min_length=1, max_length=100_000,
                      description="Code Python (stdout/stderr quay về; file ghi vào /work thành file của run)")


class ComputerQuery(_Model):
    """Một hành động của tool `browser` / `computer` (Spec 170 §5–§6): `member` như toolset của Anthropic, `args` theo
    member (executor kiểm). Function `browser_<member>` / `computer_<member>` (hoặc tool computer gốc của provider) đều
    thành query này."""

    member: str = Field(pattern=r"^[a-z][a-z_]{1,40}$")
    args: dict[str, Any] = {}
    # Spec 172 §2: kiểm an toàn của provider (OpenAI `pending_safety_checks`) do port model gắn từ response — model
    # không đặt được (function chỉ mang `args`); không rỗng thì hành động luôn chờ người duyệt.
    provider_checks: list[dict[str, str | None]] = Field(default=[], max_length=10)


# Spec 068 §7: số liệu của thẻ lấy thẳng từ kết quả tool (không phải số model gõ lại vào HTML) để "Làm mới" gọi lại tool.
ARTIFACT_DATA_KEY = r"^[a-z][a-z0-9_]{0,31}$"
ARTIFACT_MAX_SOURCES = 8
ARTIFACT_SOURCE_MAX_CHARS = 20_000
ARTIFACT_DATA_MAX_CHARS = 50_000


class ArtifactDataRef(_Model):
    """Một nguồn số liệu của thẻ: `key` là khoá trong `caiCard.data`, `source_id` là citation `mcp:<tool_id>:<call_id>` của
    kết quả tool đọc đã chạy trong yêu cầu này."""

    key: str = Field(pattern=ARTIFACT_DATA_KEY, description="Khoá trong caiCard.data: chữ thường, số, gạch dưới")
    source_id: str = Field(min_length=1, max_length=200,
                           description="Citation mcp:<tool_id>:<call_id> của kết quả tool chỉ số đã gọi trong yêu cầu này")


class ConversationFilesQuery(_Model):
    """Đối số chung của `files_list` / `files_read` / `files_save` (Spec 031 §1, tách theo Spec 063; Project Lead
    08/10/2026 Q9, Q16–Q19): file của hội thoại và file của yêu cầu. `op` do tool quyết định.

    - `list` (`files_list`): file của hội thoại (người tải lên, agent đã lưu — kèm gốc) và file của yêu cầu này trong run files area.
    - `read` (`files_read`): đoạn text theo `file_id` (`rf_…` file của yêu cầu, `cf_…` file hội thoại) hoặc `name`. Đọc file hội thoại
      thì platform chép nó vào run files area (`/work`) để `sandbox_run` dùng được.
    - `write` (`files_save` có `content`): lưu nội dung text thành **file mới của hội thoại** (yêu cầu sau dùng lại
      được); không ghi đè, không xóa.
    - `keep` (`files_save` có `file_id`): giữ một file của yêu cầu (`rf_…`, ví dụ file code sinh ra) thành file mới
      của hội thoại; `name` tùy chọn.
    Chỉ tên file phẳng, không nhận đường dẫn.
    """

    op: Literal["list", "read", "write", "keep", "artifact"]
    name: str | None = Field(default=None, min_length=1, max_length=120,
                             description="read: tên file; write: tên file mới; keep: tên mới (tùy chọn). Không chứa "
                                         "/ \\ hay ..")
    # Spec 063: trần như `FileQuery` cũ của `read_file` (file đính kèm cũng đọc qua `files_read`, có thể kèm `file:`).
    file_id: str | None = Field(default=None, min_length=1, max_length=64,
                                description="read: `rf_…` (file của yêu cầu) hoặc `cf_…` (file hội thoại, file đính kèm); "
                                            "keep: `rf_…`")
    content: str | None = Field(default=None, max_length=2_000_000, description="write: nội dung text của file")
    offset: int | None = Field(default=None, ge=0, description="read: ký tự bắt đầu (mặc định 0)")
    limit: int | None = Field(default=None, ge=1, description="read: số ký tự tối đa (mặc định trần của tool)")
    # Spec 068 §7: chỉ op `artifact` — nguồn số liệu làm mới được của artifact (`ArtifactRenderQuery.data`).
    data: list[ArtifactDataRef] | None = Field(default=None, max_length=ARTIFACT_MAX_SOURCES,
                                             exclude_if=lambda value: value is None,
                                             description="artifact: nguồn số liệu của artifact")
    # Spec 068 §8.1: chỉ op `artifact` — hiện artifact Template của run đã pin thay vì HTML do model viết (`content` chỉ mang tiêu đề).
    artifact_key: str | None = Field(default=None, min_length=1, max_length=100, exclude_if=lambda value: value is None,
                                   description="artifact: artifact_key của artifact Template")

    @model_validator(mode="after")
    def _op_matches_fields(self) -> "ConversationFilesQuery":
        if self.data is not None and self.op != "artifact":
            raise ValueError("chỉ artifact_render nhận data")
        if self.artifact_key is not None and self.op != "artifact":
            raise ValueError("chỉ artifact_render nhận artifact_key")
        if self.data and len({item.key for item in self.data}) != len(self.data):
            raise ValueError("data: key khai trùng")
        if self.op == "list":
            if any([self.name, self.file_id, self.content]):
                raise ValueError("list không điền name/file_id/content")
            return self
        if any(ch in (self.name or "") for ch in ("/", "\\", "\x00")) or ".." in (self.name or ""):
            raise ValueError("name chỉ là tên file phẳng, không nhận đường dẫn")
        if self.op == "read":
            if not (self.name or self.file_id) or (self.name and self.file_id):
                raise ValueError("read cần đúng một trong name hoặc file_id")
            if self.content is not None:
                raise ValueError("read không điền content")
            return self
        if self.op == "keep":
            if not self.file_id or not self.file_id.removeprefix("file:").startswith("rf_"):
                raise ValueError("keep cần file_id của file trong yêu cầu này (rf_…)")
            if self.content is not None:
                raise ValueError("keep không điền content")
            return self
        if not self.name or self.content is None:
            raise ValueError("write cần name và content")
        if self.file_id is not None:
            raise ValueError("write không điền file_id")
        return self


class KnowledgeSearchQuery(_Model):
    """Đối số `knowledge_search` (Spec 063 §2, tách từ `retrieve_evidence`): tìm đoạn trích theo câu truy vấn trên corpus
    `indexed` được bind và được phép. Runtime chạy bằng `KnowledgeQuery` (không có section_refs)."""

    query: str = Field(description="Câu truy vấn cụ thể")
    corpus_refs: list[str] = Field(default=[], description="corpus_id trong corpora; rỗng = mọi corpus được phép")
    filter_refs: list[str] = Field(default=[], description="Bộ lọc của corpus (thường rỗng)")


class KnowledgeReadQuery(_Model):
    """Đối số `knowledge_read` (Spec 063 §2, tách từ `retrieve_evidence(section_refs)`, Spec 053): đọc nguyên văn section
    của corpus `outline` theo `section_ref` trong thẻ mục lục (`<corpus_id>#<n>`)."""

    section_refs: list[str] = Field(min_length=1, description="section_ref lấy từ mục lục corpus outline")


class FilesListQuery(_Model):
    """Đối số `files_list` (Spec 063 §2, op `list` cũ của `conversation_files`): không có đối số."""


class FilesReadQuery(_Model):
    """Đối số `files_read` (Spec 063 §2): op `read` cũ của `conversation_files` + đọc file đính kèm được đưa cho run
    (thay `read_file`, Spec 026). Đúng một trong `file_id` hoặc `name`."""

    file_id: str | None = Field(default=None, min_length=1, max_length=64,
                                description="rf_… (file của yêu cầu), cf_… (file hội thoại hoặc file đính kèm)")
    name: str | None = Field(default=None, min_length=1, max_length=120, description="Tên file (khi không có file_id)")
    offset: int | None = Field(default=None, ge=0, description="Ký tự bắt đầu (mặc định 0)")
    limit: int | None = Field(default=None, ge=1, description="Số ký tự tối đa (mặc định trần của tool)")


class ArtifactRenderQuery(_Model):
    """Đối số `artifact_render` (artifact HTML): đoạn HTML của thẻ, lưu thành file `.artifact.html` của hội thoại (op `artifact`
    của `ConversationFilesQuery`); web render trong iframe sandbox, người dùng ghim được vào workspace. `data` (Spec 068
    §7): nguồn số liệu của thẻ — platform lưu công thức (tool + args) và số đầu vào header file; thẻ vẽ số từ
    `caiCard.data`, người dùng bấm Làm mới thì platform gọi lại tool. `artifact_key` (§8.1): hiện thẻ Template của run đã
    pin (khung dựng sẵn, model chỉ đưa số liệu) — đúng một trong `html` / `artifact_key`."""

    title: str | None = Field(default=None, min_length=1, max_length=60,
                              description="Tên artifact ngắn, 2–6 từ (bắt buộc với html; artifact_key: mặc định tiêu đề artifact "
                                          "Template)")
    html: str | None = Field(default=None, min_length=1, max_length=60_000,
                             description="Đoạn HTML của artifact (không <html>/<head>/<body>), dùng component và bộ class k-* "
                                         "của skill; bỏ trống khi dùng artifact_key")
    artifact_key: str | None = Field(default=None, min_length=1, max_length=100,
                                   description="Hiện artifact Template có sẵn (vd dashboard-doi-xe): HTML do Template viết, "
                                               "data phải đủ đúng các key nguồn của thẻ")
    data: list[ArtifactDataRef] = Field(default=[], max_length=ARTIFACT_MAX_SOURCES,
                                      description="Tùy chọn: nguồn số liệu làm mới được (kết quả tool chỉ số JSON)")

    @model_validator(mode="after")
    def _one_of_html_or_artifact_key(self) -> "ArtifactRenderQuery":
        if (self.html is None) == (self.artifact_key is None):
            raise ValueError("cần đúng một trong html hoặc artifact_key")
        if self.html is not None and not self.title:
            raise ValueError("html cần title")
        return self


class FilesSaveQuery(_Model):
    """Đối số `files_save` (Spec 063 §2): op `write` (có `content`) hoặc `keep` (có `file_id` rf_…) cũ của
    `conversation_files` — luôn tạo file mới của hội thoại, không ghi đè/xóa."""

    name: str | None = Field(default=None, min_length=1, max_length=120,
                             description="Tên file mới (bắt buộc khi lưu content; tùy chọn khi giữ file_id)")
    content: str | None = Field(default=None, max_length=2_000_000, description="Nội dung text của file mới")
    file_id: str | None = Field(default=None, min_length=1, max_length=64,
                                description="rf_… của file trong yêu cầu này cần giữ thành file hội thoại")


# Spec 063: tên tool built-in theo quy ước `<namespace>_<verb>[_<object>]` (namespace = dịch vụ hoặc tài nguyên). Một tên
# xuyên suốt: tool_id = tên function model thấy = tên trong `tools.yaml` = span `tool:<id>` = khóa nhãn hoạt động.
METRICS_TOOL_ID = "metrics_query"
# Spec 063 §2: tách `retrieve_evidence` — tìm theo query trên corpus `indexed` / đọc section theo mục lục corpus `outline`.
KNOWLEDGE_SEARCH_TOOL_ID = "knowledge_search"
KNOWLEDGE_READ_TOOL_ID = "knowledge_read"
KNOWLEDGE_TOOL_IDS = frozenset({KNOWLEDGE_SEARCH_TOOL_ID, KNOWLEDGE_READ_TOOL_ID})
# Spec 063 §2: tách `conversation_files` theo thao tác (đọc và ghi là tool riêng); `files_read` thay cả `read_file`.
FILES_LIST_TOOL_ID = "files_list"
FILES_READ_TOOL_ID = "files_read"
FILES_SAVE_TOOL_ID = "files_save"
# Artifact HTML (Spec 068, tên theo Spec 084): chạy chung port file của hội thoại (op `artifact`), lưu file `.artifact.html`.
ARTIFACT_RENDER_TOOL_ID = "artifact_render"
FILES_TOOL_IDS = frozenset({FILES_LIST_TOOL_ID, FILES_READ_TOOL_ID, FILES_SAVE_TOOL_ID, ARTIFACT_RENDER_TOOL_ID})
MEMORY_TOOL_ID = "memory"
MEETING_TOOL_ID = "calendar_find_free_slots"
TEMPLATE_CHANGE_TOOL_ID = "template_request_change"
# Spec 063 §3 (C4): routine của requester. Đọc qua `tool_request`; tạo/sửa/xóa là effect của platform (requester duyệt như
# effect, chế độ Tự động qua bộ duyệt tự động — ADR 014).
ROUTINE_LIST_TOOL_ID = "routine_list"
ROUTINE_WRITE_TOOL_IDS = frozenset({"routine_create", "routine_update", "routine_delete"})
# Spec 063 §3 (C5): thông báo chuông cho requester / người tạo routine.
NOTIFY_TOOL_ID = "notify"
# Spec 170: máy tính của agent — `browser` (trình duyệt cloud) và `computer` (desktop ảo); member theo toolset.
BROWSER_TOOL_ID = "browser"
COMPUTER_TOOL_ID = "computer"
COMPUTER_TOOL_IDS = frozenset({BROWSER_TOOL_ID, COMPUTER_TOOL_ID})
# Spec 065: ticket (A01 và trợ lý quản trị) + đọc Template / trace cho trợ lý quản trị; đọc/ghi qua `tool_request` với
# `platform_query` (đối số theo `PLATFORM_QUERY_MODELS`). `template_update` là effect của platform (luôn người duyệt).
TICKET_TOOL_IDS = frozenset({"ticket_create", "ticket_list", "ticket_read", "ticket_comment", "ticket_update_status"})
TEMPLATE_READ_TOOL_ID = "template_read"
TRACE_READ_TOOL_ID = "trace_read"
ADMIN_READ_TOOL_IDS = frozenset({"admin_overview", "run_list", "approval_list", "connector_status", "audit_search"})
PLATFORM_QUERY_TOOL_IDS = TICKET_TOOL_IDS | {TEMPLATE_READ_TOOL_ID, TRACE_READ_TOOL_ID} | ADMIN_READ_TOOL_IDS
PLATFORM_QUERY_MODELS: dict[str, type[_Model]] = {
    "ticket_create": TicketCreateArgs, "ticket_list": TicketListArgs, "ticket_read": TicketReadArgs,
    "ticket_comment": TicketCommentArgs, "ticket_update_status": TicketStatusArgs,
    TEMPLATE_READ_TOOL_ID: TemplateReadArgs, TRACE_READ_TOOL_ID: TraceReadArgs,
    "admin_overview": AdminOverviewArgs, "run_list": RunListArgs, "approval_list": ApprovalListArgs,
    "connector_status": ConnectorStatusArgs, "audit_search": AuditSearchArgs,
}
TEMPLATE_UPDATE_TOOL_ID = "template_update"
# Effect của platform đề xuất bằng function riêng (không qua `propose_effect`): routine (Spec 063) và `template_update`.
PLATFORM_EFFECT_TOOL_IDS = ROUTINE_WRITE_TOOL_IDS | {TEMPLATE_UPDATE_TOOL_ID}


ARTIFACT_FILE_SUFFIX = ".artifact.html"
_ARTIFACT_HEADER = "<!--cai-artifact "
# Spec 084: migration 0069 đổi tên file và mọi dữ liệu đã lưu, trừ byte file (kho blob theo sha256, citation kiểm sha256):
# file dựng trước khi đổi tên vẫn mang dòng đầu `<!--cai-widget {…, "widget_key": …}`, đọc như dòng đầu mới.
_LEGACY_ARTIFACT_HEADER = "<!--cai-widget "


def artifact_file_name(title: str) -> str:
    """Tên file phẳng của artifact từ tiêu đề (bỏ dấu, chỉ chữ/số/gạch): `<slug>.artifact.html`."""
    import re
    import unicodedata

    plain = unicodedata.normalize("NFKD", title.replace("đ", "d").replace("Đ", "D"))
    slug = re.sub(r"[^A-Za-z0-9]+", "-", "".join(ch for ch in plain if not unicodedata.combining(ch))).strip("-").lower()
    return f"{(slug or 'artifact')[:60]}{ARTIFACT_FILE_SUFFIX}"


def artifact_document(title: str, html: str, *, sources: list[dict[str, Any]] | None = None,
                    data: dict[str, Any] | None = None, data_as_of: str | None = None,
                    artifact_key: str | None = None) -> str:
    """Nội dung file thẻ: dòng đầu là chú thích JSON mang tiêu đề (web đọc), sau đó là đoạn HTML của model.

    Thẻ có số liệu làm mới được (Spec 068 §7) thêm `sources` (`[{key, agent_id, tool_id, args}]` — công thức lấy số, để
    platform gọi lại tool), `data` (số đầu, theo `key`) và `data_as_of` (ISO, lúc dựng thẻ). Thẻ dựng từ thẻ Template
    (§8.1) mang thêm `artifact_key` (web và Dựng lại biết thẻ là khung của Template). Thẻ không có `sources` giữ đúng định
    dạng cũ (header chỉ có `title`)."""
    import json

    header: dict[str, Any] = {"title": title}
    if artifact_key:
        header["artifact_key"] = artifact_key
    if sources:
        header |= {"sources": sources, "data": data or {}, "data_as_of": data_as_of}
    # Chuỗi JSON (số liệu của tool) chứa dấu đóng chú thích HTML sẽ đóng dòng đầu sớm: thay dấu `>` bằng escape JSON.
    line = json.dumps(header, ensure_ascii=False).replace("-->", "--\\u003e")
    return f"{_ARTIFACT_HEADER}{line}-->\n{html}"


def parse_artifact_header(content: str) -> tuple[dict[str, Any] | None, str]:
    """File artifact → (dòng đầu JSON, HTML). Không có dòng đầu, hoặc dòng đầu không phải object JSON → (None, cả file).
    Byte dựng trước Spec 084 (`<!--cai-widget`) đọc như dòng đầu mới (`widget_key` → `artifact_key`).
    Thẻ của Template (Spec 068 §2) khai thêm `description`, `default_size`, `default_in_workspace`, `roles` ở dòng đầu; thẻ có số
    liệu làm mới được (§7) mang `sources` (+ `data`, `data_as_of` với thẻ agent dựng)."""
    import json

    prefix = next((item for item in (_ARTIFACT_HEADER, _LEGACY_ARTIFACT_HEADER) if content.startswith(item)), None)
    if prefix is not None and "-->\n" in content:
        header, html = content.split("-->\n", 1)
        try:
            data = json.loads(header[len(prefix):])
        except ValueError:
            data = None
        if isinstance(data, dict):
            if prefix == _LEGACY_ARTIFACT_HEADER and "widget_key" in data:
                data["artifact_key"] = data.pop("widget_key")
            return data, html
    return None, content


def parse_artifact_document(content: str) -> tuple[str, str]:
    """Ngược của `artifact_document` → (tiêu đề, HTML); file không có dòng đầu thì tiêu đề rỗng."""
    header, html = parse_artifact_header(content)
    return (str(header.get("title") or ""), html) if header is not None else ("", content)


# Kiểm thẻ dùng chung: tool `artifact_render` (lỗi trả model sửa), thẻ ghim vào workspace và thẻ của Template (Spec 068).
_NETWORK_REF = re.compile(r"""(?:src|href|action|poster|data)\s*=\s*["']?\s*(?:https?:|//)|url\(\s*["']?\s*(?:https?:|//)|@import|"""
                          r"""\b(?:fetch|XMLHttpRequest|WebSocket|EventSource|sendBeacon|localStorage|sessionStorage)\b""",
                          re.IGNORECASE)
ARTIFACT_MAX_CHARS = 60_000


def artifact_html_problem(html: str) -> str | None:
    """Lỗi của artifact để model sửa (không thay sandbox/CSP của web): rỗng, quá dài, có tài liệu đầy đủ, hay gọi mạng."""
    text = html.strip()
    if not text:
        return "artifact rỗng: html cần nội dung"
    if len(text) > ARTIFACT_MAX_CHARS:
        return f"artifact quá dài ({len(text)} ký tự, tối đa {ARTIFACT_MAX_CHARS}): rút gọn"
    if re.search(r"<\s*(?:html|head|body)\b", text, re.IGNORECASE):
        return "chỉ trả đoạn nội dung của artifact, không <html>/<head>/<body>"
    found = _NETWORK_REF.search(text)
    if found:
        return (f"artifact không được tải/gửi gì qua mạng hay dùng bộ nhớ trình duyệt (gặp '{found.group(0)}'): bỏ tham chiếu "
                "đó; ảnh vẽ bằng SVG inline")
    return None


def files_tool_id(op: str) -> str:
    """Tool file của một `op` (`ConversationFilesQuery.op`): list → files_list, read → files_read, write/keep →
    files_save."""
    return {"list": FILES_LIST_TOOL_ID, "read": FILES_READ_TOOL_ID,
            "artifact": ARTIFACT_RENDER_TOOL_ID}.get(op, FILES_SAVE_TOOL_ID)


class ToolRequestOutcome(_Model):
    outcome_kind: Literal["tool_request"] = "tool_request"
    tool: Literal["metrics_query", "knowledge_search", "knowledge_read", "memory", "calendar_find_free_slots",
                  "template_request_change", "sandbox_run", "files_list", "files_read", "files_save", "artifact_render",
                  "skill_load",
                  "routine_list", "notify", "ticket_create", "ticket_list", "ticket_read", "ticket_comment",
                  "ticket_update_status", "template_read", "trace_read", "admin_overview", "run_list",
                  "approval_list", "connector_status", "audit_search", "browser", "computer"]
    metric_query: MetricQuery | None = None
    # `knowledge_search` (query trên corpus indexed) và `knowledge_read` (section_refs của corpus outline).
    knowledge_query: KnowledgeQuery | None = None
    # F16: `memory` chạy một lệnh trên kho `/memories` của agent.
    memory_query: MemoryCommand | None = None
    # Spec 057 §4: `calendar_find_free_slots` tìm khung giờ trống chung với đồng nghiệp.
    meeting_query: MeetingQuery | None = None
    # Spec 058 §8: `template_request_change` tạo yêu cầu sửa Template cho admin duyệt.
    template_change_query: TemplateChangeQuery | None = None
    # Spec 031 §2: `sandbox_run` backend docker chạy code trong container của cây run.
    sandbox_query: SandboxQuery | None = None
    # Spec 031 §1 / Spec 063: `files_list` / `files_read` / `files_save` — file của hội thoại và của yêu cầu này; `op` khớp
    # tool. `files_read` còn đọc file đính kèm được đưa cho run (thay `read_file`, Spec 026).
    conversation_files_query: ConversationFilesQuery | None = None
    # Spec 062 (D24): `skill_load` — thân skill của agent (snapshot đã pin), không phải tool của Template.
    skill_query: SkillQuery | None = None
    # Spec 063 §3: `routine_list` (routine của requester) và `notify` (thông báo cho requester).
    routine_query: RoutineListQuery | None = None
    notify_query: NotifyQuery | None = None
    # Spec 065: đối số của tool ticket / template_read / trace_read (validate theo `PLATFORM_QUERY_MODELS[tool]`).
    platform_query: dict[str, Any] | None = None
    # Spec 170: `browser` / `computer` — một hành động trên máy tính của agent.
    computer_query: ComputerQuery | None = None

    @model_validator(mode="after")
    def _query_matches_tool(self) -> "ToolRequestOutcome":
        names = {"metrics_query": "metric_query", "knowledge_search": "knowledge_query",
                 "knowledge_read": "knowledge_query", "memory": "memory_query",
                 "calendar_find_free_slots": "meeting_query", "template_request_change": "template_change_query",
                 "sandbox_run": "sandbox_query", "files_list": "conversation_files_query",
                 "files_read": "conversation_files_query", "files_save": "conversation_files_query",
                 "artifact_render": "conversation_files_query",
                 "skill_load": "skill_query", "routine_list": "routine_query", "notify": "notify_query",
                 **{tool: "platform_query" for tool in PLATFORM_QUERY_TOOL_IDS},
                 **{tool: "computer_query" for tool in COMPUTER_TOOL_IDS}}
        filled = {name for name in set(names.values()) if getattr(self, name) is not None}
        if filled != {names[self.tool]}:
            raise ValueError(f"{self.tool} cần đúng {names[self.tool]}")
        knowledge = self.knowledge_query
        if self.tool == KNOWLEDGE_SEARCH_TOOL_ID and knowledge.section_refs:
            raise ValueError("knowledge_search tìm theo query; đọc section theo mục lục bằng knowledge_read")
        if self.tool == KNOWLEDGE_READ_TOOL_ID and not knowledge.section_refs:
            raise ValueError("knowledge_read cần section_refs lấy từ mục lục corpus outline")
        files = self.conversation_files_query
        if files is not None and files_tool_id(files.op) != self.tool:
            raise ValueError(f"{self.tool} không làm op {files.op}")
        if self.tool in PLATFORM_QUERY_TOOL_IDS:
            PLATFORM_QUERY_MODELS[self.tool].model_validate(self.platform_query)
        return self


# ID tool trong cAI (ADR 011 D9): built-in hoặc tool connector khai trong `tools.yaml` của Template.
ToolIdRef = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,62}$")]
BUILTIN_TOOL_IDS = frozenset({METRICS_TOOL_ID, *KNOWLEDGE_TOOL_IDS, MEMORY_TOOL_ID, MEETING_TOOL_ID,
                              TEMPLATE_CHANGE_TOOL_ID, "sandbox_run", *FILES_TOOL_IDS, "skill_load",
                              ROUTINE_LIST_TOOL_ID, NOTIFY_TOOL_ID, *PLATFORM_QUERY_TOOL_IDS, *COMPUTER_TOOL_IDS})
# Spec 062 (D24): built-in của platform cho skill (progressive disclosure) — mọi agent có skill bind đều có, không khai
# trong `tools.yaml` của Template (skill bind cho agent đã là binding); thân skill lấy từ snapshot đã pin của run.
LOAD_SKILL_TOOL_ID = "skill_load"
# File đính kèm được đưa vào context lượt model: mỗi file là một `ToolCallResult` với `tool_id` này (evidence
# `file:<file_id>` chỉ mang mô tả file) để model cite được file mà không cần đọc (Spec 026 §2). Văn bản đọc bằng
# `files_read` (kết quả `tool_id = files_read`, nguồn `file:<file_id>`).
ATTACHMENT_TOOL_ID = "attachment"
# Tool built-in sandbox chạy code: backend hosted (Spec 024) model gọi qua tool hosted của provider trong lượt model;
# backend docker (Spec 031 §2) model gọi qua `tool_request` với `sandbox_query` — đều không qua `tool_call`.
SANDBOX_TOOL_ID = "sandbox_run"


class ToolCallOutcome(_Model):
    """Gọi tool connector tổng quát (Spec 012 §4.1): `tool_id` + `args` theo inputSchema đã pin.

    Built-in giữ `tool_request` (query có kiểu riêng). Args được gate validate theo manifest trong
    Template version run đã pin trước khi gọi; sai thì trả lỗi có cấu trúc, không gọi server.
    """

    outcome_kind: Literal["tool_call"] = "tool_call"
    tool_id: ToolIdRef
    args: dict[str, Any] = {}

    @model_validator(mode="after")
    def _connector_tool(self) -> "ToolCallOutcome":
        if self.tool_id in BUILTIN_TOOL_IDS:
            raise ValueError(f"{self.tool_id} là tool built-in, dùng outcome tool_request")
        if self.tool_id == SANDBOX_TOOL_ID:
            raise ValueError(f"{SANDBOX_TOOL_ID} chạy code ngay trong lượt model (code interpreter), không qua tool_call")
        if self.tool_id == ATTACHMENT_TOOL_ID:
            raise ValueError("file đính kèm đã nằm trong context (attachments); đọc văn bản bằng tool_request files_read")
        return self


# Tiền tố delegation_key dành riêng cho vòng tranh luận do platform dựng (Spec 019); model không dùng được.
DEBATE_KEY_PREFIX = "debate:"


class DelegateOutcome(_Model):
    outcome_kind: Literal["delegate"] = "delegate"
    assignments: list[DelegationRequest] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_keys(self) -> "DelegateOutcome":
        keys = [a.delegation_key for a in self.assignments]
        if len(keys) != len(set(keys)):
            raise ValueError("delegation_key trùng trong cùng outcome")
        if any(key.startswith(DEBATE_KEY_PREFIX) for key in keys):
            raise ValueError(f"delegation_key không được bắt đầu bằng '{DEBATE_KEY_PREFIX}' (dành cho vòng tranh luận)")
        return self


class HumanRequestOutcome(_Model):
    outcome_kind: Literal["human_request"] = "human_request"
    wait_reason: Literal["approval", "access", "input"]
    question: str | None = None
    report: Report | None = None
    proposal: ProposalDraft | None = None
    # Spec 055 §6 (`ask_member`): principal_id của thành viên phòng được hỏi (không phải requester); None = hỏi requester.
    # Chỉ trusted adapter (protocol native) điền; không nằm trong schema output của protocol decision.
    addressee: str | None = Field(default=None, exclude_if=lambda value: value is None)
    # Review UX 04/10 (#4): resource bị từ chối (`<loại>:<id>`) khi platform (kiểm context) dừng run chờ quyền; để câu chờ
    # quyền nêu nguồn thiếu. Chỉ trusted adapter điền; không nằm trong schema output của model.
    access_refs: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)
    # Spec 086: câu hỏi trắc nghiệm của `ask_requester`/`ask_member` (1–4 câu); `question` là câu dẫn của thẻ. Chỉ trusted
    # adapter (protocol native) điền; None = câu hỏi chữ như cũ.
    choices: list[ChoiceQuestion] | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def _approval_needs_proposal(self) -> "HumanRequestOutcome":
        if self.wait_reason == "input" and not (self.question or "").strip():
            raise ValueError("wait_reason=input cần câu hỏi")
        if self.choices is not None and (self.wait_reason != "input" or not 1 <= len(self.choices) <= MAX_CHOICE_QUESTIONS):
            raise ValueError(f"choices chỉ dùng với wait_reason=input, 1–{MAX_CHOICE_QUESTIONS} câu")
        if self.wait_reason == "approval" and self.proposal is None:
            raise ValueError("wait_reason=approval cần proposal")
        if self.addressee is not None and self.wait_reason != "input":
            raise ValueError("addressee chỉ dùng với wait_reason=input (ask_member)")
        return self


class StepApprovalOutcome(_Model):
    """Agent xin con người duyệt một bước trước khi làm (Phase H).

    Lớp duyệt một chiều: agent được THÊM điểm duyệt cho bước nó thấy rủi ro/chưa rõ, không bỏ
    được điểm duyệt platform/Template bắt buộc. `action` là hành động cụ thể (tool/giao việc) sẽ
    chạy đúng như mô tả nếu được duyệt; None khi bước chỉ mô tả bằng lời (model làm tiếp sau khi
    được duyệt). Từ chối/yêu cầu sửa → không được làm bước đó.
    """

    outcome_kind: Literal["step_approval"] = "step_approval"
    description: str = Field(min_length=1, max_length=2000)
    reason: str = Field(min_length=1, max_length=2000)
    action: Annotated[Union[ToolRequestOutcome, ToolCallOutcome, DelegateOutcome],
                      Field(discriminator="outcome_kind")] | None = None

    @model_validator(mode="after")
    def _not_blank(self) -> "StepApprovalOutcome":
        if not self.description.strip() or not self.reason.strip():
            raise ValueError("step_approval cần mô tả bước và lý do xin duyệt")
        return self


class FinalOutcome(_Model):
    outcome_kind: Literal["final"] = "final"
    # Chỉ trusted adapter thêm nguồn; không nằm trong schema output của OpenAI.
    source_refs: list[SourceRef] = []
    summary: str | None = None
    report: Report | None = None


class AskParentOutcome(_Model):
    """Spec 055 §5 (Q5): run con hỏi agent cha về phạm vi/ý định của việc được giao. Run con chờ (`waiting_parent`); cha
    trả lời trong một lượt trả lời hoặc hỏi tiếp requester. Run gốc không có cha nên không dùng được."""

    outcome_kind: Literal["ask_parent"] = "ask_parent"
    question: str = Field(min_length=1, max_length=4000)

    @model_validator(mode="after")
    def _not_blank(self) -> "AskParentOutcome":
        if not self.question.strip():
            raise ValueError("ask_parent cần câu hỏi")
        return self


class AnswerChildOutcome(_Model):
    """Spec 055 §5: agent cha trả lời câu hỏi của run con trong lượt trả lời (`phase = answer_child`); câu trả lời là dữ
    liệu cho con, không cấp quyền. `assignment_id` phải là việc đang hỏi."""

    outcome_kind: Literal["answer_child"] = "answer_child"
    assignment_id: str = Field(min_length=1)
    answer: str = Field(min_length=1, max_length=8000)

    @model_validator(mode="after")
    def _not_blank(self) -> "AnswerChildOutcome":
        if not self.answer.strip():
            raise ValueError("answer_child cần câu trả lời")
        return self


class FailureOutcome(_Model):
    outcome_kind: Literal["failure"] = "failure"
    code: str
    message: str


# --- Tranh luận có điều phối (Spec 019) ---


class DebateConfig(_Model):
    """`interaction` của agent moderator trong Template (Spec 019 §1), pin trong snapshot của run.

    Validator Template kiểm participants (≥ 2, không trùng, là agent trong `delegates`, không phải chính
    moderator) và `max_rounds` ≤ `CAI_DEBATE_MAX_ROUNDS`; ở đây chỉ giữ hình dạng.
    """

    mode: Literal["debate"] = "debate"
    participants: tuple[str, ...] = Field(min_length=2)
    max_rounds: int = Field(ge=1)
    stop: Literal["consensus_or_max_rounds", "max_rounds"] = "consensus_or_max_rounds"
    judge: Literal["requester", "moderator"] = "requester"


class OpenDebateOutcome(_Model):
    """Moderator mở tranh luận (Spec 019 §2): chỉ nêu câu hỏi; participant, số vòng, điều kiện dừng và
    người phân xử lấy từ Template, không do model khai. Platform chạy các vòng một cách tất định."""

    outcome_kind: Literal["open_debate"] = "open_debate"
    question: str = Field(min_length=1, max_length=4000)

    @model_validator(mode="after")
    def _not_blank(self) -> "OpenDebateOutcome":
        if not self.question.strip():
            raise ValueError("open_debate cần câu hỏi tranh luận")
        return self


class DebateAssessmentOutcome(_Model):
    """Moderator đánh giá đồng thuận sau một vòng (`stop: consensus_or_max_rounds`)."""

    outcome_kind: Literal["debate_assessment"] = "debate_assessment"
    consensus: bool
    agreed_points: list[str] = []
    open_points: list[str] = []


class DebatePosition(_Model):
    participant_id: str
    position: str
    source_refs: list[str] = []


class DisputedPoint(_Model):
    point: str
    positions: list[DebatePosition] = []


class DebateSummaryOutcome(_Model):
    """Bản tổng hợp của moderator khi tranh luận kết thúc: điểm đồng thuận, điểm còn tranh chấp (kèm
    evidence mỗi bên), khuyến nghị. `conclusion` chỉ dùng khi `judge: moderator`."""

    outcome_kind: Literal["debate_summary"] = "debate_summary"
    agreed_points: list[str] = []
    disputed_points: list[DisputedPoint] = []
    recommendation: str = ""
    conclusion: str | None = None
    limitations: list[str] = []


class DebateCitation(_Model):
    source_id: str
    label: str


class DebateArgument(_Model):
    """Lập luận cuối của một participant trong một vòng: summary của run con + citation đã lọc."""

    participant_id: str
    status: Literal["succeeded", "failed"]
    argument: str = ""
    citations: list[DebateCitation] = []
    child_run_id: str | None = None
    failure_code: str | None = None


class DebateRound(_Model):
    round: int
    arguments: list[DebateArgument] = []


class DebateAssessment(_Model):
    round: int
    consensus: bool
    agreed_points: list[str] = []
    open_points: list[str] = []
    # Model không trả đánh giá hợp lệ: coi như chưa đồng thuận, ghi chú để người đọc biết.
    note: str | None = None


class DebateSummary(_Model):
    agreed_points: list[str] = []
    disputed_points: list[DisputedPoint] = []
    recommendation: str = ""
    conclusion: str | None = None
    limitations: list[str] = []
    # True khi platform tự dựng tổng hợp (hết budget, model không trả tổng hợp hợp lệ).
    platform_generated: bool = False


class DebateJudgment(_Model):
    """Phân xử của requester: dữ liệu cho moderator, không phải chỉ dẫn hệ thống (Spec 019 §2)."""

    choice: Literal["side", "conclusion", "more_round"]
    participant_id: str | None = None
    text: str = ""
    actor_id: str
    after_round: int


class DebateState(_Model):
    """Trạng thái tranh luận trong state của run moderator; orchestrator lưu bền để hiển thị/audit."""

    question: str
    config: DebateConfig
    rounds: list[DebateRound] = []
    assessments: list[DebateAssessment] = []
    status: Literal["running", "awaiting_judgment", "concluded"] = "running"
    end_reason: Literal["consensus", "max_rounds", "tree_budget", "run_budget", "participants_failed"] | None = None
    summary: DebateSummary | None = None
    judgments: list[DebateJudgment] = []

    @property
    def rounds_completed(self) -> int:
        return len(self.rounds)


class DebateOption(_Model):
    """Agent này được mở tranh luận (Template `interaction.mode: debate`); dữ liệu tham khảo cho model."""

    participants: list[str]
    max_rounds: int
    stop: str
    judge: str


class PlanProposalOutcome(PlanContent):
    """Agent gọi tool `plan_update` (Spec 042; Spec 062 sửa đổi 10/10/2026): tạo / cập nhật kế hoạch và thẻ bước của yêu cầu.
    Chế độ duyệt Tự động: áp dụng ngay; Duyệt kế hoạch: run dừng chờ requester duyệt / sửa / yêu cầu lập lại. Gọi khi đã
    có kế hoạch được áp dụng = bản sửa đổi (Duyệt kế hoạch: phải duyệt lại nếu đổi bước/agent)."""

    outcome_kind: Literal["plan_proposal"] = "plan_proposal"


class PlanVersion(PlanContent):
    """Một bản kế hoạch trong run: `revision` tăng theo mỗi bản agent đề xuất; `edited` = bản được duyệt là bản người
    duyệt sửa; `approval`: `human` = con người duyệt, `not_required` = bản sửa đổi chỉ đổi câu chữ (áp dụng ngay), `auto`
    = request ở chế độ duyệt Tự động (Spec 054 §2): kế hoạch tự áp dụng, không proposal/wait."""

    revision: int = Field(ge=1)
    edited: bool = False
    approval: Literal["human", "not_required", "auto"] | None = None
    diff: PlanDiff | None = None
    # Spec 062 (D6): các bước của bản đã duyệt trước bị bỏ ở bản này hoặc bản trước nữa (thẻ bước gạch ngang); bước
    # được thêm lại thì ra khỏi danh sách.
    removed_steps: list[PlanStep] = []
    # Spec 062 (D22): lúc agent gửi bản này (lời gọi tool `plan_update`) — mục của bản trong dòng thời gian hội thoại đứng tại
    # đây; bản người duyệt sửa giữ giờ của bản đề xuất. None với kế hoạch ghi trước sửa đổi.
    created_at: datetime | None = None


class PlanAttempt(_Model):
    """Một lần giao việc thực hiện một bước (giao lại sau lỗi là lần mới của cùng bước)."""

    step_id: str
    delegation_key: str
    target_agent_id: str


class PlanState(_Model):
    """Kế hoạch của run (state graph; orchestrator lưu bền để hiển thị). `status`: `proposed` (chờ duyệt), `revising`
    (người duyệt yêu cầu lập lại, agent đang soạn bản mới), `approved`, `rejected` (người duyệt từ chối, yêu cầu dừng),
    `not_approved` (hết số lần lập lại). Trạng thái từng bước suy ra từ `attempts` + kết quả con (`planning.step_statuses`)."""

    plan_id: str
    status: Literal["proposed", "revising", "approved", "rejected", "not_approved"]
    approved: PlanVersion | None = None
    pending: PlanVersion | None = None
    last_revision: int = 0
    rejections: int = 0
    attempts: list[PlanAttempt] = []
    # Spec 062 (D22): các bản đã áp dụng trước bản `approved` hiện hành, cũ trước mới sau — mỗi bản một mục trong dòng
    # thời gian (bản sửa thêm vào, không ghi đè bản cũ). Rỗng với kế hoạch ghi trước sửa đổi.
    history: list[PlanVersion] = []


class PlanStepProgress(PlanStep):
    status: PlanStepStatus = "pending"
    attempts: int = 0


class PlanContext(_Model):
    """Kế hoạch trong context lượt model (dữ liệu, không phải chỉ dẫn hệ thống): bản đã duyệt kèm trạng thái từng bước,
    hoặc bản đang chờ/đang được yêu cầu lập lại."""

    status: Literal["proposed", "revising", "approved", "rejected", "not_approved"]
    revision: int
    title: str
    scope: str = ""
    steps: list[PlanStepProgress]
    assumptions: list[str] = []
    open_questions: list[str] = []
    edited: bool = False


class PlanningOption(_Model):
    """Agent được bind tool `plan_update` (Spec 062, sửa đổi 10/10/2026); dữ liệu tham khảo cho model: số lần còn được lập lại
    kế hoạch và cách kế hoạch được áp dụng."""

    revisions_left: int
    # Spec 054 §2: `auto` = kế hoạch được áp dụng ngay (chế độ duyệt Tự động của request); `required` = chờ duyệt.
    approval: Literal["auto", "required"] = "required"


# --- Function calling gốc (Spec 043) ---

# Giao thức quyết định của model: `decision` = một envelope structured output (`_Decision`); `native` = function calling
# gốc của provider (mỗi outcome/tool là một function). Pin theo run (snapshot), không đổi giữa chừng.
ModelProtocol = Literal["decision", "native"]
MODEL_PROTOCOLS: tuple[str, ...] = ("decision", "native")
# Trần số lời gọi tool/dữ liệu song song trong một response (protocol native); vượt → output sai, model sửa một lần.
MAX_PARALLEL_TOOL_CALLS = 8

ToolAction = Annotated[Union[ToolRequestOutcome, ToolCallOutcome], Field(discriminator="outcome_kind")]


class ToolBatchOutcome(_Model):
    """Các lời gọi tool/dữ liệu của MỘT response (protocol native, Spec 043 §3): mỗi phần tử là đúng outcome nội bộ như
    protocol decision (`tool_request`/`tool_call`), `call_refs[i]` là `call_id` provider cấp cho lời gọi thứ i để kết
    quả trả lại model thành `function_call_output`. Graph tách lô thành từng lời gọi, mỗi lời gọi qua gate như cũ."""

    outcome_kind: Literal["tool_batch"] = "tool_batch"
    calls: list[ToolAction] = Field(min_length=1, max_length=MAX_PARALLEL_TOOL_CALLS)
    call_refs: list[str] = Field(min_length=1, max_length=MAX_PARALLEL_TOOL_CALLS)

    @model_validator(mode="after")
    def _paired(self) -> "ToolBatchOutcome":
        if len(self.calls) != len(self.call_refs):
            raise ValueError("mỗi lời gọi cần đúng một call_ref")
        if len(set(self.call_refs)) != len(self.call_refs) or not all(ref.strip() for ref in self.call_refs):
            raise ValueError("call_ref phải khác rỗng và không trùng")
        return self


class NativeCallRecord(_Model):
    """Một lời gọi tool của protocol native đã có kết quả trong run (Spec 043 §4, Spec 046): `call_id` provider cấp và
    vị trí kết quả trong state (`<field>:<index>`, field ∈ tool_results/metrics_results/knowledge_results). Lượt model
    sau trả kết quả đó cho model thành `function_call_output` đúng `call_id`; nội dung vẫn đọc từ view của context."""

    call_id: str
    result: str


class JoinTaskOutcome(_Model):
    """Spec 062 §5: tin của requester thuộc một việc đang chạy của chính họ với cùng agent gốc (`running_tasks`) —
    platform chuyển tin gốc thành câu trả lời (việc đang hỏi requester) hoặc điều hướng của việc #n, rồi kết thúc
    request mới (không câu trả lời riêng). Chỉ run gốc; không cấp quyền."""

    outcome_kind: Literal["task_join"] = "task_join"
    task_number: int = Field(ge=1)


# Spec 066 §3: trần số `task_message` của một lượt (một response gọi nhiều lần, mỗi lần một việc).
MAX_TASK_MESSAGES_PER_TURN = 8


class TaskMessageItem(_Model):
    """Một chỉ dẫn agent giao việc gửi vào việc đang chạy nó đã giao (con trực tiếp)."""

    assignment_id: str = Field(min_length=1)
    text: str = Field(min_length=1, max_length=4000)

    @model_validator(mode="after")
    def _not_blank(self) -> "TaskMessageItem":
        if not self.text.strip():
            raise ValueError("task_message cần nội dung")
        return self


class TaskMessageOutcome(_Model):
    """Spec 066 §3: lượt `guidance_waiting` của run đang chờ con — gửi chỉ dẫn vào các việc đang chạy run này đã giao
    (cơ chế điều hướng Spec 055 §4, tác giả = agent giao việc), rồi run chờ con tiếp. Không cấp quyền."""

    outcome_kind: Literal["task_message"] = "task_message"
    messages: list[TaskMessageItem] = Field(min_length=1, max_length=MAX_TASK_MESSAGES_PER_TURN)


class KeepWaitingOutcome(_Model):
    """Spec 066 §3: lượt `guidance_waiting` không cần nhắn việc nào — run chờ con tiếp (chỉ dẫn vẫn ở history)."""

    outcome_kind: Literal["keep_waiting"] = "keep_waiting"


Outcome = Annotated[
    Union[ToolRequestOutcome, ToolCallOutcome, DelegateOutcome, HumanRequestOutcome, StepApprovalOutcome,
          FinalOutcome, FailureOutcome, OpenDebateOutcome, DebateAssessmentOutcome, DebateSummaryOutcome,
          PlanProposalOutcome, ToolBatchOutcome, AskParentOutcome, AnswerChildOutcome, JoinTaskOutcome,
          TaskMessageOutcome, KeepWaitingOutcome],
    Field(discriminator="outcome_kind"),
]
OUTCOME_ADAPTER: TypeAdapter[Outcome] = TypeAdapter(Outcome)

# Mã failure khi output model không đúng contract outcome; harness cho model sửa một lần (graphs.py).
MODEL_OUTPUT_INVALID = "model_output_invalid"
# Spec 051: lỗi tạm thời của provider hết retry trong lượt → run chờ provider rồi chạy tiếp cùng run (`provider_backoff`);
# cờ tạm dừng đặt giữa hai lần thử → node dừng như điểm an toàn (`pause_requested`); hết lịch chờ mà chưa thu được gì →
# run `failed` với `provider_unavailable` (có gì rồi thì kết quả một phần cùng lý do). Hai mã đầu chỉ là tín hiệu nội bộ
# giữa model port và graph, không bao giờ thành failure của run.
PROVIDER_BACKOFF = "provider_backoff"
PAUSE_REQUESTED = "pause_requested"
PROVIDER_UNAVAILABLE = "provider_unavailable"


def validation_summary(exc: Exception, limit: int = 1000) -> str:
    """Tóm tắt lỗi validate đọc được: `vị trí: lý do` cho từng lỗi, không kèm input của model.

    `str(ValidationError)` của tagged union mở đầu bằng danh sách mọi nhánh union nên phần hữu ích
    (field nào, validator nào) bị cắt mất khi rút gọn; ở đây chỉ giữ vị trí và thông điệp.
    """
    errors = getattr(exc, "errors", None)
    if callable(errors):
        try:
            items = errors(include_url=False, include_input=False, include_context=False)
        except TypeError:  # không phải ValidationError của pydantic
            items = None
        if items:
            parts = [f"{'.'.join(str(part) for part in item.get('loc', ())) or '(root)'}: {item.get('msg', '')}"
                     for item in items]
            text = f"{len(parts)} lỗi validate outcome: " + "; ".join(parts)
            return text if len(text) <= limit else text[: limit - 1] + "…"
    text = f"{type(exc).__name__}: {exc}"
    return text if len(text) <= limit else text[: limit - 1] + "…"


class FailureInfo(_Model):
    code: str
    message: str


# Spec 036: lý do một run kết thúc sớm với kết quả một phần (không phải failure). `budget_exhausted` kèm `budget`
# cho biết ngân sách nào hết; `repeated_tool_error` (loop guard) và `model_output_invalid` (output vẫn sai sau khi cho
# sửa) cũng kết thúc mềm như vậy.
# `stopped_by_user` (Spec 055 §4): người yêu cầu bấm Dừng riêng phần việc này; platform tự lập kết quả một phần.
StopReason = Literal["budget_exhausted", "repeated_tool_error", "model_output_invalid", "provider_unavailable",
                     "stopped_by_user"]
BudgetKind = Literal["run_steps", "tree_steps", "run_tokens", "tree_tokens", "tree_time"]


class PartialResult(_Model):
    """Kết quả một phần (Spec 036 §2): run vẫn `succeeded`, kết quả mang lý do dừng sớm.

    `finished_by`: `model` = lượt cuối không tool do agent tự viết; `platform` = lượt cuối không dùng được (hết hẳn
    budget, lỗi, output sai) nên platform tự tổng hợp từ phần đã có, không gọi model.
    """

    reason: StopReason
    budget: BudgetKind | None = None
    finished_by: Literal["model", "platform"] = "model"


class HumanTaskResult(_Model):
    """Kết quả human task (Spec 009 §3): dữ liệu do con người gửi, không phải chỉ dẫn.

    `cannot_do` gồm cả người nhận báo không làm được, requester hủy (S4), người duyệt từ chối giao
    việc và run giao việc đã dừng (failed/cancelled); `reason` phân biệt nguồn gốc. `refs` là ref tùy ý người nhận gửi kèm, không phải
    source đã xác minh nên không cite được như evidence.
    """

    task_id: str | None = None
    assignee_ref: str
    outcome: Literal["done", "cannot_do"]
    summary: str
    refs: list[str] = []
    reason: Literal["submitted", "cancelled_by_requester", "not_approved", "parent_run_ended"] = "submitted"


class ChildFileRef(_Model):
    """File một nhánh con đã sinh ra (Spec 052 B3), platform dựng từ `run_files` của cây con (không do model viết):
    lời gọi đã sinh ra file (`tool_id`, args), `meta` rút gọn (mốc/khung, số dòng, cắt…), số dòng và nguồn cite được.
    Run cha dùng để kiểm số liệu trên file trong sandbox của mình thay vì giao lại."""

    file_id: str
    name: str
    tool_id: str | None = None
    args: dict[str, Any] | None = None
    meta: dict[str, Any] = {}
    row_count: int | None = None
    source_id: str


class ChildResult(_Model):
    """Kết quả một nhánh con, keyed theo assignment_id khi trả về parent.

    Human task: `assignee_kind = user`, không có child run, `agent_id` là principal người nhận
    và kết quả nằm ở `human_result` (status luôn `succeeded`; `cannot_do` là dữ liệu cho agent xử lý).
    """

    assignment_id: str
    delegation_key: str
    child_run_id: str | None
    agent_id: str
    status: Literal["succeeded", "failed"]
    assignee_kind: Literal["agent", "user"] = "agent"
    human_result: HumanTaskResult | None = None
    summary: str | None = None
    # Source ID mà agent con cite trong report/kết quả cuối (Spec 015 §2, Q15.12), đã lọc về các ID
    # thật sự được trả về trong cây của con. Evidence thô nằm ở các field kết quả bên dưới.
    citations: list[str] = []
    metrics_results: list[MetricsResult] = []
    knowledge_results: list[KnowledgeResult] = []
    # Kết quả tool connector (MCP) của nhánh con; evidence cite được như nguồn khác.
    tool_results: list[ToolCallResult] = []
    failure: FailureInfo | None = None
    # Spec 036: nhánh con dừng sớm (hết ngân sách, lặp lỗi tool, output sai) nhưng vẫn trả phần đã làm được.
    partial: PartialResult | None = None
    # Spec 041: report cuối của con (claim, số liệu, công thức, nguồn, hạn chế) — phần cô đọng run cha thấy thay cho
    # evidence thô. None với kết quả con ghi trước spec, human task, run con lỗi.
    report: Report | None = None
    # Spec 050 §7: chỉ có trong VIEW của run cha (`condense_child`): nguồn của nhánh con không được cite (kết quả tool,
    # truy xuất) — model thấy danh sách handle, không thấy stub/nội dung. State giữ evidence thô ở các field trên.
    uncited_sources: list[SourceRef] = []
    # Spec 052 B3: file của cây con (export, file sandbox sinh ra, file tái dùng) kèm lời gọi và mốc — thay stub kết quả tool
    # chưa cite trong view của run cha. Rỗng với kết quả con ghi trước spec, human task. Key cũ `artifacts` (trước Spec 084):
    # migration 0069 đổi trong `assignments.result`, còn lại ở state checkpoint LangGraph của run đang dở lúc nâng cấp.
    files: list[ChildFileRef] = Field(default=[], validation_alias=AliasChoices("files", "artifacts"))
    # Spec 055 §4 (retest 04/10): chỉ dẫn requester gửi riêng cho run con trong lúc nó làm (Điều hướng). Cha cần biết để
    # giữ phần requester đã yêu cầu trong câu trả lời cuối. Rỗng = không có chỉ dẫn / kết quả ghi trước thay đổi.
    requester_guidance: list[str] = []
    # R-04 (Project Lead 04/10/2026): nguồn từ history (việc trước của con trong hội thoại) mà con đã cite, kèm SourceRef
    # đầy đủ — cha cite lại được và message giữ lineage. Rỗng = con không cite nguồn history / kết quả ghi trước thay đổi.
    history_sources: list[SourceRef] = []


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
    # `room_member` (Spec 055 §6): thành viên khác của phòng chứa run, hỏi được bằng `ask_member`.
    # `invitee` (Spec 057 §4): người trong org mời họp được (agent bind `calendar_find_free_slots`).
    relations: list[Literal["requester", "approver", "delegate", "effect_candidate", "task_candidate", "room_member",
                            "invitee"]]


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
    # Spec 022: `tool` = gọi tool ghi sau khi con người duyệt; `payload.fields` là đối số tool đúng
    # `payload_schema` (input_schema đã pin), `recipient_ref` = `tool:<tool_id>`, không có ứng viên.
    kind: Literal["task", "tool"] = "task"
    tool_id: str | None = None
    risk_tier: Literal["W", "X"] | None = None


class CorpusOption(_Model):
    """Corpus `knowledge_search`/`knowledge_read` được dùng trong run: bind cho agent và được phép (ADR 010 §12).

    Chỉ gồm corpus `indexed`; corpus `full_context` và thẻ mục lục `outline` đã nằm trong `knowledge_results` từ đầu run.
    Dữ liệu tham khảo, không cấp quyền: router vẫn kiểm lại lúc truy xuất.
    """

    corpus_id: str
    description: str
    # Corpus Template khai `requires_approval`: truy xuất dừng chờ requester duyệt (một lần mỗi run).
    requires_approval: bool = False


class ToolOption(_Model):
    """Tool connector agent được bind (Spec 012 §4.1): manifest đã pin trong Template version.

    Model gọi bằng outcome `tool_call` với `args` đúng `input_schema`. Dữ liệu tham khảo, không cấp
    quyền: gate vẫn kiểm `tool.execute` lúc gọi. Mô tả do server khai là dữ liệu không tin cậy.
    """

    tool_id: str
    description: str
    input_schema: dict[str, Any]
    risk_tier: Literal["R", "RX"]


class DelegateOption(_Model):
    """Agent mà agent hiện tại được giao việc trong run này (Spec 015 §2, Q15.1).

    Chỉ gồm agent khai trong `delegates` của agent **và** requester còn quyền `agent.execute` trên
    agent đó; agent bị tắt bị ẩn. `description` lấy từ `responsibilities` của agent nhận. Dữ liệu
    tham khảo, không cấp quyền: orchestrator vẫn kiểm lại khi ghi assignment.
    """

    agent_id: str
    display_name: str
    description: str = ""


class AttachmentFile(_Model):
    """File hội thoại được đưa cho run (Spec 026 §2): metadata, không có nội dung. Dữ liệu người dùng cung cấp, không
    phải chỉ dẫn.

    - Bảng: `row_count`/`column_count`/`columns`/`sheets`; `preview_rows` (vài dòng đầu) chỉ khi agent không có sandbox.
    - `in_sandbox`: file có trong sandbox của agent (Spec 024). `readable`: đọc được bằng `files_read` (văn bản, agent
      bind `files_read`). `image_attached`: ảnh được gửi kèm request model lượt này.
    - `source_id` = `file:<file_id>`: cite như nguồn.
    """

    file_id: str
    source_id: str
    name: str
    kind: Literal["table", "text", "image", "file"]
    mime_type: str
    size_bytes: int
    row_count: int | None = None
    column_count: int | None = None
    columns: list[str] = []
    sheets: list[str] = []
    preview_rows: list[list[str]] = []
    in_sandbox: bool = False
    readable: bool = False
    image_attached: bool = False
    notes: list[str] = []


class ModelContext(_Model):
    """Context giới hạn cho một lượt model; không mang toàn transcript."""

    run_id: str
    agent_id: str
    # Graph hợp nhất (Spec 015): `act` = lượt thường (đầu run, sau kết quả tool, sau khi requester trả
    # lời); `synthesize` = lượt ngay sau khi đủ kết quả delegate; `revise`/`repair` như trước;
    # `step_decided`: lượt ngay sau khi con người quyết định một bước agent/luật xin duyệt (Phase H);
    # `feedback` mang quyết định (và ghi chú nếu có).
    # Tranh luận (Spec 019): `debate_assess` = đánh giá đồng thuận sau một vòng; `debate_summarize` =
    # lập bản tổng hợp khi tranh luận kết thúc.
    # Spec 036: `finalize` = lượt cuối không tool (hết ngân sách, lặp lỗi tool, output sai): chỉ trả `final`.
    # Spec 042: `plan_decided` = lượt ngay sau khi người duyệt quyết định kế hoạch, hoặc kế hoạch vừa ghi được áp dụng /
    # bị trả lại vì không hợp lệ (`feedback` mang quyết định/thông báo).
    # Spec 055 §5: `answer_child` = lượt trả lời của agent cha khi một run con hỏi (`feedback` mang câu hỏi): chỉ trả lời
    # (`answer_child`) hoặc hỏi requester, không giao việc mới.
    # Spec 066 §3: `guidance_waiting` = lượt của run đang chờ con khi có chỉ dẫn mới cho nó (history mang chỉ dẫn,
    # `feedback` mang các việc đang chạy): chỉ `task_message`, `ask_requester` hoặc `keep_waiting`.
    phase: Literal["act", "synthesize", "revise", "repair", "step_decided", "debate_assess", "debate_summarize",
                   "finalize", "plan_decided", "answer_child", "guidance_waiting"]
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
    # Chỉ org dùng Template và agent có knowledge_search/knowledge_read (Spec 009 §7).
    corpora: list[CorpusOption] = []
    # Tool connector được bind cho agent (Spec 012) và kết quả gọi tool trong run.
    tools: list[ToolOption] = []
    tool_results: list[ToolCallResult] = []
    # Agent được giao việc trong run này (Spec 015 §2): `delegates` của agent ∩ quyền hiện hành.
    delegates: list[DelegateOption] = []
    # Tên hiển thị của agent khai trong `delegates` mà requester chưa có `agent.execute` (persona test 18/10): chỉ để model
    # nói rõ là thiếu quyền và đề nghị ticket, không gửi như context và không cấp quyền.
    unavailable_delegates: list[str] = []
    # Spec 140 §8c (ST-3): múi giờ IANA requester đã chọn trong Tùy chọn (None = chưa chọn, dùng múi giờ của org); đối số
    # timezone của tool (lịch chạy, giờ hẹn) theo múi giờ này. Context Builder (MemberContextModel) thêm trước model call.
    requester_timezone: str | None = None
    # Spec 019: agent moderator chưa mở tranh luận trong run → được trả `open_debate`; tranh luận đã mở
    # → trạng thái các vòng, đánh giá, tổng hợp và phân xử (dữ liệu, không phải chỉ dẫn).
    debate_option: DebateOption | None = None
    debate: DebateState | None = None
    # Spec 026: file hội thoại được đưa cho run (đính kèm tin nhắn/reply, hoặc `input_refs` của assignment).
    attachments: list[AttachmentFile] = []
    # Spec 031 §1 (Q19, 08/10/2026): tối đa 10 file hội thoại có từ trước yêu cầu này (chưa đưa cho run), mỗi file một
    # dòng chữ: id, tên, gốc (người tải lên / agent lưu, từ yêu cầu nào), "không khả dụng" khi thiếu quyền nguồn. Chỉ agent
    # bind `files_list`/`files_read`/`files_save`; chuỗi thuần (không mang source_id: file chưa được đưa cho run, lấy
    # bằng tool khi cần).
    conversation_files: list[str] = []
    # Spec 036: dòng ngân sách còn lại (lượt model, token, thời gian) do platform sinh cho lượt này; None = không có
    # budget nào được cấu hình (test).
    budget: str | None = None
    # Spec 042 / Spec 062 (sửa đổi 10/10/2026): agent được bind tool `plan_update` (None = không lập kế hoạch được) và kế hoạch
    # hiện có của run.
    planning: PlanningOption | None = None
    plan: PlanContext | None = None
    # Spec 054 §1: chế độ duyệt của request (None = không rõ, như `plan_first`). Chỉ để chọn chỉ dẫn platform (`auto`:
    # nêu giả định thay vì hỏi lại); không gửi như context.
    approval_mode: Literal["auto", "plan_first"] | None = None
    # Spec 043: lời gọi tool của protocol native đã có kết quả (theo thứ tự chạy); rỗng ở protocol decision.
    native_calls: list[NativeCallRecord] = []
    # Spec 046: input đã gửi model ở lượt trước của run (append-only, `harness.runtime.transcript`); None = lượt đầu
    # hoặc port không dùng transcript. Không phải dữ liệu nguồn: không gửi như context JSON, không kiểm quyền nguồn
    # (nội dung trong đó là bản dựng từ chính các field của context đã kiểm).
    transcript: dict[str, Any] | None = None
    # Spec 050: handle nguồn của hội thoại đã gán cho lượt này (`"<source_id>@<source_version>"` → `"S7"`), do lớp
    # context (`SourceHandleModel`) gán theo lô sau kiểm quyền. None = port tự đánh số local trong transcript. Không phải
    # dữ liệu nguồn: không kiểm quyền, không gửi như context.
    source_handles: dict[str, str] | None = None
    # F16: khối memory (chỉ mục MEMORY.md + protocol) do MemoryContextModel nạp một lần đầu run, render vào
    # system instructions (ổn định trong run); không gửi như context JSON.
    memory_block: str = ""
    # Spec 055 §5: run con (không phải bên tranh luận) được hỏi agent cha bằng `ask_parent`; ổn định trong run. Không gửi
    # như context.
    can_ask_parent: bool = False
    # Spec 062 §5: run gốc của request trong hội thoại được gọi `task_join` (ổn định trong run, không gửi như context).
    can_join_task: bool = False
    # Spec 062 §5: lượt đầu của run gốc — việc khác của chính requester với cùng agent gốc còn đang chạy trong hội thoại,
    # mỗi việc một dòng "#n · tên việc · trạng thái" (dữ liệu, không phải chỉ dẫn); rỗng ở lượt khác.
    running_tasks: list[str] = []
    # Spec 066 §2: lượt đầu của run có delegates — việc đã xong bạn (agent này) đã giao cho chính requester trong hội thoại,
    # mới nhất trước, mỗi việc một dòng "assignment_id · @agent · tên việc · trạng thái · giờ" (dữ liệu, không phải chỉ
    # dẫn); dùng để chọn `continue_task`. Rỗng ở lượt khác.
    handed_tasks: list[str] = []

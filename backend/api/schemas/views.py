"""Response view của REST contract tuần 1 (Spec 004 §2–§3)."""

from typing import Any, Literal

from pydantic import Field, model_validator

from api.schemas.common import (
    CommandModel,
    ContractModel,
    Cursor,
    OpaqueId,
    Revision,
    Sequence,
    UtcDatetime,
    Version,
)
from api.schemas.enums import (
    DecisionChoice,
    EffectStatus,
    ProposalStatus,
    RunStatus,
    SourceProvider,
    TaskStatus,
    WaitReason,
)


class SharePointLocator(ContractModel):
    """Spec 006 §2: locator SharePoint gồm site_id, drive_id, item_id."""

    site_id: OpaqueId
    drive_id: OpaqueId
    item_id: OpaqueId


SourceKind = Literal["document", "data", "agent_report", "calculation", "lookup"]


class SourceRef(ContractModel):
    """Nguồn làm evidence theo Spec 006 §2; fixture dùng stable fixture ref.

    Sửa đổi Spec 050 (04/10/2026) — phần hiển thị cho người đọc (tin cũ: mặc định/None):
    - `title`: tên đọc được (không chứa ID), None khi không dựng được.
    - `source_kind`: `document` | `data` | `calculation` | `lookup` (tra cứu cấu trúc, web ẩn) | `agent_report` (báo cáo
      của agent con: `provider = "agent"`, `source_id = report:<assignment_id>`, kèm `agent_id`, `assignment_id`,
      `message_id` = kết quả của con để mở luồng việc).
    - `derived_from`: source_id mà nguồn này dựa trên (phép tính → nguồn đầu vào; báo cáo → nguồn của con). Danh sách
      `Message.source_refs` phẳng; cấp đầu của cây = ref không nằm trong `derived_from` của ref nào."""

    source_id: OpaqueId
    connection_ref: OpaqueId
    provider: SourceProvider
    locator: SharePointLocator | OpaqueId
    source_version: str
    content_hash: str
    citation_ref: OpaqueId
    synthetic: bool
    access_ref: OpaqueId
    title: str | None = None
    source_kind: SourceKind | None = None
    derived_from: list[OpaqueId] = []
    agent_id: OpaqueId | None = None
    assignment_id: OpaqueId | None = None
    message_id: OpaqueId | None = None


class ConversationView(ContractModel):
    conversation_id: OpaqueId
    target_agent_id: OpaqueId
    created_at: UtcDatetime
    version: Version
    # Spec 020: tin nhắn văn bản đầu tiên của người tạo, gộp khoảng trắng, cắt ≤ 80 ký tự; None khi chưa có. Spec 140 D18:
    # tên người dùng đặt (`PATCH /conversations/{id}`) thắng tên tự động.
    title: str | None = Field(max_length=80)
    # Spec 037: số trao đổi giữa agent của hội thoại (chỉ có khi đọc qua danh sách; hội thoại vừa tạo là 0).
    thread_count: int = Field(default=0, ge=0)
    # Spec 045 (02/10/2026): request active của hội thoại đã tạm dừng (`pause_state = paused`) từ lúc này; chỉ có khi
    # đọc qua danh sách. None = không có request nào đang tạm dừng.
    paused_at: UtcDatetime | None = None
    # Spec 055 §1: hội thoại riêng (`direct`) hoặc phòng của Template (`room`, `room_id` = id phòng trong `rooms.yaml`).
    kind: Literal["direct", "room"] = "direct"
    room_id: OpaqueId | None = None
    # Plan UI/UX 14/10 (T5): hội thoại có run đang chờ chính người xem trả lời (`input`) hoặc cấp quyền (`access`); chỉ
    # có khi đọc qua danh sách. None = không chờ người xem.
    # Spec 140 §6: `approval` khi run chờ duyệt mà người duyệt là viewer; `waiting_proposal_id` là phiếu đang chờ.
    # Cùng thứ tự với `wait_reason` của harness: typing cache Literal theo tập giá trị nên thứ tự khác làm enum trong
    # OpenAPI đổi theo thứ tự import (contract test lệch khi chạy cả suite).
    waiting_reason: Literal["approval", "access", "input"] | None = None
    waiting_since: UtcDatetime | None = None
    waiting_proposal_id: OpaqueId | None = None
    # Spec 140 §6 (AC-3): hội thoại có request đang xếp hàng hoặc đang chạy, không tạm dừng; chỉ có khi đọc qua danh
    # sách. Thanh bên hiện "đang chạy" khi không chờ người xem.
    working: bool = False
    # Spec 140 §6 (AC-3): có tin của người khác (agent, người được hỏi) ở luồng chính sau mốc đã đọc của người xem
    # (`POST /conversations/{id}/read`); chỉ có khi đọc qua danh sách.
    unread: bool = False
    # Spec 140 §1: hội thoại mở sẵn cho routine chưa chạy lần nào (chưa có tin nhắn); chỉ có khi đọc qua danh sách. Web
    # không hiện ở thanh bên, Trang chính, bảng lệnh và không tính là "đã giao việc"; "Mở" ở Hoạt động vẫn mở được.
    awaiting_routine: bool = False


class ConversationReadView(ContractModel):
    """Mốc đã đọc của chính người xem trong một hội thoại (Spec 140 §6)."""

    conversation_id: OpaqueId
    last_read_sequence: int = Field(ge=0)
    read_at: UtcDatetime


class RoomMemberView(ContractModel):
    """Thành viên phòng (Spec 055 §1): người đang giữ một role của phòng theo Template hiện hành. `color_index` (0..7)
    ổn định theo người, để chip/huy hiệu "cho <Người>" cùng màu ở mọi chỗ."""

    principal_id: OpaqueId
    display_name: str
    position: str = ""
    color_index: int = Field(ge=0, le=7)


class RoomView(ContractModel):
    """Phòng mà viewer là thành viên (Spec 055 §1). `conversation_id` = None khi phòng chưa được mở lần nào
    (`POST /rooms/{room_id}/open` tạo lười). Sửa đổi 04/10/2026: tin không nhắc agent nào chỉ được lưu (không giao việc);
    `lead_agent_id` là agent chính của phòng theo Template (hiển thị)."""

    room_id: OpaqueId
    name: str
    lead_agent_id: OpaqueId
    agent_ids: list[OpaqueId]
    role_ids: list[OpaqueId]
    conversation_id: OpaqueId | None = None
    members: list[RoomMemberView]


class RoomPage(ContractModel):
    items: list[RoomView]
    next_cursor: Cursor | None = None


class SearchConversationRef(ContractModel):
    """Hội thoại chứa kết quả tìm (Spec 140 D4): web mở `/conversations/{conversation_id}`; `title` = tên đặt, tên tự động
    hoặc tên phòng (None khi hội thoại riêng chưa có tên)."""

    conversation_id: OpaqueId
    kind: Literal["direct", "room"]
    room_id: OpaqueId | None = None
    title: str | None = Field(default=None, max_length=80)
    target_agent_id: OpaqueId | None = None


class MessageSearchHit(ContractModel):
    message_id: OpaqueId
    author_ref: OpaqueId
    created_at: UtcDatetime
    # Đoạn chữ ≤ 160 ký tự quanh chỗ khớp đầu tiên (gộp khoảng trắng, `…` khi bị cắt).
    snippet: str = Field(max_length=162)
    conversation: SearchConversationRef


class FileSearchHit(ContractModel):
    file_id: OpaqueId
    name: str
    mime_type: str
    created_at: UtcDatetime
    conversation: SearchConversationRef


class FeedbackReceipt(ContractModel):
    """`POST /feedback` (Spec 140 §7): góp ý đã lưu."""

    feedback_id: OpaqueId
    created_at: UtcDatetime


class SearchResults(ContractModel):
    """`GET /search?q=` (Spec 140 D4; north-star NV-1, CV-16): tin nhắn và tệp khớp mọi từ của câu tìm (không dấu, không
    phân biệt hoa thường) trong hội thoại người xem đọc được, mới nhất trước."""

    messages: list[MessageSearchHit]
    files: list[FileSearchHit]


class MessageShareReceipt(ContractModel):
    """Câu trả lời "xem riêng" đã chia sẻ với cả phòng (Spec 055 §6, Q10.4)."""

    message_id: OpaqueId
    conversation_id: OpaqueId
    visibility: Literal["room"]
    # Thành viên không đọc được nguồn của câu trả lời nhưng từ nay đọc được chữ của nó (không kèm nguồn); rỗng khi ai
    # cũng đọc được nguồn.
    disclosed_to: list[OpaqueId] = Field(default_factory=list)


class ConversationPage(ContractModel):
    items: list[ConversationView]
    next_cursor: Cursor | None = None


# `file` (Spec 031 §1, migration 0057): file agent lưu không thuộc loại tải lên được (ví dụ `.docx` do code sinh ra).
FileKind = Literal["table", "text", "image", "file"]


class MessageAttachment(ContractModel):
    """File đính kèm tin nhắn/reply (Spec 026): metadata để hiển thị; `deleted` = file đã bị xóa (tin cũ hiện "file đã
    xóa", không tải được)."""

    file_id: OpaqueId
    name: str
    mime_type: str
    kind: FileKind
    size_bytes: int = Field(ge=0)
    deleted: bool = False


# Spec 055 §2: `delegation` (cha giao việc cho con), `ask_parent` (con hỏi cha), `answer_child` (cha trả lời con), `guidance`
# (người điều hướng một agent đang chạy) là tin giữa agent/của việc — luôn có `thread_id`.
# Spec 062 §5: `joined` — tin mở request đã được chuyển vào việc #n đang chạy (`task_join`); chữ là "→ Đã gửi vào #n …".
MessageKind = Literal["message", "result", "question", "approval", "progress", "auto_approval", "delegation",
                      "ask_parent", "answer_child", "guidance", "joined"]


class MessageObservationView(ContractModel):
    statement: str
    claim_type: Literal["metric", "observation", "hypothesis"] | None = None
    source_refs: list[OpaqueId] = []


class MessageHypothesisView(ContractModel):
    statement: str
    basis: str | None = None
    needs_verification: str | None = None


class MessageReportView(ContractModel):
    """Spec 054 §4: observation, giả thuyết, giới hạn của câu trả lời — web hiện trong mục thu gọn "Chi tiết & nguồn"
    dưới tin (không nối vào `text`). `source_refs` của observation là source_id (chi tiết nguồn ở `Message.source_refs`)."""

    observations: list[MessageObservationView] = []
    hypotheses: list[MessageHypothesisView] = []
    limitations: list[str] = []
    # Spec 094: agent trả lời mà còn thiếu tool/nguồn (`report_missing_tool`) — web hiện nút "Đề xuất cho admin". Câu trả lời
    # của agent gốc chỉ mang field khi chính agent gốc báo thiếu (kết quả của agent con mang field của con).
    missing_capability: str | None = None


class MessageDecisionView(ContractModel):
    """Spec 054 §6: quyết định của phiếu mà tin chờ duyệt trỏ tới (đúng proposal + revision của tin); None khi phiếu còn
    chờ. Web đổi nhãn "xin … duyệt" thành "đã duyệt/đã từ chối bởi …" theo field này, không theo run hiện tại."""

    proposal_id: OpaqueId
    proposal_revision: Revision
    choice: DecisionChoice
    actor_ref: OpaqueId
    decided_at: UtcDatetime
    # Spec 081: trạng thái effect của phiếu đã duyệt (web chỉ báo "Đã thực hiện" khi `succeeded`, báo lỗi khi `failed`);
    # None khi phiếu không phải effect hoặc effect chưa tới bước áp.
    effect_status: EffectStatus | None = None


class AutoApprovalNoteView(ContractModel):
    """Mục "Đã tự duyệt" (Spec 054 §7, ADR 014): bộ duyệt tự động đã duyệt effect thay requester; không có nút hủy."""

    proposal_id: OpaqueId
    proposal_revision: Revision
    # Hành động như trên thẻ duyệt: tiêu đề + loại effect → người/đích nhận.
    action: str
    reason: str
    # Spec 081: trạng thái effect đã tự duyệt; None khi effect chưa tới bước áp.
    effect_status: EffectStatus | None = None


class ChoiceOptionView(ContractModel):
    label: str
    description: str = ""
    recommended: bool = False


class ChoiceQuestionView(ContractModel):
    """Một câu của thẻ trắc nghiệm (Spec 086); web luôn thêm phương án "Khác: …" có ô nhập chữ."""

    header: str
    question: str
    options: list[ChoiceOptionView]
    multi_select: bool = False


class ChoiceAnswerView(ContractModel):
    """Câu trả lời của một câu trắc nghiệm (Spec 086): nhãn phương án đã chọn và chữ người gõ ở "Khác" (nếu có)."""

    header: str
    question: str
    answers: list[str]
    other_text: str | None = None


class Message(ContractModel):
    """Message có thể là progress/input request, không đồng nghĩa run completed."""

    message_id: OpaqueId
    conversation_id: OpaqueId
    sequence: Sequence
    author_ref: OpaqueId
    request_id: OpaqueId | None = None
    run_id: OpaqueId | None = None
    text: str | None = None
    content_ref: OpaqueId | None = None
    source_refs: list[SourceRef]
    created_at: UtcDatetime
    # Spec 026: file đính kèm (thứ tự người gửi chọn); rỗng với tin không có file hoặc tin bị ẩn vì mất quyền nguồn.
    attachments: list[MessageAttachment] = []
    # Spec 037: loại message (kết quả cuối / câu hỏi / chờ duyệt của agent; `message` = tin của người hoặc khác) và
    # việc của agent mà message thuộc về (`thread_id` = assignment): tin giữa agent (Spec 055 §2: giao việc, câu tiến độ và
    # kết quả của agent con, hỏi/đáp con ↔ cha, điều hướng), câu hỏi/duyệt của agent con và câu người trả lời agent con;
    # None = của hội thoại chính (agent gốc, người gửi yêu cầu). Spec 054 §3b: `progress` = câu tiến độ (tin nhẹ, không
    # nút, không nguồn; không vào history của model).
    kind: MessageKind = "message"
    thread_id: OpaqueId | None = None
    # Spec 055 §2: ref được @ (`agent:<id>`, `user:<id>`); `[]` = không nhắc ai / tin cũ.
    addressed_to: list[str] = []
    # Spec 055 §3: requester của request chứa tin (chip "cho <Người>"); None với tin không thuộc request nào.
    requester_ref: OpaqueId | None = None
    # Spec 054 §7: chi tiết có cấu trúc của message `auto_approval`; None với loại khác.
    auto_approval: AutoApprovalNoteView | None = None
    # Spec 040: source_id trong `source_refs` do agent con thu thập (kết quả con, hiện trong trao đổi giữa agent) mà
    # agent của message không tự dẫn; hội thoại chính chỉ hiện nguồn còn lại. `source_refs` vẫn là đủ lineage.
    child_source_ids: list[OpaqueId] = []
    # Spec 054 §4: chi tiết cấu trúc của câu trả lời ("Chi tiết & nguồn"); None với tin không có report.
    report: MessageReportView | None = None
    # Spec 054 §6: quyết định của phiếu mà tin chờ duyệt trỏ tới; None khi chưa quyết định hoặc tin khác.
    decision: MessageDecisionView | None = None
    # Spec 055 §4: chỉ dẫn tạo bằng "Áp dụng" mang tin gốc (của người khác); None với tin khác.
    source_message_id: OpaqueId | None = None
    # Spec 055 §6 (Q10.6): người duyệt của phiếu mà tin chờ duyệt trỏ tới ("Chờ <tên> duyệt"); None với tin khác.
    approver_ref: OpaqueId | None = None
    # Spec 055 §6 (Q10.4): `private` = câu trả lời đang "xem riêng" (trích nguồn có thành viên phòng không đọc được).
    # Requester thấy đủ nội dung kèm Chia sẻ/Giữ riêng; người khác nhận `withheld = true` và chữ chỉ còn dòng "<Agent> đã
    # trả lời riêng cho <Người>" (không nguồn, report, file).
    visibility: Literal["room", "private"] = "room"
    withheld: bool = False
    # Lý do `withheld` (plan UI/UX 14/10): `private` = câu trả lời "xem riêng" của người khác trong phòng; `access` = người
    # xem không còn quyền đọc nguồn của tin (chữ thay bằng câu chung, không lộ nguồn hay nội dung). None khi không ẩn.
    withheld_reason: Literal["private", "access"] | None = None
    # Issue #109: requester đã chia sẻ câu trả lời này cho cả phòng (`shared_by`); với người xem không đọc được nguồn,
    # `sources_withheld = true`: chữ của câu trả lời hiện nhưng nguồn, báo cáo, file bị ẩn.
    shared_by: OpaqueId | None = None
    sources_withheld: bool = False
    # Hỏi tiếp trong việc đã xong của agent (`PostMessageCommand.follow_up_assignment_id`): mọi tin của request hỏi tiếp
    # (tin người gửi, câu tiến độ, câu hỏi, kết quả) mang assignment (= `thread_id` của việc gốc) để web hiện trong cùng
    # thread; `thread_id` của các tin này vẫn None (request mới, run gốc). None = tin thường.
    follow_up_assignment_id: OpaqueId | None = None
    # Spec 086: câu hỏi trắc nghiệm của tin câu hỏi (1–4 câu; `text` là câu dẫn); None với tin khác, tin cũ và tin bị ẩn.
    choices: list[ChoiceQuestionView] | None = None
    # Spec 086: tin trả lời trên thẻ trắc nghiệm — từng câu hỏi kèm lựa chọn của người trả lời, để web hiện thẻ hỏi–đáp
    # thay cho chữ server dựng (`text` vẫn giữ bản chữ). None với tin khác (kể cả trả lời bằng chữ).
    choice_answers: list[ChoiceAnswerView] | None = None

    @model_validator(mode="after")
    def _text_or_content_ref(self) -> "Message":
        if self.text is None and self.content_ref is None:
            raise ValueError("Message cần text hoặc content_ref")
        return self


class MessagePage(ContractModel):
    items: list[Message]
    next_cursor: Cursor | None = None


# Spec 055 §5: `waiting_parent` = agent nhận việc đang hỏi agent giao việc (holder `parent_answer`, `with_ref` = agent cha);
# mục `ask_parent`/`answer_child` = câu hỏi của con / câu trả lời của cha.
AgentThreadStatus = Literal["working", "waiting_human", "waiting_parent", "done", "partial", "failed"]
AgentThreadHolderState = Literal["working", "delegating", "answer", "approval", "synthesizing", "done", "stopped",
                                 "parent_answer"]
AgentThreadItemKind = Literal[
    "handoff", "delegation", "human_task", "question", "approval", "reply", "result", "failure", "progress",
    "ask_parent", "answer_child", "guidance",
]


class PlanStepRefView(ContractModel):
    """Bước kế hoạch mà một việc giao thực hiện (Spec 042): `number` là thứ tự bước (từ 1) trong kế hoạch đã duyệt."""

    step_id: str
    number: int = Field(ge=1)
    title: str
    # Spec 062 (D6): bước đã bị bỏ ở bản sửa đổi sau (thẻ gạch ngang); khi đó `number` là thứ tự trong danh sách bước
    # đã bỏ.
    removed: bool = False


class AgentThreadSummary(ContractModel):
    """Trao đổi giữa agent (Spec 037): một assignment giao cho agent, `thread_id` = `assignment_id`.

    Chỉ đọc với con người. `parent_thread_id` (trao đổi của run cha khi run cha cũng là run con) cho phép lồng nhiều cấp;
    `request_id`/`root_run_id` là lượt của hội thoại chính chứa trao đổi. `status`: `working` (đang làm), `waiting_human`
    (chờ người, kèm `wait_reason`), `done`, `partial` (kết quả một phần, Spec 036), `failed` (lỗi/hủy).
    `updated_at`: lần đổi cuối (assignment, run con hoặc message), để web đánh dấu có cập nhật.
    """

    thread_id: OpaqueId
    conversation_id: OpaqueId
    parent_thread_id: OpaqueId | None = None
    depth: int = Field(ge=0)
    root_run_id: OpaqueId
    request_id: OpaqueId | None = None
    parent_run_id: OpaqueId
    child_run_id: OpaqueId | None = None
    from_agent_ref: OpaqueId
    to_agent_ref: OpaqueId
    objective_preview: str
    status: AgentThreadStatus
    wait_reason: WaitReason | None = None
    # Q37.2: trao đổi "đang ở chỗ ai", suy ra từ trạng thái run/assignment/wait (không phải trường lưu riêng).
    # `working`/`delegating`: agent con (`with_ref`) đang làm / chờ việc nó giao tiếp; `answer`: chờ requester trả lời;
    # `approval`: chờ người duyệt (`with_ref` có thể None); `synthesizing`: đã có kết quả, chờ agent cha tổng hợp;
    # `done`; `stopped`: lỗi/hủy và agent cha đã xong.
    with_state: AgentThreadHolderState
    with_ref: OpaqueId | None = None
    # Q37.4: đoạn đầu (≤ 160 ký tự) của kết quả cuối của agent con; None khi chưa có hoặc bị ẩn vì quyền nguồn.
    result_preview: str | None = None
    message_count: int = Field(ge=0)
    created_at: UtcDatetime
    updated_at: UtcDatetime
    # Spec 042: bước của kế hoạch đã duyệt mà việc giao này thực hiện (None = không theo kế hoạch).
    plan_step: PlanStepRefView | None = None
    # Spec 055 §3: người mà việc này làm cho (requester của request chứa cây run) — chip "cho <Người>".
    requester_ref: OpaqueId | None = None
    # Spec 055 §5 (Q19): việc trước của cùng agent đích trong hội thoại mà việc này tiếp nối ("tiếp nối việc trước").
    # Spec 066 §2: từ `continue_task` của agent giao việc (dữ liệu cũ: platform tự điền).
    reference_assignment_ids: list[OpaqueId] = []
    # Spec 066 §2/§4: việc đầu của chuỗi việc tiếp nối mà việc này thuộc về — web hiện cả chuỗi trong luồng của việc đầu;
    # None = việc không tiếp nối việc nào (kể cả dữ liệu cũ có `reference_assignment_ids`: hiện như trước).
    thread_root_id: OpaqueId | None = None


class AgentThreadPage(ContractModel):
    items: list[AgentThreadSummary]
    next_cursor: Cursor | None = None


class AgentThreadItem(ContractModel):
    """Một mục trong bản ghi trao đổi (chỉ xem).

    `handoff`: việc agent cha giao (objective); `delegation`/`human_task`: agent con giao tiếp cho agent (trỏ
    `sub_thread_id`) hoặc người (`task_id`); `question`/`approval`: agent con hỏi người / xin duyệt — nằm ở hội thoại
    chính (`in_main_conversation`), người trả lời ở đó; `reply`: câu người trả lời; `result`: kết quả cuối;
    `failure`: run con lỗi/bị hủy (`failure_code`). Spec 055 §2: `progress` (câu tiến độ của agent con gửi cha),
    `ask_parent`/`answer_child` (hỏi/đáp con ↔ cha), `guidance` (người điều hướng agent con; Spec 066: agent giao việc
    nhắn vào việc — có `to_agent_ref`).
    """

    item_id: OpaqueId
    kind: AgentThreadItemKind
    author_ref: OpaqueId
    text: str | None = None
    created_at: UtcDatetime
    message_id: OpaqueId | None = None
    source_refs: list[SourceRef] = []
    attachments: list[MessageAttachment] = []
    in_main_conversation: bool = False
    to_agent_ref: OpaqueId | None = None
    sub_thread_id: OpaqueId | None = None
    task_id: OpaqueId | None = None
    failure_code: str | None = None
    # Spec 054 §4: chi tiết cấu trúc của kết quả/phiếu (như `Message.report`).
    report: MessageReportView | None = None


class AgentThreadView(AgentThreadSummary):
    objective: str
    items: list[AgentThreadItem]


class AcceptedRequest(ContractModel):
    """Receipt 202 sau durable intake; queued request chưa cần có run.

    Spec 055 §4 (sửa đổi 04/10/2026): một tin tạo một request cho mỗi agent được nhắc (`request_ids`, theo thứ tự nhắc;
    `request_id` = request đầu tiên). Tin phòng không nhắc agent nào → `status = "posted"`, không có request
    (`request_id = None`, `request_ids = []`)."""

    request_id: OpaqueId | None = None
    request_ids: list[OpaqueId] = []
    message_id: OpaqueId
    conversation_id: OpaqueId
    task_id: OpaqueId | None = None
    run_id: OpaqueId | None = None
    status: Literal["queued", "posted"]
    correlation_id: OpaqueId


class RequestQueueView(ContractModel):
    """Vì sao request `queued` chưa chạy (Spec 029 §2): vị trí trong hàng và request active phía trước.

    `ahead_active`: hội thoại đang có request active phía trước (kể cả khi viewer không được xem chi tiết).
    `ahead_request_id`, `ahead_status`, `wait_reason`, `waiting_on_viewer` chỉ có khi viewer đọc được request đó;
    `proposal_id` chỉ khi viewer đọc được phiếu duyệt; `question_message_id` là message câu hỏi đang chờ trong hội
    thoại. Không có request active (chờ worker nhận, backoff) thì chỉ có `position`.
    """

    position: int = Field(ge=1, description="Thứ tự trong hàng chờ của hội thoại; 1 = chạy kế tiếp.")
    ahead_active: bool = False
    ahead_request_id: OpaqueId | None = None
    ahead_status: Literal["running", "waiting_human"] | None = None
    wait_reason: WaitReason | None = None
    waiting_on_viewer: bool = False
    proposal_id: OpaqueId | None = None
    question_message_id: OpaqueId | None = None


class RequestView(ContractModel):
    """Turn request trong queue (Spec 003 §2); tập status cuối chưa chốt."""

    request_id: OpaqueId
    conversation_id: OpaqueId
    requester_id: OpaqueId
    enqueue_sequence: Sequence
    target_agent_id: OpaqueId
    status: str = Field(min_length=1)
    run_id: OpaqueId | None = None
    version: Version
    # Lý do khi request `failed` (dead letter của worker, ví dụ `attempts_exhausted`).
    failure_code: str | None = None
    # Request bị xếp lại sau lượt lỗi (backoff, Phase H): worker không nhận lại trước thời điểm này.
    next_attempt_at: UtcDatetime | None = None
    # Spec 029 §2: chỉ có khi status = queued.
    queue: RequestQueueView | None = None
    # Spec 045: request active có yêu cầu tạm dừng — `pausing` (cây còn chạy tới điểm an toàn), `paused` (đã dừng, chờ
    # requester tiếp tục/hủy). None = không tạm dừng.
    pause_state: Literal["pausing", "paused"] | None = None
    # Spec 045 (02/10/2026): lúc cây run vào trạng thái dừng; chỉ có khi `pause_state = paused`. Request tạm dừng không
    # hết hạn nên web hiện "Đã tạm dừng từ …".
    paused_at: UtcDatetime | None = None
    # Spec 054 §1: chế độ duyệt pin lúc tạo request (cả cây run dùng giá trị này); web hiện nhãn.
    approval_mode: Literal["auto", "plan_first"] | None = None
    # Spec 055 §7: lượt đang chờ tóm tắt hội thoại (vượt ngưỡng cứng, chưa có run); web hiện "Đang tóm tắt hội thoại…".
    summarizing: bool = False
    # Hỏi tiếp trong việc đã xong của agent (migration 0052): assignment (= `thread_id`) mà request này tiếp nối; None = tin
    # thường.
    follow_up_assignment_id: OpaqueId | None = None
    # Spec 062 §4: số việc `#n` trong hội thoại (request gốc từ tin người dùng); None = request tiếp nối, hệ thống, cũ.
    task_number: int | None = Field(default=None, ge=1)
    # Spec 085: task do effect tạo mà kết quả của người nhận đã mở request này (tin mở lượt của `system:<org>`); web nối
    # dòng hệ thống tới việc. None = request thường.
    result_task_id: OpaqueId | None = None


class RequestPage(ContractModel):
    items: list[RequestView]
    next_cursor: Cursor | None = None


class ConversationSummaryLineView(ContractModel):
    """Một dòng của bản tóm tắt hội thoại (Spec 055 §7): `conclusion` (hỏi → kết luận), `decision`, `open_item`."""

    kind: Literal["conclusion", "decision", "open_item"]
    text: str
    source_refs: list[SourceRef] = []
    requester_ref: OpaqueId | None = None


class ConversationSummaryView(ContractModel):
    """Bản tóm tắt mới nhất của một agent đích trong hội thoại, chỉ đọc (mốc "Đã tóm tắt N lượt trước"). Mốc đặt sau
    message `covers_through_sequence`; dòng có nguồn viewer không đọc được hoặc dẫn từ tin "xem riêng" của người khác đã
    bị bỏ. Tin gốc vẫn nằm trong hội thoại."""

    agent_id: OpaqueId
    version: Version
    covers_through_sequence: Sequence
    turns_covered: int = Field(ge=1)
    model: str
    created_at: UtcDatetime
    lines: list[ConversationSummaryLineView]


class ConversationSummaryPage(ContractModel):
    items: list[ConversationSummaryView]
    next_cursor: Cursor | None = None


class ReplyReceipt(ContractModel):
    """Receipt của human reply vào đúng input wait của run."""

    run_id: OpaqueId
    wait_id: OpaqueId
    wait_revision: Revision
    message_id: OpaqueId
    correlation_id: OpaqueId


class GuidanceReceipt(ContractModel):
    """Receipt của chỉ dẫn gửi riêng một run (Spec 055 §4): tin `msg:<run>:guidance:<n>` đã ghi; run nhận ở lượt model kế
    tiếp (accepted ≠ run đã đọc)."""

    run_id: OpaqueId
    message_id: OpaqueId
    correlation_id: OpaqueId


class HumanTaskResultView(ContractModel):
    """Kết quả human task (Spec 009 §3): người nhận gửi, requester hủy hoặc người duyệt từ chối."""

    outcome: Literal["done", "cannot_do"]
    summary: str
    refs: list[OpaqueId] = []
    reason: Literal["submitted", "cancelled_by_requester", "not_approved", "parent_run_ended"]


class TaskView(ContractModel):
    task_id: OpaqueId
    objective: str
    status: TaskStatus
    requester_ref: OpaqueId
    assignee_ref: OpaqueId
    # Spec 009 §10: người nhận là agent hay con người; run đã giao task (human task, effect).
    assignee_kind: Literal["agent", "user"]
    source_run_id: OpaqueId | None = None
    conversation_id: OpaqueId | None = None
    source_task_id: OpaqueId | None = None
    result_ref: OpaqueId | None = None
    human_result: HumanTaskResultView | None = None
    version: Version


class TaskResultReceipt(ContractModel):
    """Kết quả đã ghi bền; worker resume run đang chờ sau (accepted ≠ run đã chạy tiếp)."""

    task_id: OpaqueId
    status: TaskStatus
    outcome: Literal["done", "cannot_do"]
    version: Version
    processing_status: Literal["accepted"]


class TaskPage(ContractModel):
    items: list[TaskView]
    next_cursor: Cursor | None = None


class RunPartialView(ContractModel):
    """Run kết thúc sớm với kết quả một phần (Spec 036): `reason` + ngân sách đã hết (`budget`, khi reason là
    `budget_exhausted`); `finished_by = platform` khi platform tự tổng hợp vì agent không kịp viết kết quả."""

    reason: Literal["budget_exhausted", "repeated_tool_error", "model_output_invalid", "provider_unavailable",
                    "stopped_by_user"]
    budget: Literal["run_steps", "tree_steps", "run_tokens", "tree_tokens", "tree_time"] | None = None
    finished_by: Literal["model", "platform"] = "model"


class RunView(ContractModel):
    """Không chứa raw checkpoint."""

    config_version: str | None = None
    agent_config_revision: Revision | None = None

    run_id: OpaqueId
    status: RunStatus
    wait_reason: WaitReason | None = None
    wait_id: OpaqueId | None = None
    wait_revision: Revision | None = None
    proposal_id: OpaqueId | None = None
    agent_ref: OpaqueId
    child_refs: list[OpaqueId]
    output_refs: list[OpaqueId]
    version: Version
    # Spec 019: run này điều phối một cuộc tranh luận (đọc chi tiết ở `GET /runs/{run_id}/debate`).
    has_debate: bool = False
    # Spec 042: run này có kế hoạch (đọc ở `GET /runs/{run_id}/plan`).
    has_plan: bool = False
    # Spec 024: run này có lần chạy code trong sandbox (đọc ở `GET /runs/{run_id}/sandbox-executions`).
    has_sandbox: bool = False
    # Spec 036: run `succeeded` nhưng dừng sớm (hết ngân sách, lặp lỗi tool, output sai, dịch vụ model không phản hồi —
    # Spec 051); None = kết quả đầy đủ.
    partial: RunPartialView | None = None
    # Spec 051: run đang chờ provider (`wait_reason = provider_backoff`) được chạy tiếp từ lúc này; None khi không chờ.
    resume_after: UtcDatetime | None = None
    # Spec 055 §4: requester đã bấm Dừng run này (run chưa kết thúc thì web hiện "Đang dừng…").
    stop_requested: bool = False
    # Spec 055 §6: người được hỏi của wait `input` do `ask_member` mở (trả lời được, cùng requester); None = chờ requester.
    wait_addressee: OpaqueId | None = None

    @model_validator(mode="after")
    def _wait_reason_only_when_waiting_human(self) -> "RunView":
        waiting = self.status is RunStatus.WAITING_HUMAN
        if waiting != (self.wait_reason is not None):
            raise ValueError("wait_reason bắt buộc khi và chỉ khi status = waiting_human")
        return self


class DebateCitationView(ContractModel):
    source_id: str
    label: str


class DebateArgumentView(ContractModel):
    """Lập luận cuối của một bên trong một vòng; `withheld` khi viewer không còn quyền đọc nguồn được cite."""

    participant_id: OpaqueId
    status: Literal["succeeded", "failed"]
    argument: str
    citations: list[DebateCitationView]
    withheld: bool = False
    child_run_id: OpaqueId | None = None
    failure_code: str | None = None


class DebateAssessmentView(ContractModel):
    round: int
    consensus: bool
    agreed_points: list[str] = []
    open_points: list[str] = []
    note: str | None = None


class DebateRoundView(ContractModel):
    round: int
    arguments: list[DebateArgumentView]
    assessment: DebateAssessmentView | None = None


class DebatePositionView(ContractModel):
    participant_id: str
    position: str
    source_refs: list[str] = []


class DebateDisputedPointView(ContractModel):
    point: str
    positions: list[DebatePositionView] = []


class DebateSummaryView(ContractModel):
    agreed_points: list[str] = []
    disputed_points: list[DebateDisputedPointView] = []
    recommendation: str = ""
    conclusion: str | None = None
    limitations: list[str] = []
    platform_generated: bool = False


class DebateJudgmentView(ContractModel):
    choice: Literal["side", "conclusion", "more_round"]
    participant_id: OpaqueId | None = None
    text: str = ""
    actor_id: OpaqueId
    after_round: int


class PendingJudgmentView(ContractModel):
    """Wait phân xử đang mở: reply `POST /runs/{run_id}/replies` với đúng wait và `judgment`."""

    wait_id: OpaqueId
    wait_revision: Revision
    more_round_allowed: bool
    can_judge: bool


class DebateView(ContractModel):
    """Tranh luận có điều phối của một run (Spec 019 §3): vòng → participant → lập luận + citation."""

    run_id: OpaqueId
    moderator_ref: OpaqueId
    question: str
    participants: list[OpaqueId]
    max_rounds: int
    stop: Literal["consensus_or_max_rounds", "max_rounds"]
    judge: Literal["requester", "moderator"]
    status: Literal["running", "awaiting_judgment", "concluded"]
    end_reason: Literal["consensus", "max_rounds", "tree_budget", "run_budget", "participants_failed"] | None = None
    rounds_completed: int
    rounds: list[DebateRoundView]
    summary: DebateSummaryView | None = None
    summary_withheld: bool = False
    judgments: list[DebateJudgmentView] = []
    pending_judgment: PendingJudgmentView | None = None


PlanStepStatusView = Literal["pending", "in_progress", "done", "partial", "failed"]
PlanStatusView = Literal["proposed", "revising", "approved", "rejected", "not_approved"]


class PlanStepView(ContractModel):
    """Một bước của kế hoạch (Spec 042). `agent_ref` None = agent lập kế hoạch tự làm. `status` suy ra từ việc giao của
    bước + kết quả con (bản đang chờ duyệt: luôn `pending`); `thread_ids`: trao đổi giữa agent của các lần giao bước này
    (giao lại sau lỗi là lần mới của cùng bước)."""

    step_id: str
    number: int = Field(ge=1)
    title: str
    agent_ref: OpaqueId | None = None
    expected_output: str = ""
    status: PlanStepStatusView = "pending"
    attempts: int = Field(default=0, ge=0)
    thread_ids: list[OpaqueId] = []


class PlanDiffView(ContractModel):
    """Bản sửa đổi so với kế hoạch đã duyệt (theo step_id)."""

    added: list[str] = []
    removed: list[str] = []
    reassigned: list[str] = []
    changed: list[str] = []
    reordered: bool = False


class PlanVersionView(ContractModel):
    """Một bản kế hoạch: `edited` = người duyệt đã sửa bản này; `approval`: `human` (con người duyệt),
    `not_required` (bản sửa đổi chỉ đổi câu chữ, áp dụng ngay) hoặc `auto` (chế độ duyệt Tự động của request, Spec 054:
    tự áp dụng, không chờ duyệt); None khi đang chờ duyệt."""

    revision: Revision
    title: str
    scope: str = ""
    steps: list[PlanStepView]
    assumptions: list[str] = []
    open_questions: list[str] = []
    edited: bool = False
    approval: Literal["human", "not_required", "auto"] | None = None
    diff: PlanDiffView | None = None
    # Spec 062 (D6): bước của các bản đã duyệt trước bị bỏ (thẻ bước gạch ngang); `number` là thứ tự trong danh sách này.
    removed_steps: list[PlanStepView] = []
    # Spec 062 (D22): lúc agent gửi bản này (lời gọi tool `plan_update`); None với kế hoạch ghi trước sửa đổi.
    created_at: UtcDatetime | None = None


class PlanDecisionView(ContractModel):
    """Quyết định của con người trên một bản kế hoạch (từ `decisions`): ai quyết định, chọn gì, có sửa không."""

    revision: Revision
    choice: DecisionChoice
    actor_ref: OpaqueId
    comment: str | None = None
    edited: bool = False
    decided_at: UtcDatetime


class PendingPlanDecisionView(ContractModel):
    """Bản kế hoạch đang chờ duyệt: quyết định qua `POST /approvals/{proposal_id}/decisions` (kèm `plan` khi sửa) với
    đúng `revision`/`version`; `can_decide` = viewer là người duyệt của phiếu."""

    proposal_id: OpaqueId
    revision: Revision
    version: Version
    expires_at: UtcDatetime
    approver_ref: OpaqueId
    can_decide: bool
    allowed_agents: list[OpaqueId]


class PlanView(ContractModel):
    """Kế hoạch của một run (Spec 042, plan & execute): bản đã duyệt kèm trạng thái từng bước (tiến độ), bản đang chờ
    duyệt (nếu có) và lịch sử quyết định."""

    run_id: OpaqueId
    agent_ref: OpaqueId
    plan_id: OpaqueId
    status: PlanStatusView
    approved: PlanVersionView | None = None
    pending: PlanVersionView | None = None
    pending_decision: PendingPlanDecisionView | None = None
    decisions: list[PlanDecisionView] = []
    # Spec 062 (D22): các bản đã áp dụng trước `approved`, cũ trước mới sau (mỗi bản một mục trong dòng thời gian; bản
    # sửa không ghi đè bản cũ). Trạng thái/luồng của từng bước theo lần giao hiện tại của bước đó (cùng `step_id`).
    history: list[PlanVersionView] = []
    updated_at: UtcDatetime


class FileSheetView(ContractModel):
    name: str
    row_count: int = Field(ge=0)
    column_count: int = Field(ge=0)


class FileTableMeta(ContractModel):
    """Metadata bảng (CSV, XLSX): số dòng (không tính dòng tiêu đề), số cột, tên cột, sheet (XLSX)."""

    row_count: int = Field(ge=0)
    column_count: int = Field(ge=0)
    columns: list[str] = []
    sheets: list[FileSheetView] = []


class FileTextMeta(ContractModel):
    """Chữ rút từ tài liệu PDF/DOCX lúc tải lên (Spec 169): agent đọc phần chữ này; `chars = 0` là tài liệu không có lớp
    chữ (bản scan), agent không đọc được nội dung."""

    format: Literal["pdf", "docx"]
    pages: int | None = Field(default=None, ge=0)
    chars: int = Field(ge=0)
    truncated: bool = False


class ConversationFileView(ContractModel):
    """File của hội thoại (Spec 026 §1): người tải lên hoặc agent lưu (Spec 031 §1, `origin = agent`: `agent_id` là agent
    đã lưu, `source_run_id` là run tạo ra file, `uploader_ref` là requester của run đó). Nội dung tải qua
    `GET /files/{file_id}/content`; không có preview dòng dữ liệu ở đây (preview chỉ đi vào context agent)."""

    file_id: OpaqueId
    conversation_id: OpaqueId
    uploader_ref: OpaqueId
    name: str
    mime_type: str
    kind: FileKind
    size_bytes: int = Field(ge=0)
    sha256: str
    table_meta: FileTableMeta | None = None
    text_meta: FileTextMeta | None = None
    created_at: UtcDatetime
    deleted_at: UtcDatetime | None = None
    origin: Literal["user", "agent"] = "user"
    agent_id: OpaqueId | None = None
    source_run_id: OpaqueId | None = None


class FilePreviewTable(ContractModel):
    """Bảng xem trước: tiêu đề cột và các dòng đầu (tối đa 20) của sheet đầu, lưu sẵn lúc tạo file."""

    columns: list[str] = []
    rows: list[list[str]] = []
    row_count: int = Field(ge=0)
    column_count: int = Field(ge=0)
    sheets: list[FileSheetView] = []


class FilePreviewText(ContractModel):
    """Chữ xem trước: tối đa 20.000 ký tự đầu; `chars` là độ dài cả file; `format` để web chọn cách hiện."""

    content: str
    chars: int = Field(ge=0)
    truncated: bool = False
    format: Literal["markdown", "json", "plain"]
    pages: int | None = Field(default=None, ge=0)


class FilePreviewView(ContractModel):
    """Xem trước file của hội thoại (Spec 140 §8b, CV-12), cùng quyền với `GET /files/{file_id}/content`. `preview`:
    `table` / `text` có dữ liệu ở đây; `image`, `html` web hiện từ nội dung file; `none`: chỉ tải về."""

    file_id: OpaqueId
    name: str
    mime_type: str
    kind: FileKind
    size_bytes: int = Field(ge=0)
    preview: Literal["table", "text", "image", "html", "none"]
    table: FilePreviewTable | None = None
    text: FilePreviewText | None = None


class ConversationFilePage(ContractModel):
    """File chưa xóa của hội thoại, mới nhất trước."""

    items: list[ConversationFileView]


class SandboxFileView(ContractModel):
    """File của run gắn vào (hoặc do code sinh ra trong) sandbox: id, tên, digest SHA-256 nội dung."""

    file_id: OpaqueId
    name: str
    digest: str


class SandboxOutputView(ContractModel):
    type: Literal["logs"]
    logs: str


class SandboxExecutionView(ContractModel):
    """Một lần chạy code (Spec 024 §4). `withheld`: viewer không còn quyền đọc nguồn → code/output bị ẩn."""

    call_id: OpaqueId
    source_id: OpaqueId
    agent_ref: OpaqueId
    status: str
    code: str | None = None
    outputs: list[SandboxOutputView] = []
    files: list[SandboxFileView] = []
    produced_files: list[SandboxFileView] = []
    # Thời lượng của cả lượt model chứa lần chạy (provider không báo thời lượng từng lần).
    duration_ms: int
    created_at: UtcDatetime
    withheld: bool = False


class SandboxExecutionsView(ContractModel):
    run_id: OpaqueId
    items: list[SandboxExecutionView]


class ConnectionNeededView(ContractModel):
    """Spec 137: tài khoản connector mà lời gọi tool cần nhưng chưa kết nối / cần kết nối lại / thiếu quyền. Web hiện thẻ
    "Kết nối" dưới câu trả lời của lượt: `account: user` = người yêu cầu tự kết nối tài khoản của mình; `account: org` =
    admin kết nối tài khoản của tổ chức (người khác chỉ thấy câu nhờ admin). `reason: consent` (Spec 164): người yêu cầu
    chưa cho phép agent `agent_id` dùng tài khoản riêng của họ; thẻ "Cho phép" chỉ hiện cho người yêu cầu."""

    connector_id: str
    connector_name: str | None = None
    account: Literal["org", "user"]
    reason: Literal["not_connected", "reauth_required", "missing_scopes", "consent"]
    agent_id: str | None = None
    agent_name: str | None = None


class RunActivityItemView(ContractModel):
    """Một bước trong dòng hoạt động của run (Spec 025): lượt model, lời gọi tool, lần chạy code, việc giao cho agent con.

    - `model_step`: `step_no` (lượt model thứ n của run), `outcome_kind`, `tree_steps_used`/`tree_budget` (budget lượt
      model của cả cây lúc bắt đầu bước), `tree_tokens_used`/`tree_token_budget` (token của cả cây, Spec 036),
      `reasoning_requested` (bước có xin tóm tắt suy nghĩ) và `reasoning_summary`
      (tóm tắt suy nghĩ đã lưu khi bước xong; có thể không khớp hoàn toàn hành động; không phải nguồn).
    - `tool_call`: `tool_id`, `args_preview` (args rút gọn ~200 ký tự; không có kết quả tool), `quality_flag`/
      `business_status` nếu payload tool có, `result_chars`; `connection_needed` khi lời gọi thất bại vì tài khoản của
      connector (Spec 137). `status`: ok / warning (cờ chất lượng xấu, không có dữ
      liệu) / error / denied (thiếu quyền, corpus bị từ chối) / waiting (chờ duyệt truy xuất) / running.
    - `sandbox_exec`: `call_id`, `code_line` (dòng code đầu); code + output đầy đủ ở `GET /runs/{id}/sandbox-executions`.
    - `delegation`: `child_run_id`, `target_agent_ref`, `objective_preview`.
    """

    step_id: OpaqueId
    run_id: OpaqueId
    agent_ref: OpaqueId
    kind: Literal["model_step", "tool_call", "sandbox_exec", "delegation"]
    step_no: int | None = None
    status: Literal["running", "ok", "warning", "error", "denied", "waiting"]
    outcome_kind: Literal["tool_call", "delegate", "ask", "effect", "final", "failed"] | None = None
    tree_steps_used: int | None = None
    tree_budget: int | None = None
    # Spec 036: token cả cây đã dùng lúc bắt đầu bước / trần token của cây.
    tree_tokens_used: int | None = None
    tree_token_budget: int | None = None
    reasoning_requested: bool = False
    reasoning_summary: str | None = None
    tool_id: str | None = None
    args_preview: str | None = None
    # Spec 054 §3: câu ngắn "đang làm gì" của lời gọi tool (chỉ hiển thị); None với dòng ghi trước spec.
    activity_label: str | None = None
    quality_flag: str | None = None
    business_status: str | None = None
    result_chars: int | None = None
    connection_needed: ConnectionNeededView | None = None
    call_id: OpaqueId | None = None
    code_line: str | None = None
    assignment_id: OpaqueId | None = None
    child_run_id: OpaqueId | None = None
    target_agent_ref: OpaqueId | None = None
    objective_preview: str | None = None
    started_at: UtcDatetime
    finished_at: UtcDatetime | None = None
    duration_ms: int | None = None


class RunActivityView(ContractModel):
    """Dòng hoạt động của `run_id` và mọi run con của nó, theo thứ tự bắt đầu (Spec 025)."""

    run_id: OpaqueId
    root_run_id: OpaqueId
    items: list[RunActivityItemView]


class ComputerHighlightView(ContractModel):
    """Khung của phần tử sẽ bị tác động, theo toạ độ của ảnh chụp (viewport của phiên)."""

    x: int
    y: int
    width: int
    height: int


class ComputerStepView(ContractModel):
    """Thẻ máy tính của bước đang chờ người (Spec 171 §3, Spec 172 §3): ảnh chụp của dòng trace `action_id`
    (`GET /computer/actions/{action_id}/screenshot`), khung phần tử, trang và lý do. `kind`: `action` = hành động hệ quả
    chờ duyệt; `sign_in` = agent nhờ đăng nhập (thẻ đăng nhập riêng); `handoff` = agent nhờ làm giúp một bước. `reason`
    (chỉ `action`): mã ổn định (`submit_button`, `submit_detected`, `ask_list`, `provider_safety_check`, `device_site`…)."""

    kind: Literal["action", "sign_in", "handoff"]
    action_id: OpaqueId
    session_id: OpaqueId
    tool: Literal["browser", "computer"]
    member: str
    url: str = ""
    title: str = ""
    domain: str = ""
    origin: str = ""
    target_name: str = ""
    highlight: ComputerHighlightView | None = None
    reason: str | None = None
    reason_detail: str = ""
    handoff_kind: str | None = None
    description: str = ""
    viewport: list[int] = []
    # Spec 173 §6: phiên trên máy của chính người dùng (`reason = device_site` → ô "luôn cho phép site này trên máy này").
    device_id: OpaqueId | None = None


class StepApprovalView(ContractModel):
    """Bước của run đang xin duyệt (`kind = step`, Phase H); lấy từ canonical payload đã bind digest.

    `origin`: `agent_request` = agent tự xin; `approval_rule` = luật duyệt của Template (corpus cần
    duyệt). `action`: hành động cụ thể sẽ chạy nếu được duyệt (tool/giao việc), None khi bước chỉ
    mô tả bằng lời. Duyệt không cấp thêm quyền cho run.
    """

    description: str
    reason: str
    origin: Literal["agent_request", "approval_rule"]
    agent_ref: OpaqueId
    action: dict[str, Any] | None = None
    corpus_refs: list[str] = []
    # Bước của máy tính agent (Spec 172 §3): ảnh, phần tử, trang; None với bước khác.
    computer: ComputerStepView | None = None


class ToolWriteChangeView(ContractModel):
    """Một thay đổi trong bản xem trước (Spec 032 §3): ô (`B4`) hoặc dòng (`5:6`), giá trị trước → sau."""

    cell: str
    # None = giá trị ô; `format` / `note` / `insert_rows` = đổi định dạng, ghi chú, chèn dòng.
    kind: str | None = None
    before: str
    after: str
    # Ô đang có công thức (ghi đè/xóa sẽ mất công thức).
    before_formula: str | None = None
    # Đổi định dạng số: giá trị hiển thị sau khi đổi.
    value_after: str | None = None


class ToolWriteBlockView(ContractModel):
    code: str
    message: str


class ToolWriteSpendView(ContractModel):
    """Khoản chi cam kết nếu lời gọi được duyệt (Spec 132 §4, Spec 135): theo tiền tệ của tài khoản quảng cáo, đơn vị
    chính (25.5 USD, 200000 VND). `monthly_max` = trần một tháng (ngân sách ngày × 30,4, hoặc ngân sách trọn đời).
    `cai_monthly_cap` = trần tháng admin đặt cho tài khoản quảng cáo ở trang Kết nối; vượt trần thì bản xem trước có
    `blocked` (`spend_cap_exceeded`) và server từ chối lệnh ghi."""

    ad_account_id: str | None = None
    currency: str | None = None
    daily_budget: float | None = None
    lifetime_budget: float | None = None
    monthly_max: float | None = None
    account_spend_cap: float | None = None
    amount_spent: float | None = None
    cai_monthly_cap: float | None = None
    note: str | None = None


class ToolWritePreviewView(ContractModel):
    """Bản xem trước (dry-run) của tool ghi do server trả lúc đề xuất (Spec 032 §3); dữ liệu của server, chỉ hiển thị.

    `unavailable`: không lấy được (mã ở `code`); `blocked`: lời gọi sẽ bị server từ chối nếu duyệt (ví dụ
    `formula_protected`). Sheet có thể đổi giữa lúc xem trước và lúc ghi. `visibility` (Spec 132): ai nhìn thấy kết quả
    (bài công khai, chỉ quản trị viên…); `spend`: khoản chi cam kết của lệnh quảng cáo.
    """

    status: Literal["ok", "unavailable"]
    code: str | None = None
    summary: str | None = None
    name: str | None = None
    link: str | None = None
    sheet: str | None = None
    target: str | None = None
    modified_time: str | None = None
    changes: list[ToolWriteChangeView] = []
    changes_total: int = 0
    changes_truncated: bool = False
    warnings: list[str] = []
    blocked: ToolWriteBlockView | None = None
    visibility: str | None = None
    spend: ToolWriteSpendView | None = None


class MeetingInviteeView(ContractModel):
    """Một người được mời: email trong đối số tool; `principal_id`/`display_name` = người trong org có email Google đó
    (None khi email không thuộc ai — effect sẽ bị chặn `attendee_not_in_org`)."""

    email: str
    principal_id: OpaqueId | None = None
    display_name: str | None = None


class MeetingEffectView(ContractModel):
    """Phần hiển thị thẻ duyệt sự kiện (Spec 057 §5)."""

    # Múi giờ hiển thị giờ họp của org (`CAI_MEETING_TIMEZONE`, mặc định Asia/Ho_Chi_Minh); None khi cấu hình lỗi.
    timezone: str | None = None
    # Google sẽ tạo link Meet khi duyệt (`add_meet_link` của đối số, mặc định true).
    add_meet_link: bool = True
    invitees: list[MeetingInviteeView] = []


class ToolEffectView(ContractModel):
    """Tool ghi mà effect `kind: tool` sẽ gọi sau khi duyệt (Spec 022): theo Template version run đã pin.

    Không có URL, địa chỉ máy chủ connector hay credential: người duyệt là người dùng nghiệp vụ, không cần địa chỉ máy chủ,
    và địa chỉ nội bộ (vd. `http://10.0.x.x`) chỉ hiện ở trang quản trị (tab Kết nối). Đối số tool là
    `canonical_payload.fields` (đã validate theo `input_schema`).
    """

    tool_id: OpaqueId
    connector: Literal["mcp"]
    # Mục danh mục connector (`directory:<id>`); None khi binding dùng `env:NAME`.
    connector_id: str | None = None
    remote_tool: str
    risk_tier: Literal["W", "X"]
    input_schema: dict[str, Any]
    # Spec 032 §3: diff trước → sau lúc đề xuất; None khi connector không có bản xem trước.
    preview: ToolWritePreviewView | None = None
    # Spec 057 §5: effect mời người (sự kiện Calendar): người được mời theo tên, múi giờ hiển thị, link Meet; None với
    # effect khác. Tiêu đề/giờ/địa điểm đọc từ `canonical_payload.fields` (summary, start, end, location, description).
    meeting: MeetingEffectView | None = None


class PlanApprovalView(ContractModel):
    """Kế hoạch đang xin duyệt (`kind = plan`, Spec 042); lấy từ canonical payload đã bind digest."""

    agent_ref: OpaqueId
    title: str
    scope: str = ""
    steps: list[PlanStepView]
    assumptions: list[str] = []
    open_questions: list[str] = []
    allowed_agents: list[OpaqueId] = []
    revision_of: Revision | None = None
    diff: PlanDiffView | None = None


class TaskEffectView(ContractModel):
    """Spec 054 §5: effect `kind: task` mà phiếu sẽ thực hiện khi "Duyệt" — theo Template version run đã pin: loại effect,
    mô tả trong catalog, role nhận (người nhận cụ thể ở `ApprovalView.recipient_ref`)."""

    effect_type: str
    description: str | None = None
    recipient_role: str | None = None
    recipient_role_title: str | None = None
class AutoReviewView(ContractModel):
    """Kết luận của bộ duyệt tự động cho phiếu (Spec 054 §7): `approve` = đã duyệt thay requester; `block` = chặn, về
    requester; `none` = không có kết luận; `limit` = request đã chạm ngưỡng chặn (3 liên tiếp / 20 tổng); `ask` (Spec 167
    §4) = quy tắc Hỏi trước hoặc bộ duyệt thấy quy tắc của người dùng muốn hỏi — về requester, không tính là chặn."""

    verdict: Literal["approve", "block", "none", "limit", "ask"]
    reason: str


# Spec 167 §5: lý do thẻ không có "Luôn cho phép" — mã của `rule_block` (bước 3), Template khai `approval: human`, tổ chức
# không cho thành viên Tự cho phép, chế độ duyệt không phải Tự động, người duyệt không phải requester.
RuleOfferBlocked = Literal["permission_change", "connector_floor", "template_always_human", "deletion", "outside_org",
                           "unknown_tool", "template_human", "members_cannot_allow", "auto_disabled", "not_requester"]


class RuleOfferView(ContractModel):
    """Spec 167 §5: quy tắc "Luôn cho phép" thẻ đề nghị (câu sửa được; phạm vi agent + hành động do server đặt)."""

    text: str
    agent_id: str
    action: str
    connector_id: str | None = None


class EditableFieldView(ContractModel):
    """Spec 167 §6: một trường chữ người duyệt sửa được trước khi duyệt (`path`: `title`, `summary`,
    `requested_followup` hoặc `fields.<tên>`)."""

    path: str
    value: str
    multiline: bool
    label: str


class EditedFieldView(ContractModel):
    path: str
    before: Any = None
    after: Any = None


class EditedApprovalView(ContractModel):
    """Spec 167 §6: phiếu đã duyệt bản sửa — từng trường trước → sau, digest của bản đã sửa."""

    fields: list[EditedFieldView]
    digest: str | None = None


class TemplateUpdateItemView(ContractModel):
    """Một mục bị đổi của `template_update` (Spec 065 §7): unified diff trên YAML của mục (trước → sau)."""

    section: str
    id: str | None = None
    change: Literal["add", "update", "remove", "create", "enable", "disable"]
    diff: str


class TemplateUpdateFileView(ContractModel):
    """Một file bị đổi của `template_update` (Spec 090 §6): unified diff giữa bản dựng chuẩn của base và của bản cuối.
    `change`: `create` = tạo agent, `enable`/`disable` = bật/tắt agent, `add`/`remove` = thêm/xóa file khác."""

    path: str
    change: Literal["add", "update", "remove", "create", "enable", "disable"]
    diff: str


class TemplateUpdateAccessWarningView(ContractModel):
    """Khoảng hở quyền mới của `template_update` (Spec 095 §1): sau thay đổi role chạy được agent (`agent.execute`) nhưng
    không nằm trong `readers` của một corpus của agent. Chỉ là thông tin, không chặn duyệt."""

    role_id: str
    role_title: str
    agent_id: str
    agent_name: str
    corpus_id: str
    corpus_description: str


class TemplateUpdateView(ContractModel):
    """Thẻ duyệt `template_update` (Spec 065 §6, §7; Spec 090 §6): diff theo file dựng lúc đề xuất trên Template
    `base_version`. `items` (diff theo mục) chỉ có ở proposal trước Spec 090. `unavailable`: không dựng được (mã ở `code`, lý
    do ở `message`) — duyệt sẽ thất bại."""

    status: Literal["ok", "unavailable"]
    base_version: int | None = None
    # Spec 087 §11: Template org sở hữu mà không dùng (Template của space); None = Template org đang dùng.
    template_id: str | None = None
    template_name: str | None = None
    note: str = ""
    ticket_refs: list[str] = []
    files: list[TemplateUpdateFileView] = []
    items: list[TemplateUpdateItemView] = []
    # Spec 095 §2: cảnh báo quyền chưa đủ; proposal trước Spec 095 không có → rỗng.
    access_warnings: list[TemplateUpdateAccessWarningView] = []
    code: str | None = None
    message: str | None = None


class ApprovalView(ContractModel):
    """Canonical payload đầy đủ là nội dung effect sẽ dùng, không phải summary.

    `kind`: `effect` (effect của Template tới role), `assignment` (duyệt giao việc cho người trước
    khi tạo task), `step` (duyệt một bước của run, chi tiết ở `step`), `plan` (duyệt kế hoạch, Spec 042, chi tiết ở
    `plan`), `template_change` (yêu cầu sửa Template do admin duyệt, Spec 058; nội dung ở `canonical_payload`).
    """

    proposal_id: OpaqueId
    run_id: OpaqueId
    revision: Revision
    version: Version
    status: ProposalStatus
    action: str = Field(min_length=1)
    recipient_ref: OpaqueId
    canonical_payload: dict[str, Any]
    content_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    expires_at: UtcDatetime
    source_refs: list[SourceRef]
    approver_ref: OpaqueId
    effect_ref: OpaqueId | None = None
    # Ứng viên người nhận platform giải từ role (Spec 009 §4, §10); rỗng khi proposal không qua
    # routing theo role (duyệt giao việc cho người, duyệt một bước).
    candidates: list[OpaqueId] = []
    kind: Literal["effect", "assignment", "step", "plan", "template_change"] = "effect"
    step: StepApprovalView | None = None
    plan: PlanApprovalView | None = None
    # Effect gọi tool ghi (Spec 022): connector, tool, tier; None với effect task/giao việc/một bước.
    tool_effect: ToolEffectView | None = None
    # Spec 054 §5: effect task (giao việc/thông báo tới role): loại, mô tả, role nhận; None với loại phiếu khác.
    task_effect: TaskEffectView | None = None
    # Spec 054 §7: phiếu đã qua bộ duyệt tự động (lý do chặn hiện cho requester); None = không qua bộ duyệt.
    auto_review: AutoReviewView | None = None
    # Spec 065 §7: phiếu `template_update` — diff trước → sau theo mục; None với phiếu khác.
    template_update: TemplateUpdateView | None = None
    # Spec 167 §5–§6 (phiếu effect đang chờ, chỉ người duyệt thấy): "Luôn cho phép" hoặc lý do không có; trường sửa được.
    rule_offer: RuleOfferView | None = None
    rule_offer_blocked: RuleOfferBlocked | None = None
    editable_fields: list[EditableFieldView] = []
    # Spec 167 §6: phiếu đã duyệt bản sửa; None khi duyệt bản gốc.
    edited: EditedApprovalView | None = None


class DecisionReceipt(ContractModel):
    """Decision đã được nhận; accepted không có nghĩa effect succeeded."""

    decision_id: OpaqueId
    proposal_id: OpaqueId
    proposal_revision: Revision
    choice: DecisionChoice
    processing_status: str = Field(min_length=1)
    # Trạng thái phiếu ngay sau quyết định (approved, rejected, superseded…): web cập nhật thẻ mà không đọc lại.
    status: ProposalStatus


class EffectView(ContractModel):
    effect_id: OpaqueId
    effect_type: str | None = None
    proposal_id: OpaqueId
    proposal_revision: Revision
    status: EffectStatus
    version: Version
    reason: str | None = None
    task_ref: OpaqueId | None = None
    receipt_ref: OpaqueId | None = None
    # Receipt effect tool (Spec 022): tool đã gọi, ID lần gọi, status + digest kết quả (không nội dung), thời điểm.
    tool_ref: OpaqueId | None = None
    call_id: str | None = None
    result_status: str | None = None
    result_digest: str | None = None
    committed_at: UtcDatetime | None = None


class NotificationView(ContractModel):
    notification_id: OpaqueId
    sequence: Sequence
    kind: str = Field(min_length=1)
    # Spec 140 §5: nhóm của kind (khớp preference thông báo kênh × nhóm); FE lọc thông báo trình duyệt theo nhóm này.
    category: Literal["approvals", "questions", "task_results", "mentions", "tickets", "routines"]
    target_ref: OpaqueId
    summary: str
    read_at: UtcDatetime | None = None
    # Spec 096 §2: chuông hiện giờ tương đối của từng mục.
    created_at: UtcDatetime


class NotificationPage(ContractModel):
    items: list[NotificationView]
    next_cursor: Cursor | None = None


class NotificationUnreadCount(ContractModel):
    """Spec 096 §2: số thông báo chưa đọc của viewer, sau bước dọn; khớp danh sách `unread=true`."""

    unread: int = Field(ge=0)


class NotificationReadAllResult(ContractModel):
    """Spec 096 §2: số thông báo vừa được "Đọc tất cả" đánh dấu đã đọc."""

    marked: int = Field(ge=0)


# --- Member và Template (Spec 009 §2, §10) ---


class AgentDetailsView(ContractModel):
    """Cấu hình agent; chỉ trả khi viewer có `agent.read` trên agent đó."""

    instructions: str
    model_ref: str
    tools: list[str]
    corpora: list[str]
    effects: list[str]
    delegate_ids: list[OpaqueId]


class MemberView(ContractModel):
    """Trường danh bạ đọc được bởi mọi member của org; `agent` cần `agent.read`."""

    member_id: OpaqueId
    kind: Literal["user", "agent"]
    display_name: str
    position: str
    responsibilities: str
    role_ids: list[str]
    reports_to: OpaqueId | None = None
    supervisor_ref: OpaqueId | None = None
    availability: Literal["available", "unavailable"]
    # Spec 014: agent bị tắt không nhận request/trigger mới; người luôn `false`. Trường danh bạ (không cần `agent.read`)
    # để trang Thành viên báo trạng thái cho người không có quyền đọc cấu hình agent.
    disabled: bool = False
    agent: AgentDetailsView | None = None
    # Spec 057 §2: email Google admin đã nhập cho người này (None = chưa có; agent luôn None) và đã đăng nhập bằng Google
    # ít nhất một lần chưa (`false` = "chưa đăng nhập lần nào"). Mọi member đọc được (cần để mời họp).
    google_email: str | None = None
    google_linked: bool = False


class SetGoogleIdentityCommand(CommandModel):
    """PUT `/members/{id}/google-identity` (`role.manage`): email Google của người này; đổi email → bỏ `sub` đã lưu
    (người đó đăng nhập lại bằng tài khoản mới)."""

    email: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class MemberPage(ContractModel):
    items: list[MemberView]
    next_cursor: Cursor | None = None


class TemplateRoleView(ContractModel):
    role_id: str
    title: str
    responsibilities: str
    reports_to: str | None = None


class TemplateAgentView(ContractModel):
    member_id: OpaqueId
    display_name: str
    position: str
    supervisor_role: str
    delegate_ids: list[OpaqueId]
    details: AgentDetailsView | None = None


class TemplateCorpusView(ContractModel):
    corpus_id: str
    description: str
    strategy: Literal["full_context", "indexed", "outline"]
    # Approval rule corpus nhạy cảm (Phase H): truy xuất dừng chờ requester duyệt.
    requires_approval: bool = False


class TemplateEffectView(ContractModel):
    effect_type: str
    description: str
    # Effect task: role nhận việc; effect tool (Spec 022): None.
    recipient_role: str | None = None
    requires_approval: bool
    kind: Literal["task", "tool"] = "task"
    tool_id: str | None = None


class TemplateToolView(ContractModel):
    """Tool bind trong `tools.yaml` (Spec 012 §7): built-in hoặc tool connector, kèm risk tier.

    Không có URL server hay credential; `remote_tool` là tên tool phía MCP server. `connector_id` là mục danh mục
    connector của tool MCP (Spec 016); tên và mô tả lấy từ danh mục deployment để UI gộp tool theo connector,
    không kèm URL hay tài khoản.
    """

    tool_id: OpaqueId
    description: str
    connector: str | None = None
    remote_tool: str | None = None
    risk_tier: Literal["R", "RX", "W", "X"]
    builtin: bool
    connector_id: str | None = None
    connector_name: str | None = None
    connector_description: str | None = None


class TemplateSummaryView(ContractModel):
    """Tóm tắt Template version hiện hành, lọc theo quyền của viewer (Spec 009 §10)."""

    template_id: str
    org_id: OpaqueId
    name: str
    description: str
    version: Version
    digest: str
    investigate_gate: bool
    roles: list[TemplateRoleView]
    agents: list[TemplateAgentView]
    corpora: list[TemplateCorpusView]
    effects: list[TemplateEffectView]
    tools: list[TemplateToolView] = Field(default_factory=list)

"""Request body của mutation REST (Spec 004 §2); client không khai intent/quyền."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from api.schemas.common import CommandModel, OpaqueId, Revision, Version
from api.schemas.enums import DecisionChoice
from domain.choices import MAX_OPTIONS as MAX_CHOICE_OPTIONS, MAX_QUESTIONS as MAX_CHOICE_QUESTIONS
from domain.choices import OTHER_TEXT_MAX_CHARS


class CreateConversationCommand(CommandModel):
    target_agent_id: OpaqueId
    context_ref: OpaqueId | None = None


class RenameConversationCommand(CommandModel):
    """Spec 140 D18: đặt tên hội thoại riêng; `null` hoặc chuỗi chỉ có khoảng trắng = quay về tên tự động."""

    title: Annotated[str, Field(max_length=80)] | None
    expected_version: Annotated[int, Field(ge=0)]


FeedbackCategory = Literal["bug", "idea", "other"]


class SubmitFeedbackCommand(CommandModel):
    """Spec 140 §7: góp ý gửi admin. Web gửi kèm đường dẫn trang (không query) và phiên bản web; server lấy user agent."""

    category: FeedbackCategory
    message: Annotated[str, Field(min_length=1, max_length=4000)]
    page_path: Annotated[str, Field(max_length=500)] | None = None
    app_version: Annotated[str, Field(max_length=100)] | None = None


class MarkConversationReadCommand(CommandModel):
    """Spec 140 §6: đã thấy tới tin có `sequence` này (tin cuối đang hiện). Mốc không lùi; lớn hơn tin cuối thì lấy tin cuối."""

    through_sequence: Annotated[int, Field(ge=0)]


class SetTypingCommand(CommandModel):
    """Spec 060: báo đang nhập (`true`, FE gửi lại định kỳ khi còn gõ) hoặc thôi nhập (`false`)."""

    typing: bool


class PostMessageCommand(CommandModel):
    """Không có client_message_id; dedupe bằng Idempotency-Key header."""

    text: str = Field(min_length=1)
    # Hội thoại riêng (`direct`): bắt buộc (thiếu → 422 `target_agent_required`). Phòng: chỉ dùng cùng
    # `follow_up_assignment_id` (hỏi tiếp trong luồng); agent của tin phòng là các `agent:<id>` trong `mentions`.
    target_agent_id: OpaqueId | None = None
    attachment_refs: list[OpaqueId] = Field(default_factory=list)
    # Spec 055 §4 (sửa đổi 04/10/2026): ref được @ (`agent:<id>`, `user:<id>`). Mỗi agent được nhắc → một request riêng
    # cho agent đó (theo thứ tự nhắc). Phòng: không nhắc agent nào và không hỏi tiếp → tin chỉ lưu và hiện (người nói
    # chuyện với nhau), không tạo request.
    mentions: list[str] = Field(default_factory=list, max_length=20)
    # Hỏi tiếp trong việc đã xong của agent (thread): assignment của việc đó; request mới giao thẳng agent của việc
    # (`target_agent_id` phải là agent đó), history mở đầu bằng brief + kết quả của việc. Việc không thuộc hội thoại → 404
    # `follow_up_not_found`; agent khác → 422 `follow_up_agent_mismatch`; việc chưa xong → 409 `follow_up_not_finished`;
    # người gửi không đọc được kết quả (tin "xem riêng" của người khác) → 403 `follow_up_not_readable`.
    follow_up_assignment_id: OpaqueId | None = None


class ShareMessageCommand(CommandModel):
    """Chia sẻ câu trả lời "xem riêng" với cả phòng (issue #109). Có thành viên không đọc được nguồn của câu trả lời thì
    requester phải xác nhận (`acknowledge_disclosure = true`): họ sẽ đọc được chữ của câu trả lời, không kèm nguồn."""

    acknowledge_disclosure: bool = False


class CancelRequestCommand(CommandModel):
    expected_version: Version


class PauseRequestCommand(CommandModel):
    """Tạm dừng request đang chạy (Spec 045); bind đúng version của request."""

    expected_version: Version


class ResumeRequestCommand(CommandModel):
    """Tiếp tục request đã tạm dừng (Spec 045). `text`: chỉ dẫn mới cho agent (thành tin nhắn trong hội thoại); bỏ trống =
    chạy tiếp như cũ."""

    expected_version: Version
    text: str | None = None


class RunGuidanceCommand(CommandModel):
    """Điều hướng riêng một run đang chạy (Spec 055 §4); bind đúng version của request chứa run. `source_message_id`:
    tin của người khác mà requester "Áp dụng" thành chỉ dẫn (Q10.3)."""

    text: str = Field(min_length=1, max_length=8000)
    expected_version: Version
    source_message_id: OpaqueId | None = None


class DebateJudgmentCommand(CommandModel):
    """Phân xử của requester cho wait phân xử tranh luận (Spec 019 §2): dữ liệu cho moderator.

    `side` = chọn lập luận của `participant_id`; `conclusion` = kết luận khác (nội dung ở `text` của reply);
    `more_round` = thêm một vòng (chỉ khi tranh luận chưa chạm `max_rounds`, nếu không 409).
    """

    choice: Literal["side", "conclusion", "more_round"]
    participant_id: OpaqueId | None = None

    @model_validator(mode="after")
    def _participant_only_for_side(self) -> "DebateJudgmentCommand":
        if (self.choice == "side") != (self.participant_id is not None):
            raise ValueError("participant_id bắt buộc khi và chỉ khi choice = side")
        return self


class ChoiceAnswerCommand(CommandModel):
    """Câu trả lời cho một câu của thẻ trắc nghiệm (Spec 086 §3); server kiểm theo đúng câu đã hỏi."""

    question_index: int = Field(ge=0, le=MAX_CHOICE_QUESTIONS - 1)
    # Chỉ số phương án (0-based); câu chọn một có đúng một lựa chọn (một phương án hoặc `other_text`).
    selected: list[Annotated[int, Field(ge=0, le=MAX_CHOICE_OPTIONS - 1)]] = Field(default_factory=list,
                                                                                   max_length=MAX_CHOICE_OPTIONS)
    # Chữ của phương án "Khác: …".
    other_text: str | None = Field(default=None, max_length=OTHER_TEXT_MAX_CHARS)


class RunReplyCommand(CommandModel):
    """`text` (trả lời bằng chữ) hoặc `choice_answers` (Spec 086: bấm phương án trên thẻ trắc nghiệm; server dựng chữ của
    tin trả lời), không gửi cả hai."""

    wait_id: OpaqueId
    wait_revision: Revision
    text: str | None = Field(default=None, min_length=1)
    attachment_refs: list[OpaqueId] = Field(default_factory=list)
    # Chỉ cho wait phân xử tranh luận (Spec 019); reply thường không gửi field này.
    judgment: DebateJudgmentCommand | None = None
    choice_answers: list[ChoiceAnswerCommand] | None = Field(default=None, min_length=1,
                                                             max_length=MAX_CHOICE_QUESTIONS)

    @model_validator(mode="after")
    def _text_or_choices(self) -> "RunReplyCommand":
        if (self.text is None) == (self.choice_answers is None):
            raise ValueError("gửi text hoặc choice_answers (đúng một trong hai)")
        if self.choice_answers is not None and self.judgment is not None:
            raise ValueError("choice_answers không dùng cho wait phân xử tranh luận")
        return self


class SubmitTaskResultCommand(CommandModel):
    """Kết quả human task (Spec 009 §3 bước 4); chỉ assignee gửi, một lần mỗi task."""

    outcome: Literal["done", "cannot_do"]
    summary: str = Field(min_length=1)
    refs: list[OpaqueId] = Field(default_factory=list)


class CancelTaskCommand(CommandModel):
    """Requester hủy human task (S4); run đang chờ nhận `cannot_do`."""

    reason: str | None = None


class PlanStepCommand(CommandModel):
    """Một bước của kế hoạch người duyệt sửa (Spec 042); `agent_ref` None = agent lập kế hoạch tự làm."""

    step_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$")
    title: str = Field(min_length=1, max_length=300)
    agent_ref: OpaqueId | None = None
    expected_output: str = Field(default="", max_length=1000)


class PlanEditCommand(CommandModel):
    """Kế hoạch người duyệt sửa rồi duyệt (Spec 042): bản này là kế hoạch được duyệt. Agent của từng bước phải là agent
    lập kế hoạch hoặc một agent trong `allowed_agents` của phiếu (kiểm ở server)."""

    title: str = Field(min_length=1, max_length=300)
    scope: str = Field(default="", max_length=2000)
    steps: list[PlanStepCommand] = Field(min_length=1, max_length=12)
    assumptions: list[str] = Field(default_factory=list, max_length=10)
    open_questions: list[str] = Field(default_factory=list, max_length=10)


class AlwaysAllowCommand(CommandModel):
    """Câu của quy tắc (không gửi = câu mặc định của thẻ)."""

    text: Annotated[str, Field(min_length=1, max_length=300)] | None = None


class DecisionCommand(CommandModel):
    """Choice revise cần feedback, dùng field comment. `plan` (Spec 042): chỉ với `approve` của phiếu duyệt kế hoạch —
    người duyệt sửa kế hoạch rồi duyệt."""

    proposal_revision: Revision
    expected_version: Version
    choice: DecisionChoice
    comment: str | None = None
    plan: PlanEditCommand | None = None
    # Spec 167 §6: bản nháp đã sửa của phiếu effect (đường dẫn trong `editable_fields` → giá trị mới).
    edits: Annotated[dict[str, str], Field(max_length=50)] | None = None
    # Spec 167 §5: duyệt và tạo quy tắc "Luôn cho phép" (câu tùy chọn; phạm vi do server đặt).
    always_allow: AlwaysAllowCommand | None = None

    @model_validator(mode="after")
    def _revise_requires_feedback(self) -> "DecisionCommand":
        if self.choice is DecisionChoice.REVISE and not (self.comment and self.comment.strip()):
            raise ValueError("choice = revise cần comment làm feedback")
        if self.plan is not None and self.choice is not DecisionChoice.APPROVE:
            raise ValueError("plan (kế hoạch đã sửa) chỉ đi với choice = approve")
        if (self.edits is not None or self.always_allow is not None) and self.choice is not DecisionChoice.APPROVE:
            raise ValueError("edits / always_allow chỉ đi với choice = approve")
        if self.plan is not None and self.edits is not None:
            raise ValueError("plan và edits không đi cùng nhau")
        return self

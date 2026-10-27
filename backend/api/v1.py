"""Router /api/v1 theo Spec 004 §2 và Spec 007 §3.

Nhóm route của platform đã nối persistence + policy; các route còn lại vẫn trả 501
`not_implemented` và không trả dữ liệu giả. Danh tính đến từ dependency `verified_user_id`
(hiện là nhận diện tạm cho local, xem api/dev_identity.py).
"""

from typing import Annotated, Any, Literal
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Depends, FastAPI, Header, Path, Query, Request, status
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.routing import APIRoute
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from api import mappers, stream
from api.deps import get_services
from api.dev_identity import verified_user_id
from api.errors import (
    ApiError,
    api_error_handler,
    conflict,
    forbidden,
    invalid_cursor,
    not_found,
    rate_limited,
    template_not_configured,
)
from governance.auth.repository import PolicyNotFound
from persistence.rate_limits import RateLimited
from template.errors import TemplateNotConfigured
from template.store import TemplateManagedByParent
from task_services.pagination import InvalidCursor, InvalidLimit, resolve_limit, paginate_authorized
from runtime_config import ConfigurationError
from api.errors import unavailable
from domain.choices import InvalidChoiceAnswer
from task_services.platform import ApprovalRequired, Conflict, Denied, NotFound
from task_services.routines import RoutineServices
from task_services.agent_configuration import AgentConfigurationServices
from task_services.agent_lifecycle import AgentLifecycleServices
from task_services.model_settings import ModelSettingsServices
from task_services.org_settings import OrgSettingsServices
from task_services.provider_keys import ProviderKeyServices
from task_services.usage import UsageServices
from task_services.agent_pins import AgentPinServices
from task_services.access import AccessServices
from task_services.agent_sidebar_hidden import AgentSidebarHiddenServices
from task_services.notification_channels import NotificationChannelServices
from task_services.user_preferences import UserPreferenceServices
from task_services.activity import ActivityServices
from task_services.agent_activity import AgentActivityServices
from task_services.human_tasks import HumanTaskServices
from task_services.members import MemberServices
from task_services.google_identity import GoogleIdentityServices
from task_services.debates import DebateServices
from task_services.plans import PlanServices
from task_services.sandbox import SandboxServices
from task_services.run_activity import RunActivityServices
from task_services.files import FileServices, too_large
from task_services.agent_threads import AgentThreadServices
from task_services.memory import MemoryServices
from task_services.rooms import RoomServices
from task_services.feedback import FeedbackServices
from task_services.search import SearchServices

from api.schemas.commands import (
    SubmitFeedbackCommand,
    CancelRequestCommand,
    CancelTaskCommand,
    CreateConversationCommand,
    DecisionCommand,
    PauseRequestCommand,
    PostMessageCommand,
    RenameConversationCommand,
    MarkConversationReadCommand,
    SetTypingCommand,
    ResumeRequestCommand,
    RunGuidanceCommand,
    RunReplyCommand,
    ShareMessageCommand,
    SubmitTaskResultCommand,
)
from api.schemas.common import Cursor, ErrorBody, OpaqueId, Revision, Sequence
from api.schemas.configuration import (
    AgentConfigurationRevisionView,
    AgentConfigurationView,
    AgentPage,
    ApplyConfigurationCommand,
    ConfigurationApplyReceipt,
    CreateConfigurationRevisionCommand,
    CreateRoutineCommand,
    RoutinePage,
    RoutineTriggerReceipt,
    RoutineWebhookSecret,
    RoutineView,
    UpdateRoutineCommand,
    AgentCreationOptions, AgentLifecycleReceipt, CreateAgentCommand, SetAgentStatusCommand,
    ModelSettingsRevisionPage, ModelSettingsView, UpdateModelSettingsCommand,
    ProviderKeysView, SaveProviderKeyCommand, UsageReportView, OrgSettingsView, UpdateOrgSettingsCommand,
    AgentPinsView, UpdateAgentPinsCommand, HiddenAgentsView, UpdateHiddenAgentsCommand, AccessView,
    MutedAgentsView, UpdateMutedAgentsCommand, PresenceCommand, PushConfigView, PushDeviceList, PushDeviceView,
    SubscribePushCommand,
    ActivityView,
    AgentActivityView,
    MemoryDeletedReceipt, MemoryFileContent, MemoryPage, MemoryWriteCommand,
    UserPreferencesView, UpdateUserPreferencesCommand,
)
from api.schemas.views import (
    AcceptedRequest,
    FeedbackReceipt,
    ConversationSummaryPage,
    AgentThreadPage,
    AgentThreadView,
    ApprovalView,
    ConversationFilePage,
    FilePreviewView,
    ConversationFileView,
    ConversationPage,
    DebateView,
    PlanView,
    ConversationView,
    ConversationReadView,
    SandboxExecutionsView,
    RunActivityView,
    DecisionReceipt,
    EffectView,
    GuidanceReceipt,
    MemberPage,
    MemberView,
    MessagePage,
    MessageShareReceipt,
    RoomPage,
    RoomView,
    SearchResults,
    NotificationPage,
    NotificationReadAllResult,
    NotificationUnreadCount,
    NotificationView,
    ReplyReceipt,
    RequestPage,
    RequestView,
    RunView,
    SetGoogleIdentityCommand,
    TaskPage,
    TaskResultReceipt,
    TaskView,
    TemplateSummaryView,
)

API_V1_PREFIX = "/api/v1"


class NotImplementedRoute(Exception):
    """Route đã khóa contract nhưng chưa có implementation."""


async def _not_implemented_handler(_: Request, __: Exception) -> JSONResponse:
    body = ErrorBody(
        code="not_implemented",
        message="Route đã khóa contract nhưng chưa được triển khai.",
        correlation_id=uuid4().hex,
        retryable=False,
    )
    return JSONResponse(status_code=status.HTTP_501_NOT_IMPLEMENTED, content=body.model_dump())


def _operation_id(route: APIRoute) -> str:
    return route.name


# Header bắt buộc cho mọi mutation; thiếu → 422.
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1)]
# Pagination: limit được resolve/validate theo config T08 ở mỗi request.
PageCursor = Annotated[Cursor | None, Query()]
def configured_page_limit(limit: Annotated[int | None, Query(ge=1)] = None) -> int:
    return resolve_limit(limit)


PageLimit = Annotated[int, Depends(configured_page_limit)]

_ERROR = {"model": ErrorBody}
_READ_ERRORS: dict[int | str, dict[str, Any]] = {
    401: _ERROR,
    403: _ERROR,
    404: _ERROR,
    501: _ERROR,
}
# 429: giới hạn mutation theo người và giới hạn request theo tenant (Spec 112 §7).
_MUTATION_ERRORS: dict[int | str, dict[str, Any]] = {**_READ_ERRORS, 409: _ERROR, 429: _ERROR}

router = APIRouter(prefix=API_V1_PREFIX, generate_unique_id_function=_operation_id)

# Danh tính đã xác minh và service dùng chung cho mọi route nghiệp vụ.
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]


# --- Conversations / messages / requests ---


@router.get(
    "/conversations",
    response_model=ConversationPage,
    responses=_READ_ERRORS,
    tags=["conversations"],
)
def list_conversations(
    caller: Caller, services: Services, cursor: PageCursor = None, limit: PageLimit = None
) -> ConversationPage:
    """Chỉ trả conversation viewer là thành viên; mới nhất trước."""
    page = services.list_conversations(caller, cursor=cursor, limit=limit)
    return ConversationPage(
        items=[mappers.conversation_view(row) for row in page.items], next_cursor=page.next_cursor
    )


@router.post(
    "/conversations",
    response_model=ConversationView,
    status_code=status.HTTP_201_CREATED,
    responses=_MUTATION_ERRORS,
    tags=["conversations"],
)
def create_conversation(
    body: CreateConversationCommand, idempotency_key: IdempotencyKey, caller: Caller, services: Services
) -> ConversationView:
    """Idempotent theo Idempotency-Key: cùng key + payload trả lại conversation cũ, khác payload → 409."""
    row = services.create_conversation(caller, target_agent_id=body.target_agent_id, idempotency_key=idempotency_key)
    return mappers.conversation_view(row)


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=AcceptedRequest,
    status_code=status.HTTP_202_ACCEPTED,
    responses={**_MUTATION_ERRORS, 402: _ERROR},
    tags=["conversations"],
)
def post_message(
    conversation_id: OpaqueId,
    body: PostMessageCommand,
    idempotency_key: IdempotencyKey,
    caller: Caller,
    services: Services,
) -> AcceptedRequest:
    """Không bắt client chọn chat hay work: phân loại do backend/runtime quyết (P01.6). Spec 055 §4 (sửa đổi 04/10/2026):
    mỗi agent được nhắc một request; tin phòng không nhắc agent nào chỉ được lưu (`status = "posted"`)."""
    accepted = services.post_message(
        caller,
        conversation_id=conversation_id,
        text=body.text,
        target_agent_id=body.target_agent_id,
        idempotency_key=idempotency_key,
        attachment_refs=body.attachment_refs,
        mentions=body.mentions,
        follow_up_assignment_id=body.follow_up_assignment_id,
    )
    return AcceptedRequest(
        request_id=accepted.request_ids[0] if accepted.request_ids else None,
        request_ids=list(accepted.request_ids),
        message_id=accepted.message_id,
        conversation_id=accepted.conversation_id,
        status="queued" if accepted.request_ids else "posted",
        correlation_id=accepted.correlation_id,
    )


@router.post(
    "/conversations/{conversation_id}/typing",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_MUTATION_ERRORS,
    tags=["conversations"],
)
def set_typing(
    conversation_id: OpaqueId, body: SetTypingCommand, idempotency_key: IdempotencyKey, caller: Caller, services: Services
) -> Response:
    """Spec 060: chỉ báo "đang nhập" tới thành viên khác của hội thoại. Dữ liệu tạm (không lưu, không replay). Header
    `Idempotency-Key` theo quy ước mọi mutation nhưng không dùng để dedupe: gọi lại chỉ làm mới chỉ báo."""
    services.set_typing(caller, conversation_id=conversation_id, typing=body.typing)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/conversations/{conversation_id}/read",
    response_model=ConversationReadView,
    responses=_MUTATION_ERRORS,
    tags=["conversations"],
)
def mark_conversation_read(
    conversation_id: OpaqueId, body: MarkConversationReadCommand, idempotency_key: IdempotencyKey, caller: Caller,
    services: Services,
) -> ConversationReadView:
    """Spec 140 §6 (AC-3): đã thấy tới tin `through_sequence`; danh sách hội thoại tính `unread` từ mốc này. Quyền như
    đọc history. Mốc chỉ tăng, quá tin cuối thì lấy tin cuối. Header `Idempotency-Key` theo quy ước mọi mutation nhưng
    không dùng để dedupe: gọi lại không đổi gì."""
    return ConversationReadView.model_validate(
        services.mark_conversation_read(caller, conversation_id=conversation_id, through_sequence=body.through_sequence))


@router.delete(
    "/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_MUTATION_ERRORS,
    tags=["conversations"],
)
def delete_conversation(
    conversation_id: OpaqueId, idempotency_key: IdempotencyKey, caller: Caller, services: Services
) -> Response:
    """Xóa mềm hội thoại riêng (chỉ người tạo): ẩn khỏi danh sách, đọc/gửi tin trả 404; dữ liệu và audit giữ nguyên.
    Phòng / hội thoại của routine → 409 `conversation_not_deletable`; còn việc đang chạy hoặc chờ → 409
    `conversation_busy`. Gọi lại sau khi đã xóa vẫn 204. Audit `conversation.deleted`."""
    services.delete_conversation(caller, conversation_id=conversation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch(
    "/conversations/{conversation_id}",
    response_model=ConversationView,
    responses=_MUTATION_ERRORS,
    tags=["conversations"],
)
def rename_conversation(
    conversation_id: OpaqueId, body: RenameConversationCommand, idempotency_key: IdempotencyKey, caller: Caller,
    services: Services,
) -> ConversationView:
    """Spec 140 D18: đặt tên hội thoại riêng (chỉ người tạo); `title = null` hoặc chỉ khoảng trắng → quay về tên tự động.
    Phòng → 409 `conversation_not_renamable`; lệch `expected_version` → 409 `version_conflict`. Gọi lại cùng tên không
    ghi thêm. Audit `conversation.renamed`."""
    row = services.rename_conversation(caller, conversation_id=conversation_id, title=body.title,
                                       expected_version=body.expected_version)
    return mappers.conversation_view(row)


@router.get("/search", response_model=SearchResults, responses=_READ_ERRORS, tags=["conversations"])
def search_workspace(
    caller: Caller, services: Services,
    q: Annotated[str, Query(min_length=1, max_length=200)],
    limit: Annotated[int | None, Query(ge=1, le=50)] = None,
) -> SearchResults:
    """Spec 140 D4 (north-star NV-1, CV-16): tin nhắn và tệp khớp mọi từ của `q` (không dấu, không phân biệt hoa
    thường) trong hội thoại riêng của người xem và phòng họ là thành viên, mới nhất trước. Tin "xem riêng" của người khác
    và tin/tệp dựa trên nguồn người xem không đọc được không có trong kết quả."""
    return mappers.search_results(SearchServices(services).search(caller, q, limit=limit))


@router.get(
    "/conversations/{conversation_id}/messages",
    response_model=MessagePage,
    responses=_READ_ERRORS,
    tags=["conversations"],
)
def list_messages(
    conversation_id: OpaqueId,
    caller: Caller,
    services: Services,
    after_sequence: Annotated[Sequence | None, Query()] = None,
    cursor: PageCursor = None,
    limit: PageLimit = None,
) -> MessagePage:
    """History theo quyền conversation; `after_sequence` dùng cho incremental fetch của FE."""
    page = services.list_messages(
        caller,
        conversation_id=conversation_id,
        after_sequence=after_sequence,
        cursor=cursor,
        limit=limit,
    )
    return MessagePage(
        items=[mappers.message_view(row) for row in page.items], next_cursor=page.next_cursor
    )


@router.get(
    "/conversations/{conversation_id}/requests",
    response_model=RequestPage,
    responses=_READ_ERRORS,
    tags=["requests"],
)
def list_requests(
    conversation_id: OpaqueId,
    caller: Caller,
    services: Services,
    cursor: PageCursor = None,
    limit: PageLimit = None,
) -> RequestPage:
    rows = services.list_requests(caller, conversation_id=conversation_id)
    page = paginate_authorized(rows, limit=limit, kind="requests", cursor=cursor,
        key_of=lambda row: {"enqueue_sequence": row["enqueue_sequence"]})
    return RequestPage(items=[mappers.request_view(row) for row in page.items], next_cursor=page.next_cursor)


@router.get(
    "/conversations/{conversation_id}/summaries",
    response_model=ConversationSummaryPage,
    responses=_READ_ERRORS,
    tags=["conversations"],
)
def list_conversation_summaries(
    conversation_id: OpaqueId, caller: Caller, services: Services, cursor: PageCursor = None, limit: PageLimit = None
) -> ConversationSummaryPage:
    """Spec 055 §7: bản tóm tắt hội thoại mới nhất của mỗi agent đích (chỉ đọc); quyền như đọc history hội thoại, dòng
    lọc theo quyền nguồn của viewer."""
    from task_services.history_compaction import ConversationSummaryServices
    rows = ConversationSummaryServices(services).list_for_conversation(caller, conversation_id)
    page = paginate_authorized(rows, limit=limit, kind="conversation_summaries", cursor=cursor,
                               key_of=lambda row: {"covers_through_sequence": row["covers_through_sequence"],
                                                   "agent_id": row["agent_id"]})
    return ConversationSummaryPage(items=page.items, next_cursor=page.next_cursor)


# --- Trao đổi giữa agent (Spec 037): chỉ đọc với con người ---


@router.get(
    "/conversations/{conversation_id}/threads",
    response_model=AgentThreadPage,
    responses=_READ_ERRORS,
    tags=["conversations"],
)
def list_agent_threads(
    conversation_id: OpaqueId, caller: Caller, services: Services, cursor: PageCursor = None, limit: PageLimit = None
) -> AgentThreadPage:
    """Trao đổi giữa agent của hội thoại (mọi cấp, theo thứ tự giao việc); quyền như đọc history hội thoại."""
    rows = AgentThreadServices(services).list_for_conversation(caller, conversation_id)
    page = paginate_authorized(rows, limit=limit, kind="agent_threads", cursor=cursor,
                               key_of=lambda row: {"created_seq": row["created_seq"]})
    return AgentThreadPage(items=[mappers.agent_thread_summary(row) for row in page.items],
                           next_cursor=page.next_cursor)


@router.get(
    "/conversations/{conversation_id}/threads/{thread_id}",
    response_model=AgentThreadView,
    responses=_READ_ERRORS,
    tags=["conversations"],
)
def get_agent_thread(conversation_id: OpaqueId, thread_id: OpaqueId, caller: Caller,
                     services: Services) -> AgentThreadView:
    """Bản ghi trao đổi: việc giao, câu hỏi/duyệt (đã ở hội thoại chính), câu trả lời, kết quả, việc giao tiếp."""
    return mappers.agent_thread_view(AgentThreadServices(services).get(caller, conversation_id, thread_id))


@router.post(
    "/conversations/{conversation_id}/threads/{thread_id}/messages",
    status_code=status.HTTP_409_CONFLICT,
    response_model=ErrorBody,
    responses=_READ_ERRORS,
    tags=["conversations"],
)
def post_agent_thread_message(conversation_id: OpaqueId, thread_id: OpaqueId, caller: Caller,
                              services: Services) -> ErrorBody:
    """Luôn từ chối: con người chỉ xem trao đổi giữa agent. Kiểm quyền đọc trước (403/404), rồi 409
    `agent_thread_read_only`; trả lời câu hỏi của agent con qua `POST /runs/{run_id}/replies` ở hội thoại chính."""
    AgentThreadServices(services).reject_post(caller, conversation_id, thread_id)
    raise AssertionError("reject_post luôn raise")


@router.post(
    "/requests/{request_id}/cancel",
    response_model=RequestView,
    responses=_MUTATION_ERRORS,
    tags=["requests"],
)
def cancel_request(
    request_id: OpaqueId,
    body: CancelRequestCommand,
    idempotency_key: IdempotencyKey,
    caller: Caller,
    services: Services,
) -> RequestView:
    row = services.cancel_request(caller, request_id=request_id, expected_version=body.expected_version)
    return mappers.request_view(row)


@router.post(
    "/requests/{request_id}/cancel-waiting",
    response_model=RequestView,
    responses=_MUTATION_ERRORS,
    tags=["requests"],
)
def cancel_waiting_request(
    request_id: OpaqueId,
    body: CancelRequestCommand,
    idempotency_key: IdempotencyKey,
    caller: Caller,
    services: Services,
) -> RequestView:
    """Hủy request active đang chờ người (Spec 030 B1): cả cây run `cancelled`, phiếu duyệt đang chờ hết hạn, slot hội
    thoại được giải phóng để tin nhắn đang xếp hàng chạy tiếp. `request.cancel` trên requester (requester, hoặc người
    được Template cấp quyền hủy), bind request + `expected_version`; request đang được xử lý → 409.
    """
    row = services.cancel_waiting_request(caller, request_id=request_id, expected_version=body.expected_version)
    return mappers.request_view(row)


@router.post(
    "/requests/{request_id}/pause",
    response_model=RequestView,
    responses=_MUTATION_ERRORS,
    tags=["requests"],
)
def pause_request(
    request_id: OpaqueId,
    body: PauseRequestCommand,
    idempotency_key: IdempotencyKey,
    caller: Caller,
    services: Services,
) -> RequestView:
    """Tạm dừng request đang chạy (Spec 045): mọi run của cây dừng ở điểm an toàn kế tiếp (trước lượt model/lời gọi tool),
    giữ phần đã làm; `pause_state` = `pausing` rồi `paused`. `request.cancel` trên requester, bind request +
    `expected_version`; request không có việc đang chạy (queued, chờ người, đã kết thúc) → 409; đã tạm dừng → trả như cũ.
    """
    row = services.pause_request(caller, request_id=request_id, expected_version=body.expected_version)
    return mappers.request_view(row)


@router.post(
    "/requests/{request_id}/resume",
    response_model=RequestView,
    responses=_MUTATION_ERRORS,
    tags=["requests"],
)
def resume_request(
    request_id: OpaqueId,
    body: ResumeRequestCommand,
    idempotency_key: IdempotencyKey,
    caller: Caller,
    services: Services,
) -> RequestView:
    """Tiếp tục request đã tạm dừng (Spec 045): worker chạy tiếp cùng run(s); `text` = chỉ dẫn mới (thành tin nhắn trong
    hội thoại, vào context của run), bỏ trống = chạy tiếp như cũ. Chỉ requester (`request.reply`, bind request +
    version + chỉ dẫn); không đang tạm dừng → 409. Idempotent theo Idempotency-Key.
    """
    row = services.resume_request(caller, request_id=request_id, expected_version=body.expected_version,
                                  text=body.text, idempotency_key=idempotency_key)
    return mappers.request_view(row)


# --- File tải lên hội thoại (Spec 026) ---

# Phần dư cho boundary/header của multipart khi so `Content-Length` với trần byte của file.
MULTIPART_OVERHEAD_BYTES = 64 * 1024
_UPLOAD_ERRORS: dict[int | str, dict[str, Any]] = {**_MUTATION_ERRORS, 411: _ERROR, 413: _ERROR, 415: _ERROR, 422: _ERROR,
                                                  503: _ERROR}
_UPLOAD_BODY = {"requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
    "type": "object", "required": ["file"],
    "properties": {"file": {"type": "string", "format": "binary",
                            "description": "CSV, XLSX, TXT, MD, JSON, PNG, JPG, PDF hoặc DOCX; tối đa CAI_UPLOAD_MAX_BYTES."}},
}}}}}


async def _read_limited(upload: UploadFile, limit: int) -> bytes:
    chunks: list[bytes] = []
    size = 0
    while True:
        chunk = await upload.read(1024 * 1024)
        if not chunk:
            return b"".join(chunks)
        size += len(chunk)
        if size > limit:
            raise too_large(limit)
        chunks.append(chunk)


@router.post(
    "/conversations/{conversation_id}/files",
    response_model=ConversationFileView,
    status_code=status.HTTP_201_CREATED,
    responses=_UPLOAD_ERRORS,
    tags=["files"],
    openapi_extra=_UPLOAD_BODY,
)
async def upload_conversation_file(
    conversation_id: OpaqueId, request: Request, idempotency_key: IdempotencyKey, caller: Caller, services: Services
) -> ConversationFileView:
    """Tải một file lên hội thoại (multipart, phần `file`). Quyền như gửi tin nhắn: kiểm thành viên + `conversation.read`
    **trước khi đọc body**, rồi `conversation.write` bind tên + sha256. Loại kiểm theo đuôi và nội dung thật (415
    `file_type_not_allowed`, 422 `file_content_mismatch`/`file_empty`), 413 `file_too_large`, 411 khi thiếu
    `Content-Length`. PDF/DOCX (Spec 169): chữ được rút ngay (`text_meta`); 422 `file_encrypted` khi PDF có mật khẩu
    mở, 422 `file_unreadable` khi quá nặng/quá lâu, 503 `document_text_busy` khi đang rút quá nhiều tài liệu cùng lúc.
    Idempotent theo Idempotency-Key. Audit `file.uploaded` (không nội dung)."""
    files = FileServices(services)
    ticket = await run_in_threadpool(files.check_upload, caller, conversation_id)
    length = request.headers.get("content-length", "")
    if not length.isdigit():
        raise ApiError(411, "length_required", "Cần header Content-Length khi tải file lên.")
    if int(length) > ticket.max_bytes + MULTIPART_OVERHEAD_BYTES:
        raise too_large(ticket.max_bytes)
    try:
        form = await request.form(max_files=1, max_fields=4)
    except Exception:
        raise ApiError(422, "invalid_multipart", "Body phải là multipart/form-data có đúng một phần `file`.") from None
    try:
        upload = form.get("file")
        if not isinstance(upload, UploadFile):
            raise ApiError(422, "file_missing", "Thiếu phần `file` trong multipart/form-data.")
        content = await _read_limited(upload, ticket.max_bytes)
        row = await run_in_threadpool(files.upload, ticket, filename=upload.filename, content=content,
                                      idempotency_key=idempotency_key)
    finally:
        await form.close()
    return mappers.conversation_file_view(row)


@router.get(
    "/conversations/{conversation_id}/files",
    response_model=ConversationFilePage,
    responses=_READ_ERRORS,
    tags=["files"],
)
def list_conversation_files(conversation_id: OpaqueId, caller: Caller, services: Services) -> ConversationFilePage:
    """File chưa xóa của hội thoại (để đính kèm lại); quyền như đọc hội thoại."""
    rows = FileServices(services).list_files(caller, conversation_id)
    return ConversationFilePage(items=[mappers.conversation_file_view(row) for row in rows])


def _content_disposition(kind: str, name: str) -> str:
    ascii_name = "".join(char if 32 <= ord(char) < 127 and char not in '"\\' else "_" for char in name) or "file"
    return f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name, safe='')}"


@router.get(
    "/files/{file_id}/content",
    response_class=Response,
    responses={200: {"description": "Nội dung file (Content-Type = mime của file).",
                     "content": {"application/octet-stream": {}}}, **_READ_ERRORS, 410: _ERROR},
    tags=["files"],
)
def download_file(
    file_id: OpaqueId,
    caller: Caller,
    services: Services,
    disposition: Annotated[Literal["attachment", "inline"], Query()] = "attachment",
) -> Response:
    """Tải file về (`Content-Disposition: attachment`); ảnh được phép `inline` để hiện thumbnail, loại khác luôn là
    attachment. Quyền như đọc hội thoại; file đã xóa → 410 `file_deleted`."""
    row, content = FileServices(services).content(caller, file_id)
    kind = "inline" if disposition == "inline" and row["kind"] == "image" else "attachment"
    return Response(content=content, media_type=row["mime_type"], headers={
        "Content-Disposition": _content_disposition(kind, row["name"]),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
        "Content-Security-Policy": "default-src 'none'; sandbox",
    })


@router.get(
    "/files/{file_id}/preview",
    response_model=FilePreviewView,
    responses={**_READ_ERRORS, 410: _ERROR, 503: _ERROR},
    tags=["files"],
)
def preview_file(file_id: OpaqueId, caller: Caller, services: Services) -> FilePreviewView:
    """Xem trước file (Spec 140 §8b, CV-12): bảng (cột + dòng đầu), chữ/tài liệu (ký tự đầu); ảnh/HTML web tự hiện.
    Quyền như tải về; file đã xóa → 410 `file_deleted`."""
    return FilePreviewView.model_validate(FileServices(services).preview(caller, file_id))


@router.delete(
    "/files/{file_id}",
    response_model=ConversationFileView,
    responses=_MUTATION_ERRORS,
    tags=["files"],
)
def delete_file(file_id: OpaqueId, idempotency_key: IdempotencyKey, caller: Caller,
                services: Services) -> ConversationFileView:
    """Xóa mềm (người tải lên hoặc quản trị org có `admin.view`); gọi lại trả trạng thái hiện tại. Tin nhắn cũ hiện "file
    đã xóa", tải về trả 410, agent không còn thấy file. Audit `file.deleted`."""
    return mappers.conversation_file_view(FileServices(services).delete(caller, file_id))


# --- Runs / tasks ---


@router.post(
    "/runs/{run_id}/replies",
    response_model=ReplyReceipt,
    status_code=status.HTTP_202_ACCEPTED,
    responses=_MUTATION_ERRORS,
    tags=["runs"],
)
def post_run_reply(
    run_id: OpaqueId,
    body: RunReplyCommand,
    idempotency_key: IdempotencyKey,
    caller: Caller,
    services: Services,
) -> ReplyReceipt:
    """Reply đi thẳng vào wait đang mở, không xếp sau queue; approval vẫn dùng endpoint riêng.

    Reply được ghi bền ở đây; worker mới là nơi resume run (accepted ≠ run đã chạy tiếp). Spec 086: `choice_answers` thay
    `text` cho thẻ trắc nghiệm (server dựng chữ của tin trả lời); không khớp câu đã hỏi → 422 `invalid_choice_answer`.
    """
    try:
        receipt = services.reply_to_run(
            caller,
            run_id=run_id,
            wait_id=body.wait_id,
            wait_revision=body.wait_revision,
            text=body.text,
            idempotency_key=idempotency_key,
            judgment=body.judgment.model_dump(mode="json") if body.judgment is not None else None,
            attachment_refs=body.attachment_refs,
            choice_answers=([item.model_dump(mode="json") for item in body.choice_answers]
                            if body.choice_answers is not None else None),
        )
    except InvalidChoiceAnswer as exc:
        # Spec 086: câu trả lời không khớp câu đã hỏi (thiếu câu, chỉ số ngoài khoảng, hai lựa chọn ở câu chọn một…).
        raise ApiError(422, "invalid_choice_answer", str(exc)) from None
    return ReplyReceipt(
        run_id=receipt["run_id"],
        wait_id=receipt["wait_id"],
        wait_revision=receipt["wait_revision"],
        message_id=receipt["message_id"],
        correlation_id=receipt["correlation_id"],
    )


@router.post(
    "/runs/{run_id}/guidance",
    response_model=GuidanceReceipt,
    status_code=status.HTTP_202_ACCEPTED,
    responses=_MUTATION_ERRORS,
    tags=["runs"],
)
def post_run_guidance(
    run_id: OpaqueId,
    body: RunGuidanceCommand,
    idempotency_key: IdempotencyKey,
    caller: Caller,
    services: Services,
) -> GuidanceReceipt:
    """Điều hướng riêng một run đang chạy (Spec 055 §4): chỉ dẫn thành tin trong hội thoại và vào context của run ở lượt
    model kế tiếp (không ngắt lời gọi đang chạy; run đang chờ con nhận khi chạy tiếp). Chỉ requester của request chứa run
    (`request.reply`, bind run + version + chỉ dẫn); request không active/version khác/run đã kết thúc → 409.
    """
    receipt = services.guide_run(caller, run_id=run_id, text=body.text, expected_version=body.expected_version,
                                 idempotency_key=idempotency_key, source_message_id=body.source_message_id)
    return GuidanceReceipt(**receipt)


@router.post(
    "/runs/{run_id}/stop",
    response_model=RunView,
    responses=_MUTATION_ERRORS,
    tags=["runs"],
)
def stop_run(run_id: OpaqueId, idempotency_key: IdempotencyKey, caller: Caller, services: Services) -> RunView:
    """Dừng riêng một run (Spec 055 §4): run con kết thúc ở điểm an toàn kế tiếp với kết quả một phần `stopped_by_user`,
    run cha nhận như kết quả con và làm tiếp; run gốc như hủy request. Chỉ requester (`request.cancel`, bind run);
    request không active hoặc run đã kết thúc → 409; đã bấm Dừng → trả như cũ.
    """
    return mappers.run_view(services.stop_run(caller, run_id=run_id))


@router.get("/runs/{run_id}", response_model=RunView, responses=_READ_ERRORS, tags=["runs"])
def get_run(run_id: OpaqueId, caller: Caller, services: Services) -> RunView:
    return mappers.run_view(services.get_run(caller, run_id=run_id))


@router.get("/runs/{run_id}/debate", response_model=DebateView, responses=_READ_ERRORS, tags=["runs"])
def get_run_debate(run_id: OpaqueId, caller: Caller, services: Services) -> DebateView:
    """Tranh luận của run (Spec 019): vòng → participant → lập luận + citation, tổng hợp, phân xử.

    Quyền đọc như `GET /runs/{run_id}`; nội dung suy ra từ nguồn viewer không còn quyền đọc bị ẩn. 404 khi
    run không có tranh luận.
    """
    return DebateView.model_validate(DebateServices(services).get(caller, run_id))


@router.get("/runs/{run_id}/plan", response_model=PlanView, responses=_READ_ERRORS, tags=["runs"])
def get_run_plan(run_id: OpaqueId, caller: Caller, services: Services) -> PlanView:
    """Kế hoạch của run (Spec 042): bản đã duyệt kèm trạng thái từng bước, bản đang chờ duyệt, lịch sử quyết định.

    Quyền đọc như `GET /runs/{run_id}`; 404 khi run không có kế hoạch. Quyết định (duyệt / sửa rồi duyệt / yêu cầu lập
    lại / từ chối) đi qua `POST /approvals/{proposal_id}/decisions` như mọi phiếu duyệt.
    """
    return PlanView.model_validate(PlanServices(services).get(caller, run_id))


@router.get("/runs/{run_id}/sandbox-executions", response_model=SandboxExecutionsView, responses=_READ_ERRORS,
            tags=["runs"])
def list_run_sandbox_executions(run_id: OpaqueId, caller: Caller, services: Services) -> SandboxExecutionsView:
    """Các lần chạy code trong sandbox của run (Spec 024 §4): code, output, file đã gắn/sinh ra, thời lượng.

    Quyền đọc như `GET /runs/{run_id}`; code/output bị ẩn (`withheld`) khi viewer không còn `source.read` trên nguồn
    `sandbox:<call_id>` hoặc nguồn tạo ra file đầu vào. Run không có lần chạy nào → danh sách rỗng.
    """
    return SandboxExecutionsView.model_validate(SandboxServices(services).list_for_run(caller, run_id))


@router.get("/runs/{run_id}/activity", response_model=RunActivityView, responses=_READ_ERRORS, tags=["runs"])
def get_run_activity(run_id: OpaqueId, caller: Caller, services: Services) -> RunActivityView:
    """Dòng hoạt động của run và mọi run con (Spec 025): bước model (kèm tóm tắt suy nghĩ đã lưu), lời gọi tool (args
    rút gọn, không có kết quả), lần chạy code (dòng đầu), việc giao cho agent con.

    Quyền đọc như `GET /runs/{run_id}` (Q1/Q2: mọi người đọc được run thấy tóm tắt suy nghĩ và args rút gọn). Web dựng
    lại dòng hoạt động từ đây khi tải lại trang/mất kết nối; event SSE chỉ báo có thay đổi.
    """
    return RunActivityView.model_validate(RunActivityServices(services).list_for_run(caller, run_id))


@router.get("/tasks", response_model=TaskPage, responses=_READ_ERRORS, tags=["tasks"])
def list_tasks(
    caller: Caller, services: Services, cursor: PageCursor = None, limit: PageLimit = None
) -> TaskPage:
    """Chỉ trả task viewer được phép đọc; task bị deny không xuất hiện trong danh sách."""
    page = services.list_tasks(caller, cursor=cursor, limit=limit)
    return TaskPage(items=[mappers.task_view(row) for row in page.items], next_cursor=page.next_cursor)


@router.get("/tasks/{task_id}", response_model=TaskView, responses=_READ_ERRORS, tags=["tasks"])
def get_task(task_id: OpaqueId, caller: Caller, services: Services) -> TaskView:
    return mappers.task_view(services.get_task(caller, task_id=task_id))


def _task_receipt(receipt: dict[str, Any]) -> TaskResultReceipt:
    return TaskResultReceipt(task_id=receipt["task_id"], status=receipt["status"], outcome=receipt["outcome"],
                             version=receipt["version"], processing_status="accepted")


@router.post(
    "/tasks/{task_id}/result",
    response_model=TaskResultReceipt,
    status_code=status.HTTP_202_ACCEPTED,
    responses=_MUTATION_ERRORS,
    tags=["tasks"],
)
def submit_task_result(
    task_id: OpaqueId,
    body: SubmitTaskResultCommand,
    idempotency_key: IdempotencyKey,
    caller: Caller,
    services: Services,
) -> TaskResultReceipt:
    """Người nhận human task gửi kết quả (Spec 009 §3 bước 4): chỉ assignee, một lần mỗi task.

    Kết quả được ghi bền ở đây; worker mới đưa kết quả vào run đang chờ và resume run.
    """
    return _task_receipt(HumanTaskServices(services).submit_result(
        caller, task_id=task_id, outcome=body.outcome, summary=body.summary, refs=body.refs,
        idempotency_key=idempotency_key))


@router.post(
    "/tasks/{task_id}/cancel",
    response_model=TaskResultReceipt,
    status_code=status.HTTP_202_ACCEPTED,
    responses=_MUTATION_ERRORS,
    tags=["tasks"],
)
def cancel_task(
    task_id: OpaqueId,
    body: CancelTaskCommand,
    idempotency_key: IdempotencyKey,
    caller: Caller,
    services: Services,
) -> TaskResultReceipt:
    """Requester hủy human task (S4, không tự timeout); run đang chờ nhận `cannot_do`."""
    return _task_receipt(HumanTaskServices(services).cancel(
        caller, task_id=task_id, reason=body.reason, idempotency_key=idempotency_key))


# --- Members / Template (Spec 009 §2, §10) ---


@router.get("/members", response_model=MemberPage, responses=_READ_ERRORS, tags=["members"])
def list_members(
    caller: Caller,
    services: Services,
    kind: Annotated[Literal["user", "agent"] | None, Query()] = None,
    role: Annotated[str | None, Query(min_length=1)] = None,
    cursor: PageCursor = None,
    limit: PageLimit = None,
) -> MemberPage:
    """Danh bạ org; cấu hình agent chỉ có khi viewer có `agent.read`."""
    page = MemberServices(services).list(caller, kind=kind, role=role, cursor=cursor, limit=limit)
    return MemberPage(items=[MemberView.model_validate(row) for row in page.items], next_cursor=page.next_cursor)


@router.get("/members/{member_id}", response_model=MemberView, responses=_READ_ERRORS, tags=["members"])
def get_member(member_id: OpaqueId, caller: Caller, services: Services) -> MemberView:
    return MemberView.model_validate(MemberServices(services).get(caller, member_id))


_IDENTITY_ERRORS: dict[int | str, dict[str, Any]] = {**_MUTATION_ERRORS, 422: _ERROR}


@router.put("/members/{member_id}/google-identity", response_model=MemberView, responses=_IDENTITY_ERRORS,
            tags=["members"])
def set_member_google_identity(member_id: OpaqueId, body: SetGoogleIdentityCommand, idempotency_key: IdempotencyKey,
                               caller: Caller, services: Services) -> MemberView:
    """Spec 057 §2: gán email Google cho một người của org (`role.manage` trên org). Lần đăng nhập đầu bằng email đó lưu
    `sub` của Google; đổi email → bỏ `sub` cũ và thu hồi phiên Google đang mở. Email đang thuộc người khác → 409
    `google_email_taken`; agent/người không thuộc org → 404. Audit `identity.google_linked`."""
    return MemberView.model_validate(GoogleIdentityServices(services).link(caller, member_id, body.email))


@router.delete("/members/{member_id}/google-identity", response_model=MemberView, responses=_MUTATION_ERRORS,
               tags=["members"])
def delete_member_google_identity(member_id: OpaqueId, idempotency_key: IdempotencyKey, caller: Caller,
                                  services: Services) -> MemberView:
    """Spec 057 §2: gỡ liên kết Google của một người (`role.manage`); phiên Google đang mở của người đó bị thu hồi.
    Chưa liên kết → trả như cũ. Audit `identity.google_unlinked`."""
    return MemberView.model_validate(GoogleIdentityServices(services).unlink(caller, member_id))


@router.get("/templates/current", response_model=TemplateSummaryView, responses=_READ_ERRORS, tags=["templates"])
def get_current_template(caller: Caller, services: Services) -> TemplateSummaryView:
    """Tóm tắt Template version hiện hành của org viewer, lọc theo quyền."""
    return TemplateSummaryView.model_validate(MemberServices(services).template_summary(caller))


# --- Phòng (Spec 055 slice 4) ---


@router.get("/rooms", response_model=RoomPage, responses=_READ_ERRORS, tags=["rooms"])
def list_rooms(caller: Caller, services: Services) -> RoomPage:
    """Phòng của Template hiện hành mà viewer là thành viên (đang giữ một role của phòng), kèm thành viên và
    `conversation_id` nếu phòng đã được mở."""
    return RoomPage(items=[RoomView.model_validate(row) for row in RoomServices(services).list_rooms(caller)])


@router.post("/rooms/{room_id}/open", response_model=RoomView, responses=_MUTATION_ERRORS, tags=["rooms"])
def open_room(room_id: OpaqueId, idempotency_key: IdempotencyKey, caller: Caller, services: Services) -> RoomView:
    """Bảo đảm hội thoại của phòng tồn tại (tạo lười lần đầu, ID xác định theo org + phòng) và trả `conversation_id`.
    Không phải thành viên → 404 (có audit)."""
    return RoomView.model_validate(RoomServices(services).open(caller, room_id))


@router.post("/messages/{message_id}/share", response_model=MessageShareReceipt, responses=_MUTATION_ERRORS,
             tags=["rooms"])
def share_message(message_id: OpaqueId, idempotency_key: IdempotencyKey, caller: Caller, services: Services,
                  body: ShareMessageCommand | None = None) -> MessageShareReceipt:
    """Requester chia sẻ câu trả lời đang "xem riêng" với cả phòng (Q10.4); kiểm lại thành viên và quyền nguồn lúc chia
    sẻ. Người không phải requester → 403 `message_not_requester`. Có thành viên không đọc được nguồn: cần
    `acknowledge_disclosure = true` (thiếu → 409); họ đọc được chữ của câu trả lời, không kèm nguồn (issue #109, có audit)."""
    acknowledged = bool(body and body.acknowledge_disclosure)
    return MessageShareReceipt.model_validate(
        RoomServices(services).share(caller, message_id, acknowledge_disclosure=acknowledged))


# --- Approvals / effect ---


@router.get(
    "/approvals/{proposal_id}",
    response_model=ApprovalView,
    responses=_READ_ERRORS,
    tags=["approvals"],
)
def get_approval(proposal_id: OpaqueId, caller: Caller, services: Services) -> ApprovalView:
    """Trả canonical payload đầy đủ để người duyệt đọc đúng thứ sẽ được thực hiện."""
    return mappers.approval_view(services.get_approval(caller, proposal_id=proposal_id))


@router.post(
    "/approvals/{proposal_id}/decisions",
    response_model=DecisionReceipt,
    status_code=status.HTTP_202_ACCEPTED,
    responses=_MUTATION_ERRORS,
    tags=["approvals"],
)
def post_decision(
    proposal_id: OpaqueId,
    body: DecisionCommand,
    idempotency_key: IdempotencyKey,
    caller: Caller,
    services: Services,
) -> DecisionReceipt:
    """Ghi decision; effect do worker thực hiện sau nên accepted khác succeeded."""
    receipt = services.decide(
        caller,
        proposal_id=proposal_id,
        proposal_revision=body.proposal_revision,
        expected_version=body.expected_version,
        choice=body.choice.value,
        comment=body.comment,
        plan=body.plan.model_dump(mode="json") if body.plan is not None else None,
        edits=body.edits,
        always_allow=body.always_allow.model_dump() if body.always_allow is not None else None,
    )
    return DecisionReceipt(
        decision_id=receipt["decision_id"],
        proposal_id=receipt["proposal_id"],
        proposal_revision=receipt["proposal_revision"],
        choice=receipt["choice"],
        processing_status=receipt["processing_status"],
        status=receipt["status"],
    )


@router.get(
    "/approvals/{proposal_id}/effect",
    response_model=EffectView,
    responses=_READ_ERRORS,
    tags=["approvals"],
)
def get_effect(
    proposal_id: OpaqueId, revision: Annotated[Revision, Query()], caller: Caller, services: Services
) -> EffectView:
    """Trạng thái bền của effect đã duyệt; không cần quyền đọc notification của người nhận."""
    return mappers.effect_view(services.get_effect(caller, proposal_id=proposal_id, revision=revision))


# --- Notifications / stream ---


@router.get(
    "/notifications",
    response_model=NotificationPage,
    responses=_READ_ERRORS,
    tags=["notifications"],
)
def list_notifications(
    caller: Caller, services: Services, cursor: PageCursor = None, limit: PageLimit = None,
    unread: Annotated[bool, Query(description="Spec 096: chỉ thông báo chưa đọc")] = False,
) -> NotificationPage:
    """Recipient resolve từ identity, không nhận từ query. Thông báo có việc đi kèm mà việc đã đóng được đánh dấu đã đọc
    trước khi đọc (Spec 096 §1)."""
    page = paginate_authorized(services.list_notifications(caller, unread=unread), limit=limit,
        kind="notifications:unread" if unread else "notifications", cursor=cursor,
        key_of=lambda row: {"sequence": row["sequence"]})
    return NotificationPage(items=[mappers.notification_view(row) for row in page.items], next_cursor=page.next_cursor)


@router.get(
    "/notifications/unread-count",
    response_model=NotificationUnreadCount,
    responses=_READ_ERRORS,
    tags=["notifications"],
)
def count_unread_notifications(caller: Caller, services: Services) -> NotificationUnreadCount:
    """Số trên chuông (Spec 096 §2): cùng bước dọn và cùng lọc với danh sách `unread=true`."""
    return NotificationUnreadCount(unread=services.count_unread_notifications(caller))


@router.post(
    "/notifications/read-all",
    response_model=NotificationReadAllResult,
    responses=_MUTATION_ERRORS,
    tags=["notifications"],
)
def mark_all_notifications_read(
    idempotency_key: IdempotencyKey, caller: Caller, services: Services
) -> NotificationReadAllResult:
    """Đánh dấu đọc mọi thông báo chưa đọc của viewer trong một request (Spec 096 §2); đã đọc thì giữ read_at lần đầu."""
    return NotificationReadAllResult(marked=services.mark_all_notifications_read(caller))


@router.post(
    "/notifications/{notification_id}/read",
    response_model=NotificationView,
    responses=_MUTATION_ERRORS,
    tags=["notifications"],
)
def mark_notification_read(
    notification_id: OpaqueId, idempotency_key: IdempotencyKey, caller: Caller, services: Services
) -> NotificationView:
    """Idempotent: gọi lại giữ nguyên read_at lần đầu."""
    return mappers.notification_view(services.mark_notification_read(caller, notification_id=notification_id))


@router.get(
    "/stream",
    responses={
        200: {
            "description": "Fetch-based SSE; schema event ở contracts/events/.",
            "content": {"text/event-stream": {}},
        },
        **_READ_ERRORS,
        503: _ERROR,
    },
    tags=["stream"],
)
def open_stream(
    request: Request,
    caller: Caller,
    services: Services,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID", min_length=1)] = None,
) -> StreamingResponse:
    """Một SSE stream theo viewer; cursor reconnect gửi qua header.

    Cursor chỉ định vị trí trong stream, không cấp quyền: mọi event vẫn lọc theo quyền hiện
    hành của viewer ở cả replay lẫn live (Spec 004 §5).
    """
    return stream.open_stream(request, services, caller, last_event_id)


# --- Thiết lập model của org (Spec 033) ---


@router.get("/settings/model", response_model=ModelSettingsView, responses=_READ_ERRORS, tags=["settings"])
def get_model_settings(caller: Caller, services: Services) -> ModelSettingsView:
    """Thiết lập model của org; cần `agent.configure` trên mọi agent. 200/403 quyết định FE hiện mục "Cài đặt"."""
    return ModelSettingsView.model_validate(ModelSettingsServices(services).get(caller))


@router.get("/settings/model/revisions", response_model=ModelSettingsRevisionPage, responses=_READ_ERRORS,
            tags=["settings"])
def list_model_settings_revisions(caller: Caller, services: Services, cursor: PageCursor = None,
                                  limit: PageLimit = None) -> ModelSettingsRevisionPage:
    """Lịch sử thiết lập (mới nhất trước), cùng quyền với GET /settings/model. "Dùng lại" = PUT với giá trị cũ."""
    page = ModelSettingsServices(services).history(caller, cursor=cursor, limit=limit)
    return ModelSettingsRevisionPage(items=page.items, next_cursor=page.next_cursor)


@router.put("/settings/model", response_model=ModelSettingsView, responses=_MUTATION_ERRORS, tags=["settings"])
def update_model_settings(body: UpdateModelSettingsCommand, idempotency_key: IdempotencyKey, caller: Caller,
                          services: Services) -> ModelSettingsView:
    """Lưu revision mới + audit `org.model_settings.applied`; run mới pin giá trị hiệu lực, run đang chạy giữ nguyên."""
    return ModelSettingsView.model_validate(ModelSettingsServices(services).save(caller, body, idempotency_key))


# --- Thiết lập của tổ chức (Spec 177 §3) ---


@router.get("/settings/organization", response_model=OrgSettingsView, responses=_READ_ERRORS, tags=["settings"])
def get_org_settings(caller: Caller, services: Services) -> OrgSettingsView:
    """Múi giờ, giờ làm việc, ngày làm việc và hạn duyệt của tổ chức (giá trị hiệu lực, mặc định, trường đang theo mặc
    định); cùng quyền với thiết lập duyệt của tổ chức, từ space → 403."""
    return OrgSettingsView.model_validate(OrgSettingsServices(services).get(caller))


@router.put("/settings/organization", response_model=OrgSettingsView, responses={**_MUTATION_ERRORS, 422: _ERROR},
            tags=["settings"])
def update_org_settings(body: UpdateOrgSettingsCommand, idempotency_key: IdempotencyKey, caller: Caller,
                        services: Services) -> OrgSettingsView:
    """Trường không gửi = giữ, `null` = về mặc định; lệch `expected_version` → 409; giá trị sai → 422
    `invalid_org_setting`. Header `Idempotency-Key` theo quy ước mọi mutation; gửi lại cùng giá trị sau khi đã lưu → 409
    (version đã tăng). Audit `org_settings.updated`. Đề xuất ghi sau đó dùng hạn duyệt mới."""
    changes = {field: getattr(body, field) for field in body.model_fields_set if field != "expected_version"}
    return OrgSettingsView.model_validate(OrgSettingsServices(services).save(
        caller, expected_version=body.expected_version, changes=changes))


# --- Khóa API riêng của org (BYOK, Spec 121 §3) ---

ProviderPath = Annotated[Literal["openai", "anthropic"], Path()]
_KEY_ERRORS: dict[int | str, dict[str, Any]] = {**_MUTATION_ERRORS, 422: _ERROR, 429: _ERROR, 502: _ERROR, 503: _ERROR}


@router.get("/settings/provider-keys", response_model=ProviderKeysView, responses=_READ_ERRORS, tags=["settings"])
def list_provider_keys(caller: Caller, services: Services) -> ProviderKeysView:
    """Khóa của org gốc theo provider (chỉ 4 ký tự cuối); cần `connector.manage`, từ space → 403."""
    return ProviderKeysView.model_validate(ProviderKeyServices(services).listing(caller))


@router.put("/settings/provider-keys/{provider}", response_model=ProviderKeysView, responses=_KEY_ERRORS,
            tags=["settings"])
def save_provider_key(provider: ProviderPath, body: SaveProviderKeyCommand, idempotency_key: IdempotencyKey,
                      caller: Caller, services: Services) -> ProviderKeysView:
    """Kiểm khóa với provider (lời gọi miễn phí) rồi lưu mã hóa; thay khóa cũ. 422 `provider_key_invalid` khi provider
    từ chối, 502 `provider_key_unverified` khi không kiểm được (không lưu)."""
    return ProviderKeysView.model_validate(
        ProviderKeyServices(services).save(caller, provider, body.api_key, idempotency_key))


@router.delete("/settings/provider-keys/{provider}", response_model=ProviderKeysView, responses=_MUTATION_ERRORS,
               tags=["settings"])
def remove_provider_key(provider: ProviderPath, idempotency_key: IdempotencyKey, caller: Caller,
                        services: Services) -> ProviderKeysView:
    """Gỡ khóa riêng: lượt model sau (tối đa 60 giây) dùng lại khóa của platform, hoặc provider đó tắt nếu platform
    không có khóa."""
    return ProviderKeysView.model_validate(ProviderKeyServices(services).remove(caller, provider, idempotency_key))


# --- Usage và chi phí model (Spec 122 §5) ---

UsageMonth = Annotated[str | None, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]


@router.get("/settings/usage", response_model=UsageReportView, responses={**_READ_ERRORS, 422: _ERROR},
            tags=["settings"])
def get_usage_report(caller: Caller, services: Services, month: UsageMonth = None) -> UsageReportView:
    """Usage và chi phí của tháng `month` (YYYY-MM, mặc định tháng hiện tại, UTC) theo model, mục đích, space, ngày và
    run tốn nhất; trạng thái hạn mức tháng của tenant. Cần `admin.view`."""
    return UsageReportView.model_validate(UsageServices(services).report(caller, month))


# --- Trạng thái làm việc của agent (sơ đồ agent ở Workspace, apps/web/AGENT.md §9.12) ---


@router.get("/agent-activity", response_model=AgentActivityView, responses=_READ_ERRORS, tags=["agents"])
def get_agent_activity(caller: Caller, services: Services) -> AgentActivityView:
    """Agent đang có run hoạt động do chính viewer khởi tạo (kể cả run con), qua owner rule S2 `request.read`;
    không lộ việc của người khác. `working` = đang chạy/xếp hàng/chờ việc đã giao, `waiting` = chỉ còn chờ người."""
    return AgentActivityView.model_validate(AgentActivityServices(services).list(caller))


@router.get("/activity", response_model=ActivityView, responses=_READ_ERRORS, tags=["agents"])
def get_activity(caller: Caller, services: Services, agent_id: OpaqueId | None = None, cursor: PageCursor = None,
                 limit: PageLimit = None) -> ActivityView:
    """Spec 166: việc chính viewer gửi đang làm, routine đang bật của viewer theo lần chạy tới, việc đã xong trong 7 ngày
    (`cursor`/`limit` chỉ cho Đã xong). `agent_id` lọc theo agent. Owner rule S2 `request.read` + `routine.read`."""
    return ActivityServices(services).list(caller, agent_id=agent_id, cursor=cursor, limit=limit)


# --- Agent ghim của người dùng (Spec 040) ---


@router.get("/agent-pins", response_model=AgentPinsView, responses=_READ_ERRORS, tags=["agents"])
def get_agent_pins(caller: Caller, services: Services) -> AgentPinsView:
    """Agent đã ghim của chính viewer (owner rule S2 `preference.read`); agent không còn `agent.execute` bị bỏ khỏi
    danh sách và xóa khỏi DB khi đọc."""
    return AgentPinsView.model_validate(AgentPinServices(services).get(caller))


@router.put("/agent-pins", response_model=AgentPinsView, responses=_MUTATION_ERRORS, tags=["agents"])
def update_agent_pins(body: UpdateAgentPinsCommand, idempotency_key: IdempotencyKey, caller: Caller,
                      services: Services) -> AgentPinsView:
    """Lưu đè danh sách ghim (tối đa 5, không trùng); mỗi agent phải qua `agent.execute` (thiếu một → 403, không lưu).
    Lưu đè vốn idempotent: gửi lại cùng danh sách cho cùng kết quả."""
    return AgentPinsView.model_validate(AgentPinServices(services).save(caller, body.agent_ids))


# --- Agent ẩn khỏi thanh bên (Spec 140 §6, AG-4) ---


@router.get("/hidden-agents", response_model=HiddenAgentsView, responses=_READ_ERRORS, tags=["agents"])
def get_hidden_agents(caller: Caller, services: Services) -> HiddenAgentsView:
    """Agent chính viewer đã ẩn khỏi thanh bên (owner rule S2 `preference.read`), theo thứ tự ẩn."""
    return HiddenAgentsView.model_validate(AgentSidebarHiddenServices(services).get(caller))


@router.put("/hidden-agents", response_model=HiddenAgentsView, responses=_MUTATION_ERRORS, tags=["agents"])
def update_hidden_agents(body: UpdateHiddenAgentsCommand, idempotency_key: IdempotencyKey, caller: Caller,
                         services: Services) -> HiddenAgentsView:
    """Lưu đè danh sách agent ẩn (tối đa 100, không trùng; owner rule S2 `preference.write`). Chỉ đổi thanh bên của
    chính mình, không đổi quyền. Lưu đè vốn idempotent: gửi lại cùng danh sách cho cùng kết quả."""
    return HiddenAgentsView.model_validate(AgentSidebarHiddenServices(services).save(caller, body.agent_ids))


@router.get("/me/access", response_model=AccessView, responses=_READ_ERRORS, tags=["preferences"])
def get_my_access(caller: Caller, services: Services) -> AccessView:
    """Mục nào của app viewer dùng được (Spec 140 PR 8b), thay các lần gọi thử 403 khi mở app. Mỗi cờ chạy đúng kiểm quyền
    (có audit) của route tương ứng; cờ chỉ để ẩn/hiện, route vẫn tự kiểm quyền."""
    return AccessView.model_validate(AccessServices(services).get(caller))


# --- Thông báo ngoài app: agent tắt thông báo, hiện diện, thiết bị web push (Spec 168) ---


@router.get("/muted-agents", response_model=MutedAgentsView, responses=_READ_ERRORS, tags=["notifications"])
def get_muted_agents(caller: Caller, services: Services) -> MutedAgentsView:
    """Agent chính viewer đã tắt thông báo ngoài app (owner rule S2 `preference.read`), theo thứ tự tắt."""
    return MutedAgentsView.model_validate(NotificationChannelServices(services).muted_agents(caller))


@router.put("/muted-agents", response_model=MutedAgentsView, responses=_MUTATION_ERRORS, tags=["notifications"])
def update_muted_agents(body: UpdateMutedAgentsCommand, idempotency_key: IdempotencyKey, caller: Caller,
                        services: Services) -> MutedAgentsView:
    """Lưu đè danh sách agent tắt thông báo ngoài app (tối đa 200, không trùng; owner rule S2 `preference.write`): không
    push, không email từ các agent này; chuông trong app vẫn có. Lưu đè vốn idempotent."""
    return MutedAgentsView.model_validate(NotificationChannelServices(services).save_muted_agents(caller, body.agent_ids))


@router.put("/presence", status_code=status.HTTP_204_NO_CONTENT, responses=_MUTATION_ERRORS, tags=["notifications"])
def put_presence(body: PresenceCommand, idempotency_key: IdempotencyKey, caller: Caller,
                 services: Services) -> Response:
    """Heartbeat của một thiết bị (tab hiện và đang focus: mỗi 60 giây; ẩn/đóng: `active: false`). Dùng để không push
    ngay khi người dùng đang ở cAI (Spec 168 §2–§3); không hiện cho ai. Owner rule S2 `preference.write`."""
    NotificationChannelServices(services).presence(caller, device_id=body.device_id, active=body.active)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/push/config", response_model=PushConfigView, responses=_READ_ERRORS, tags=["notifications"])
def get_push_config(caller: Caller, services: Services) -> PushConfigView:
    """Web push có bật không và khóa công khai VAPID cho `PushManager.subscribe` (owner rule S2 `preference.read`)."""
    return PushConfigView.model_validate(NotificationChannelServices(services).push_config(caller))


@router.get("/push/subscriptions", response_model=PushDeviceList, responses=_READ_ERRORS, tags=["notifications"])
def list_push_subscriptions(caller: Caller, services: Services) -> PushDeviceList:
    """Thiết bị nhận web push của chính viewer, mới nhất trước; không trả endpoint hay khóa của thiết bị."""
    return PushDeviceList(items=[PushDeviceView.model_validate(row)
                                 for row in NotificationChannelServices(services).push_devices(caller)])


@router.post("/push/subscriptions", response_model=PushDeviceView, status_code=status.HTTP_201_CREATED,
             responses={**_MUTATION_ERRORS, 422: _ERROR}, tags=["notifications"])
def create_push_subscription(body: SubscribePushCommand, idempotency_key: IdempotencyKey, caller: Caller,
                             services: Services) -> PushDeviceView:
    """Đăng ký thiết bị này nhận web push (trùng endpoint = cập nhật). Endpoint phải https và thuộc dịch vụ push trong
    `CAI_PUSH_ALLOWED_HOSTS` (422 `push_endpoint_invalid`); push chưa bật → 409 `push_disabled`. Tối đa 10 thiết bị mỗi
    người (thiết bị cũ nhất bị thay). Audit `push.subscribed`."""
    return PushDeviceView.model_validate(NotificationChannelServices(services).subscribe(
        caller, endpoint=body.endpoint, p256dh=body.keys.p256dh, auth=body.keys.auth, label=body.label))


@router.delete("/push/subscriptions/{subscription_id}", status_code=status.HTTP_204_NO_CONTENT,
               responses=_MUTATION_ERRORS, tags=["notifications"])
def delete_push_subscription(subscription_id: OpaqueId, idempotency_key: IdempotencyKey, caller: Caller,
                             services: Services) -> Response:
    """Hủy đăng ký một thiết bị của chính viewer (không phải của mình hoặc không có → 404). Audit `push.unsubscribed`."""
    NotificationChannelServices(services).unsubscribe(caller, subscription_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Preference của người dùng (Spec 054 §1) ---


@router.get("/me/preferences", response_model=UserPreferencesView, responses=_READ_ERRORS, tags=["preferences"])
def get_user_preferences(caller: Caller, services: Services) -> UserPreferencesView:
    """Chế độ duyệt của chính viewer (owner rule S2 `preference.read`); chưa chọn = `auto`. `effective_approval_mode`
    là chế độ request mới sẽ pin (`plan_first` khi admin org tắt `auto`)."""
    return UserPreferencesView.model_validate(UserPreferenceServices(services).get(caller))


@router.put("/me/preferences", response_model=UserPreferencesView, responses=_MUTATION_ERRORS, tags=["preferences"])
def update_user_preferences(body: UpdateUserPreferencesCommand, idempotency_key: IdempotencyKey, caller: Caller,
                            services: Services) -> UserPreferencesView:
    """Đặt preference của chính mình (`preference.write`): chế độ duyệt, lúc rảnh/bận, ngôn ngữ, thông báo (Spec 140 §5),
    múi giờ (Spec 140 §8c);
    lệch `expected_version` → 409; audit `preference.updated`. Chế độ duyệt áp cho request kế tiếp."""
    return UserPreferencesView.model_validate(UserPreferenceServices(services).save(
        caller, approval_mode=body.approval_mode, expected_version=body.expected_version,
        idempotency_key=idempotency_key, calendar_freebusy_shared=body.calendar_freebusy_shared, locale=body.locale,
        timezone=body.timezone, notification_preferences=None if body.notification_preferences is None
        else body.notification_preferences.model_dump()))


# --- Góp ý trong app (Spec 140 §7) ---


@router.post("/feedback", response_model=FeedbackReceipt, status_code=status.HTTP_201_CREATED,
             responses={**_MUTATION_ERRORS, 429: _ERROR}, tags=["preferences"])
def submit_feedback(body: SubmitFeedbackCommand, idempotency_key: IdempotencyKey, request: Request, caller: Caller,
                    services: Services) -> FeedbackReceipt:
    """Gửi góp ý cho admin (owner rule S2 `feedback.submit`): loại, nội dung, trang và phiên bản web; server ghi user agent
    rút gọn. Tối đa 20 góp ý mỗi người mỗi ngày (429 `feedback_rate_limited`). Audit `feedback.submitted`."""
    return FeedbackReceipt.model_validate(FeedbackServices(services).submit(
        caller, category=body.category, message=body.message, page_path=body.page_path, app_version=body.app_version,
        user_agent=request.headers.get("user-agent"), idempotency_key=idempotency_key))


# --- Agent configuration (Spec 007) ---


@router.get("/agents", response_model=AgentPage, responses=_READ_ERRORS, tags=["agents"])
def list_agents(caller: Caller, services: Services, cursor: PageCursor = None, limit: PageLimit = None) -> AgentPage:
    page = AgentConfigurationServices(services).list(caller, cursor=cursor, limit=limit)
    return AgentPage(items=page.items, next_cursor=page.next_cursor)


@router.get("/agents/creation-options", response_model=AgentCreationOptions, responses=_READ_ERRORS, tags=["agents"])
def get_agent_creation_options(caller: Caller, services: Services) -> AgentCreationOptions:
    """Lựa chọn tạo agent (Spec 014): cần `agent.create` trên org; chỉ gồm thứ người gọi được gắn.

    200/403 của route này quyết định FE có hiện nút "Tạo agent" hay không.
    """
    return AgentCreationOptions.model_validate(AgentLifecycleServices(services).options(caller))


@router.post(
    "/agents",
    response_model=AgentLifecycleReceipt,
    status_code=status.HTTP_201_CREATED,
    responses=_MUTATION_ERRORS,
    tags=["agents"],
)
def create_agent(body: CreateAgentCommand, idempotency_key: IdempotencyKey, caller: Caller,
                 services: Services) -> AgentLifecycleReceipt:
    """Tạo agent mới → Template version mới + audit `agent.created` (Spec 014 §2)."""
    return AgentLifecycleReceipt.model_validate(AgentLifecycleServices(services).create(caller, body, idempotency_key))


@router.post(
    "/agents/{agent_id}/status",
    response_model=AgentLifecycleReceipt,
    responses=_MUTATION_ERRORS,
    tags=["agents"],
)
def set_agent_status(agent_id: OpaqueId, body: SetAgentStatusCommand, idempotency_key: IdempotencyKey,
                     caller: Caller, services: Services) -> AgentLifecycleReceipt:
    """Tắt/bật agent (cần `agent.configure`) → Template version mới + audit `agent.disabled`/`agent.enabled`."""
    return AgentLifecycleReceipt.model_validate(
        AgentLifecycleServices(services).set_status(caller, agent_id, body, idempotency_key))


@router.get(
    "/agents/{agent_id}/configuration",
    response_model=AgentConfigurationView,
    responses=_READ_ERRORS,
    tags=["agents"],
)
def get_agent_configuration(agent_id: OpaqueId, caller: Caller, services: Services) -> AgentConfigurationView:
    return AgentConfigurationView.model_validate(AgentConfigurationServices(services).get(caller, agent_id))


@router.post(
    "/agents/{agent_id}/configuration-revisions",
    response_model=AgentConfigurationRevisionView,
    status_code=status.HTTP_201_CREATED,
    responses=_MUTATION_ERRORS,
    tags=["agents"],
)
def create_configuration_revision(
    agent_id: OpaqueId,
    body: CreateConfigurationRevisionCommand,
    idempotency_key: IdempotencyKey,
    caller: Caller,
    services: Services,
) -> AgentConfigurationRevisionView:
    return AgentConfigurationRevisionView.model_validate(
        AgentConfigurationServices(services).save(caller, agent_id, body, idempotency_key))


@router.post(
    "/agents/{agent_id}/configuration-revisions/{revision}/apply",
    response_model=ConfigurationApplyReceipt,
    status_code=status.HTTP_202_ACCEPTED,
    responses=_MUTATION_ERRORS,
    tags=["agents"],
)
def apply_configuration_revision(
    agent_id: OpaqueId,
    revision: Revision,
    body: ApplyConfigurationCommand,
    idempotency_key: IdempotencyKey,
    caller: Caller,
    services: Services,
) -> ConfigurationApplyReceipt:
    # Compatibility endpoint: save đã apply atomically; không rollback revision cũ.
    current = AgentConfigurationServices(services).get(caller, agent_id)
    if revision != current["version"] or body.expected_version != current["version"]:
        raise Conflict("Revision không còn là cấu hình hiện hành.")
    return ConfigurationApplyReceipt(agent_id=agent_id, revision=revision,
        processing_status="applied", correlation_id=uuid4().hex)


# --- Memory bền của agent (F16): cần `memory.read`/`memory.write` trên agent; trong run agent
# dùng tool `memory` với grant sinh từ binding, đây là đường xem/sửa của con người ---


@router.get("/agents/{agent_id}/memory", response_model=MemoryPage, responses=_READ_ERRORS, tags=["agents"])
def list_agent_memory(agent_id: OpaqueId, caller: Caller, services: Services) -> MemoryPage:
    """Kho `/memories` của agent: path, revision, kích thước từng file; không kèm nội dung."""
    return MemoryPage.model_validate(MemoryServices(services).list(caller, agent_id))


@router.get("/agents/{agent_id}/memory/content", response_model=MemoryFileContent,
            responses=_READ_ERRORS, tags=["agents"])
def get_agent_memory_content(agent_id: OpaqueId, caller: Caller, services: Services,
                             path: Annotated[str, Query(min_length=1)]) -> MemoryFileContent:
    """Nội dung một file memory theo `path` (chuẩn hóa `/memories/…`)."""
    return MemoryFileContent.model_validate(MemoryServices(services).content(caller, agent_id, path))


@router.put("/agents/{agent_id}/memory/content", response_model=MemoryFileContent,
            responses=_MUTATION_ERRORS, tags=["agents"])
def write_agent_memory_content(agent_id: OpaqueId, body: MemoryWriteCommand, idempotency_key: IdempotencyKey,
                               caller: Caller, services: Services) -> MemoryFileContent:
    """Ghi đè nguyên một file memory (tương đương lệnh `create` của tool); lịch sử giữ trong
    `memory_file_revisions`."""
    return MemoryFileContent.model_validate(
        MemoryServices(services).write(caller, agent_id, body.path, body.content))


@router.delete("/agents/{agent_id}/memory/content", response_model=MemoryDeletedReceipt,
               responses=_MUTATION_ERRORS, tags=["agents"])
def delete_agent_memory_content(agent_id: OpaqueId, idempotency_key: IdempotencyKey, caller: Caller,
                                services: Services, path: Annotated[str, Query(min_length=1)]) -> MemoryDeletedReceipt:
    """Xóa một file memory (path là thư mục ảo thì xóa cả nhánh); trả danh sách path đã xóa."""
    return MemoryDeletedReceipt.model_validate(MemoryServices(services).delete(caller, agent_id, path))


# --- Routines (Spec 007) ---


@router.get("/routines", response_model=RoutinePage, responses=_READ_ERRORS, tags=["routines"])
def list_routines(caller: Caller, services: Services, cursor: PageCursor = None, limit: PageLimit = None) -> RoutinePage:
    return RoutineServices(services).list(caller, cursor=cursor, limit=limit)


@router.get(
    "/routines/{routine_id}",
    response_model=RoutineView,
    responses=_READ_ERRORS,
    tags=["routines"],
)
def get_routine(routine_id: OpaqueId, caller: Caller, services: Services) -> RoutineView:
    return RoutineServices(services).get(caller, routine_id)


@router.post(
    "/routines",
    response_model=RoutineView,
    status_code=status.HTTP_201_CREATED,
    responses=_MUTATION_ERRORS,
    tags=["routines"],
)
def create_routine(body: CreateRoutineCommand, idempotency_key: IdempotencyKey, caller: Caller, services: Services) -> RoutineView:
    return RoutineServices(services).create(caller, body, idempotency_key)


@router.patch(
    "/routines/{routine_id}",
    response_model=RoutineView,
    responses=_MUTATION_ERRORS,
    tags=["routines"],
)
def update_routine(
    routine_id: OpaqueId, body: UpdateRoutineCommand, idempotency_key: IdempotencyKey,
    caller: Caller, services: Services,
) -> RoutineView:
    return RoutineServices(services).update(caller, routine_id, body, idempotency_key)


@router.post(
    "/routines/{routine_id}/trigger",
    response_model=RoutineTriggerReceipt,
    status_code=status.HTTP_202_ACCEPTED,
    responses=_MUTATION_ERRORS,
    tags=["routines"],
)
def trigger_routine(routine_id: OpaqueId, idempotency_key: IdempotencyKey, caller: Caller, services: Services) -> RoutineTriggerReceipt:
    return RoutineServices(services).trigger(caller, routine_id, idempotency_key)


@router.post(
    "/routines/{routine_id}/webhook",
    response_model=RoutineWebhookSecret,
    status_code=status.HTTP_201_CREATED,
    responses=_MUTATION_ERRORS,
    tags=["routines"],
)
def create_routine_webhook(routine_id: OpaqueId, caller: Caller, services: Services) -> RoutineWebhookSecret:
    """Spec 165 §3: bật webhook hoặc đổi khóa. Khóa chỉ có trong response này (không lưu thô), nên không nhận
    Idempotency-Key: gọi lại là đổi khóa lần nữa."""
    return RoutineServices(services).create_webhook(caller, routine_id)


@router.delete(
    "/routines/{routine_id}/webhook",
    response_model=RoutineView,
    responses=_MUTATION_ERRORS,
    tags=["routines"],
)
def delete_routine_webhook(routine_id: OpaqueId, caller: Caller, services: Services) -> RoutineView:
    """Spec 165 §3: tắt webhook (xóa khóa); lặp lại không đổi gì."""
    return RoutineServices(services).delete_webhook(caller, routine_id)


async def _denied_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, Denied)
    return await api_error_handler(request, forbidden(exc.reason_code))


async def _approval_required_handler(request: Request, _: Exception) -> JSONResponse:
    # Policy cho phép nhưng approval rule bắt duyệt, mà route này chưa có luồng duyệt: fail closed.
    return await api_error_handler(request, ApiError(
        403, "approval_required", "Hành động cần con người phê duyệt; chưa có luồng duyệt cho hành động này."))


async def _not_found_handler(request: Request, _: Exception) -> JSONResponse:
    return await api_error_handler(request, not_found())


async def _conflict_handler(request: Request, exc: Exception) -> JSONResponse:
    return await api_error_handler(request, conflict(str(exc)))


async def _rate_limited_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RateLimited)
    return await api_error_handler(request, rate_limited(exc.code, exc.retry_after))


async def _invalid_cursor_handler(request: Request, _: Exception) -> JSONResponse:
    return await api_error_handler(request, invalid_cursor())


async def _invalid_limit_handler(request: Request, exc: Exception) -> JSONResponse:
    return await api_error_handler(request, ApiError(422, "invalid_limit", str(exc)))


async def _policy_not_found_handler(request: Request, exc: Exception) -> JSONResponse:
    message = str(exc) if isinstance(exc, TemplateNotConfigured) else "Org chưa có Template hiện hành."
    return await api_error_handler(request, template_not_configured(message))


async def _managed_by_parent_handler(request: Request, exc: Exception) -> JSONResponse:
    # Spec 087 §5: org con không sửa định nghĩa Template; định nghĩa thuộc org cha.
    return await api_error_handler(request, ApiError(409, "template_managed_by_parent", str(exc)))


async def _configuration_handler(request: Request, exc: Exception) -> JSONResponse:
    return await api_error_handler(request, unavailable(str(exc)))


def install(app: FastAPI) -> None:
    """Gắn router /api/v1 cùng handler lỗi chung."""
    app.include_router(router)
    app.add_exception_handler(NotImplementedRoute, _not_implemented_handler)
    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(Denied, _denied_handler)
    app.add_exception_handler(ApprovalRequired, _approval_required_handler)
    app.add_exception_handler(NotFound, _not_found_handler)
    app.add_exception_handler(Conflict, _conflict_handler)
    app.add_exception_handler(RateLimited, _rate_limited_handler)
    app.add_exception_handler(InvalidCursor, _invalid_cursor_handler)
    app.add_exception_handler(InvalidLimit, _invalid_limit_handler)
    app.add_exception_handler(ConfigurationError, _configuration_handler)
    app.add_exception_handler(PolicyNotFound, _policy_not_found_handler)
    app.add_exception_handler(TemplateManagedByParent, _managed_by_parent_handler)

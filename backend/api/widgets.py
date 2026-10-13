"""Route soạn widget workspace `/api/v1/widgets` (bản thử Intelligent UI, nhánh feat/intelligent-workspace).

Quyền: đọc tin kết quả qua `PlatformServices.list_messages` của người gọi (conversation.read + source.read, có audit);
không có quyền thì 403 như đọc lịch sử hội thoại của người khác.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from api.deps import get_services
from api.dev_identity import verified_user_id
from api.schemas.common import ErrorBody
from task_services.widgets import WidgetComposer

router = APIRouter(prefix="/api/v1/widgets", tags=["widgets"], generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 404, 409, 422, 502, 503)}


class ComposeWidgetCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation_id: str = Field(min_length=1, max_length=200)
    message_id: str = Field(min_length=1, max_length=300)
    prompt: str = Field(min_length=1, max_length=1000)


class WidgetUsageView(BaseModel):
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int


class ComposedWidgetView(BaseModel):
    title: str
    # Thẻ HTML do model viết; web render trong iframe sandbox (HtmlCard.tsx), không chèn thẳng vào trang.
    html: str
    model: str
    usage: WidgetUsageView


@router.post("/compose", response_model=ComposedWidgetView, responses=ERRORS)
def compose_widget(body: ComposeWidgetCommand, caller: Caller, services: Services) -> ComposedWidgetView:
    """Chuyển kết quả cuối của agent (đọc theo quyền người gọi) thành thẻ HTML bằng một lượt model, không gọi tool."""
    result = WidgetComposer(services).compose(
        caller, conversation_id=body.conversation_id, message_id=body.message_id, prompt=body.prompt)
    return ComposedWidgetView.model_validate(result)

"""Route cấu hình Template `/api/v1/admin/template-config` và quản trị thành viên `/api/v1/admin/members` (Spec 061).

Cả hai cần `role.manage` trên org của caller (đọc cấu hình cũng vậy vì nội dung gồm instructions của agent); mỗi lần ghi
tạo Template version mới (bất biến) rồi mới trả receipt, có audit. Chỉ chạy ở `local`/`test`/`demo`; `production` → 403
`demo_configuration_only`.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Path, Query

from api.deps import get_services
from api.dev_identity import verified_user_id
from api.schemas.common import ErrorBody
from api.schemas.template_config import (
    CreateMemberCommand,
    DeleteAgentReceipt,
    MemberWriteReceipt,
    SaveTemplateConfigCommand,
    SkillFileView,
    TemplateConfigReceipt,
    TemplateConfigView,
    UpdateMemberCommand,
)
from task_services.member_admin import MemberAdminServices
from task_services.template_config import TemplateConfigServices

config_router = APIRouter(prefix="/api/v1/admin/template-config", tags=["admin"],
                          generate_unique_id_function=lambda route: route.name)
members_router = APIRouter(prefix="/api/v1/admin/members", tags=["admin"],
                           generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1)]
# Cùng ràng buộc slug với `template.model.Slug`.
MemberId = Annotated[str, Path(min_length=1, max_length=63, pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]
ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 404, 409, 422, 503)}
TemplateIdQuery = Annotated[str | None, Query(min_length=1, max_length=100)]


@config_router.get("", response_model=TemplateConfigView, responses=ERRORS)
def get_template_config(caller: Caller, services: Services,
                        version: Annotated[int | None, Query(ge=1)] = None,
                        template_id: TemplateIdQuery = None) -> TemplateConfigView:
    """Nội dung Template hiện hành (agents, skills, corpora, ...) + lựa chọn cho dropdown; cần `role.manage`.
    `version`: nội dung một version cũ để nạp vào màn sửa (chỉ đọc; lưu lại mới tạo version mới). `template_id`: Template
    org gốc sở hữu mà không dùng (bộ chọn Template, Spec 087 §5); `version` khi đó là version định nghĩa."""
    return TemplateConfigView.model_validate(TemplateConfigServices(services).view(caller, version, template_id))


@config_router.get("/skill-file", response_model=SkillFileView, responses=ERRORS)
def get_template_skill_file(caller: Caller, services: Services,
                            skill_id: Annotated[str, Query(min_length=1, max_length=63, pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")],
                            path: Annotated[str, Query(min_length=1, max_length=300)],
                            version: Annotated[int | None, Query(ge=1)] = None,
                            template_id: TemplateIdQuery = None) -> SkillFileView:
    """Spec 063 §3: nội dung một file trong thư mục skill (text; `scripts/`, `assets/` đọc từ kho blob) để xem ở màn
    Template; cần `role.manage` như đọc cấu hình."""
    return SkillFileView.model_validate(
        TemplateConfigServices(services).skill_file(caller, skill_id, path, version, template_id))


@config_router.put("", response_model=TemplateConfigReceipt, responses=ERRORS)
def save_template_config(body: SaveTemplateConfigCommand, idempotency_key: IdempotencyKey, caller: Caller,
                         services: Services) -> TemplateConfigReceipt:
    """Thay các mục gửi lên: validate, ghi Template version mới, audit `template_config.saved`."""
    return TemplateConfigReceipt.model_validate(TemplateConfigServices(services).save(caller, body, idempotency_key))


@config_router.delete("/agents/{agent_id}", response_model=DeleteAgentReceipt, responses=ERRORS)
def delete_template_agent(agent_id: MemberId, expected_template_version: Annotated[int, Query(ge=1)],
                          idempotency_key: IdempotencyKey, caller: Caller, services: Services) -> DeleteAgentReceipt:
    """Xóa hẳn agent đã tắt và không còn tham chiếu: Template version mới, audit `agent.deleted`."""
    return DeleteAgentReceipt.model_validate(
        TemplateConfigServices(services).delete_agent(caller, agent_id, expected_template_version, idempotency_key))


@members_router.post("", response_model=MemberWriteReceipt, responses=ERRORS)
def create_member(body: CreateMemberCommand, idempotency_key: IdempotencyKey, caller: Caller,
                  services: Services) -> MemberWriteReceipt:
    """Thêm người: Template version mới, audit `member.created`."""
    return MemberWriteReceipt.model_validate(MemberAdminServices(services).create(caller, body, idempotency_key))


@members_router.put("/{member_id}", response_model=MemberWriteReceipt, responses=ERRORS)
def update_member(member_id: MemberId, body: UpdateMemberCommand, idempotency_key: IdempotencyKey, caller: Caller,
                  services: Services) -> MemberWriteReceipt:
    """Sửa người (tên, role, tuyến báo cáo, khả dụng) hoặc agent (agent cha, người giám sát): audit `member.updated`."""
    return MemberWriteReceipt.model_validate(
        MemberAdminServices(services).update(caller, member_id, body, idempotency_key))


@members_router.delete("/{member_id}", response_model=MemberWriteReceipt, responses=ERRORS)
def delete_member(member_id: MemberId, expected_template_version: Annotated[int, Query(ge=1)],
                  idempotency_key: IdempotencyKey, caller: Caller, services: Services) -> MemberWriteReceipt:
    """Gỡ người khỏi org (principal `disabled`): audit `member.deleted`; chặn khi còn ràng buộc."""
    return MemberWriteReceipt.model_validate(
        MemberAdminServices(services).delete(caller, member_id, expected_template_version, idempotency_key))

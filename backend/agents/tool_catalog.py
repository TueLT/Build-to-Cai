"""Định nghĩa tool chuẩn (canonical) của platform (ADR 011; dựa trên 9253e5c).

`ToolDefinition` là hình dạng duy nhất mà policy, snapshot, audit và UI dùng để nhìn một tool.
Tool built-in khai ở đây; tool connector (Spec 012, MCP M1) dựng cùng hình dạng từ binding +
manifest trong nội dung Template version (pin theo digest) qua `connector_tool_definition`, không có
catalog DB theo org.

Định nghĩa chỉ mô tả capability; không cấp quyền. Grant của agent vẫn sinh từ binding
(`template.policy`); `required_actions` phải khớp đúng grant đó để gateway sau này kiểm được.
Credential không nằm ở đây: connector nhận `env:NAME` trong tham số binding (`template.connectors`).
"""

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from governance.auth.actions import ACTION_REGISTRY, Action, ResourceType
from harness.runtime.types import ComputerQuery, FilesListQuery, FilesReadQuery, FilesSaveQuery, KnowledgeReadQuery, ArtifactRenderQuery, \
    KnowledgeSearchQuery, MeetingQuery, MetricQuery, NotifyQuery, PlanContent, RoutineCreateArgs, RoutineDeleteArgs, \
    RoutineListQuery, RoutineUpdateArgs, SandboxQuery, TemplateChangeQuery, TemplateReadArgs, TemplateUpdateArgs, \
    TicketCommentArgs, TicketCreateArgs, TicketListArgs, TicketReadArgs, TicketStatusArgs, TraceReadArgs, \
    AdminOverviewArgs, ApprovalListArgs, AuditSearchArgs, ConnectorStatusArgs, RunListArgs
from memory.model import memory_tool_parameters


class ToolRiskTier(StrEnum):
    """Mức rủi ro do connector type khai; Template chỉ được siết thêm (ADR 011). Không phải quyền."""

    R = "R"    # đọc dữ liệu nội bộ
    RX = "RX"  # đọc từ bên ngoài: nội dung là untrusted input
    W = "W"    # ghi nội bộ
    X = "X"    # ghi ra ngoài org: chỉ qua effect sau khi con người duyệt


class ToolActionRequirement(BaseModel):
    """Action dữ liệu mà kết quả tool phải còn quyền khi vào context (addendum P-A2).

    `resource_id=None`: resource xác định lúc gọi từ binding/đối số (ví dụ corpus được chọn),
    không khai cứng trong định nghĩa.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    action: Action
    resource_type: ResourceType
    resource_id: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _resource_type_of_action(self) -> "ToolActionRequirement":
        expected = ACTION_REGISTRY[self.action].resource_type
        if self.resource_type is not expected:
            raise ValueError(f"{self.action.value} dùng resource_type {expected.value}")
        return self


class ToolDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    tool_id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,62}$")
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    # JSON Schema kiểu object mô tả đối số model được phép truyền cho tool.
    parameters: dict[str, Any]
    risk_tier: ToolRiskTier
    required_actions: tuple[ToolActionRequirement, ...] = ()

    @model_validator(mode="after")
    def _parameters_is_object_schema(self) -> "ToolDefinition":
        if self.parameters.get("type") != "object":
            raise ValueError("parameters phải là JSON Schema kiểu object")
        return self


# Tool built-in, khai đúng một lần (tên theo quy ước Spec 063: `<namespace>_<verb>[_<object>]`, đọc và ghi là tool
# riêng). JSON Schema sinh từ model đối số của runtime nên không lệch contract. `required_actions` khớp grant sinh từ
# binding (`template.policy`): `metrics_query` → `source.read` trên source `metrics_query`; corpus → `knowledge.retrieve`
# + `source.read` trên từng corpus được bind (`knowledge_search`, `knowledge_read` không có grant riêng); `sandbox_run`
# (Spec 024, Spec 031 §2) → `source.read` trên `sandbox_run` (kết quả chạy code là nguồn `sandbox:<call_id>`). Backend
# hosted (Spec 024) model không truyền đối số (provider chạy code trong lượt model); backend docker (Spec 031) đối số là
# `sandbox_query` của `tool_request`. Phần đọc file đính kèm của `files_read` (thay `read_file`, Spec 026) không cần
# grant riêng: quyền đọc nguồn `file:<file_id>` là quyền đọc hội thoại chứa file của requester + file được đưa cho run
# (kiểm ở `PlatformServices.authorize`).


def _files_definition(tool_id: str, name: str, description: str, model: type[BaseModel],
                      risk_tier: ToolRiskTier) -> ToolDefinition:
    # Spec 031 §1 (Project Lead 08/10/2026 Q9, Q16–Q19), tách theo Spec 063: mỗi lệnh qua `source.read` trên chính tool.
    return ToolDefinition(
        tool_id=tool_id, name=name, description=description, parameters=model.model_json_schema(), risk_tier=risk_tier,
        required_actions=(ToolActionRequirement(action=Action.SOURCE_READ, resource_type=ResourceType.SOURCE,
                                                resource_id=tool_id),))


BUILTIN_TOOL_DEFINITIONS: dict[str, ToolDefinition] = {
    "metrics_query": ToolDefinition(
        tool_id="metrics_query",
        name="Đọc số liệu",
        description="Đọc số liệu theo metric, khoảng thời gian và chiều lọc từ nguồn Template bind; kết quả kèm provenance nguồn.",
        parameters=MetricQuery.model_json_schema(),
        risk_tier=ToolRiskTier.R,
        required_actions=(
            ToolActionRequirement(action=Action.SOURCE_READ, resource_type=ResourceType.SOURCE,
                                  resource_id="metrics_query"),
        ),
    ),
    # Spec 063 §2: `retrieve_evidence` tách thành tìm (`knowledge_search`) và đọc section (`knowledge_read`); cùng quyền
    # theo từng corpus, cùng điểm dừng chờ duyệt của corpus requires_approval, cùng nguồn/evidence.
    "knowledge_search": ToolDefinition(
        tool_id="knowledge_search",
        name="Tìm trong tài liệu",
        description="Tìm đoạn trích theo câu truy vấn trong corpus indexed được bind; quyền kiểm theo từng corpus.",
        parameters=KnowledgeSearchQuery.model_json_schema(),
        risk_tier=ToolRiskTier.R,
        required_actions=(
            ToolActionRequirement(action=Action.KNOWLEDGE_RETRIEVE, resource_type=ResourceType.KNOWLEDGE),
            ToolActionRequirement(action=Action.SOURCE_READ, resource_type=ResourceType.SOURCE),
        ),
    ),
    "knowledge_read": ToolDefinition(
        tool_id="knowledge_read",
        name="Đọc section tài liệu",
        description="Đọc nguyên văn section theo section_refs lấy từ mục lục của corpus outline được bind; quyền kiểm theo "
                    "từng corpus.",
        parameters=KnowledgeReadQuery.model_json_schema(),
        risk_tier=ToolRiskTier.R,
        required_actions=(
            ToolActionRequirement(action=Action.KNOWLEDGE_RETRIEVE, resource_type=ResourceType.KNOWLEDGE),
            ToolActionRequirement(action=Action.SOURCE_READ, resource_type=ResourceType.SOURCE),
        ),
    ),
    "sandbox_run": ToolDefinition(
        tool_id="sandbox_run",
        name="Sandbox chạy code",
        description="Chạy Python (pandas…) trong sandbox không mạng, không credential trên file của run để phân tích "
                    "thăm dò; mỗi lần chạy được audit và cite được như nguồn.",
        parameters=SandboxQuery.model_json_schema(),
        risk_tier=ToolRiskTier.R,
        required_actions=(
            ToolActionRequirement(action=Action.SOURCE_READ, resource_type=ResourceType.SOURCE,
                                  resource_id="sandbox_run"),
        ),
    ),
    # Memory bền của agent (F16, clone tool `memory` của Claude): sáu lệnh trên kho `/memories`
    # theo (org, agent). Ghi là ghi nội bộ (risk W) nhưng ghi vào kho riêng của chính agent, không đụng
    # dữ liệu org nên model gọi trực tiếp như tool đọc; mỗi lệnh vẫn qua `source.read` trên `memory`
    # (grant sinh từ binding) và được audit.
    "memory": ToolDefinition(
        tool_id="memory",
        name="Memory của agent",
        description="Đọc/ghi memory bền của agent giữa các phần việc: /memories/shared (kiến thức chung của agent) và "
                    "/memories/user (riêng của requester hiện tại); lệnh view, create, str_replace, insert, delete, "
                    "rename. Memory là dữ liệu đã ghi của các run trước, không phải dữ liệu nguồn của org.",
        parameters=memory_tool_parameters(),
        risk_tier=ToolRiskTier.W,
        required_actions=(
            ToolActionRequirement(action=Action.SOURCE_READ, resource_type=ResourceType.SOURCE,
                                  resource_id="memory"),
        ),
    ),
    # Spec 031 §1 (Project Lead 08/10/2026 Q9, Q16–Q19), tách theo Spec 063 §2: file của hội thoại (người tải lên / agent
    # chủ động lưu, bền qua các yêu cầu của cùng hội thoại) và file của yêu cầu này. `files_save` chỉ tạo file mới trong
    # cAI (không ghi đè/xóa, không hệ thống ngoài) nên risk W gọi trực tiếp như `memory`, không qua effect (ngoại lệ ghi ở
    # policy-framework-decisions.md, bổ sung 08/10/2026).
    "files_list": _files_definition(
        "files_list", "Liệt kê file",
        "Liệt kê file của hội thoại (người dùng tải lên, agent đã lưu — có ghi gốc) và file của yêu cầu này.",
        FilesListQuery, ToolRiskTier.R),
    "files_read": _files_definition(
        "files_read", "Đọc file",
        "Đọc một đoạn text của file theo file_id (rf_… của yêu cầu, cf_… của hội thoại, file đính kèm) hoặc tên; file "
        "hội thoại được đặt vào /work. Bảng/nhị phân lớn đọc bằng sandbox_run.",
        FilesReadQuery, ToolRiskTier.R),
    "files_save": _files_definition(
        "files_save", "Lưu file vào hội thoại",
        "Lưu file mới vào hội thoại để các yêu cầu sau dùng lại: nội dung text (content) hoặc giữ file của yêu cầu này "
        "(file_id rf_…, vd file code sinh ra). Không xóa/ghi đè.",
        FilesSaveQuery, ToolRiskTier.W),
    # Artifact HTML (Spec 068, tên theo Spec 084): tạo file `.artifact.html` mới của hội thoại (như files_save, không ghi đè,
    # không hệ thống ngoài → risk W gọi trực tiếp); web render trong iframe sandbox, người dùng ghim vào workspace.
    "artifact_render": _files_definition(
        "artifact_render", "Dựng artifact",
        "Dựng một artifact (thẻ HTML nhỏ) hiện dưới câu trả lời, người dùng ghim được lên workspace thành widget: số "
        "liệu chính, so sánh, việc cần làm; tương tác tại chỗ và nút giao việc. Dựng bằng html (component k-*) hoặc "
        "hiện artifact Template có sẵn bằng artifact_key + data. Không tải gì từ mạng.",
        ArtifactRenderQuery, ToolRiskTier.W),
    # Spec 057 §4: tìm giờ họp — platform hỏi khối bận (không tiêu đề/người/địa điểm) của requester và người được mời
    # đã cho phép + đã kết nối Google cá nhân, bằng token của chính từng người (server Google, connector `user_oauth`
    # khai ở binding), rồi trả tối đa 5 khung trống chung trong giờ làm việc của org. Kết quả không chứa khối bận của ai.
    "calendar_find_free_slots": ToolDefinition(
        tool_id="calendar_find_free_slots",
        name="Tìm giờ họp",
        description="Tìm khung giờ trống chung trong giờ làm việc của org để họp với đồng nghiệp (chỉ người trong org "
                    "có email Google đã liên kết); trả tối đa 5 khung trống và ai chưa biết lịch rảnh, không trả lịch "
                    "bận của từng người.",
        parameters=MeetingQuery.model_json_schema(),
        risk_tier=ToolRiskTier.R,
        required_actions=(
            ToolActionRequirement(action=Action.SOURCE_READ, resource_type=ResourceType.SOURCE,
                                  resource_id="calendar_find_free_slots"),
        ),
    ),
    # Spec 058 §8: agent tạo yêu cầu sửa Template (role, cấu hình/bật-tắt agent) cho admin duyệt thay requester. Ghi nội
    # bộ (W) nhưng chỉ là một yêu cầu chờ duyệt, không đổi Template; quyền = `template.propose` trên org của requester ∩
    # agent bind tool (grant agent sinh từ binding, không lan sang requester).
    "template_request_change": ToolDefinition(
        tool_id="template_request_change",
        name="Yêu cầu sửa Template",
        description="Gửi yêu cầu sửa Template (tạo/sửa/xóa role, sửa cấu hình agent, bật/tắt agent) cho admin duyệt "
                    "thay requester; chỉ mô tả phần thay đổi. Không áp thay đổi: admin duyệt rồi mới có hiệu lực.",
        parameters=TemplateChangeQuery.model_json_schema(),
        risk_tier=ToolRiskTier.W,
        required_actions=(
            ToolActionRequirement(action=Action.TEMPLATE_PROPOSE, resource_type=ResourceType.TEMPLATE),
        ),
    ),
    # Spec 062 (sửa đổi 10/10/2026): kế hoạch / thẻ bước của yêu cầu. Agent chỉ lập kế hoạch khi Template bind tool này;
    # cách viết bước (khi nào lập, tên bước…) nằm trong skill của Template, không ở core. Chỉ ghi kế hoạch của chính run
    # (state + `run_plans`), không đọc nguồn nên không có grant riêng: quyền = requester có `agent.execute` trên agent ∩
    # agent bind tool. Áp dụng ngay hay chờ requester duyệt theo chế độ duyệt của requester (Spec 054). Tool id = tên
    # function (Spec 063).
    "plan_update": ToolDefinition(
        tool_id="plan_update",
        name="Kế hoạch (thẻ bước)",
        description="Tạo hoặc cập nhật kế hoạch / thẻ bước của yêu cầu này (tiêu đề, phạm vi, các bước theo thứ tự với "
                    "agent nhận, kết quả mong đợi, giả định, câu hỏi mở); áp dụng ngay hoặc chờ requester duyệt theo "
                    "chế độ duyệt của requester.",
        parameters=PlanContent.model_json_schema(),
        risk_tier=ToolRiskTier.W,
    ),
    # Spec 063 §3 (C4): routine của chính requester. `routine_list` chỉ đọc; tạo/sửa/xóa là effect của platform — requester
    # duyệt (thẻ duyệt như effect, chế độ Tự động qua bộ duyệt tự động, ADR 014), rồi platform gọi đúng service của
    # `/routines` dưới danh tính requester (cùng authorize, có audit). Không có grant riêng: quyền = requester có
    # `agent.execute` trên agent ∩ agent bind tool ∩ quyền routine của requester.
    "routine_list": ToolDefinition(
        tool_id="routine_list", name="Xem lịch chạy định kỳ",
        description="Liệt kê routine (lịch chạy) của chính requester: id, agent, việc, lịch bằng lời, trạng thái, lần chạy "
                    "kế tiếp.",
        parameters=RoutineListQuery.model_json_schema(), risk_tier=ToolRiskTier.R),
    "routine_create": ToolDefinition(
        tool_id="routine_create", name="Tạo lịch chạy định kỳ",
        description="Đề xuất tạo routine cho requester (hằng ngày một hoặc nhiều giờ, mỗi N giờ, hằng tháng hoặc một lần; "
                    "theo timezone); chỉ tạo sau khi requester duyệt.",
        parameters=RoutineCreateArgs.model_json_schema(), risk_tier=ToolRiskTier.W),
    "routine_update": ToolDefinition(
        tool_id="routine_update", name="Sửa lịch chạy định kỳ",
        description="Đề xuất sửa routine của requester (việc, lịch, ngày kết thúc, tạm dừng/bật lại); chỉ áp dụng sau khi "
                    "requester duyệt.",
        parameters=RoutineUpdateArgs.model_json_schema(), risk_tier=ToolRiskTier.W),
    "routine_delete": ToolDefinition(
        tool_id="routine_delete", name="Xóa lịch chạy định kỳ",
        description="Đề xuất xóa routine của requester; chỉ xóa sau khi requester duyệt.",
        parameters=RoutineDeleteArgs.model_json_schema(), risk_tier=ToolRiskTier.W),
    # Spec 063 §3 (C5): thông báo chuông cho đúng requester của run (người tạo routine với run của routine). Không cần duyệt,
    # không gửi được cho người khác (gửi người khác vẫn chỉ qua effect đã duyệt); trần số thông báo mỗi run.
    "notify": ToolDefinition(
        tool_id="notify", name="Thông báo cho requester",
        description="Gửi một thông báo chuông ngắn cho requester (với run của routine: người tạo routine); không gửi được "
                    "cho người khác.",
        parameters=NotifyQuery.model_json_schema(), risk_tier=ToolRiskTier.W),
    # Spec 065: ticket yêu cầu thay đổi. Không có grant riêng (như `notify`/routine): quyền = requester có `agent.execute` trên
    # agent ∩ agent bind tool ∩ quyền ticket của requester (`ticket.create` / `ticket.manage`, kiểm qua service ticket dưới
    # danh tính requester, có audit). Agent không bao giờ làm được điều requester không tự làm được ở trang Tickets.
    "ticket_create": ToolDefinition(
        tool_id="ticket_create", name="Tạo ticket",
        description="Tạo ticket thay requester (tiêu đề, loại, mô tả, khu vực, trích đoạn hội thoại); preview=true chỉ dựng "
                    "bản nháp để requester xác nhận.",
        parameters=TicketCreateArgs.model_json_schema(), risk_tier=ToolRiskTier.W),
    "ticket_list": ToolDefinition(
        tool_id="ticket_list", name="Xem danh sách ticket",
        description="Ticket requester xem được (người gửi: của mình; người xử lý: mọi ticket của org): số, tiêu đề, trạng "
                    "thái, bình luận mới nhất.",
        parameters=TicketListArgs.model_json_schema(), risk_tier=ToolRiskTier.R),
    "ticket_read": ToolDefinition(
        tool_id="ticket_read", name="Đọc ticket",
        description="Một ticket requester xem được: mô tả, trích đoạn, nguồn, luồng bình luận.",
        parameters=TicketReadArgs.model_json_schema(), risk_tier=ToolRiskTier.R),
    "ticket_comment": ToolDefinition(
        tool_id="ticket_comment", name="Bình luận ticket",
        description="Bình luận trên ticket thay requester (hiện \"qua <agent>\"); phía bên kia nhận thông báo.",
        parameters=TicketCommentArgs.model_json_schema(), risk_tier=ToolRiskTier.W),
    "ticket_update_status": ToolDefinition(
        tool_id="ticket_update_status", name="Đổi trạng thái ticket",
        description="Đổi trạng thái ticket thay requester (cần ticket.manage); người gửi nhận thông báo.",
        parameters=TicketStatusArgs.model_json_schema(), risk_tier=ToolRiskTier.W),
    # Spec 065 §5: trợ lý quản trị đọc Template hiện hành (cùng quyền đọc của màn sửa Template, Spec 061: `role.manage`) và
    # cây bước của run (Spec 062 admin trace view: chỉ cấu trúc, không input/output; `admin.view`).
    "template_read": ToolDefinition(
        tool_id="template_read", name="Đọc Template",
        description="Đọc Template hiện hành dạng file (như template:export, cộng people.yaml): danh sách file hoặc nguyên "
                    "văn một file; cần quyền sửa Template của requester.",
        parameters=TemplateReadArgs.model_json_schema(), risk_tier=ToolRiskTier.R),
    "trace_read": ToolDefinition(
        tool_id="trace_read", name="Đọc trace của run",
        description="Cây bước của một run: tên bước, trạng thái, thời lượng, token, mã lỗi — không có input/output; cần "
                    "admin.view của requester.",
        parameters=TraceReadArgs.model_json_schema(), risk_tier=ToolRiskTier.R),
    # Spec 065 (sửa đổi 13/10/2026): công cụ ĐỌC ngang các tab của màn Quản trị cho trợ lý quản trị; cần `admin.view` của
    # requester (kiểm ở `AdminServices`), không grant riêng.
    "admin_overview": ToolDefinition(
        tool_id="admin_overview", name="Tổng quan quản trị",
        description="Số liệu tổng quan của org: run, phê duyệt, dead letter, lỗi tool, tracing; cần admin.view.",
        parameters=AdminOverviewArgs.model_json_schema(), risk_tier=ToolRiskTier.R),
    "run_list": ToolDefinition(
        tool_id="run_list", name="Danh sách run",
        description="Các run của org (trạng thái, agent, người yêu cầu, mã lỗi); không có input/output; cần admin.view.",
        parameters=RunListArgs.model_json_schema(), risk_tier=ToolRiskTier.R),
    "approval_list": ToolDefinition(
        tool_id="approval_list", name="Danh sách phê duyệt",
        description="Các phê duyệt của org (chỉ đọc; quyết định là của con người); cần admin.view.",
        parameters=ApprovalListArgs.model_json_schema(), risk_tier=ToolRiskTier.R),
    "connector_status": ToolDefinition(
        tool_id="connector_status", name="Trạng thái kết nối MCP",
        description="Máy chủ MCP truy cập được hay không, tool lệch manifest, lời gọi tool gần đây; cần admin.view.",
        parameters=ConnectorStatusArgs.model_json_schema(), risk_tier=ToolRiskTier.R),
    "audit_search": ToolDefinition(
        tool_id="audit_search", name="Tìm audit",
        description="Tìm sự kiện audit của org (mặc định bỏ lượt xem thường lệ); cần admin.view.",
        parameters=AuditSearchArgs.model_json_schema(), risk_tier=ToolRiskTier.R),
    # Spec 065 §6, Spec 090: đề xuất sửa file Template — effect của platform, LUÔN thẻ duyệt có diff theo file cho requester
    # (kể cả chế độ Tự động, không qua bộ duyệt tự động); áp bằng đúng service của `PUT /admin/template-config` dưới quyền
    # requester, một đề xuất = một version.
    "template_update": ToolDefinition(
        tool_id="template_update", name="Sửa Template (cần duyệt)",
        description="Đề xuất sửa file Template (thay đoạn, tạo file, xóa file skill; kèm ticket được xử lý); mọi edit thành "
                    "một thẻ duyệt và một version, chỉ áp sau khi requester duyệt.",
        parameters=TemplateUpdateArgs.model_json_schema(), risk_tier=ToolRiskTier.W),
    # Spec 170 (ADR 032): máy tính của agent. Mỗi agent có trình duyệt (`browser`) / desktop (`computer`) riêng theo
    # requester; nội dung trang/ứng dụng là input bên ngoài (RX). Hành động hệ quả (gửi, đăng, mua…) luôn dừng chờ người
    # duyệt (Spec 172), không qua effect. Quyền: `source.read` trên chính tool (ảnh chụp và chữ của trang là nguồn
    # `computer:<action_id>`).
    "browser": ToolDefinition(
        tool_id="browser", name="Trình duyệt của agent",
        description="Trình duyệt riêng trên đám mây: mở trang, đọc, điền, bấm, tải file; người dùng xem trực tiếp và "
                    "tiếp quản được. Gửi/đăng/mua… chỉ chạy sau khi người dùng duyệt; đăng nhập do người dùng tự làm.",
        parameters=ComputerQuery.model_json_schema(), risk_tier=ToolRiskTier.RX,
        required_actions=(ToolActionRequirement(action=Action.SOURCE_READ, resource_type=ResourceType.SOURCE,
                                                resource_id="browser"),)),
    "computer": ToolDefinition(
        tool_id="computer", name="Máy tính desktop của agent",
        description="Desktop Linux riêng trên đám mây (chụp màn hình, chuột, bàn phím) để làm việc trong ứng dụng không "
                    "có API; người dùng xem trực tiếp và tiếp quản được. Hành động hệ quả chỉ chạy sau khi duyệt.",
        parameters=ComputerQuery.model_json_schema(), risk_tier=ToolRiskTier.RX,
        required_actions=(ToolActionRequirement(action=Action.SOURCE_READ, resource_type=ResourceType.SOURCE,
                                                resource_id="computer"),)),
}

# Spec 176: kho tri thức đã tháo (như Telegram, ADR 012). Định nghĩa giữ lại để Template version cũ bind `knowledge_*`
# vẫn nạp được (version đã ghim không vỡ); runtime không đưa các tool này cho model, editor không cho gắn.
RETIRED_TOOL_IDS = frozenset({"knowledge_search", "knowledge_read"})


def connector_tool_definition(tool_id: str, *, description: str, input_schema: dict[str, Any],
                              risk_tier: str) -> ToolDefinition:
    """Tool connector từ binding + manifest đã pin (Spec 012 §4.1).

    `required_actions` khớp grant sinh từ binding (`template.policy`): `tool.execute` để gọi và
    `source.read` để kết quả vào context, cùng trên `<tool_id>`.
    """
    return ToolDefinition(
        tool_id=tool_id, name=tool_id, description=description or tool_id, parameters=input_schema,
        risk_tier=ToolRiskTier(risk_tier),
        required_actions=(
            ToolActionRequirement(action=Action.TOOL_EXECUTE, resource_type=ResourceType.TOOL, resource_id=tool_id),
            ToolActionRequirement(action=Action.SOURCE_READ, resource_type=ResourceType.SOURCE, resource_id=tool_id),
        ),
    )

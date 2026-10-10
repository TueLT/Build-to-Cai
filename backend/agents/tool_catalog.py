"""Định nghĩa tool chuẩn (canonical) của platform (ADR 011; dựa trên 9253e5c).

`ToolDefinition` là hình dạng duy nhất mà policy, snapshot, audit và UI dùng để nhìn một tool.
Hai tool built-in khai ở đây; tool connector (Spec 012, MCP M1) dựng cùng hình dạng từ binding +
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
from harness.runtime.types import ConversationFilesQuery, FileQuery, KnowledgeQuery, MeetingQuery, MetricQuery, \
    PlanContent, SandboxQuery, TemplateChangeQuery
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


# Tool built-in, khai đúng một lần. JSON Schema sinh từ model đối số của runtime nên không
# lệch contract. `required_actions` khớp grant sinh từ binding (`template.policy`):
# `read_metrics` → `source.read` trên source `read_metrics`; corpus → `knowledge.retrieve` +
# `source.read` trên từng corpus được bind; `code_sandbox` (Spec 024, Spec 031 §2) → `source.read` trên
# `code_sandbox` (kết quả chạy code là nguồn `sandbox:<call_id>`). Backend hosted (Spec 024) model không truyền đối số
# (provider chạy code trong lượt model); backend docker (Spec 031) đối số là `sandbox_query` của `tool_request`.
# `read_file` (Spec 026) không có grant Template: quyền đọc nguồn `file:<file_id>`
# là quyền đọc hội thoại chứa file của requester + file được đưa cho run (kiểm ở `PlatformServices.authorize`).
BUILTIN_TOOL_DEFINITIONS: dict[str, ToolDefinition] = {
    "read_metrics": ToolDefinition(
        tool_id="read_metrics",
        name="Đọc số liệu",
        description="Đọc số liệu theo metric, khoảng thời gian và chiều lọc từ nguồn Template bind; kết quả kèm provenance nguồn.",
        parameters=MetricQuery.model_json_schema(),
        risk_tier=ToolRiskTier.R,
        required_actions=(
            ToolActionRequirement(action=Action.SOURCE_READ, resource_type=ResourceType.SOURCE,
                                  resource_id="read_metrics"),
        ),
    ),
    "retrieve_evidence": ToolDefinition(
        tool_id="retrieve_evidence",
        name="Tra cứu bằng chứng",
        description="Truy xuất evidence từ corpus indexed được bind; quyền kiểm theo từng corpus.",
        parameters=KnowledgeQuery.model_json_schema(),
        risk_tier=ToolRiskTier.R,
        required_actions=(
            ToolActionRequirement(action=Action.KNOWLEDGE_RETRIEVE, resource_type=ResourceType.KNOWLEDGE),
            ToolActionRequirement(action=Action.SOURCE_READ, resource_type=ResourceType.SOURCE),
        ),
    ),
    "read_file": ToolDefinition(
        tool_id="read_file",
        name="Đọc file đính kèm",
        description="Đọc theo đoạn (offset/limit ký tự) file văn bản (TXT, MD, JSON) người dùng đính kèm hội thoại và "
                    "được đưa cho run; kết quả cite được bằng nguồn file:<file_id>.",
        parameters=FileQuery.model_json_schema(),
        risk_tier=ToolRiskTier.R,
    ),
    "code_sandbox": ToolDefinition(
        tool_id="code_sandbox",
        name="Sandbox chạy code",
        description="Chạy Python (pandas…) trong sandbox không mạng, không credential trên file của run để phân tích "
                    "thăm dò; mỗi lần chạy được audit và cite được như nguồn.",
        parameters=SandboxQuery.model_json_schema(),
        risk_tier=ToolRiskTier.R,
        required_actions=(
            ToolActionRequirement(action=Action.SOURCE_READ, resource_type=ResourceType.SOURCE,
                                  resource_id="code_sandbox"),
        ),
    ),
    # Memory bền của agent (F16, clone tool `memory` của Claude): sáu lệnh trên kho `/memories`
    # theo (org, agent). Ghi là ghi nội bộ (risk W) nhưng ghi vào kho riêng của chính agent, không đụng
    # dữ liệu org nên model gọi trực tiếp như tool đọc; mỗi lệnh vẫn qua `source.read` trên `memory`
    # (grant sinh từ binding) và được audit.
    "memory": ToolDefinition(
        tool_id="memory",
        name="Memory của agent",
        description="Đọc/ghi memory bền của chính agent giữa các phần việc (kho /memories: view, create, str_replace, "
                    "insert, delete, rename). Kiểm tra chỉ mục MEMORY.md trước khi làm việc; ghi tiến độ và điều đáng "
                    "nhớ khi làm; memory là dữ liệu đã ghi của các run trước, không phải dữ liệu nguồn của org.",
        parameters=memory_tool_parameters(),
        risk_tier=ToolRiskTier.W,
        required_actions=(
            ToolActionRequirement(action=Action.SOURCE_READ, resource_type=ResourceType.SOURCE,
                                  resource_id="memory"),
        ),
    ),
    # Spec 031 §1 (Project Lead 08/10/2026 Q9, Q16–Q19): file của hội thoại (người tải lên / agent chủ động lưu, bền
    # qua các yêu cầu của cùng hội thoại) và file của yêu cầu này. Ghi chỉ tạo file mới trong cAI (không ghi đè/xóa,
    # không hệ thống ngoài) nên risk W gọi trực tiếp như `memory`, không qua effect (ngoại lệ ghi ở
    # policy-framework-decisions.md, bổ sung 08/10/2026); mỗi lệnh qua `source.read` trên `conversation_files`.
    "conversation_files": ToolDefinition(
        tool_id="conversation_files",
        name="File của hội thoại",
        description="Liệt kê/đọc file của hội thoại (người dùng tải lên, agent đã lưu — có ghi gốc) và file của yêu cầu "
                    "này; lưu file mới vào hội thoại (write: nội dung text; keep: giữ file code sinh ra) để các yêu "
                    "cầu sau dùng lại. Không xóa/ghi đè. Bảng/nhị phân lớn đọc bằng code_sandbox.",
        parameters=ConversationFilesQuery.model_json_schema(),
        risk_tier=ToolRiskTier.W,
        required_actions=(
            ToolActionRequirement(action=Action.SOURCE_READ, resource_type=ResourceType.SOURCE,
                                  resource_id="conversation_files"),
        ),
    ),
    # Spec 057 §4: tìm giờ họp — platform hỏi khối bận (không tiêu đề/người/địa điểm) của requester và người được mời
    # đã cho phép + đã kết nối Google cá nhân, bằng token của chính từng người (server Google, connector `user_oauth`
    # khai ở binding), rồi trả tối đa 5 khung trống chung trong giờ làm việc của org. Kết quả không chứa khối bận của ai.
    "find_meeting_time": ToolDefinition(
        tool_id="find_meeting_time",
        name="Tìm giờ họp",
        description="Tìm khung giờ trống chung trong giờ làm việc của org để họp với đồng nghiệp (chỉ người trong org "
                    "có email Google đã liên kết); trả tối đa 5 khung trống và ai chưa biết lịch rảnh, không trả lịch "
                    "bận của từng người.",
        parameters=MeetingQuery.model_json_schema(),
        risk_tier=ToolRiskTier.R,
        required_actions=(
            ToolActionRequirement(action=Action.SOURCE_READ, resource_type=ResourceType.SOURCE,
                                  resource_id="find_meeting_time"),
        ),
    ),
    # Spec 058 §8: agent tạo yêu cầu sửa Template (role, cấu hình/bật-tắt agent) cho admin duyệt thay requester. Ghi nội
    # bộ (W) nhưng chỉ là một yêu cầu chờ duyệt, không đổi Template; quyền = `template.propose` trên org của requester ∩
    # agent bind tool (grant agent sinh từ binding, không lan sang requester).
    "template_change": ToolDefinition(
        tool_id="template_change",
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
    # agent bind tool. Áp dụng ngay hay chờ requester duyệt theo chế độ duyệt của requester (Spec 054).
    "plan": ToolDefinition(
        tool_id="plan",
        name="Kế hoạch (thẻ bước)",
        description="Tạo hoặc cập nhật kế hoạch / thẻ bước của yêu cầu này (tiêu đề, phạm vi, các bước theo thứ tự với "
                    "agent nhận, kết quả mong đợi, giả định, câu hỏi mở); áp dụng ngay hoặc chờ requester duyệt theo "
                    "chế độ duyệt của requester.",
        parameters=PlanContent.model_json_schema(),
        risk_tier=ToolRiskTier.W,
    ),
}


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

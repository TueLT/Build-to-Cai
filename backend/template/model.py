"""Pydantic model cho từng file của Template (Spec 009 §1).

Model chỉ kiểm hình dạng từng phần tử; kiểm tham chiếu chéo, vòng báo cáo, connector, cap
full_context và secret nằm ở `template.validate` để lỗi chỉ đúng file + trường.
"""

import re
from typing import Annotated, Any, Literal, get_args
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel, ConfigDict, Field, PrivateAttr, StringConstraints, field_validator, model_serializer, model_validator,
)

from agents.catalog import TOOL_IDS
from domain.payload_schema import schema_issues
from governance.auth.actions import Action
from harness.runtime.types import ARTIFACT_DATA_KEY, ARTIFACT_MAX_SOURCES, KnowledgeResult, MetricsResult
from template.connectors import CONNECTOR_ID_PATTERN, MAX_SCOPE_REFS, SCOPE_REF_PATTERN
from template.connector_units import UNIT_PATTERN, ConnectorLevel

# 2 = graph hợp nhất (Spec 015): agent khai `delegates` trực tiếp, không còn `delegation.role`.
FORMAT_VERSION = 2

# ID trong Template: chữ thường, số, gạch ngang (kiểu slug). tool_id có gạch dưới (built-in hoặc tool
# connector, ADR 011 D2); không trùng dạng với slug nên `tool:`/`corpus:` không lẫn nhau.
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]
# template_id cho phép gạch dưới đầu để khớp thư mục Template fixture test `_sample`, `_sample_b`.
TemplateId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_][a-z0-9_-]{0,62}$")]
EffectType = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,62}$")]
ToolId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,62}$")]
NonEmpty = Annotated[str, StringConstraints(min_length=1)]
# Spec 140 §1 (ON-8): việc gợi ý để bắt đầu với agent; người dùng bấm thì câu điền vào ô nhập để sửa trước khi gửi.
Starter = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
MAX_STARTERS = 6
# Giá trị tham số connector: scalar JSON hoặc danh sách chuỗi (Spec 032: `allowed_folders`, `file_ids`); chuỗi có thể
# là `env:NAME` (giá trị lấy lúc chạy). Model tham số của từng connector quyết định field nào nhận danh sách.
ParamValue = str | int | float | bool | list[str]

# Status hợp lệ theo tool lấy từ contract kết quả của port, tránh lệch khi port đổi enum.
TOOL_STATUSES: dict[str, frozenset[str]] = {
    "metrics_query": frozenset(get_args(MetricsResult.model_fields["status"].annotation)),
    # Spec 063 §2: kết quả knowledge (mọi chiến lược) tính cho cả hai tên tool knowledge.
    "knowledge_search": frozenset(get_args(KnowledgeResult.model_fields["status"].annotation)),
    "knowledge_read": frozenset(get_args(KnowledgeResult.model_fields["status"].annotation)),
    "files_read": frozenset({"ok", "error"}),
    # F16: kết quả lệnh memory (denied không bao giờ vào context).
    "memory": frozenset({"ok", "error"}),
    # Spec 057: kết quả tìm giờ họp.
    "calendar_find_free_slots": frozenset({"ok", "error"}),
    # Spec 058 §8: kết quả gửi yêu cầu sửa Template.
    "template_request_change": frozenset({"ok", "error"}),
}
# Tool ID platform dành riêng, Template không khai được (Spec 026: kết quả "file đính kèm" trong context).
RESERVED_TOOL_IDS = frozenset({"attachment"})
# Status của tool connector mà evidence rule tham chiếu được (`denied` không bao giờ vào context).
CONNECTOR_TOOL_STATUSES = frozenset({"ok", "error"})
BUILTIN_TOOLS = frozenset(TOOL_IDS)
RESOURCE_PREFIXES = ("agent", "corpus", "role", "tool", "org")
# `self` = chính principal; `org:<org_id>` chỉ nhận org của chính Template (Spec 013, `admin.view`).
ResourceSpec = Annotated[str, StringConstraints(pattern=r"^(self|(agent|corpus|role|tool|org):[a-z0-9][a-z0-9_-]{0,62})$")]
MemberRef = Annotated[str, StringConstraints(pattern=r"^(role|agent):[a-z0-9][a-z0-9-]{0,62}$")]
# Spec 039: mục danh mục connector (`connector_id`) và tham chiếu tài nguyên (id hoặc `env:NAME`) của phạm vi agent.
ConnectorId = Annotated[str, StringConstraints(pattern=CONNECTOR_ID_PATTERN)]
ScopeRef = Annotated[str, StringConstraints(pattern=SCOPE_REF_PATTERN)]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Permission(_Model):
    """Quyền theo role; phase sau mở rộng thành grant theo principal lúc load policy (S8)."""

    action: Action
    resource: ResourceSpec


ConnectorUnit = Annotated[str, StringConstraints(pattern=UNIT_PATTERN)]


class Role(_Model):
    """Profile theo role của con người; Template không chứa người thật.

    `connectors` (Spec 069): mức của role trên từng đơn vị connector (`google:<namespace>` hoặc `server_ref`);
    không khai đơn vị = không giới hạn thêm. Rỗng thì không ghi, để nội dung/digest Template cũ không đổi.
    """

    role_id: Slug
    title: NonEmpty
    responsibilities: str = ""
    reports_to: Slug | None = None
    permissions: tuple[Permission, ...] = ()
    connectors: dict[ConnectorUnit, ConnectorLevel] = Field(default_factory=dict)

    @model_serializer(mode="wrap")
    def _serialize(self, handler):
        value = handler(self)
        if not self.connectors:
            value.pop("connectors", None)
        return value


class Interaction(_Model):
    """Cách agent tương tác với các agent khác ngoài delegate thường (Spec 019 §1).

    `mode: debate`: agent này là moderator của một cuộc tranh luận nhiều vòng giữa `participants`.
    Validator kiểm participants (≥ 2, không trùng, là agent trong `delegates`, không phải chính agent)
    và `max_rounds` trong 1..`CAI_DEBATE_MAX_ROUNDS` (`template.validate`) để lỗi có câu chữ rõ.
    """

    mode: Literal["debate"]
    participants: tuple[Slug, ...] = ()
    max_rounds: int
    stop: Literal["consensus_or_max_rounds", "max_rounds"] = "consensus_or_max_rounds"
    # D1: người phân xử mặc định là requester (con người); `moderator` = moderator tự kết luận.
    judge: Literal["requester", "moderator"] = "requester"


class AgentBudget(_Model):
    """Budget một run riêng của agent (Spec 036, Spec 170 §13): `max_model_steps` / `max_tokens` (token vào + ra). Thay trần
    chung của một run cho agent này (nâng hoặc hạ); validator kiểm không vượt trần platform (`CAI_AGENT_MAX_*_CEILING`)."""

    max_model_steps: int | None = Field(default=None, ge=1)
    max_tokens: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _not_empty(self):
        if self.max_model_steps is None and self.max_tokens is None:
            raise ValueError("budget cần ít nhất một trong max_model_steps, max_tokens")
        return self

    @model_serializer(mode="wrap")
    def _serialize(self, handler):
        value = handler(self)
        return {key: item for key, item in value.items() if item is not None}


class ConnectorScope(_Model):
    """Phạm vi tài nguyên của agent trên một connector (Spec 039), tách đọc và ghi.

    Giá trị là id tài nguyên (ví dụ id thư mục Drive) hoặc `env:NAME` (đọc lúc gọi). Loại tài nguyên và cách truyền cho
    server do mục danh mục connector khai (`resource_scope`, `integrations.mcp_directory`), không nằm trong core. Agent
    đã khai phạm vi cho connector thì mọi lời gọi tool của connector đó bị giới hạn: tool đọc (R/RX) dùng `read`, tool
    ghi (W/X, qua effect đã duyệt) dùng `write`; danh sách rỗng = không được dùng (fail closed).

    Spec 163 §2: `unrestricted: true` (không đi cùng `read`/`write`) = Template cố ý không giới hạn thư mục cho agent trên
    connector này; chỉ ghi ra khi `true` để digest của Template cũ không đổi.
    """

    read: tuple[ScopeRef, ...] = Field(default=(), max_length=MAX_SCOPE_REFS)
    write: tuple[ScopeRef, ...] = Field(default=(), max_length=MAX_SCOPE_REFS)
    unrestricted: bool = False

    @field_validator("read", "write")
    @classmethod
    def _unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(value)) != len(value):
            raise ValueError("phạm vi không được khai trùng")
        return value

    @model_validator(mode="after")
    def _unrestricted_alone(self):
        if self.unrestricted and (self.read or self.write):
            raise ValueError("unrestricted: true không đi cùng read/write")
        return self

    @model_serializer(mode="wrap")
    def _serialize(self, handler):
        value = handler(self)
        if not value.get("unrestricted"):
            value.pop("unrestricted", None)
        return value


def limited_defaults(value: dict[str, ConnectorScope]) -> dict[str, ConnectorScope]:
    """Spec 163 §2: `unrestricted` chỉ khai ở agent; mặc định không giới hạn = không khai mặc định."""
    loose = sorted(connector for connector, scope in value.items() if scope.unrestricted)
    if loose:
        raise ValueError(f"default_scopes không nhận unrestricted ({', '.join(loose)}); bỏ mục đó thay vì khai")
    return value


# Màu mascot đại diện agent (chỉ để hiển thị; admin chọn khi tạo/sửa agent). Danh sách khớp `MASCOT_COLORS` của web
# (`apps/web/src/lib/caiMascotSprite.ts`); không khai = giao diện tự gán màu từ `member_id`.
MascotColor = Literal["red", "blue", "yellow", "green", "purple", "orange", "pink", "teal", "sky", "lime", "indigo",
                      "brown"]


class AgentMember(_Model):
    """Agent member: profile chung + instructions, model, tools và role giám sát là con người.

    Mọi agent chạy cùng một graph (Spec 015): `delegates`, `tools`, `corpora`, `effects`, `skills`
    đều tùy chọn và kết hợp tự do (agent vừa gọi tool vừa giao việc được).
    """

    member_id: Slug
    display_name: NonEmpty
    position: NonEmpty
    responsibilities: str = ""
    supervisor_role: Slug
    reports_to: Slug | None = None
    model_ref: NonEmpty
    # Agent mà agent này được giao việc (Spec 015); đồ thị delegate không vòng, độ sâu có trần.
    delegates: tuple[Slug, ...] = ()
    tools: tuple[ToolId, ...] = ()
    corpora: tuple[Slug, ...] = ()
    # Effect agent được phép đề xuất (Spec 009 §5); chỉ agent này có quyền giao việc tới role nhận.
    effects: tuple[EffectType, ...] = ()
    # Skill trong `skills/` của Template được bind cho agent (hướng dẫn quy trình, không cấp quyền).
    skills: tuple[Slug, ...] = ()
    instructions: NonEmpty
    # Agent bị tắt (Spec 014 §3): không nhận request/trigger mới, bị ẩn khỏi danh sách delegate lúc chạy;
    # vẫn nằm trong `delegates` của cha. Run đang chạy giữ version đã pin.
    disabled: bool = False
    # Spec 019: agent là moderator của tranh luận có điều phối; không khai = hoạt động như Spec 015.
    interaction: Interaction | None = None
    # Spec 036, Spec 170 §13: budget một run riêng của agent (nâng hoặc hạ tới trần platform); không khai = trần mặc
    # định của agent (trần chung; agent có tool máy tính dùng trần máy tính).
    budget: AgentBudget | None = None
    # Spec 039: phạm vi tài nguyên theo connector (`connector_id` của danh mục → đọc/ghi). Tool khai một lần trong
    # tools.yaml; quyền theo tài nguyên gắn với agent, platform tính phạm vi hiệu lực mỗi lần gọi.
    connector_scopes: dict[ConnectorId, ConnectorScope] = Field(default_factory=dict)
    # Spec 054 §8: mức suy nghĩ của agent (`reasoning.effort`), ghi đè giá trị của mục model catalog; không khai = theo
    # catalog. Model không nhận tham số thì port bỏ tham số như AB-19.
    reasoning_effort: Literal["minimal", "low", "medium", "high"] | None = None
    # Màu mascot do admin chọn; không khai = giao diện tự gán. Chỉ hiển thị, không ảnh hưởng runtime.
    mascot_color: MascotColor | None = None
    # Spec 140 §1 (ON-4, ON-8): việc gợi ý khi hội thoại với agent còn trống (≤ 6 câu, mỗi câu ≤ 200 ký tự). Chỉ hiển thị,
    # không vào prompt của run.
    starters: tuple[Starter, ...] = Field(default=(), max_length=MAX_STARTERS)

    @field_validator("starters")
    @classmethod
    def _unique_starters(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(value)) != len(value):
            raise ValueError("starters không được khai trùng")
        return value

    @model_serializer(mode="wrap")
    def _serialize(self, handler):
        value = handler(self)
        # Không khai `interaction`/`budget`/`connector_scopes` thì không ghi: Template cũ giữ nguyên nội dung/digest.
        if self.interaction is None:
            value.pop("interaction", None)
        if self.budget is None:
            value.pop("budget", None)
        if not self.connector_scopes:
            value.pop("connector_scopes", None)
        if self.reasoning_effort is None:
            value.pop("reasoning_effort", None)
        if self.mascot_color is None:
            value.pop("mascot_color", None)
        if not self.starters:
            value.pop("starters", None)
        return value


# Spec 063 §3 (C1): đường dẫn file trong thư mục skill (tương đối, `/` phân tách). `scripts/` và `assets/` là file nhị phân
# hoặc text nằm trong kho blob; file còn lại (`references/…`, `LICENSE.txt`…) là text lưu trong nội dung Template.
# Mỗi đoạn bắt đầu bằng chữ/số/_ (không file ẩn, không `..`), tối đa 5 tầng.
SKILL_FILE_PATH = r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,127}(?:/[A-Za-z0-9_][A-Za-z0-9._-]{0,127}){0,4}$"
SkillFilePath = Annotated[str, StringConstraints(pattern=SKILL_FILE_PATH, max_length=300)]
SKILL_ENTRY_FILE = "SKILL.md"
# Thư mục con của skill có byte nằm trong kho blob (manifest `{path, sha256, size}` trong nội dung Template).
SKILL_BLOB_DIRS = ("scripts", "assets")


def is_skill_blob_path(path: str) -> bool:
    return path.split("/", 1)[0] in SKILL_BLOB_DIRS and "/" in path


class SkillFile(_Model):
    """File `scripts/`/`assets/` của skill (Spec 063 §3): byte trong kho blob theo (org, sha256), ở đây chỉ manifest."""

    path: SkillFilePath
    sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    size: int = Field(ge=0)

    @field_validator("path")
    @classmethod
    def _blob_dir(cls, value: str) -> str:
        if not is_skill_blob_path(value):
            raise ValueError(f"file blob của skill phải nằm trong {' hoặc '.join(d + '/' for d in SKILL_BLOB_DIRS)}")
        return value


class Skill(_Model):
    """Skill = hướng dẫn quy trình (ADR 003): không phải tool, không cấp quyền, không mang credential.

    Spec 063 §3 (C1): skill là **thư mục** `skills/<skill_id>/` theo layout Agent Skills của Anthropic — `SKILL.md`
    (front matter YAML `skill_id`, `name`, `description`, `required_tools` + thân Markdown là `instructions`) và tùy chọn
    `references/` (text), `scripts/`, `assets/`. File text ngoài `scripts/`/`assets/` (vd `references/x.md`, `LICENSE.txt`)
    nằm trong `references` (path → nội dung, version cùng Template, sửa được ở màn Template); `scripts/`/`assets/` nằm
    trong kho blob (Spec 064), nội dung Template chỉ giữ manifest `files`. Hai field rỗng thì không ghi (Template/skill cũ
    dạng file phẳng `skills/<skill_id>.md` giữ nguyên nội dung/digest).
    """

    skill_id: Slug
    name: NonEmpty
    # Khi nào dùng skill; hiển thị cho người chọn skill và cho model.
    description: NonEmpty
    # Tool built-in skill cần; agent bind skill phải được bind đủ các tool này.
    required_tools: tuple[ToolId, ...] = ()
    instructions: NonEmpty
    references: dict[SkillFilePath, str] = Field(default_factory=dict)
    files: tuple[SkillFile, ...] = ()

    @field_validator("name", "description", "instructions")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("không được để trống")
        return value

    @field_validator("references")
    @classmethod
    def _text_paths(cls, value: dict[str, str]) -> dict[str, str]:
        for path in value:
            if path == SKILL_ENTRY_FILE or is_skill_blob_path(path):
                raise ValueError(f"'{path}': SKILL.md là thân skill; scripts/, assets/ nằm trong files (kho blob)")
        return value

    @model_validator(mode="after")
    def _unique_paths(self) -> "Skill":
        paths = [item.path for item in self.files]
        if len(set(paths)) != len(paths):
            raise ValueError("files: path trùng")
        return self

    @model_serializer(mode="wrap")
    def _serialize(self, handler):
        value = handler(self)
        if not self.references:
            value.pop("references", None)
        if not self.files:
            value.pop("files", None)
        return value

    @property
    def size_bytes(self) -> int:
        """Tổng byte của thư mục skill (SKILL.md ước theo thân + mọi file) để áp trần mỗi skill."""
        return (len(self.instructions.encode()) + sum(len(text.encode()) for text in self.references.values())
                + sum(item.size for item in self.files))

    def file_list(self) -> list[tuple[str, int]]:
        """(path, byte) của mọi file ngoài SKILL.md, theo path."""
        items = [(path, len(text.encode())) for path, text in self.references.items()]
        items += [(item.path, item.size) for item in self.files]
        return sorted(items)

    @property
    def prompt_text(self) -> str:
        """Văn bản đưa vào prompt (và pin vào snapshot): tên, khi nào dùng, rồi thân hướng dẫn.

        Cap kích thước skill tính trên chuỗi này.
        """
        return f"{self.name}\nKhi dùng: {self.description}\n\n{self.instructions}"


class Source(_Model):
    connector: NonEmpty
    params: dict[str, ParamValue] = Field(default_factory=dict)


class Corpus(_Model):
    """Nguồn và chiến lược là hai trục độc lập (ADR 010 §2)."""

    corpus_id: Slug
    description: NonEmpty
    source: Source
    # `outline` (Spec 053): mục lục section nạp đầu run, model đọc section qua `knowledge_read(section_refs)`.
    strategy: Literal["full_context", "indexed", "outline"]
    max_tokens: int | None = Field(default=None, gt=0)
    top_k: int | None = Field(default=None, gt=0)
    min_similarity: float | None = Field(default=None, ge=0, le=1)
    readers: tuple[Slug, ...] = ()
    # Approval rule "corpus nhạy cảm" (Phase H): truy xuất corpus này dừng chờ requester duyệt trước
    # khi chạy (một lần mỗi run). Chỉ hỗ trợ `indexed` (truy xuất qua knowledge_search; `outline` chưa hỗ trợ).
    requires_approval: bool = False

    @model_validator(mode="after")
    def _strategy_fields(self) -> "Corpus":
        if self.strategy in ("full_context", "outline"):
            # `outline` dùng `max_tokens` như full_context: trần cỡ tài liệu, vượt là lỗi khi nạp (Spec 053 §1).
            if self.max_tokens is None:
                raise ValueError(f"{self.strategy} cần max_tokens")
            if self.top_k is not None or self.min_similarity is not None:
                raise ValueError("top_k/min_similarity chỉ dùng cho indexed")
        else:
            if self.top_k is None:
                raise ValueError("indexed cần top_k")
            if self.max_tokens is not None:
                raise ValueError("max_tokens chỉ dùng cho full_context/outline")
        return self


class ToolSourceDisplay(_Model):
    """Cách hiện kết quả của tool như một nguồn cho người đọc (sửa đổi Spec 050, 04/10/2026). Chỉ để hiển thị: không
    đổi quyền, citation hay view gửi model.

    - `kind`: `data` (mặc định) = dữ liệu làm bằng chứng; `document` = tool đọc tài liệu (Docs, file văn bản); `lookup` =
      tra cứu cấu trúc/danh mục (describe, schema, tìm/liệt kê file), web ẩn.
    - `title`: tên đọc được của dữ liệu ("Tình trạng xe"); không khai → mệnh đề đầu của `description`.
    - `name_arg` + `value_titles`: arg chọn bảng/view của lời gọi và tên đọc được theo giá trị (giá trị có dấu `.` tra cả
      phần sau dấu chấm cuối) — tên khớp thay cho `title`.
    - `scope_args`: arg phạm vi đưa vào tiêu đề theo thứ tự (giá trị lồng/JSON → các giá trị lá; mốc ISO → giờ ngày).
    Mốc dữ liệu lấy từ metadata kết quả (`data_as_of`/`as_of`) nếu tool trả."""

    kind: Literal["data", "document", "lookup"] = "data"
    title: Annotated[str, StringConstraints(min_length=1, max_length=80)] | None = None
    name_arg: Annotated[str, StringConstraints(min_length=1, max_length=64)] | None = None
    value_titles: dict[Annotated[str, StringConstraints(min_length=1, max_length=128)],
                       Annotated[str, StringConstraints(min_length=1, max_length=80)]] = Field(
        default_factory=dict, max_length=100)
    scope_args: tuple[Annotated[str, StringConstraints(min_length=1, max_length=64)], ...] = Field(
        default=(), max_length=10)


# Built-in có cách hiện nguồn cố định (sandbox = phép tính, corpus = tài liệu, file đính kèm, memory): không khai `source`.
_FIXED_SOURCE_TOOLS = frozenset({"knowledge_search", "knowledge_read", "sandbox_run", "files_list", "files_read",
                                 "files_save", "memory", "calendar_find_free_slots", "template_request_change",
                                 "plan_update", "routine_list", "routine_create", "routine_update", "routine_delete",
                                 "notify", "ticket_create", "ticket_list", "ticket_read", "ticket_comment",
                                 "ticket_update_status", "template_read", "trace_read", "template_update", "admin_overview",
                                 "run_list", "approval_list", "connector_status", "audit_search", "browser",
                                 "computer"})
# Built-in không có connector/params: nguồn, sandbox, file, kế hoạch và yêu cầu sửa Template là của platform.
_PLATFORM_TOOLS = {
    "knowledge_search": "lấy nguồn từ corpora.yaml", "knowledge_read": "lấy nguồn từ corpora.yaml",
    "sandbox_run": "là sandbox của platform", "files_list": "là file hội thoại của platform",
    "files_read": "là file hội thoại / file đính kèm của platform", "files_save": "là file hội thoại của platform",
    "template_request_change": "là tool của platform (yêu cầu sửa Template)",
    "plan_update": "là tool của platform (kế hoạch / thẻ bước của yêu cầu)",
    "memory": "là kho của platform theo (org, agent)",
    "routine_list": "là routine của platform", "routine_create": "là routine của platform",
    "routine_update": "là routine của platform", "routine_delete": "là routine của platform",
    "notify": "là thông báo của platform",
    # Spec 065: ticket và công cụ của trợ lý quản trị.
    "ticket_create": "là ticket của platform", "ticket_list": "là ticket của platform",
    "ticket_read": "là ticket của platform", "ticket_comment": "là ticket của platform",
    "ticket_update_status": "là ticket của platform", "template_read": "là Template của platform",
    "trace_read": "là trace của platform", "template_update": "là Template của platform",
    # Spec 065 (sửa đổi 13/10/2026): công cụ đọc ngang các tab của màn Quản trị.
    "admin_overview": "là số liệu quản trị của platform", "run_list": "là danh sách run của platform",
    "approval_list": "là danh sách phê duyệt của platform", "connector_status": "là trạng thái kết nối của platform",
    "audit_search": "là audit của platform",
    # Spec 170: máy tính của agent (phiên, chính sách mạng của org).
    "browser": "là trình duyệt của platform", "computer": "là máy tính desktop của platform",
}
# Spec 063: tên built-in cũ → tên mới, chỉ để báo lỗi rõ khi nạp Template/cấu hình cũ (gợi ý, không phải alias).
RENAMED_BUILTIN_TOOLS = {
    "retrieve_evidence": ("knowledge_search", "knowledge_read"), "code_sandbox": ("sandbox_run",),
    "conversation_files": ("files_list", "files_read", "files_save"), "read_file": ("files_read",),
    "read_metrics": ("metrics_query",), "plan": ("plan_update",), "find_meeting_time": ("calendar_find_free_slots",),
    "template_change": ("template_request_change",), "load_skill": ("skill_load",),
    # Spec 084: thẻ HTML gọi là artifact.
    "widget_render": ("artifact_render",),
}


def renamed_tool_hint(tool_id: str) -> str | None:
    """Câu báo lỗi cho tool_id built-in đã đổi tên (Spec 063, 084; None = không phải tên cũ)."""
    new = RENAMED_BUILTIN_TOOLS.get(tool_id)
    if new is None:
        return None
    spec = "Spec 084" if tool_id == "widget_render" else "Spec 063"
    return f"tool `{tool_id}` đổi tên thành {'/'.join(f'`{item}`' for item in new)} ({spec})"
# Spec 057 §4: `calendar_find_free_slots` khai đúng một tham số — mục danh mục connector `user_oauth` (tài khoản Google cá nhân)
# mà platform hỏi khối bận (`directory:<connector_id>`).
MEETING_CONNECTOR_PARAM = "calendar_connector"


# Spec 091 §3: đường duyệt của effect — `human` luôn chờ người; `auto` qua bộ duyệt tự động ở chế độ Tự động.
ApprovalRoute = Literal["human", "auto"]
AttendeeField = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")]


class ToolBinding(_Model):
    """Binding tool → connector.

    Built-in: `metrics_query` cần connector nguồn số liệu, `knowledge_search`/`knowledge_read` đi qua corpus nên không
    có connector, `sandbox_run` (Spec 024) là sandbox chạy code của platform, `files_list`/`files_read`/`files_save`
    (Spec 026, 031) là file của hội thoại, nên cũng không có connector. Tool ID
    khác là tool connector (ADR 011 D2, Spec 012 §1), bắt buộc khai connector loại `tool` (hiện là `mcp`);
    manifest discover được nằm ở `Template.tool_manifests`, không khai tay.

    `result` (Spec 024 §2): `context` (mặc định) = kết quả tool vào context của model như trước; `file` = kết quả
    lưu thành file của run (đưa vào sandbox), model chỉ thấy tóm tắt + `file_id`. Validator chỉ nhận `file` cho
    tool connector đọc (R/RX). Không khai (`context`) thì không ghi, để nội dung/digest Template cũ không đổi.
    """

    tool_id: ToolId
    description: str = ""
    connector: str | None = None
    params: dict[str, ParamValue] = Field(default_factory=dict)
    result: Literal["context", "file"] = "context"
    # Sửa đổi Spec 050 (04/10/2026): tiêu đề/loại nguồn cho người đọc. Không khai thì không ghi (digest cũ không đổi).
    source: ToolSourceDisplay | None = None
    # Spec 091 §2–§3 (chỉ tool ghi): tool ghi bind cho agent là effect ngầm. `approval` ghi đè đường duyệt suy ra từ
    # annotation (`human` = luôn người; `auto` = bộ duyệt tự động ở chế độ Tự động); `attendee_field` như của effect
    # (Spec 057 §5). Không khai thì không ghi (digest cũ không đổi).
    approval: ApprovalRoute | None = None
    attendee_field: AttendeeField | None = None

    @model_validator(mode="after")
    def _connector_by_tool(self) -> "ToolBinding":
        if self.source is not None and self.tool_id in _FIXED_SOURCE_TOOLS:
            raise ValueError(f"{self.tool_id} có cách hiện nguồn cố định của platform, không khai source")
        hint = renamed_tool_hint(self.tool_id) if not self.connector else None
        if hint is not None:
            raise ValueError(hint)
        if self.tool_id in _PLATFORM_TOOLS and (self.connector is not None or self.params):
            raise ValueError(f"{self.tool_id} {_PLATFORM_TOOLS[self.tool_id]}, không khai connector/params")
        if self.tool_id == "calendar_find_free_slots":
            ref = self.params.get(MEETING_CONNECTOR_PARAM)
            if (self.connector is not None or set(self.params) != {MEETING_CONNECTOR_PARAM}
                    or not isinstance(ref, str) or not re.match(r"^directory:[a-z][a-z0-9-]{0,62}$", ref)):
                raise ValueError("calendar_find_free_slots là tool của platform: không khai connector, params chỉ có "
                                 f"{MEETING_CONNECTOR_PARAM}: directory:<connector_id> (mục user_oauth của danh mục)")
        if self.tool_id in RESERVED_TOOL_IDS:
            raise ValueError(f"tool_id '{self.tool_id}' là tên dành riêng của platform")
        if self.tool_id == "metrics_query" and not self.connector:
            raise ValueError("metrics_query cần connector")
        if self.tool_id not in BUILTIN_TOOLS and not self.connector:
            raise ValueError(f"tool '{self.tool_id}' không phải built-in nên cần connector (ví dụ mcp)")
        return self

    @model_serializer(mode="wrap")
    def _serialize(self, handler):
        value = handler(self)
        if self.result == "context":
            value.pop("result", None)
        if self.source is None:
            value.pop("source", None)
        if self.approval is None:
            value.pop("approval", None)
        if self.attendee_field is None:
            value.pop("attendee_field", None)
        return value


class ToolManifest(_Model):
    """Manifest một tool connector, discover lúc seed/validate (Spec 012 §3, ADR 011 D2).

    Lưu trong nội dung Template version nên tính vào digest; run pin version nên cũng pin manifest.
    `server_origin` là origin đã resolve từ `server_ref` lúc discover (research §3: định danh server
    bằng URL, không bằng tên); lúc chạy URL hiện hành phải cùng origin. `description` và
    `annotations` do server khai: chỉ ghi nhận, không cấp quyền hay hạ risk tier.
    """

    tool_id: ToolId
    connector: Literal["mcp"]
    server_origin: NonEmpty
    remote_tool: NonEmpty
    description: str = ""
    input_schema: dict[str, Any]
    input_schema_digest: NonEmpty
    annotations: dict[str, Any] = Field(default_factory=dict)


class InteractionRule(_Model):
    """Ai được giao việc cho ai; `requires_approval` bổ sung cho rule nền 'ngoài chuỗi phải duyệt'."""

    rule_id: Slug
    assigner: MemberRef
    assignee: MemberRef
    requires_approval: bool


class EvidenceRequirement(_Model):
    tool: ToolId
    status: NonEmpty

    @model_validator(mode="after")
    def _status_of_tool(self) -> "EvidenceRequirement":
        # Tool connector có chung tập status; tool có được bind hay không do validate kiểm.
        allowed = TOOL_STATUSES.get(self.tool, CONNECTOR_TOOL_STATUSES)
        if self.status not in allowed:
            raise ValueError(f"status của {self.tool} phải thuộc {sorted(allowed)}")
        return self


class EvidenceRule(_Model):
    """Loại claim bắt buộc có evidence trả về trong chính run (ADR 010 §6).

    `metric` là observation mang số liệu; `observation`/`hypothesis` theo Report của harness.
    """

    rule_id: Slug
    claim_type: Literal["metric", "observation", "hypothesis"]
    require: tuple[EvidenceRequirement, ...] = Field(min_length=1)
    on_missing: Literal["block", "add_limitation"]
    message: NonEmpty


class AssignToRoleApproval(_Model):
    """Approval rule "giao việc cho role" (Phase H): mọi human task (và effect) giao cho member giữ
    `role` phải được requester duyệt trước, kể cả khi người nhận nằm trong chuỗi của requester.

    v1 chỉ có hai loại approval rule: rule này (`rules.yaml` `approval_rules`) và corpus nhạy cảm
    (`corpora.yaml` `requires_approval`). Rule là sàn: agent không bỏ qua được, chỉ được xin thêm.
    """

    kind: Literal["assign_to_role"]
    role: Slug


class Rules(_Model):
    investigate_gate: bool = False
    interactions: tuple[InteractionRule, ...] = ()
    evidence: tuple[EvidenceRule, ...] = ()
    approval_rules: tuple[AssignToRoleApproval, ...] = ()


class Trigger(_Model):
    """Routine hằng ngày: schedule `HH:MM` theo timezone IANA, giống bảng `routines`."""

    trigger_id: Slug
    kind: Literal["routine"] = "routine"
    schedule: Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
    timezone: NonEmpty
    target: Slug
    task_content: NonEmpty

    @field_validator("timezone")
    @classmethod
    def _iana(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("timezone phải là IANA timezone hợp lệ") from exc
        return value


# Nội dung task luôn có title + summary (bảng tasks, notification); field khác tùy effect.
TASK_CONTENT_FIELDS = ("title", "summary")


class Effect(_Model):
    """Effect của Template (Spec 009 §5, Spec 022 §2).

    - `kind: task` (mặc định): "gửi task/notification tới role". `payload_schema` là JSON Schema (tập con,
      xem `domain.payload_schema`) của nội dung task `{title, summary, **fields}`; bắt buộc `recipient_role`.
    - `kind: tool`: gọi một tool MCP ghi (tier W/X) đúng một lần sau khi con người duyệt. `tool` là `tool_id`
      trong `tools.yaml`; schema đối số lấy từ `input_schema` của manifest đã pin (không khai tay), nên
      `recipient_role`/`payload_schema` không được khai.

    `requires_approval` giữ cho tương thích về sau (mặc định `true` từ Spec 091); validate từ chối `false` (ADR 009:
    phê duyệt trước mọi effect). Field của `kind: tool` không được ghi khi là effect task, nên Template cũ giữ nguyên
    nội dung/digest.

    Đường duyệt (Spec 091 §3, ADR 017): `approval` (`human` / `auto`) ghi đè đường suy ra — effect task gửi chính
    requester → `auto`, người khác → `human`; effect tool theo `openWorldHint` của tool. `always_ask_human` (Spec 054 §7,
    cũ) nghĩa là `human`. Không khai thì không ghi (digest Template cũ không đổi).

    Từ Spec 091, tool ghi bind trong `tools` của agent là effect `kind: tool` ngầm (`template.effects.tool_effect`);
    mục `kind: tool` khai ở đây vẫn được nhận (Template cũ) và thắng effect ngầm của cùng tool.

    `attendee_field` (Spec 057 §5, chỉ `kind: tool`): tên đối số của tool chứa danh sách email người được mời (chuỗi JSON
    mảng email, như `attendees` của tool Calendar). Platform kiểm mọi email đó là email Google đã liên kết của người
    trong org (Q12) khi đề xuất và ngay trước khi gọi tool (`attendee_not_in_org`); thẻ duyệt hiện tên người được mời.
    Không khai thì không ghi (digest Template cũ không đổi).

    `wake_agent_on_result` (Spec 085, chỉ `kind: task`): khi người nhận gửi kết quả (`done`/`cannot_do`) cho task effect
    tạo, platform mở một lượt mới cho agent của request gốc trong hội thoại gốc, kết quả là dữ liệu. Đọc từ effect đã pin
    của run đề xuất. Mặc định `false` và không ghi khi `false` (digest Template cũ không đổi).
    """

    effect_type: EffectType
    kind: Literal["task", "tool"] = "task"
    tool: ToolId | None = None
    recipient_role: Slug | None = None
    requires_approval: bool = True
    always_ask_human: bool = False
    approval: ApprovalRoute | None = None
    wake_agent_on_result: bool = False
    description: str = ""
    payload_schema: dict[str, Any] | None = None
    attendee_field: AttendeeField | None = None

    @field_validator("payload_schema")
    @classmethod
    def _object_schema(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return value
        issues = schema_issues(value)
        properties = value.get("properties", {}) if isinstance(value, dict) else {}
        required = value.get("required", []) if isinstance(value, dict) else []
        for name in TASK_CONTENT_FIELDS:
            field = properties.get(name) if isinstance(properties, dict) else None
            if not isinstance(field, dict) or field.get("type") != "string" or name not in required:
                issues.append(f"phải khai '{name}' kiểu string và nằm trong required (nội dung task)")
        if issues:
            raise ValueError("payload_schema: " + "; ".join(issues))
        return value

    @model_validator(mode="after")
    def _fields_by_kind(self) -> "Effect":
        if self.kind == "task":
            if self.tool is not None:
                raise ValueError("tool chỉ dùng với kind: tool")
            if self.attendee_field is not None:
                raise ValueError("attendee_field chỉ dùng với kind: tool")
            if self.recipient_role is None or self.payload_schema is None:
                raise ValueError("effect kind: task cần recipient_role và payload_schema")
        else:
            if self.tool is None:
                raise ValueError("effect kind: tool cần tool (tool_id trong tools.yaml, tier W hoặc X)")
            if self.wake_agent_on_result:
                raise ValueError("wake_agent_on_result chỉ dùng với kind: task (effect tool không có người nhận gửi "
                                 "kết quả)")
            if self.recipient_role is not None or self.payload_schema is not None:
                raise ValueError("effect kind: tool không khai recipient_role/payload_schema "
                                 "(schema lấy từ input_schema của manifest đã pin)")
        return self

    @model_serializer(mode="wrap")
    def _serialize(self, handler):
        value = handler(self)
        if not self.always_ask_human:
            value.pop("always_ask_human", None)  # Spec 054: không khai thì không ghi (digest Template cũ không đổi)
        if self.approval is None:
            value.pop("approval", None)  # Spec 091: như trên
        if self.attendee_field is None:
            value.pop("attendee_field", None)  # Spec 057: như trên
        if not self.wake_agent_on_result:
            value.pop("wake_agent_on_result", None)  # Spec 085: như trên
        # Effect task giữ đúng hình dạng cũ (nội dung/digest Template không đổi); effect tool không có field task.
        if self.kind == "task":
            value.pop("kind", None)
            value.pop("tool", None)
        else:
            value.pop("recipient_role", None)
            value.pop("payload_schema", None)
        return value


class Room(_Model):
    """Phòng của Template (Spec 055 §1, `rooms.yaml`): nhóm chat nhiều người + nhiều agent.

    Thành viên là người đang giữ một role trong `roles` (theo Template hiện hành, không có bảng participant) và vẫn cần
    `conversation.read`; tin không nhắc @ đi tới `lead`. Chỉ là cấu hình, không cấp quyền: chạy agent vẫn cần
    `agent.execute` của người gửi. Validator kiểm role/agent tồn tại, `lead ∈ agents`, agent khác lead nằm trong
    `delegates` của lead (`template.validate`).
    """

    id: Slug
    name: NonEmpty
    roles: tuple[Slug, ...] = Field(min_length=1)
    agents: tuple[Slug, ...] = Field(min_length=1)
    lead: Slug


# Spec 068 §2 (tên theo Spec 084): artifact dùng chung của org — `artifacts/<artifact_key>.artifact.html`, cùng định dạng
# file `artifact_render` lưu.
ARTIFACTS_DIR = "artifacts"
ARTIFACT_FILE_SUFFIX = ".artifact.html"
# Cỡ khởi đầu của widget (ô trên lưới workspace) khi đặt artifact lên workspace.
WidgetSize = Literal["s", "m", "l"]


class ArtifactFile(_Model):
    """File artifact của Template: byte (cả dòng đầu `<!--cai-artifact …-->`) trong kho blob theo (org, sha256), ở đây chỉ manifest."""

    path: Annotated[str, StringConstraints(pattern=r"^artifacts/[a-z0-9][a-z0-9-]{0,62}\.artifact\.html$")]
    sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    size: int = Field(ge=0)


class ArtifactSource(_Model):
    """Nguồn số liệu làm mới được của artifact (Spec 068 §7): tool đọc `tool_id` của agent `agent_id` với `args` — công thức
    platform gọi lại khi người xem bấm Làm mới, theo quyền của người xem. `key` là khoá của số liệu trong `caiCard.data`.
    Chỉ là công thức, không cấp quyền: gate `tool.execute` + `source.read` chạy lúc làm mới."""

    key: Annotated[str, StringConstraints(pattern=ARTIFACT_DATA_KEY)]
    agent_id: Slug
    tool_id: ToolId
    args: dict[str, Any] = Field(default_factory=dict)


class TemplateArtifact(_Model):
    """Artifact dùng chung (Spec 068 §2): HTML tĩnh do agent hoặc người viết, member thêm vào workspace của mình.

    Chỉ là cấu hình hiển thị, không cấp quyền dữ liệu nào. `roles` rỗng = mọi member thấy; có `roles` = chỉ người giữ một
    trong các role đó (Q3). `artifact_key` = tên file bỏ đuôi `.artifact.html`; các field còn lại khai ở dòng đầu của file.
    `sources` (Spec 068 §7.2, tùy chọn): nguồn số liệu làm mới được; không khai thì không ghi, để nội dung/digest Template
    cũ không đổi.
    """

    artifact_key: Slug
    title: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    description: Annotated[str, StringConstraints(max_length=500)] = ""
    default_size: WidgetSize = "m"
    default_in_workspace: bool = False
    roles: tuple[Slug, ...] = ()
    sources: tuple[ArtifactSource, ...] = Field(default=(), max_length=ARTIFACT_MAX_SOURCES)
    file: ArtifactFile

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("không được để trống")
        return value

    @model_validator(mode="after")
    def _file_matches_key(self) -> "TemplateArtifact":
        if self.file.path != f"{ARTIFACTS_DIR}/{self.artifact_key}{ARTIFACT_FILE_SUFFIX}":
            raise ValueError(f"file.path phải là {ARTIFACTS_DIR}/{self.artifact_key}{ARTIFACT_FILE_SUFFIX}")
        if len(set(self.roles)) != len(self.roles):
            raise ValueError("roles: role khai trùng")
        if len({source.key for source in self.sources}) != len(self.sources):
            raise ValueError("sources: key khai trùng")
        return self

    @model_serializer(mode="wrap")
    def _serialize(self, handler):
        value = handler(self)
        if not self.description:
            value.pop("description", None)
        if not self.roles:
            value.pop("roles", None)
        if not self.sources:
            value.pop("sources", None)
        return value


class TemplateMeta(_Model):
    """Phần đầu của Template đã dựng cho một org (`template_versions.content`, Spec 087 §4): `format_version: 2` và `org_id`.

    Thư mục Template (`template.yaml`) là định nghĩa, khai bằng `DefinitionMeta` (định dạng 3, không có `org_id`).
    """

    format_version: Literal[2]
    template_id: TemplateId
    org_id: Slug
    name: NonEmpty
    description: str = ""


# Spec 087 §3: định nghĩa Template (thư mục `templates/<name>/`, `template_defs.content`) dùng định dạng 3.
DEFINITION_FORMAT_VERSION = 3
SlotName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,62}$")]


class Slot(_Model):
    """Giá trị riêng của nơi dùng (Spec 087 §3), dùng trong định nghĩa dưới dạng `slot:NAME`; org điền khi ghim version.

    `drive_folder`/`drive_file`: id Drive literal hoặc `env:NAME` (dev local). Slot tùy chọn chưa điền bị bỏ khỏi danh
    sách khi dựng; chỗ nhận một giá trị (`folder_id`) chỉ dùng được slot bắt buộc.
    """

    type: Literal["drive_folder", "drive_file", "text"]
    required: bool = True
    description: str = ""


class DefinitionMeta(_Model):
    """Nội dung `template.yaml` của định nghĩa (Spec 087 §3): không có `org_id`; resource của org dùng `org:self`."""

    format_version: Literal[3]
    template_id: TemplateId
    name: NonEmpty
    description: str = ""
    slots: dict[SlotName, Slot] = Field(default_factory=dict)
    # Spec 047: phạm vi mặc định theo connector cho agent không tự khai `connector_scopes` của connector đó.
    default_scopes: dict[ConnectorId, ConnectorScope] = Field(default_factory=dict)

    @field_validator("default_scopes")
    @classmethod
    def _defaults_limited(cls, value: dict[str, ConnectorScope]) -> dict[str, ConnectorScope]:
        return limited_defaults(value)


class Template(TemplateMeta):
    """Template đã gộp đủ file; `files` giữ nội dung `fixtures/` và `eval/` theo đường dẫn tương đối.

    `skills` giữ skill đã parse từ `skills/*.md` (không nằm trong `files`). `tool_manifests` do
    discovery ghi lúc seed/validate (Spec 012 §3), không đọc từ file nào của thư mục Template.

    `shared_instructions` (Spec 048): nội dung `AGENTS.md` ở gốc thư mục Template — quy ước chung của team, đứng trước
    instructions riêng của mọi agent trong Template. Chỉ là chỉ dẫn, không cấp quyền. Rỗng = không có file; khi đó
    không ghi vào nội dung, để Template cũ giữ nguyên nội dung/digest.
    """

    roles: tuple[Role, ...] = ()
    agents: tuple[AgentMember, ...] = ()
    corpora: tuple[Corpus, ...] = ()
    tools: tuple[ToolBinding, ...] = ()
    rules: Rules = Rules()
    triggers: tuple[Trigger, ...] = ()
    effects: tuple[Effect, ...] = ()
    skills: tuple[Skill, ...] = ()
    tool_manifests: tuple[ToolManifest, ...] = ()
    files: dict[str, str] = Field(default_factory=dict)
    shared_instructions: str = ""
    # Spec 055 §1: phòng (`rooms.yaml`, tùy chọn). Rỗng thì không ghi, để Template cũ giữ nguyên nội dung/digest.
    rooms: tuple[Room, ...] = ()
    # Spec 068 §2: artifact dùng chung (`artifacts/`, tùy chọn). Rỗng thì không ghi, để Template cũ giữ nguyên nội
    # dung/digest; HTML nằm trong kho blob như file `assets/` của skill, ở đây chỉ manifest.
    artifacts: tuple[TemplateArtifact, ...] = ()
    # Spec 047: phạm vi mặc định (`template.yaml`) cho agent không khai `connector_scopes` của connector. Rỗng thì không
    # ghi, để Template cũ giữ nguyên nội dung/digest.
    default_scopes: dict[ConnectorId, ConnectorScope] = Field(default_factory=dict)

    @field_validator("default_scopes")
    @classmethod
    def _defaults_limited(cls, value: dict[str, ConnectorScope]) -> dict[str, ConnectorScope]:
        return limited_defaults(value)
    # Spec 063 §3 (C1) + Spec 068 §2: byte của file `scripts/`/`assets/` của skill và file `artifacts/` (sha256 → byte)
    # do loader đọc từ thư mục Template; không nằm trong nội dung (JSON) — lúc ghi version (`template.store`), byte vào kho
    # blob theo org. Template dựng từ DB không có byte (đã nằm trong kho).
    _skill_blobs: dict[str, bytes] = PrivateAttr(default_factory=dict)

    def skill_blob_digests(self) -> set[str]:
        """sha256 của mọi file `scripts/`/`assets/` của skill trong version này (GC giữ các blob này)."""
        return {item.sha256 for skill in self.skills for item in skill.files}

    def artifact_blob_digests(self) -> set[str]:
        """sha256 của mọi file `artifacts/` trong version này (Spec 068 §2)."""
        return {artifact.file.sha256 for artifact in self.artifacts}

    def blob_digests(self) -> set[str]:
        """Mọi digest version này tham chiếu trong kho blob (ghi vào `template_blobs`)."""
        return self.skill_blob_digests() | self.artifact_blob_digests()

    def skill_blob(self, digest: str) -> bytes | None:
        """Byte loader đã đọc cho digest — file skill hoặc file artifact (None = Template dựng từ DB, byte nằm trong kho)."""
        return self._skill_blobs.get(digest)

    def with_skill_blobs(self, blobs: dict[str, bytes]) -> "Template":
        """Gắn byte file skill / file artifact (loader gọi); trả chính Template."""
        self._skill_blobs.update(blobs)
        return self

    @model_serializer(mode="wrap")
    def _serialize(self, handler):
        value = handler(self)
        if not self.shared_instructions:
            value.pop("shared_instructions", None)
        if not self.rooms:
            value.pop("rooms", None)
        if not self.artifacts:
            value.pop("artifacts", None)
        if not self.default_scopes:
            value.pop("default_scopes", None)
        return value

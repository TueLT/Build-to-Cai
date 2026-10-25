"""Quy ước ID nguồn của evidence (Spec 012 §4.6).

Nguồn Template (`metrics_query`, corpus) dùng chính ID binding làm `source_id`, và quyền `source.read`
kiểm trên đúng ID đó. Kết quả tool connector (MCP) là nguồn theo **từng lần gọi**:
`source_id = mcp:<tool_id>:<call_id>`, để citation và source viewer trỏ đúng nội dung đã trả về. Quyền đọc
kết quả vẫn kiểm trên nguồn của tool (`source.read` trên `<tool_id>`, grant `tool:<tool_id>`), nên mọi
chỗ kiểm `source.read` quy đổi ID bằng `source_resource_id` trước khi authorize.

Lần chạy code trong sandbox (Spec 024 §4) cũng là nguồn theo từng lần gọi: `source_id = sandbox:<call_id>`
(`call_id` do provider cấp). Quyền đọc kiểm trên tool built-in `sandbox_run` (`source.read` trên `sandbox_run`, sinh
từ binding như tool khác); đầu vào của lần chạy (file của run) được kiểm thêm ở Context Builder.

File người dùng tải lên hội thoại (Spec 026) là nguồn `file:<file_id>`. Quyền đọc **không** đi qua grant của Template:
requester phải còn đọc được hội thoại chứa file, file chưa bị xóa, và (với run) file phải được đưa cho run đó (đính kèm
tin nhắn/reply của run, hoặc truyền qua `input_refs` của assignment). `PlatformServices.authorize` kiểm riêng nhánh này.

Memory của agent (persistent memory, F16) là nguồn theo từng **bản ghi**: `source_id =
memory:<path>@<revision>` (vd `memory:/memories/MEMORY.md@3`). Quyền đọc kiểm trên tool built-in `memory`
(`source.read` trên `memory`, sinh từ binding như `sandbox_run`); nội dung do agent tự ghi, không phải dữ liệu
nguồn thật của org.

Máy tính của agent (Spec 170 §5–§7) là nguồn theo từng **hành động**: `browser:<action_id>` (trang web agent đọc) và
`computer:<action_id>` (màn hình desktop). Quyền đọc kiểm trên chính tool (`source.read` trên `browser`/`computer`, sinh
từ binding); source viewer dựng lại từ trace hành động (URL, tiêu đề, ảnh chụp).

Tool ID chỉ gồm chữ thường/số/gạch dưới và corpus ID là slug, nên tiền tố `mcp:`/`sandbox:`/`file:`/`memory:`/`browser:`/
`computer:` không trùng nguồn khác.
"""

import re

MCP_SOURCE_PREFIX = "mcp:"
_MCP_SOURCE = re.compile(r"^mcp:([a-z][a-z0-9_]{0,62}):([0-9a-f]{32})$")
SANDBOX_SOURCE_PREFIX = "sandbox:"
SANDBOX_TOOL_ID = "sandbox_run"
# `call_id` của provider (OpenAI: `ci_...`); giới hạn ký tự để ID dùng được trong path URL.
_SANDBOX_SOURCE = re.compile(r"^sandbox:([A-Za-z0-9_-]{1,128})$")


FILE_SOURCE_PREFIX = "file:"
# `file_id` của file hội thoại do platform cấp (`cf_<uuid hex>`).
_FILE_SOURCE = re.compile(r"^file:(cf_[0-9a-f]{32})$")

# Tool built-in memory (F16); resource của `source.read` cho mọi nguồn `memory:`.
MEMORY_TOOL_ID = "memory"
MEMORY_SOURCE_PREFIX = "memory:"
# `<path>` giữ nguyên dạng chuẩn hóa (`/memories/…`, không ký tự `@`); revision do platform cấp phát triển đơn điệu.
_MEMORY_SOURCE = re.compile(r"^memory:(/memories/.+)@([0-9]+)$")


# Spec 170: tool built-in của máy tính agent; `action_id` do platform cấp (`ca_<hex>`).
COMPUTER_SOURCE_TOOLS = ("browser", "computer")
_COMPUTER_SOURCE = re.compile(r"^(browser|computer):(ca_[0-9a-f]{16,32})$")


def computer_source_id(tool: str, action_id: str) -> str:
    return f"{tool}:{action_id}"


def parse_computer_source_id(source_id: str) -> tuple[str, str] | None:
    """(tool, action_id) của nguồn máy tính; None nếu không phải ID nguồn máy tính hợp lệ."""
    match = _COMPUTER_SOURCE.match(source_id)
    return (match.group(1), match.group(2)) if match else None


def memory_source_id(path: str, revision: int) -> str:
    return f"{MEMORY_SOURCE_PREFIX}{path}@{revision}"


def parse_memory_source_id(source_id: str) -> tuple[str, int] | None:
    """`(path, revision)` của nguồn memory; None nếu không phải ID nguồn memory hợp lệ."""
    match = _MEMORY_SOURCE.match(source_id)
    return (match.group(1), int(match.group(2))) if match else None


def file_source_id(file_id: str) -> str:
    return f"{FILE_SOURCE_PREFIX}{file_id}"


def parse_file_source_id(source_id: str) -> str | None:
    """`file_id` của nguồn file hội thoại; None nếu không phải ID nguồn file hợp lệ."""
    match = _FILE_SOURCE.match(source_id)
    return match.group(1) if match else None


def mcp_source_id(tool_id: str, call_id: str) -> str:
    return f"{MCP_SOURCE_PREFIX}{tool_id}:{call_id}"


def parse_mcp_source_id(source_id: str) -> tuple[str, str] | None:
    """(tool_id, call_id) của nguồn MCP; None nếu không phải ID nguồn MCP hợp lệ."""
    match = _MCP_SOURCE.match(source_id)
    return (match.group(1), match.group(2)) if match else None


def sandbox_source_id(call_id: str) -> str:
    return f"{SANDBOX_SOURCE_PREFIX}{call_id}"


def parse_sandbox_source_id(source_id: str) -> str | None:
    """`call_id` của nguồn sandbox; None nếu không phải ID nguồn sandbox hợp lệ."""
    match = _SANDBOX_SOURCE.match(source_id)
    return match.group(1) if match else None


SANDBOX_LOCATOR_PREFIX = "sandbox://"
_INPUTS_MARK = "?inputs="


def sandbox_locator(call_id: str, inputs: list[str]) -> str:
    """Locator của lần chạy code: `sandbox://<call_id>?inputs=<source_id>,<source_id>` (nguồn tạo ra file đầu vào)."""
    return f"{SANDBOX_LOCATOR_PREFIX}{call_id}{_INPUTS_MARK}{','.join(inputs)}"


def sandbox_locator_inputs(locator: object) -> list[str]:
    """Nguồn đầu vào ghi trong locator của lần chạy code; locator khác dạng → rỗng."""
    if not isinstance(locator, str) or not locator.startswith(SANDBOX_LOCATOR_PREFIX) or _INPUTS_MARK not in locator:
        return []
    return [item for item in locator.split(_INPUTS_MARK, 1)[1].split(",") if item]


def source_resource_id(source_id: str) -> str:
    """Resource của `source.read` cho một source_id; ID dạng `mcp:`/`sandbox:` sai hình dạng giữ nguyên (fail closed)."""
    parsed = parse_mcp_source_id(source_id)
    if parsed:
        return parsed[0]
    if parse_memory_source_id(source_id):
        return MEMORY_TOOL_ID
    computer = parse_computer_source_id(source_id)
    if computer:
        return computer[0]
    return SANDBOX_TOOL_ID if parse_sandbox_source_id(source_id) else source_id


# --- Nguồn hiển thị cho người đọc (sửa đổi Spec 050, 04/10/2026) ---
#
# `messages.source_refs` (và `source_views` trong output run) mang thêm field hiển thị trên từng SourceRef: `title`,
# `source_kind`, `derived_from` (cây hai cấp mà web dựng), và với **báo cáo của agent con** (`source_kind =
# "agent_report"`) thêm `agent_id`, `assignment_id`, `message_id`. Báo cáo là nút của cây, không phải nguồn dữ liệu:
# `source_id = report:<assignment_id>`, `provider = "agent"`. Không có grant `source.read` cho nó — người xem đọc được báo
# cáo khi đọc được mọi nguồn nó dựa trên (các nguồn đó nằm cùng danh sách phẳng), nên mọi chỗ kiểm quyền nguồn bỏ qua
# ref báo cáo (`is_report_source`). History đưa vào model chỉ nhận SourceRef thuần (`evidence_refs`).

REPORT_SOURCE_PREFIX = "report:"
REPORT_PROVIDER = "agent"
# Khóa trong `runs.output` chứa danh sách nguồn hiển thị của message kết quả (`harness.runtime.source_views`).
SOURCE_VIEWS_KEY = "source_views"
# Field của SourceRef (harness, Spec 006 §2); field khác là phần hiển thị.
SOURCE_REF_FIELDS = ("source_id", "connection_ref", "provider", "locator", "source_version", "content_hash",
                     "citation_ref", "synthetic", "access_ref")
SOURCE_VIEW_FIELDS = ("title", "source_kind", "derived_from", "agent_id", "assignment_id", "message_id")


def report_source_id(assignment_id: str) -> str:
    return f"{REPORT_SOURCE_PREFIX}{assignment_id}"


def is_report_source(value: object) -> bool:
    """Ref (dict) hoặc source_id là nút "báo cáo của agent con" (không phải nguồn dữ liệu)."""
    if isinstance(value, dict):
        return value.get("provider") == REPORT_PROVIDER or is_report_source(value.get("source_id"))
    return isinstance(value, str) and value.startswith(REPORT_SOURCE_PREFIX)


def evidence_refs(refs: object) -> list[dict]:
    """SourceRef thuần từ `messages.source_refs`: bỏ nút báo cáo và field hiển thị (history, kiểm quyền, handle)."""
    out = []
    for ref in refs if isinstance(refs, (list, tuple)) else []:
        if isinstance(ref, dict) and not is_report_source(ref):
            out.append({key: value for key, value in ref.items() if key not in SOURCE_VIEW_FIELDS})
    return out

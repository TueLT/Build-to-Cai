"""Quy ước ID nguồn của evidence (Spec 012 §4.6).

Nguồn Template (`read_metrics`, corpus) dùng chính ID binding làm `source_id`, và quyền `source.read`
kiểm trên đúng ID đó. Kết quả tool connector (MCP) là nguồn theo **từng lần gọi**:
`source_id = mcp:<tool_id>:<call_id>`, để citation và source viewer trỏ đúng nội dung đã trả về. Quyền đọc
kết quả vẫn kiểm trên nguồn của tool (`source.read` trên `<tool_id>`, grant `tool:<tool_id>`), nên mọi
chỗ kiểm `source.read` quy đổi ID bằng `source_resource_id` trước khi authorize.

Tool ID chỉ gồm chữ thường/số/gạch dưới và corpus ID là slug, nên tiền tố `mcp:` không trùng nguồn khác.
"""

import re

MCP_SOURCE_PREFIX = "mcp:"
_MCP_SOURCE = re.compile(r"^mcp:([a-z][a-z0-9_]{0,62}):([0-9a-f]{32})$")


def mcp_source_id(tool_id: str, call_id: str) -> str:
    return f"{MCP_SOURCE_PREFIX}{tool_id}:{call_id}"


def parse_mcp_source_id(source_id: str) -> tuple[str, str] | None:
    """(tool_id, call_id) của nguồn MCP; None nếu không phải ID nguồn MCP hợp lệ."""
    match = _MCP_SOURCE.match(source_id)
    return (match.group(1), match.group(2)) if match else None


def source_resource_id(source_id: str) -> str:
    """Resource của `source.read` cho một source_id; ID dạng `mcp:` sai hình dạng giữ nguyên (fail closed)."""
    parsed = parse_mcp_source_id(source_id)
    return parsed[0] if parsed else source_id

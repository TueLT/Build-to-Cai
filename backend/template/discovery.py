"""Discover manifest tool connector lúc seed/validate (Spec 012 §3, ADR 011 D2).

Với mỗi binding `mcp` trong `tools.yaml`: resolve server từ env (allowlist, HTTPS, chặn địa chỉ nội
bộ), `initialize` + `tools/list`, lấy manifest của đúng `remote_tool` (tên, mô tả, `inputSchema`,
annotations) rồi ghi vào `Template.tool_manifests`, tính vào digest của version. Không có server hay
tool không tồn tại là lỗi validate có đường dẫn trường; không có fallback. Tính hợp lệ của manifest
(tập con schema, `destructiveHint`) do `template.validate` kiểm cho mọi Template (kể cả đọc từ DB).

Credential (`auth_ref`) chỉ dùng cho header HTTP của phiên discover, không vào manifest hay lỗi.

Tool ghi (tier W/X, Spec 022 §1): binding phải trỏ `directory:<id>` của mục danh mục `allow_write: true`; không thì
lỗi ở `tools[i].params.risk_tier` (trần của deployment, Template không vượt được) và không discover.
"""

from typing import Any

from pydantic import ValidationError

from domain.canonical import content_digest
from integrations.mcp_client import (
    McpCallError, McpSettings, check_egress, check_write_allowed, connector_settings, list_tools, resolve_server,
    tool_annotations,
)
from template.connectors import McpParams
from template.errors import Issue, field_path
from template.model import BUILTIN_TOOLS, Template, ToolManifest
from template.validate import TOOLS_FILE


def discover_manifest(tool_id: str, params: McpParams, *, environment: str | None = None,
                      settings: McpSettings | None = None) -> ToolManifest:
    """Manifest của một binding; lỗi → `McpCallError` (field = tham số binding liên quan)."""
    check_write_allowed(params)
    target = resolve_server(params, environment=environment)
    check_egress(target, environment=environment)
    tools = list_tools(target, connector_settings(params, settings))
    remote = next((tool for tool in tools if tool.name == params.remote_tool), None)
    if remote is None:
        raise McpCallError("config_error", f"MCP server không có tool '{params.remote_tool}'", field="remote_tool")
    if not isinstance(remote.input_schema, dict):
        raise McpCallError("config_error", f"inputSchema của '{params.remote_tool}' không phải object",
                           field="remote_tool")
    return manifest_from_tool(tool_id, target.origin, remote)


def manifest_from_tool(tool_id: str, origin: str, remote: Any) -> ToolManifest:
    """Manifest từ một tool của `tools/list` (tên, mô tả, inputSchema object, annotations)."""
    schema = remote.input_schema
    return ToolManifest(
        tool_id=tool_id, connector="mcp", server_origin=origin, remote_tool=remote.name,
        description=remote.description or "", input_schema=schema, input_schema_digest=content_digest(schema),
        annotations=tool_annotations(remote),
    )


def discover_tool_manifests(template: Template, *, environment: str | None = None,
                            settings: McpSettings | None = None) -> tuple[Template, list[Issue]]:
    """Template kèm manifest mới discover cho mọi binding `mcp`, cùng danh sách lỗi (file + trường)."""
    manifests: list[ToolManifest] = []
    issues: list[Issue] = []
    for index, binding in enumerate(template.tools):
        if binding.connector != "mcp" or binding.tool_id in BUILTIN_TOOLS:
            continue  # built-in bind mcp là lỗi connector/usage, báo ở validate_template
        try:
            params = McpParams.model_validate(binding.params)
        except ValidationError:
            continue  # lỗi tham số báo ở validate_template với đúng đường dẫn trường
        try:
            manifests.append(discover_manifest(binding.tool_id, params, environment=environment, settings=settings))
        except McpCallError as error:
            issues.append(Issue(TOOLS_FILE, field_path(("tools", index, "params", error.field)), error.message))
    return template.model_copy(update={"tool_manifests": tuple(manifests)}), issues

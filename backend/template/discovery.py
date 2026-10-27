"""Discover manifest tool connector lúc seed/validate (Spec 012 §3, ADR 011 D2).

Với mỗi binding `mcp` trong `tools.yaml`: resolve server từ env (allowlist, HTTPS, chặn địa chỉ nội
bộ), `initialize` + `tools/list`, lấy manifest của đúng `remote_tool` (tên, mô tả, `inputSchema`,
annotations) rồi ghi vào `Template.tool_manifests`, tính vào digest của version. Không có server hay
tool không tồn tại là lỗi validate có đường dẫn trường; không có fallback. Tính hợp lệ của manifest
(tập con schema, `destructiveHint`) do `template.validate` kiểm cho mọi Template (kể cả đọc từ DB).

Credential (`auth_ref`) chỉ dùng cho header HTTP của phiên discover, không vào manifest hay lỗi.

Tool ghi (tier W/X, Spec 022 §1): binding phải trỏ `directory:<id>` của mục danh mục `allow_write: true`; không thì
lỗi ở `tools[i].params.risk_tier` (trần của deployment, Template không vượt được). Spec 091 §1: binding không khai
`risk_tier` được điền tier suy ra từ annotation của tool (`default_tier`, tool đọc không thấp hơn tier R/RX của mục danh
mục); trần ghi kiểm sau khi biết tier (`tools/list` chỉ đọc, không gọi tool).

Phạm vi tài nguyên (Spec 039, `scope_issues`): agent khai `connector_scopes` cho connector mà nó dùng, hoặc Template khai
`default_scopes` (Spec 047) cho connector mà tool của Template dùng, thì mục danh mục phải khai `resource_scope`; binding khai `allowed_folders` trỏ mục có `resource_scope` thì header của mục phải là header
thư mục (`X-Cai-Allowed-Folders`). Mục `unrestricted` (Spec 163 §2) không cần `resource_scope` nhưng không hợp lệ trên mục
danh mục `required: true`. Kiểm cùng lúc với discover vì cần danh mục của deployment.

Mục ẩn (`listed: false`, Spec 175 §6): binding mới trỏ mục ẩn là lỗi `connector_not_listed` ở `server_ref`. Chỉ kiểm lúc
đọc định nghĩa từ file (seed/validate); version đã ghim trong DB (binding cũ `directory:google-personal`) chạy tiếp.
"""

from typing import Any

from pydantic import ValidationError

from domain.canonical import content_digest
from integrations.mcp_client import (
    ALLOWED_FOLDERS_HEADER, McpCallError, McpSettings, check_egress, check_tool_family, check_write_allowed,
    connector_settings, directory_entry,
    list_tools, resolve_server, tool_annotations,
)
from template.connectors import McpParams, default_tier
from template.errors import Issue, field_path
from template.model import BUILTIN_TOOLS, Template, ToolManifest
from template.validate import TEMPLATE_FILE, TOOLS_FILE, agent_connectors, agent_file, binding_connector


def discover_manifest(tool_id: str, params: McpParams, *, environment: str | None = None,
                      settings: McpSettings | None = None) -> ToolManifest:
    """Manifest của một binding; lỗi → `McpCallError` (field = tham số binding liên quan)."""
    entry = directory_entry(params)
    if entry is not None and not entry.listed:
        raise McpCallError("connector_not_listed", f"connector_not_listed: connector '{entry.connector_id}' là mục ẩn "
                                                   "của danh mục (listed: false), chỉ Template version cũ đã ghim còn "
                                                   "dùng; bind tool của mục đang hiện", field="server_ref")
    check_tool_family(params)
    if params.risk_tier is not None:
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


def schema_compatible(manifest: ToolManifest, live: Any) -> bool:
    """inputSchema hiện tại của server còn khớp manifest đã pin (Spec 012 §4.3)?

    Spec 130 §9.5: server **thêm** thuộc tính tùy chọn (ví dụ đối số `account` của connector nhiều tài khoản) không phải
    drift: lời gọi vẫn validate theo schema đã pin nên thuộc tính mới chưa dùng được cho tới khi admin pin lại. Đổi, xóa
    thuộc tính, đổi `required` hay mọi khóa khác vẫn là drift."""
    if not isinstance(live, dict):
        return False
    if content_digest(live) == manifest.input_schema_digest:
        return True
    pinned = manifest.input_schema
    if {key: value for key, value in pinned.items() if key != "properties"} != \
            {key: value for key, value in live.items() if key != "properties"}:
        return False
    old, new = pinned.get("properties") or {}, live.get("properties") or {}
    if not isinstance(old, dict) or not isinstance(new, dict):
        return False
    return all(new.get(name) == schema for name, schema in old.items())


def discover_tool_manifests(template: Template, *, environment: str | None = None,
                            settings: McpSettings | None = None) -> tuple[Template, list[Issue]]:
    """Template kèm manifest mới discover cho mọi binding `mcp`, cùng danh sách lỗi (file + trường)."""
    manifests: list[ToolManifest] = []
    issues: list[Issue] = []
    tools = list(template.tools)
    for index, binding in enumerate(template.tools):
        if binding.connector != "mcp" or binding.tool_id in BUILTIN_TOOLS:
            continue  # built-in bind mcp là lỗi connector/usage, báo ở validate_template
        try:
            params = McpParams.model_validate(binding.params)
        except ValidationError:
            continue  # lỗi tham số báo ở validate_template với đúng đường dẫn trường
        try:
            manifest = discover_manifest(binding.tool_id, params, environment=environment, settings=settings)
            if params.risk_tier is None:
                # Spec 091 §1: điền tier suy ra, rồi mới kiểm trần ghi của deployment.
                entry = directory_entry(params)
                tier = default_tier(manifest.annotations, entry.risk_tier if entry is not None else None)
                params = params.model_copy(update={"risk_tier": tier})
                check_write_allowed(params)
                binding = binding.model_copy(update={"params": {**binding.params, "risk_tier": tier}})
            manifests.append(manifest)
        except McpCallError as error:
            issues.append(Issue(TOOLS_FILE, field_path(("tools", index, "params", error.field)), error.message))
        tools[index] = binding
    return template.model_copy(update={"tools": tuple(tools), "tool_manifests": tuple(manifests)}), issues


def scope_issues(template: Template) -> list[Issue]:
    """Phạm vi tài nguyên khớp danh mục connector của deployment (Spec 039); danh mục sai → lỗi ở trường liên quan."""
    from integrations.mcp_directory import DirectoryError, load_directory

    connectors = {connector for agent in template.agents for connector in agent.connector_scopes}
    connectors |= set(template.default_scopes)
    connectors |= {binding_connector(b) for b in template.tools if b.params.get("allowed_folders")} - {None}
    if not connectors:
        return []
    try:
        directory = load_directory()
    except DirectoryError as error:
        return [Issue(TOOLS_FILE, "tools", str(error))]
    issues: list[Issue] = []
    for agent in template.agents:
        used = agent_connectors(template, agent)
        for connector, scope in agent.connector_scopes.items():
            entry = directory.get(connector)
            if scope.unrestricted:
                # Spec 163 §2: không giới hạn thì không cần resource_scope; mục bắt buộc phạm vi thì không miễn được.
                if entry is not None and entry.resource_scope is not None and entry.resource_scope.required:
                    issues.append(Issue(agent_file(agent.member_id), f"connector_scopes.{connector}.unrestricted",
                                        f"connector '{connector}' bắt buộc phạm vi {entry.resource_scope.kind} "
                                        "(danh mục required: true): khai read/write thay vì unrestricted"))
                continue
            if connector in used and (entry is None or entry.resource_scope is None):
                issues.append(Issue(agent_file(agent.member_id), f"connector_scopes.{connector}",
                                    f"connector '{connector}' không khai resource_scope trong danh mục connector của "
                                    "deployment: không giới hạn phạm vi được"))
    # Spec 047: mặc định áp cho mọi agent dùng connector mà không tự khai (kể cả agent tạo sau), nên kiểm khi Template
    # có tool của connector, không theo từng agent.
    used = {binding_connector(binding) for binding in template.tools}
    for connector in template.default_scopes:
        entry = directory.get(connector)
        if connector in used and (entry is None or entry.resource_scope is None):
            issues.append(Issue(TEMPLATE_FILE, f"default_scopes.{connector}",
                                f"connector '{connector}' không khai resource_scope trong danh mục connector của "
                                "deployment: không giới hạn phạm vi được"))
    for index, binding in enumerate(template.tools):
        connector = binding_connector(binding)
        entry = directory.get(connector) if connector else None
        declaration = entry.resource_scope if entry is not None else None
        if binding.params.get("allowed_folders") and declaration is not None \
                and declaration.header != ALLOWED_FOLDERS_HEADER:
            issues.append(Issue(TOOLS_FILE, field_path(("tools", index, "params", "allowed_folders")),
                                f"connector '{connector}' giới hạn phạm vi {entry.resource_scope.kind}, không phải thư "
                                "mục: khai phạm vi ở connector_scopes của agent"))
    return issues

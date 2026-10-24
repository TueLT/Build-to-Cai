"""Phạm vi tài nguyên hiệu lực của một lời gọi tool connector (Spec 039).

Tool khai **một lần** trong `tools.yaml`; phạm vi tài nguyên (ví dụ thư mục Drive) gắn với agent (`connector_scopes`)
như policy, platform tính phạm vi hiệu lực **mỗi lần gọi** và chuyển cho server bằng header của mục danh mục — giống
MCP gateway: danh mục tool dùng chung, quyền theo agent, đánh giá policy theo lời gọi, server nhận grant đã thu hẹp.

Phạm vi hiệu lực = giao (theo id đã resolve) của các lớp có khai:

1. Agent gọi tool: `connector_scopes[<connector_id>].read` cho tool đọc (R/RX), `.write` cho tool ghi (W/X, kể cả bản
   xem trước của tool ghi). Agent đã khai connector nhưng danh sách của chế độ đó rỗng → từ chối. Agent không khai
   connector thì dùng `default_scopes[<connector_id>]` của Template (Spec 047, lớp `default`); mục riêng thay hẳn mặc
   định, không giao với mặc định. Mục `unrestricted: true` (Spec 163 §2) = agent cố ý không giới hạn: không lớp agent,
   không dùng mặc định, và không tính là "Template đã khai phạm vi" cho connector.
2. Binding (cách cũ, Spec 032): `allowed_folders` của binding vẫn áp như trước.

Requester và task không mang phạm vi tài nguyên riêng: chúng là cổng quyền `tool.execute`/`source.read` (requester ∩
agent ∩ scope, kiểm trước bước này). Delegation không tăng quyền vì agent con chỉ dùng phạm vi của chính nó và
requester phải có `agent.execute` trên agent con; phạm vi của agent cha không được truyền xuống.

Fail closed:
- Không lớp nào khai mà connector bắt buộc phạm vi (danh mục `required: true`, thắng cả `unrestricted`) hoặc Template
  đã khai phạm vi cho connector ở bất kỳ agent nào (hoặc ở `default_scopes`) mà agent không khai `unrestricted` →
  `scope_required` (agent mới tạo/chưa khai không được gọi không giới hạn).
- Giao rỗng → `scope_denied`.
- Agent khai phạm vi cho connector mà mục danh mục không khai `resource_scope`, hoặc biến `env:` chưa đặt →
  `config_error`.
Không lớp nào khai và connector không bắt buộc → không gửi header (hành vi trước Spec 039).
"""

from dataclasses import dataclass

from integrations.mcp_client import ALLOWED_FOLDERS_HEADER, McpCallError, resolve_drive_refs
from template.connectors import McpParams
from template.model import AgentMember, Template

READ, WRITE = "read", "write"


@dataclass(frozen=True)
class EffectiveScope:
    """Phạm vi gửi cho server: `values` None = không gửi header (không giới hạn)."""

    header: str
    values: tuple[str, ...] | None
    # Lớp đã áp (`agent` hoặc `default`, `binding`) — cho audit/test; không chứa id tài nguyên.
    layers: tuple[str, ...] = ()


class ScopeDenied(Exception):
    """Lời gọi bị từ chối trước khi gửi: `code` là `scope_required` hoặc `scope_denied` (mã ổn định)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def access_mode(params: McpParams) -> str:
    """Tool ghi (W/X) dùng phạm vi ghi; tool đọc (R/RX) dùng phạm vi đọc. Theo tier Template khai, không theo server."""
    return WRITE if params.writes else READ


def scoped_connectors(template: Template) -> frozenset[str]:
    """Connector mà Template đã khai phạm vi (có giới hạn) ở ít nhất một agent hoặc ở `default_scopes` (opt-in theo
    Template); mục `unrestricted` không tính (Spec 163 §2)."""
    return frozenset({connector for agent in template.agents
                      for connector, scope in agent.connector_scopes.items() if not scope.unrestricted}
                     | set(template.default_scopes))


def unrestricted(agent: AgentMember | None, connector_id: str | None) -> bool:
    """Agent khai `connector_scopes.<connector>.unrestricted: true` (Spec 163 §2)."""
    scope = agent.connector_scopes.get(connector_id) if agent is not None and connector_id is not None else None
    return scope is not None and scope.unrestricted


def agent_scope_refs(agent: AgentMember | None, connector_id: str | None, mode: str) -> tuple[str, ...] | None:
    """Tham chiếu (chưa resolve) agent khai cho connector + chế độ; None = agent không khai connector."""
    if agent is None or connector_id is None:
        return None
    scope = agent.connector_scopes.get(connector_id)
    if scope is None or scope.unrestricted:
        return None
    return tuple(scope.write if mode == WRITE else scope.read)


def default_scope_refs(template: Template, connector_id: str | None, mode: str) -> tuple[str, ...] | None:
    """Tham chiếu mặc định của Template cho connector + chế độ (Spec 047); None = Template không khai mặc định."""
    scope = template.default_scopes.get(connector_id) if connector_id is not None else None
    if scope is None:
        return None
    return tuple(scope.write if mode == WRITE else scope.read)


def effective_scope(template: Template, agent_id: str, params: McpParams, entry=None) -> EffectiveScope:
    """Phạm vi hiệu lực của `agent_id` khi gọi tool có tham số `params`; `entry` là mục danh mục của binding (nếu có).

    Raise `ScopeDenied` (từ chối có mã) hoặc `McpCallError("config_error")` (cấu hình sai/thiếu biến)."""
    connector_id = params.directory_id
    declaration = getattr(entry, "resource_scope", None)
    header = declaration.header if declaration is not None else ALLOWED_FOLDERS_HEADER
    mode = access_mode(params)
    agent = next((member for member in template.agents if member.member_id == agent_id), None)
    layers: list[tuple[str, tuple[str, ...]]] = []
    if params.allowed_folders:
        layers.append(("binding", resolve_drive_refs(params.allowed_folders)))
    open_scope = unrestricted(agent, connector_id)
    refs, layer, field = agent_scope_refs(agent, connector_id, mode), "agent", "connector_scopes"
    if refs is None and not open_scope:
        refs, layer, field = default_scope_refs(template, connector_id, mode), "default", "default_scopes"
    if refs is not None:
        if declaration is None:
            raise McpCallError("config_error", f"agent '{agent_id}' có phạm vi ({field}) cho connector '{connector_id}' "
                                               "nhưng mục danh mục không khai resource_scope", field=field)
        if not refs:
            raise ScopeDenied("scope_denied", f"agent '{agent_id}' không có phạm vi {mode} trên connector "
                                              f"'{connector_id}'")
        layers.append((layer, resolve_drive_refs(refs, field=f"{field}.{connector_id}.{mode}")))
    if not layers:
        if declaration is not None and (declaration.required
                                        or (not open_scope and connector_id in scoped_connectors(template))):
            raise ScopeDenied("scope_required", f"agent '{agent_id}' chưa khai phạm vi {declaration.kind} cho connector "
                                                f"'{connector_id}' (connector này bắt buộc phạm vi)")
        return EffectiveScope(header=header, values=None)
    values = layers[0][1]
    for _, other in layers[1:]:
        allowed = set(other)
        values = tuple(value for value in values if value in allowed)
    if not values:
        raise ScopeDenied("scope_denied", "phạm vi của agent và của binding không giao nhau (so theo id)")
    return EffectiveScope(header=header, values=values, layers=tuple(name for name, _ in layers))

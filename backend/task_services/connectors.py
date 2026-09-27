"""Bật/tắt connector MCP trong danh mục của deployment cho một org (Spec 016 §2–§3).

- Quyền: `connector.manage` trên `org:<org_id>` (Template mẫu cấp cho `org-admin`); mọi thao tác qua
  `PlatformServices.authorize` (có audit). Chỉ ở `local`/`test`/`demo`; `production` →
  `demo_configuration_only` như config editor.
- Chỉ bật được server có trong danh mục (`integrations.mcp_directory`); không nhận URL từ người dùng.
- **Xem trước:** `initialize` + `tools/list` qua egress guard của Spec 012 (không gọi tool); trả tool kèm
  `tool_id` sẽ dùng, có bind được không và lý do, cùng `manifest_digest` của danh sách đã xem.
- **Bật:** discover lại, `manifest_digest` phải khớp bản admin đã xem (server đổi giữa hai bước → 409);
  ghi binding `mcp` (`server_ref: directory:<id>`) + manifest đã pin vào Template version mới, audit
  `connector.enabled`. Gắn tool vào agent là việc của editor agent / form tạo agent.
- **Tắt:** gỡ binding + manifest của connector và gỡ tool đó khỏi mọi agent trong cùng Template version
  mới, audit `connector.disabled`. Run đang chạy giữ version đã pin. Validator Template vẫn áp (skill
  hoặc evidence rule còn cần tool → 422, không tự sửa).
- Idempotency-Key bắt buộc (bảng `idempotency_keys`), `expected_template_version` khác version hiện hành
  → 409, như config editor.

Binding thuộc một connector khi `server_ref` là `directory:<id>` hoặc manifest đã pin có origin trùng
origin của mục danh mục (binding `env:` viết tay trong Template, ví dụ `_sample_b`).
"""

import hashlib
import re
from typing import Any

from pydantic import ValidationError
from sqlalchemy import insert, select

from api.errors import ApiError
from domain.canonical import canonical_json, content_digest
from domain.payload_schema import schema_issues
from governance.auth.actions import Action, ResourceType
from integrations.mcp_client import (
    McpCallError, McpSettings, check_egress, list_tools, resolve_server, tool_annotations,
)
from integrations.mcp_directory import DirectoryEntry, DirectoryError, load_directory
from integrations.mcp_probe import ConnectorProbe
from persistence.audit import append_audit
from persistence.schema import idempotency_keys
from runtime_config import ConfigurationError, demo_features_allowed
from task_services.platform import Conflict, Denied, NotFound
from template.connectors import DIRECTORY_REF_PREFIX, McpParams
from template.discovery import manifest_from_tool
from template.errors import TemplateError, TemplateNotConfigured
from template.loader import check_template
from template.model import BUILTIN_TOOLS, Template, ToolBinding
from template.repository import current_pin, load_template
from template.store import TemplateStore, lock_org
from template.validate import destructive_hint

TOOL_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
DEFAULT_PROBE = ConnectorProbe()
_BLOCKED = frozenset({"not_allowed", "egress_blocked"})
_MISCONFIGURED = frozenset({"config_error", "credential_missing"})


def tool_id_for(remote_tool: str) -> str:
    """Tool ID trong cAI suy từ tên tool phía server: chữ thường, ký tự khác `[a-z0-9_]` thành `_`."""
    return re.sub(r"[^a-z0-9_]", "_", remote_tool.lower())


def manifest_digest(tools: list[Any]) -> str:
    """Digest danh sách tool admin đã xem (tên, mô tả, inputSchema, annotations), không phụ thuộc thứ tự."""
    return content_digest(sorted(
        [{"name": tool.name, "description": tool.description or "", "input_schema": tool.input_schema,
          "annotations": tool_annotations(tool)} for tool in tools], key=lambda item: item["name"]))


class ConnectorServices:
    def __init__(self, services, *, probe: ConnectorProbe | None = None):
        self.services = services
        self.engine = services.engine
        self._probe = probe or DEFAULT_PROBE

    # --- Quyền ---

    def _manage(self, caller: str, digest: str):
        context = self.services.viewer(caller)
        if not demo_features_allowed():
            raise Denied("demo_configuration_only")
        self.services.authorize(context, Action.CONNECTOR_MANAGE, ResourceType.CONNECTOR, context.org_id,
                                payload_digest=digest)
        return context

    @staticmethod
    def _directory():
        try:
            return load_directory()
        except DirectoryError as error:
            raise ConfigurationError(str(error)) from None

    def _entry(self, connector_id: str) -> DirectoryEntry:
        entry = self._directory().get(connector_id)
        if entry is None:
            raise NotFound(connector_id)
        return entry

    def _current(self, org_id: str) -> tuple[int, Template]:
        with self.engine.connect() as conn:
            pin = current_pin(conn, org_id)
            if pin is None:
                raise TemplateNotConfigured(org_id)
            return pin.version, load_template(conn, org_id, pin.version)

    # --- Danh mục + trạng thái ---

    def listing(self, caller: str) -> dict[str, Any]:
        context = self._manage(caller, _read_digest("connector.list", "*"))
        version, template = self._current(context.org_id)
        items = []
        for entry in self._directory().connectors:
            bound = owned_tool_ids(template, entry)
            params = McpParams(server_ref=f"{DIRECTORY_REF_PREFIX}{entry.connector_id}", remote_tool="status",
                               auth_ref=entry.auth_ref, risk_tier=entry.risk_tier)
            probe = self._probe.check(context.org_id, params)
            items.append({
                "connector_id": entry.connector_id, "name": entry.name, "description": entry.description,
                "origin": entry.origin, "risk_tier": entry.risk_tier, "enabled": bool(bound),
                "tools": [{"tool_id": tool_id,
                           "remote_tool": _remote_tool(template, tool_id),
                           "bound_agents": sorted(a.member_id for a in template.agents if tool_id in a.tools)}
                          for tool_id in bound],
                "reachability": probe.reachability, "error_code": probe.error_code, "latency_ms": probe.latency_ms,
                "checked_at": probe.checked_at,
            })
        return {"template_version": version, "items": items}

    # --- Xem trước ---

    def _discover(self, entry: DirectoryEntry) -> tuple[str, list[Any]]:
        params = McpParams(server_ref=f"{DIRECTORY_REF_PREFIX}{entry.connector_id}", remote_tool="discover",
                           auth_ref=entry.auth_ref, risk_tier=entry.risk_tier)
        try:
            target = resolve_server(params)
            check_egress(target)
            return target.origin, list_tools(target, McpSettings.from_env())
        except McpCallError as error:
            if error.code in _BLOCKED:
                raise ApiError(422, "connector_not_allowed", error.message) from None
            if error.code in _MISCONFIGURED:
                raise ApiError(422, "connector_misconfigured", error.message) from None
            raise ApiError(503, "connector_unreachable", error.message) from None

    def preview(self, caller: str, connector_id: str) -> dict[str, Any]:
        context = self._manage(caller, _read_digest("connector.preview", connector_id))
        entry = self._entry(connector_id)
        version, template = self._current(context.org_id)
        origin, tools = self._discover(entry)
        return {"connector_id": connector_id, "origin": origin, "template_version": version,
                "manifest_digest": manifest_digest(tools), "enabled": bool(owned_tool_ids(template, entry)),
                "tools": [_preview_item(tool, template) for tool in sorted(tools, key=lambda t: t.name)]}

    # --- Bật ---

    def enable(self, caller: str, connector_id: str, body, idempotency_key: str) -> dict[str, Any]:
        digest = _digest({"operation": "connector.enable", "connector_id": connector_id, **body.model_dump(mode="json")})
        context = self._manage(caller, digest)
        org = context.org_id
        replay = self._replay(org, caller, "connector.enable", idempotency_key, digest)
        if replay is not None:
            return replay
        entry = self._entry(connector_id)
        origin, tools = self._discover(entry)
        if manifest_digest(tools) != body.manifest_digest:
            raise Conflict("Danh sách tool của server đã đổi sau khi xem trước. Xem lại trước khi bật.")
        chosen = list(dict.fromkeys(body.tools))
        by_name = {tool.name: tool for tool in tools}
        with self.engine.begin() as conn:
            lock_org(conn, org)
            replay = self._replay(org, caller, "connector.enable", idempotency_key, digest, conn=conn)
            if replay is not None:
                return replay
            version = self._check_version(conn, org, body.expected_template_version)
            template = load_template(conn, org, version)
            if owned_tool_ids(template, entry):
                raise Conflict(f"Connector '{connector_id}' đã được bật. Ngắt kết nối trước khi bật lại.")
            bindings, manifests = [], []
            for name in chosen:
                tool = by_name.get(name)
                if tool is None:
                    raise ApiError(422, "invalid_configuration", f"server không có tool '{name}'")
                reason = _unbindable_reason(tool, template)
                if reason is not None:
                    raise ApiError(422, "invalid_configuration", f"tool '{name}' không bind được: {reason}")
                tool_id = tool_id_for(name)
                params = {"server_ref": f"{DIRECTORY_REF_PREFIX}{connector_id}", "remote_tool": name,
                          "risk_tier": entry.risk_tier}
                if entry.auth_ref is not None:
                    params["auth_ref"] = entry.auth_ref
                bindings.append(ToolBinding(tool_id=tool_id, connector="mcp", params=params))
                manifests.append(manifest_from_tool(tool_id, origin, tool))
            updated = _validated(Template.model_validate(template.model_dump() | {
                "tools": [*(t.model_dump() for t in template.tools), *(b.model_dump() for b in bindings)],
                "tool_manifests": [*(m.model_dump() for m in template.tool_manifests),
                                   *(m.model_dump() for m in manifests)],
            }))
            new_pin = TemplateStore.append_edited_version(conn, updated, base_version=version, created_by=caller)
            response = _receipt(connector_id, new_pin.version, enabled=True,
                                tool_ids=[b.tool_id for b in bindings], removed_from_agents=[])
            self._remember(conn, org, caller, "connector.enable", idempotency_key, digest, response)
            append_audit(conn, org_id=org, actor_id=caller, event="connector.enabled", resource_type="connector",
                         resource_id=connector_id, decision="allow", reason_code=f"template_version_{new_pin.version}",
                         payload_digest=digest, connector="mcp", target_origin=origin)
        return response

    # --- Tắt ---

    def disable(self, caller: str, connector_id: str, body, idempotency_key: str) -> dict[str, Any]:
        digest = _digest({"operation": "connector.disable", "connector_id": connector_id,
                          **body.model_dump(mode="json")})
        context = self._manage(caller, digest)
        org = context.org_id
        replay = self._replay(org, caller, "connector.disable", idempotency_key, digest)
        if replay is not None:
            return replay
        entry = self._entry(connector_id)
        with self.engine.begin() as conn:
            lock_org(conn, org)
            replay = self._replay(org, caller, "connector.disable", idempotency_key, digest, conn=conn)
            if replay is not None:
                return replay
            version = self._check_version(conn, org, body.expected_template_version)
            template = load_template(conn, org, version)
            removed = set(owned_tool_ids(template, entry))
            if not removed:
                raise Conflict(f"Connector '{connector_id}' chưa được bật.")
            agents, touched = [], []
            for agent in template.agents:
                if removed & set(agent.tools):
                    touched.append(agent.member_id)
                    agent = agent.model_copy(update={"tools": tuple(t for t in agent.tools if t not in removed)})
                agents.append(agent.model_dump())
            updated = _validated(Template.model_validate(template.model_dump() | {
                "tools": [t.model_dump() for t in template.tools if t.tool_id not in removed],
                "tool_manifests": [m.model_dump() for m in template.tool_manifests if m.tool_id not in removed],
                "agents": agents,
            }))
            new_pin = TemplateStore.append_edited_version(conn, updated, base_version=version, created_by=caller)
            response = _receipt(connector_id, new_pin.version, enabled=False, tool_ids=sorted(removed),
                                removed_from_agents=sorted(touched))
            self._remember(conn, org, caller, "connector.disable", idempotency_key, digest, response)
            append_audit(conn, org_id=org, actor_id=caller, event="connector.disabled", resource_type="connector",
                         resource_id=connector_id, decision="allow", reason_code=f"template_version_{new_pin.version}",
                         payload_digest=digest, connector="mcp", target_origin=entry.origin)
        return response

    # --- Nội bộ ---

    @staticmethod
    def _check_version(conn, org: str, expected: int) -> int:
        current = current_pin(conn, org)
        if current is None:
            raise Conflict("Org không còn Template hiện hành. Tải lại trước khi lưu.")
        if expected != current.version:
            raise Conflict("Template đã có version mới. Tải lại trước khi lưu để tránh ghi đè.")
        return current.version

    def _replay(self, org, caller, operation, key, digest, *, conn=None):
        k = idempotency_keys.c
        statement = select(idempotency_keys).where(k.org_id == org, k.requester_id == caller,
                                                   k.operation == operation, k.idempotency_key == key)
        if conn is None:
            with self.engine.connect() as own:
                previous = own.execute(statement).one_or_none()
        else:
            previous = conn.execute(statement).one_or_none()
        if previous is None:
            return None
        if previous.payload_digest != digest:
            raise Conflict("Idempotency-Key đã được dùng cho thao tác khác.")
        return previous.result_ref

    @staticmethod
    def _remember(conn, org, caller, operation, key, digest, response):
        conn.execute(insert(idempotency_keys).values(org_id=org, requester_id=caller, operation=operation,
                                                     idempotency_key=key, payload_digest=digest, result_ref=response))


def owned_tool_ids(template: Template, entry: DirectoryEntry) -> list[str]:
    """Tool ID của các binding `mcp` thuộc mục danh mục (theo `directory:<id>` hoặc origin đã pin)."""
    manifests = {manifest.tool_id: manifest for manifest in template.tool_manifests}
    owned = []
    for binding in template.tools:
        if binding.connector != "mcp":
            continue
        ref = str(binding.params.get("server_ref", ""))
        manifest = manifests.get(binding.tool_id)
        if ref == f"{DIRECTORY_REF_PREFIX}{entry.connector_id}" or (
                manifest is not None and not ref.startswith(DIRECTORY_REF_PREFIX)
                and manifest.server_origin == entry.origin):
            owned.append(binding.tool_id)
    return owned


def _remote_tool(template: Template, tool_id: str) -> str | None:
    binding = next((t for t in template.tools if t.tool_id == tool_id), None)
    return str(binding.params.get("remote_tool")) if binding is not None else None


def _unbindable_reason(tool: Any, template: Template) -> str | None:
    """Lý do (mã ổn định) một tool của server không bind được; None = bind được."""
    tool_id = tool_id_for(tool.name)
    if destructive_hint(tool_annotations(tool)):
        return "destructive_hint"
    if not isinstance(tool.input_schema, dict) or schema_issues(tool.input_schema):
        return "unsupported_schema"
    if not TOOL_ID_RE.match(tool_id):
        return "tool_id_invalid"
    if tool_id in BUILTIN_TOOLS or tool_id in {t.tool_id for t in template.tools}:
        return "tool_id_conflict"
    return None


def _preview_item(tool: Any, template: Template) -> dict[str, Any]:
    reason = _unbindable_reason(tool, template)
    return {"remote_tool": tool.name, "tool_id": tool_id_for(tool.name), "description": tool.description or "",
            "read_only_hint": tool_annotations(tool).get("readOnlyHint"),
            "bindable": reason is None, "reason": reason}


def _validated(template: Template) -> Template:
    try:
        return check_template(template)
    except TemplateError as exc:
        raise ApiError(422, "invalid_configuration", str(exc)) from exc
    except (ValueError, ValidationError) as exc:
        raise ApiError(422, "invalid_configuration", str(exc)) from exc


def _digest(payload) -> str:
    return hashlib.sha256(canonical_json(payload).encode()).hexdigest()


def _read_digest(operation: str, connector_id: str) -> str:
    # `connector.manage` là action effect nên bind digest; xem danh mục/xem trước không ghi gì.
    return _digest({"operation": operation, "connector_id": connector_id})


def _receipt(connector_id, version, *, enabled, tool_ids, removed_from_agents):
    return {"connector_id": connector_id, "template_version": version, "enabled": enabled,
            "tool_ids": list(tool_ids), "removed_from_agents": list(removed_from_agents)}

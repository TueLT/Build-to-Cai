"""Bật/tắt connector MCP trong danh mục của deployment cho một org (Spec 016 §2–§3).

- Quyền: `connector.manage` trên `org:<org_id>` (Template mẫu cấp cho `org-admin`); mọi thao tác qua
  `PlatformServices.authorize` (có audit). Danh mục, xem trước, bật/tắt (ghi Template version) và mọi thao tác tài khoản
  (kết nối, kết nối lại, mặc định, ngắt một tài khoản, tài sản, tài khoản cá nhân) chạy ở mọi môi trường (Spec 130 §9.3,
  Spec 112 §3.8).
- Chỉ bật được server có trong danh mục (`integrations.mcp_directory`); không nhận URL từ người dùng.
- **Xem trước:** `initialize` + `tools/list` qua egress guard của Spec 012 (không gọi tool); trả tool kèm
  `tool_id` sẽ dùng, có bind được không và lý do, cùng `manifest_digest` của danh sách đã xem.
- **Bật:** discover lại, `manifest_digest` phải khớp bản admin đã xem (server đổi giữa hai bước → 409);
  ghi binding `mcp` (`server_ref: directory:<id>`) + manifest đã pin vào Template version mới, audit
  `connector.enabled`. Gắn tool vào agent là việc của editor agent / form tạo agent. Spec 163 §3: bật cộng dồn —
  connector đã có tool thì bật thêm tool mới (tool đã bind có lý do `already_enabled`, chọn lại → 422), vì connector có
  tài khoản không ngắt để bật lại được (Spec 092) và Template có thể bind sẵn tool của connector.
- **Tắt** connector không có tài khoản: gỡ binding + manifest của connector và gỡ tool đó khỏi mọi agent trong cùng
  Template version mới (kể cả effect `kind: tool` trỏ tới tool ghi của connector và effect đó khỏi `effects` của agent,
  Spec 022), audit `connector.disabled`. Run đang chạy giữ version đã pin. Validator Template vẫn áp (skill
  hoặc evidence rule còn cần tool → 422, không tự sửa). Connector có tài khoản: xem dưới (Spec 092).
- Idempotency-Key bắt buộc (bảng `idempotency_keys`), `expected_template_version` khác version hiện hành
  → 409, như config editor.
- **Bật** bind tool với tier suy ra từ annotation (Spec 091 §1, §4; tool đọc không thấp hơn tier R/RX của mục). Tool
  ghi (W/X) chỉ chọn được trên mục `allow_write: true` (không thì `write_tool`); gắn vào agent là effect ngầm, chờ duyệt
  theo đường suy ra (`approval` trong xem trước). Danh mục hiển thị `allow_write` và giới hạn đang áp (Spec 022 §3).

Binding thuộc một connector khi `server_ref` là `directory:<id>` hoặc manifest đã pin có origin trùng
origin của mục danh mục (binding `env:` viết tay trong Template, ví dụ Template fixture test `_sample_b`).

Kết nối tài khoản của org (Spec 018, mục danh mục `org_oauth: true`, giao thức `integrations.mcp_account`):

- **Danh mục** kèm `account` (`not_connected` / `connected` + email / `reauth_required` / `unavailable`), hỏi server
  mỗi lần (không cache) để trạng thái đúng ngay sau khi admin quay về từ màn đăng nhập.
- **Đăng nhập:** `link` xin server authorization URL cho org (state một lần, PKCE); trình duyệt tự đi tiếp. cAI
  không nhận token; server lưu token theo org.
- **Bật** cần tài khoản đang `connected` (409 `connector_account_not_connected`); audit thêm
  `connector.account_linked` (email tài khoản, không token).
- **Tắt** (Spec 092 §1) = chỉ ngắt tài khoản: server thu hồi token với nhà cung cấp và xóa token (Q5); không ghi Template
  version, binding, manifest, tool của agent và effect giữ nguyên (lời gọi tool báo chưa kết nối cho tới khi admin kết
  nối lại). Chưa có tài khoản để ngắt → 409; server không truy cập được → 503, không đổi gì.
- **Đang dùng ở** (`used_elsewhere`, Spec 092 §1): định nghĩa Template khác org sở hữu có binding của connector, agent
  dùng tool của nó và space đang chạy định nghĩa đó, để admin thấy trước khi ngắt.

Nhiều tài khoản (Spec 130 §9): server dựng trên `tools/connector_kit` giữ nhiều tài khoản mỗi connector; danh mục kèm
danh sách tài khoản + sức khỏe (`ok`, `expiring`, `reauth_required`, `missing_scopes`, `rate_limited`, `degraded`) và hành
động gợi ý; admin kết nối thêm, kết nối lại đúng một tài khoản, chọn mặc định, ngắt từng tài khoản (audit
`connector.account_default`, `connector.account_unlinked`). Server cũ chỉ có một tài khoản (`legacy`).

Trần chi tiêu (Spec 135): admin đặt trần tháng cho một tài khoản quảng cáo trong tài sản của tài khoản org; server giữ
trần và chặn lệnh ghi vượt trần (bản xem trước kèm trần, thẻ duyệt hiện); audit `connector.spend_cap_set`.

Chế độ tài khoản (Spec 175): mục có cả tài khoản cá nhân và của tổ chức có một chế độ mỗi org gốc (`org_connector_modes`,
mặc định theo danh mục), admin đổi bằng `set_account_mode` (`connector.manage` ở org gốc, version, Idempotency-Key, audit
`connector.account_mode_changed`; không ngắt tài khoản nào). Chế độ Của từng người: bật không cần tài khoản của tổ chức,
tắt thu hồi tài khoản cá nhân của mọi người; Dùng chung: như tài khoản của tổ chức. Mục `listed: false` không hiện ở danh
sách và không xem trước/bật/đổi chế độ được (binding cũ đã ghim vẫn chạy, tài khoản cá nhân của chính mình vẫn quản lý được).

Tài khoản cá nhân (Spec 032) của người đã liên kết tài khoản Google (Spec 057 §2): cAI gửi email đó làm
`expected_email` — server chỉ nhận đúng tài khoản ấy (sửa 06/10/2026). Đăng nhập không nối sang bước kết nối (Spec
174): người dùng tự kết nối ở Cài đặt › Kết nối hoặc thẻ Kết nối trong hội thoại. Tắt connector cá nhân = thu hồi token của mọi người đã liên kết (Spec 032 Q8),
binding giữ nguyên như connector org (Spec 092).
"""

import hashlib
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, insert, select

from api.errors import ApiError
from domain.canonical import canonical_json, content_digest
from domain.payload_schema import schema_issues
from governance.auth.actions import Action, ResourceType
from integrations.mcp_account import (
    ConnectedAccount, SubjectAccount, account_status, linked_subjects, list_accounts, list_assets, set_default_account,
    set_spend_cap, start_link, start_picker, unlink, worst_health,
)
from integrations.mcp_client import (
    McpCallError, check_egress, connector_settings, entry_limits, list_tools, resolve_server, tool_annotations,
)
from integrations.mcp_directory import PERSONAL, SHARED, DirectoryEntry, DirectoryError, load_directory
from integrations.mcp_probe import ConnectorProbe
from persistence.audit import append_audit
from persistence.connector_modes import StoredMode, stored_modes
from persistence.google_identities import identities_of
from persistence.orgs import root_org
from persistence.schema import idempotency_keys, org_connector_modes, orgs, template_defs
from runtime_config import ConfigurationError
from task_services.platform import Conflict, Denied, NotFound
from template.connectors import DIRECTORY_REF_PREFIX, WRITE_TIERS, McpParams, default_tier, outward
from template.definition import SlotError, parse_slots, probe_values, render_content
from template.discovery import manifest_from_tool
from template.errors import TemplateError, TemplateNotConfigured
from template.loader import check_template, template_from_content
from template.model import BUILTIN_TOOLS, Template, ToolBinding
from template.repository import current_pin, load_template
from template.store import TemplateStore, lock_org

logger = logging.getLogger(__name__)
TOOL_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
# Nhãn tài khoản là email (Google) hay tên/@username (Meta, TikTok): `@hoamai.shop` không phải email.
EMAIL_LABEL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DEFAULT_PROBE = ConnectorProbe()
_BLOCKED = frozenset({"not_allowed", "egress_blocked"})
_MISCONFIGURED = frozenset({"config_error", "credential_missing"})
# Spec 175 §5: chỉ org gốc đổi chế độ tài khoản (space dùng chế độ của org gốc).
MODE_ROOT_ONLY = "account_mode_root_only"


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
        self.services.authorize(context, Action.CONNECTOR_MANAGE, ResourceType.CONNECTOR, context.org_id,
                                payload_digest=digest)
        return context

    def _self(self, caller: str, action: Action, digest: str):
        """Route tự phục vụ của member (Spec 032): `identity.read`/`identity.link` trên principal của chính mình
        (owner rule S2), mọi môi trường (Spec 130 §9.3)."""
        context = self.services.viewer(caller)
        self.services.authorize(context, action, ResourceType.IDENTITY, context.initiator_user_id,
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

    def _listed_entry(self, connector_id: str) -> DirectoryEntry:
        """Spec 175 §1: mục `listed: false` không xem trước/bật/đổi chế độ được (như không có trong danh mục)."""
        entry = self._entry(connector_id)
        if not entry.listed:
            raise NotFound(connector_id)
        return entry

    def _modes(self, org_id: str) -> dict[str, StoredMode]:
        """Chế độ tài khoản admin của org gốc đã chọn (Spec 175 §2)."""
        with self.engine.connect() as conn:
            return stored_modes(conn, org_id)

    def _mode(self, org_id: str, entry: DirectoryEntry) -> str | None:
        stored = self._modes(org_id).get(entry.connector_id)
        return entry.mode_for(stored.mode if stored is not None else None)

    def _connection_org(self, org_id: str) -> str:
        """Org kết nối (Spec 087 §8): tài khoản org và tài khoản cá nhân nằm ở org gốc; space dùng chung."""
        with self.engine.connect() as conn:
            return root_org(conn, org_id)

    def _current(self, org_id: str) -> tuple[int, Template]:
        with self.engine.connect() as conn:
            pin = current_pin(conn, org_id)
            if pin is None:
                raise TemplateNotConfigured(org_id)
            return pin.version, load_template(conn, org_id, pin.version)

    # --- Danh mục + trạng thái ---

    def can_list(self, caller: str) -> bool:
        """Probe có audit cho `GET /me/access` (Spec 140 PR 8b): cùng kiểm quyền với `listing` (phần quản trị Kết nối)."""
        try:
            self._manage(caller, _read_digest("connector.list", "*"))
        except Denied:
            return False
        return True

    def listing(self, caller: str) -> dict[str, Any]:
        context = self._manage(caller, _read_digest("connector.list", "*"))
        version, template = self._current(context.org_id)
        connection = self._connection_org(context.org_id)
        definitions = self._other_definitions(context.org_id, template.template_id)
        modes = self._modes(context.org_id)
        items = []
        for entry in self._directory().connectors:
            if not entry.listed:
                continue
            stored = modes.get(entry.connector_id)
            mode = entry.mode_for(stored.mode if stored is not None else None)
            bound = owned_tool_ids(template, entry)
            params = McpParams(server_ref=f"{DIRECTORY_REF_PREFIX}{entry.connector_id}", remote_tool="status",
                               auth_ref=entry.auth_ref, risk_tier=entry.risk_tier)
            probe = self._probe.check(connection, params)
            items.append({
                "connector_id": entry.connector_id, "name": entry.name, "description": entry.description,
                "origin": entry.origin, "risk_tier": entry.risk_tier, "enabled": bool(bound),
                "tools": [{"tool_id": tool_id,
                           "remote_tool": _remote_tool(template, tool_id),
                           "risk_tier": _binding_tier(template, tool_id),
                           "bound_agents": tool_users(template, tool_id),
                           "bound_effects": sorted(e.effect_type for e in template.effects
                                                   if e.kind == "tool" and e.tool == tool_id),
                           "binding_scope": _binding_scope(template, tool_id)}
                          for tool_id in bound],
                "reachability": probe.reachability, "error_code": probe.error_code, "latency_ms": probe.latency_ms,
                "checked_at": probe.checked_at, "account": _account_view(entry, connection, mode),
                "allow_write": entry.allow_write, "picker": entry.picker, "limits": entry_limits(entry),
                "scope_kind": entry.resource_scope.kind if entry.resource_scope else None,
                "scope_required": bool(entry.resource_scope and entry.resource_scope.required),
                "agent_scopes": agent_scopes(template, entry.connector_id),
                "used_elsewhere": [usage for usage in (connector_usage(item, entry) for item in definitions) if usage],
                "account_modes": list(entry.account_modes), "account_mode": mode,
                "account_mode_version": stored.version if stored is not None else 0,
                "account_mode_editable": len(entry.account_modes) > 1 and connection == context.org_id,
            })
        return {"template_version": version, "items": items}

    # --- Chế độ tài khoản (Spec 175 §5) ---

    def set_account_mode(self, caller: str, connector_id: str, body, idempotency_key: str) -> dict[str, Any]:
        """Đổi chế độ tài khoản của connector cho org gốc; không ngắt tài khoản nào, không xóa đồng ý (Spec 175 §6)."""
        digest = _digest({"operation": "connector.account_mode", "connector_id": connector_id,
                          **body.model_dump(mode="json")})
        context = self._manage(caller, digest)
        org = context.org_id
        if self._connection_org(org) != org:
            raise Denied(MODE_ROOT_ONLY)
        replay = self._replay(org, caller, "connector.account_mode", idempotency_key, digest)
        if replay is not None:
            return replay
        entry = self._listed_entry(connector_id)
        if len(entry.account_modes) < 2 or body.mode not in entry.account_modes:
            raise ApiError(422, "account_mode_unsupported",
                           f"Connector '{connector_id}' không có lựa chọn chế độ tài khoản "
                           f"(chỉ {', '.join(entry.account_modes) or 'không có tài khoản'}).")
        c = org_connector_modes.c
        with self.engine.begin() as conn:
            lock_org(conn, org)
            replay = self._replay(org, caller, "connector.account_mode", idempotency_key, digest, conn=conn)
            if replay is not None:
                return replay
            row = conn.execute(select(c.mode, c.version).where(c.org_id == org, c.connector_id == connector_id)
                               ).one_or_none()
            current = row.version if row is not None else 0
            if body.expected_version != current:
                raise Conflict("Chế độ tài khoản đã được đổi ở nơi khác. Tải lại trước khi đổi.")
            previous = entry.mode_for(row.mode if row is not None else None)
            if row is None:
                conn.execute(insert(org_connector_modes).values(org_id=org, connector_id=connector_id, mode=body.mode,
                                                                version=1, updated_by=caller))
            else:
                conn.execute(org_connector_modes.update().where(c.org_id == org, c.connector_id == connector_id)
                             .values(mode=body.mode, version=current + 1, updated_by=caller, updated_at=func.now()))
            response = {"connector_id": connector_id, "account_mode": body.mode, "account_mode_version": current + 1,
                        "previous_mode": previous}
            self._remember(conn, org, caller, "connector.account_mode", idempotency_key, digest, response)
            append_audit(conn, org_id=org, actor_id=caller, event="connector.account_mode_changed",
                         resource_type="connector", resource_id=connector_id, decision="allow",
                         reason_code=f"{previous}->{body.mode}", payload_digest=digest, connector="mcp",
                         target_origin=entry.origin)
        return response

    def _other_definitions(self, org_id: str, running: str) -> list["OtherDefinition"]:
        """Spec 092 §1: version mới nhất của mọi định nghĩa org sở hữu, trừ Template org đang chạy, dựng thử cho org (như
        màn sửa Template) để đọc binding + agent; kèm tên space đang hoạt động chạy từng định nghĩa. Space không sở hữu
        định nghĩa nào nên luôn rỗng."""
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(template_defs.c.template_id, template_defs.c.version, template_defs.c.content)
                .where(template_defs.c.owner_org_id == org_id, template_defs.c.template_id != running)
                .order_by(template_defs.c.template_id, template_defs.c.version.desc())
                .distinct(template_defs.c.template_id)).all()
            spaces: dict[str, list[str]] = {}
            for template_id, name in conn.execute(
                    select(orgs.c.template_id, orgs.c.name)
                    .where(orgs.c.parent_org_id == org_id, orgs.c.status == "active", orgs.c.template_id.is_not(None))
                    .order_by(orgs.c.name, orgs.c.org_id)):
                spaces.setdefault(template_id, []).append(name)
        found = []
        for row in rows:
            content = dict(row.content)
            try:
                probe = template_from_content(render_content(content, org_id,
                                                             probe_values(parse_slots(content.get("slots")))))
            except (TemplateError, SlotError, ValueError, ValidationError) as error:
                logger.warning("Bỏ qua định nghĩa %s v%s khi liệt kê nơi dùng connector: %s", row.template_id,
                               row.version, type(error).__name__)
                continue
            found.append(OtherDefinition(template_id=row.template_id, name=str(content.get("name") or row.template_id),
                                         version=row.version, template=probe,
                                         spaces=tuple(spaces.get(row.template_id, ()))))
        return found

    # --- Xem trước ---

    def _discover(self, entry: DirectoryEntry, org_id: str) -> tuple[str, list[Any]]:
        params = McpParams(server_ref=f"{DIRECTORY_REF_PREFIX}{entry.connector_id}", remote_tool="discover",
                           auth_ref=entry.auth_ref, risk_tier=entry.risk_tier)
        try:
            target = resolve_server(params, org_id=self._connection_org(org_id))
            check_egress(target)
            return target.origin, list_tools(target, connector_settings(params))
        except McpCallError as error:
            raise _api_error(error) from None

    # --- Kết nối tài khoản của org (Spec 018) ---

    def link(self, caller: str, connector_id: str, account_id: str | None = None) -> dict[str, Any]:
        """Authorization URL để trình duyệt của admin đăng nhập tài khoản cho org (server giữ token). `account_id`
        (Spec 130 §2): kết nối lại đúng tài khoản đó (server từ chối danh tính khác); None = thêm tài khoản."""
        context = self._manage(caller, _digest({"operation": "connector.link", "connector_id": connector_id,
                                                "account_id": account_id}))
        entry = self._entry(connector_id)
        if not entry.org_oauth:
            raise ApiError(422, "connector_oauth_unsupported",
                           f"Connector '{connector_id}' không có luồng kết nối tài khoản (org_oauth) trong danh mục.")
        try:
            url = start_link(entry, self._connection_org(context.org_id), return_hint=connector_id,
                             account_id=account_id)
        except McpCallError as error:
            raise _link_error(error, connector_id, account_id) from None
        return {"connector_id": connector_id, "authorization_url": url}

    # --- Nhiều tài khoản (Spec 130 §9.2) ---

    def accounts(self, caller: str, connector_id: str) -> dict[str, Any]:
        """Các tài khoản org của connector kèm sức khỏe (hỏi server mỗi lần)."""
        context = self._manage(caller, _read_digest("connector.accounts", connector_id))
        entry = self._oauth_entry(connector_id, personal=False)
        items = self._accounts_or_error(entry, self._connection_org(context.org_id), None)
        return _accounts_view(connector_id, items)

    def set_default_account(self, caller: str, connector_id: str, account_id: str) -> dict[str, Any]:
        """Đặt tài khoản org mặc định (tool không truyền `account` dùng tài khoản này); audit `connector.account_default`."""
        digest = _digest({"operation": "connector.account_default", "connector_id": connector_id,
                          "account_id": account_id})
        context = self._manage(caller, digest)
        entry = self._oauth_entry(connector_id, personal=False)
        return self._set_default(context, caller, entry, account_id, None, digest)

    def unlink_account(self, caller: str, connector_id: str, account_id: str) -> dict[str, Any]:
        """Ngắt một tài khoản org: server thu hồi token với nhà cung cấp rồi xóa; binding và tool của agent giữ nguyên."""
        digest = _digest({"operation": "connector.account_unlink", "connector_id": connector_id,
                          "account_id": account_id})
        context = self._manage(caller, digest)
        entry = self._oauth_entry(connector_id, personal=False)
        return self._unlink_one(context, caller, entry, account_id, None, digest)

    def assets(self, caller: str, connector_id: str, account_id: str | None, kind: str | None) -> dict[str, Any]:
        """Tài sản của một tài khoản org (Page, ad account kèm tiền tệ, kênh…) để admin chọn phạm vi và trần chi tiêu."""
        context = self._manage(caller, _digest({"operation": "connector.assets", "connector_id": connector_id,
                                                "account_id": account_id, "kind": kind}))
        entry = self._oauth_entry(connector_id, personal=False)
        return self._assets(context, entry, account_id, kind, None)

    def _assets(self, context, entry: DirectoryEntry, account_id: str | None, kind: str | None,
                subject: str | None) -> dict[str, Any]:
        connector_id = entry.connector_id
        try:
            found, items = list_assets(entry, self._connection_org(context.org_id), account_id=account_id, kind=kind,
                                       subject=subject)
        except McpCallError as error:
            if error.code == "not_found":
                raise NotFound(f"{connector_id}:assets") from None
            if error.code == "not_connected":
                raise ApiError(409, "connector_account_not_connected", error.message) from None
            raise _api_error(error) from None
        return {"connector_id": connector_id, "account_id": found, "assets": items}

    # --- Trần chi tiêu (Spec 135) ---

    def set_spend_cap(self, caller: str, connector_id: str, ad_account_id: str,
                      monthly_cap: float | None) -> dict[str, Any]:
        """Đặt hoặc bỏ (`None`) trần chi tiêu tháng của một tài khoản quảng cáo; audit `connector.spend_cap_set`."""
        digest = _digest({"operation": "connector.spend_cap_set", "connector_id": connector_id,
                          "ad_account_id": ad_account_id, "monthly_cap": monthly_cap})
        context = self._manage(caller, digest)
        entry = self._oauth_entry(connector_id, personal=False)
        try:
            stored = set_spend_cap(entry, self._connection_org(context.org_id), ad_account_id, monthly_cap)
        except McpCallError as error:
            if error.code == "not_found":
                raise NotFound(f"{connector_id}:{ad_account_id}") from None
            if error.code == "invalid_argument":
                raise ApiError(422, "invalid_spend_cap", error.message) from None
            raise _api_error(error) from None
        with self.engine.begin() as conn:
            append_audit(conn, org_id=context.org_id, actor_id=caller, event="connector.spend_cap_set",
                         resource_type="connector_asset", resource_id=ad_account_id[:64], decision="allow",
                         reason_code=entry.connector_id, payload_digest=digest, connector="mcp",
                         target_origin=entry.origin)
        return {"connector_id": connector_id, **stored}

    # --- Chọn file cho tài khoản (Spec 131 §5) ---

    def picker_link(self, caller: str, connector_id: str, account_id: str) -> dict[str, Any]:
        """URL trang chọn file của server (Google Picker) cho một tài khoản org; audit `connector.picker_opened`."""
        context = self._manage(caller, _digest({"operation": "connector.picker", "connector_id": connector_id,
                                                "account_id": account_id}))
        entry = self._picker_entry(connector_id, personal=False)
        return self._picker(context, caller, entry, account_id, None)

    def my_picker_link(self, caller: str, connector_id: str, account_id: str) -> dict[str, Any]:
        """Như `picker_link` cho tài khoản cá nhân của chính caller (identity.link trên chính mình)."""
        context = self._self(caller, Action.IDENTITY_LINK, _digest(
            {"operation": "connector.my.picker", "connector_id": connector_id, "account_id": account_id}))
        entry = self._picker_entry(connector_id, personal=True)
        return self._picker(context, caller, entry, account_id, context.initiator_user_id)

    def my_assets(self, caller: str, connector_id: str, account_id: str | None, kind: str | None) -> dict[str, Any]:
        """Tài sản của một tài khoản cá nhân của chính caller (file Drive đã chọn cho cAI)."""
        context = self._self(caller, Action.IDENTITY_READ, _digest(
            {"operation": "connector.my.assets", "connector_id": connector_id, "account_id": account_id, "kind": kind}))
        entry = self._oauth_entry(connector_id, personal=True)
        return self._assets(context, entry, account_id, kind, context.initiator_user_id)

    def _picker_entry(self, connector_id: str, *, personal: bool) -> DirectoryEntry:
        entry = self._oauth_entry(connector_id, personal=personal)
        if not entry.picker:
            raise ApiError(422, "connector_picker_unsupported",
                           f"Connector '{connector_id}' không có trang chọn file (picker) trong danh mục.")
        return entry

    def _picker(self, context, caller: str, entry: DirectoryEntry, account_id: str,
                subject: str | None) -> dict[str, Any]:
        try:
            link = start_picker(entry, self._connection_org(context.org_id), account_id=account_id,
                                return_hint=entry.connector_id, subject=subject)
        except McpCallError as error:
            if error.code == "not_found":
                raise NotFound(f"{entry.connector_id}:{account_id}") from None
            if error.code == "not_connected":
                raise ApiError(409, "connector_account_not_connected", error.message) from None
            if error.code == "not_configured":
                raise ApiError(409, "connector_picker_not_configured", error.message) from None
            raise _api_error(error) from None
        with self.engine.begin() as conn:
            append_audit(conn, org_id=context.org_id, actor_id=caller, event="connector.picker_opened",
                         resource_type="connector_account", resource_id=account_id, decision="allow",
                         reason_code=entry.connector_id, connector="mcp", target_origin=entry.origin)
        return {"connector_id": entry.connector_id, "account_id": account_id, "picker_url": link.url,
                "expires_in": link.expires_in}

    def my_accounts(self, caller: str, connector_id: str) -> dict[str, Any]:
        context = self._self(caller, Action.IDENTITY_READ, _read_digest("connector.my.accounts", connector_id))
        entry = self._oauth_entry(connector_id, personal=True)
        items = self._accounts_or_error(entry, self._connection_org(context.org_id), context.initiator_user_id)
        return _accounts_view(connector_id, items)

    def my_set_default_account(self, caller: str, connector_id: str, account_id: str) -> dict[str, Any]:
        digest = _digest({"operation": "connector.my.account_default", "connector_id": connector_id,
                          "account_id": account_id})
        context = self._self(caller, Action.IDENTITY_LINK, digest)
        entry = self._oauth_entry(connector_id, personal=True)
        return self._set_default(context, caller, entry, account_id, context.initiator_user_id, digest)

    def my_unlink_one(self, caller: str, connector_id: str, account_id: str) -> dict[str, Any]:
        digest = _digest({"operation": "connector.my.account_unlink", "connector_id": connector_id,
                          "account_id": account_id})
        context = self._self(caller, Action.IDENTITY_LINK, digest)
        entry = self._oauth_entry(connector_id, personal=True)
        return self._unlink_one(context, caller, entry, account_id, context.initiator_user_id, digest)

    def _oauth_entry(self, connector_id: str, *, personal: bool) -> DirectoryEntry:
        entry = self._entry(connector_id)
        if personal and not entry.user_oauth:
            raise ApiError(422, "connector_oauth_unsupported",
                           f"Connector '{connector_id}' không có luồng kết nối tài khoản cá nhân (user_oauth).")
        if not personal and not entry.org_oauth:
            raise ApiError(422, "connector_oauth_unsupported",
                           f"Connector '{connector_id}' không có luồng kết nối tài khoản (org_oauth) trong danh mục.")
        return entry

    @staticmethod
    def _accounts_or_error(entry: DirectoryEntry, org: str, subject: str | None) -> list[ConnectedAccount]:
        try:
            return list_accounts(entry, org, subject=subject)
        except McpCallError as error:
            raise _api_error(error) from None

    def _set_default(self, context, caller: str, entry: DirectoryEntry, account_id: str, subject: str | None,
                     digest: str) -> dict[str, Any]:
        connection = self._connection_org(context.org_id)
        try:
            set_default_account(entry, connection, account_id, subject=subject)
        except McpCallError as error:
            if error.code == "not_found":
                raise NotFound(f"{entry.connector_id}:{account_id}") from None
            if error.code == "invalid_argument":
                raise ApiError(422, "invalid_configuration", error.message) from None
            raise _api_error(error) from None
        with self.engine.begin() as conn:
            append_audit(conn, org_id=context.org_id, actor_id=caller, event="connector.account_default",
                         resource_type="connector_account", resource_id=account_id, decision="allow",
                         reason_code=entry.connector_id, payload_digest=digest, connector="mcp",
                         target_origin=entry.origin)
        return _accounts_view(entry.connector_id, self._accounts_or_error(entry, connection, subject))

    def _unlink_one(self, context, caller: str, entry: DirectoryEntry, account_id: str, subject: str | None,
                    digest: str) -> dict[str, Any]:
        connection = self._connection_org(context.org_id)
        current = self._accounts_or_error(entry, connection, subject)
        target = next((item for item in current if item.account_id == account_id), None)
        if target is None:
            raise NotFound(f"{entry.connector_id}:{account_id}")
        try:
            result = unlink(entry, connection, subject=subject, account_id=account_id)
        except McpCallError as error:
            if error.code == "invalid_argument":
                raise ApiError(422, "invalid_configuration", error.message) from None
            raise _api_error(error) from None
        if not result.applicable:
            raise ApiError(409, "connector_oauth_unsupported",
                           f"Server của connector '{entry.connector_id}' không chạy luồng OAuth.")
        with self.engine.begin() as conn:
            append_audit(conn, org_id=context.org_id, actor_id=caller, event="connector.account_unlinked",
                         resource_type="connector_account", resource_id=account_id, decision="allow",
                         reason_code="revoked" if result.revoked else "unlink_failed", payload_digest=digest,
                         connector="mcp", target_origin=entry.origin)
        view = _accounts_view(entry.connector_id, self._accounts_or_error(entry, connection, subject))
        return view | {"revoked": result.revoked}

    # --- Tài khoản cá nhân của chính mình (Spec 032) ---

    def _expected_email(self, org_id: str, principal_id: str) -> str | None:
        """Spec 057 (sửa 06/10/2026): email Google đã liên kết của người dùng (`google_identities`, §2) — tài khoản
        bắt buộc khi kết nối tài khoản cá nhân. Người chưa liên kết (người mẫu) → None, như trước."""
        with self.engine.connect() as conn:
            # Email Google chỉ ghi ở org gốc (Spec 087 §7).
            identity = identities_of(conn, root_org(conn, org_id), [principal_id]).get(principal_id)
        return identity.email if identity is not None else None

    def my_listing(self, caller: str) -> dict[str, Any]:
        """Mục connector có chế độ Cá nhân + trạng thái tài khoản cá nhân của chính caller (member thường xem được)."""
        context = self._self(caller, Action.IDENTITY_READ, _read_digest("connector.my.list", "*"))
        version, template = self._current(context.org_id)
        subject = context.initiator_user_id
        connection = self._connection_org(context.org_id)
        modes = self._modes(context.org_id)
        items = []
        for entry in self._directory().connectors:
            if not entry.user_oauth or not entry.listed:
                continue
            stored = modes.get(entry.connector_id)
            mode = entry.mode_for(stored.mode if stored is not None else None)
            account = _my_account_view(entry, connection, subject)
            # Spec 175 §5: Dùng chung thì chỉ hiện khi người gọi còn tài khoản cá nhân cũ (để ngắt).
            if mode != PERSONAL and account["status"] == "not_connected":
                continue
            bound = owned_tool_ids(template, entry)
            items.append({
                "connector_id": entry.connector_id, "name": entry.name, "description": entry.description,
                "risk_tier": entry.risk_tier, "allow_write": entry.allow_write, "picker": entry.picker,
                "enabled": bool(bound),
                "tool_ids": sorted(bound),
                "account": account, "account_mode": mode,
            })
        return {"template_version": version, "subject": subject, "items": items,
                "expected_email": self._expected_email(context.org_id, subject)}

    def link_my_account(self, caller: str, connector_id: str, account_id: str | None = None) -> dict[str, Any]:
        """Authorization URL để trình duyệt của caller đăng nhập tài khoản Google cá nhân (Spec 032). Người đã liên
        kết tài khoản Google (Spec 057 §2) phải chọn đúng tài khoản đó (server từ chối tài khoản khác). `account_id`
        (Spec 130 §2): kết nối lại đúng tài khoản cá nhân đó."""
        context = self._self(caller, Action.IDENTITY_LINK,
                             _read_digest("connector.my.link", connector_id) if account_id is None else _digest(
                                 {"operation": "connector.my.link", "connector_id": connector_id,
                                  "account_id": account_id}))
        entry = self._entry(connector_id)
        if not entry.user_oauth:
            raise ApiError(422, "connector_oauth_unsupported",
                           f"Connector '{connector_id}' không có luồng kết nối tài khoản cá nhân (user_oauth).")
        expected = self._expected_email(context.org_id, context.initiator_user_id)
        try:
            url = start_link(entry, self._connection_org(context.org_id), return_hint=connector_id,
                             subject=context.initiator_user_id,
                             expected_email=expected if account_id is None else None, account_id=account_id)
        except McpCallError as error:
            raise _link_error(error, connector_id, account_id) from None
        self._audit_link_started(context, caller, entry)
        return {"connector_id": connector_id, "authorization_url": url}

    def _audit_link_started(self, context, caller: str, entry: DirectoryEntry) -> None:
        # Dấu vết yêu cầu link (email chỉ có sau khi consent, callback phía server; không token).
        with self.engine.begin() as conn:
            append_audit(conn, org_id=context.org_id, actor_id=caller, event="connector.account_linked",
                         resource_type="connector_account", resource_id=context.initiator_user_id,
                         decision="allow", reason_code=entry.connector_id, connector="mcp", target_origin=entry.origin)

    def unlink_my_account(self, caller: str, connector_id: str) -> dict[str, Any]:
        """Ngắt tài khoản cá nhân của chính caller: server thu hồi token với Google rồi xóa bản ghi."""
        context = self._self(caller, Action.IDENTITY_LINK,
                             _digest({"operation": "connector.my.unlink", "connector_id": connector_id}))
        entry = self._entry(connector_id)
        if not entry.user_oauth:
            raise ApiError(422, "connector_oauth_unsupported",
                           f"Connector '{connector_id}' không có luồng kết nối tài khoản cá nhân (user_oauth).")
        subject = context.initiator_user_id
        connection = self._connection_org(context.org_id)
        status = account_status(entry, connection, subject=subject)
        if status.status == "not_connected":
            raise NotFound(f"{connector_id}:{subject}")
        try:
            result = unlink(entry, connection, subject=subject)
        except McpCallError as error:
            raise _api_error(error) from None
        if not result.applicable:
            raise ApiError(409, "connector_oauth_unsupported",
                           f"Server của connector '{connector_id}' không chạy luồng OAuth.")
        with self.engine.begin() as conn:
            append_audit(conn, org_id=context.org_id, actor_id=caller, event="connector.account_unlinked",
                         resource_type="connector_account", resource_id=status.email or subject,
                         decision="allow", reason_code="revoked" if result.revoked else "unlink_failed",
                         connector="mcp", target_origin=entry.origin)
        return {"connector_id": connector_id, "revoked": result.revoked,
                "account": _my_account_view(entry, connection, subject)}

    def preview(self, caller: str, connector_id: str) -> dict[str, Any]:
        context = self._manage(caller, _read_digest("connector.preview", connector_id))
        entry = self._listed_entry(connector_id)
        version, template = self._current(context.org_id)
        origin, tools = self._discover(entry, context.org_id)
        # Spec 032: chỉ liệt kê tool cùng family với mục (bật chặn family khác bằng 422) — hai mục dùng chung một server
        # nên không lọc thì lựa chọn mặc định "mọi tool bind được" của hộp thoại bật luôn bị 422. Digest vẫn tính trên
        # toàn bộ danh sách của server như lúc bật.
        owned = set(owned_tool_ids(template, entry))
        return {"connector_id": connector_id, "origin": origin, "template_version": version,
                "manifest_digest": manifest_digest(tools), "enabled": bool(owned),
                "tools": [_preview_item(tool, template, entry, owned) for tool in sorted(tools, key=lambda t: t.name)
                          if _in_family(entry, tool.name)]}

    # --- Bật ---

    def enable(self, caller: str, connector_id: str, body, idempotency_key: str) -> dict[str, Any]:
        digest = _digest({"operation": "connector.enable", "connector_id": connector_id, **body.model_dump(mode="json")})
        context = self._manage(caller, digest)
        org = context.org_id
        replay = self._replay(org, caller, "connector.enable", idempotency_key, digest)
        if replay is not None:
            return replay
        entry = self._listed_entry(connector_id)
        account = None
        # Spec 175 §5: chế độ Của từng người không cần tài khoản của tổ chức (mỗi người tự kết nối khi agent cần).
        if self._mode(org, entry) == SHARED:
            account = account_status(entry, self._connection_org(org))
            if account.status != "connected":
                raise ApiError(409, "connector_account_not_connected",
                               f"Connector '{connector_id}' chưa kết nối tài khoản cho org "
                               f"({account.status}). Bấm Kết nối để đăng nhập trước khi bật tool.")
        origin, tools = self._discover(entry, org)
        if manifest_digest(tools) != body.manifest_digest:
            raise Conflict("Danh sách tool của server đã đổi sau khi xem trước. Xem lại trước khi bật.")
        chosen = list(dict.fromkeys(body.tools))
        # Spec 032: family của tool phải khớp loại account của mục danh mục — tool `personal_*` chỉ bind được
        # từ mục chỉ có tài khoản cá nhân, tool thường chỉ bind được từ mục còn lại (Spec 175: mục hai chế độ bind tool
        # tên thường, chế độ của org quyết tài khoản).
        personal_chosen = [name for name in chosen if _is_personal(name)]
        if _personal_family(entry) and len(personal_chosen) != len(chosen):
            raise ApiError(422, "connector_family_mismatch",
                           f"Connector '{connector_id}' là connector cá nhân (user_oauth): chỉ chọn được tool "
                           "personal_* (tool cá nhân của người dùng).")
        if not _personal_family(entry) and personal_chosen:
            raise ApiError(422, "connector_family_mismatch",
                           f"Connector '{connector_id}' là connector của org: không chọn được tool personal_* "
                           "(tool cá nhân theo người dùng).")
        foreign = [name for name in chosen if entry.tool_prefixes and not name.startswith(entry.tool_prefixes)]
        if foreign:
            raise ApiError(422, "connector_family_mismatch",
                           f"Tool {', '.join(foreign)} không thuộc connector '{connector_id}' (chỉ tool bắt đầu bằng "
                           f"{', '.join(entry.tool_prefixes)}).")
        by_name = {tool.name: tool for tool in tools}
        with self.engine.begin() as conn:
            lock_org(conn, org)
            replay = self._replay(org, caller, "connector.enable", idempotency_key, digest, conn=conn)
            if replay is not None:
                return replay
            version = self._check_version(conn, org, body.expected_template_version)
            template = load_template(conn, org, version)
            owned = set(owned_tool_ids(template, entry))
            bindings, manifests = [], []
            for name in chosen:
                tool = by_name.get(name)
                if tool is None:
                    raise ApiError(422, "invalid_configuration", f"server không có tool '{name}'")
                reason = _unbindable_reason(tool, template, entry.allow_write, owned)
                if reason is not None:
                    raise ApiError(422, "invalid_configuration", f"tool '{name}' không bind được: {reason}")
                tool_id = tool_id_for(name)
                # Spec 091 §1: tier suy ra từ annotation; tool đọc không thấp hơn tier của mục danh mục.
                params = {"server_ref": f"{DIRECTORY_REF_PREFIX}{connector_id}", "remote_tool": name,
                          "risk_tier": default_tier(tool_annotations(tool), entry.risk_tier)}
                if _personal_family(entry):
                    # Spec 032: gateway gửi X-Cai-Subject-Id = initiator của run cho binding user.
                    params["account"] = "user"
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
            if account is not None and account.email:
                # Email tài khoản đã kết nối (không token) cho dấu vết "agent đọc bằng tài khoản nào".
                append_audit(conn, org_id=org, actor_id=caller, event="connector.account_linked",
                             resource_type="connector_account", resource_id=account.email, decision="allow",
                             reason_code=connector_id, payload_digest=digest, connector="mcp", target_origin=origin)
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
        # Spec 092 §1: connector có tài khoản chỉ ngắt tài khoản; binding, tool của agent và effect giữ nguyên. Spec 175:
        # theo chế độ hiệu lực (Dùng chung: tài khoản của tổ chức; Của từng người: tài khoản cá nhân của mọi người).
        mode = self._mode(org, entry)
        if mode == SHARED:
            return self._unlink_account(org, caller, entry, body, idempotency_key, digest)
        if mode == PERSONAL:
            return self._unlink_user_accounts(org, caller, entry, body, idempotency_key, digest)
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
            # Effect tool trỏ tới tool bị gỡ (Spec 022) không còn tool để gọi: gỡ cùng version.
            dropped = {e.effect_type for e in template.effects if e.kind == "tool" and e.tool in removed}
            agents, touched = [], []
            for agent in template.agents:
                if removed & set(agent.tools) or dropped & set(agent.effects):
                    touched.append(agent.member_id)
                    agent = agent.model_copy(update={"tools": tuple(t for t in agent.tools if t not in removed),
                                                     "effects": tuple(e for e in agent.effects if e not in dropped)})
                agents.append(agent.model_dump())
            updated = _validated(Template.model_validate(template.model_dump() | {
                "tools": [t.model_dump() for t in template.tools if t.tool_id not in removed],
                "tool_manifests": [m.model_dump() for m in template.tool_manifests if m.tool_id not in removed],
                "effects": [e.model_dump() for e in template.effects if e.effect_type not in dropped],
                "agents": agents,
            }))
            new_pin = TemplateStore.append_edited_version(conn, updated, base_version=version, created_by=caller)
            response = _receipt(connector_id, new_pin.version, enabled=False, tool_ids=sorted(removed),
                                removed_from_agents=sorted(touched), removed_effects=sorted(dropped))
            self._remember(conn, org, caller, "connector.disable", idempotency_key, digest, response)
            append_audit(conn, org_id=org, actor_id=caller, event="connector.disabled", resource_type="connector",
                         resource_id=connector_id, decision="allow", reason_code=f"template_version_{new_pin.version}",
                         payload_digest=digest, connector="mcp", target_origin=entry.origin)
        return response

    def _unlink_account(self, org, caller, entry: DirectoryEntry, body, idempotency_key, digest) -> dict[str, Any]:
        """Thu hồi + xóa token của org ở server (Q5), không ghi Template version (Spec 092 §1).

        Kiểm version trước để request sẽ bị 409 không thu hồi token. Chưa có tài khoản → 409; server không truy cập
        được → 503 (không đổi gì).
        """
        connection = self._connection_org(org)
        version, owned = self._owned_at(org, entry, body.expected_template_version)
        account = account_status(entry, connection)
        if account.status == "unavailable":
            raise ApiError(503, "connector_unreachable",
                           f"Không kiểm tra được tài khoản của connector '{entry.connector_id}'.")
        if account.status == "not_connected":
            raise Conflict(f"Connector '{entry.connector_id}' chưa kết nối tài khoản.")
        try:
            result = unlink(entry, connection)
        except McpCallError as error:
            raise _api_error(error) from None
        if not result.applicable:
            raise ApiError(409, "connector_oauth_unsupported",
                           f"Server của connector '{entry.connector_id}' không chạy luồng OAuth.")
        return self._account_receipt(org, caller, entry, idempotency_key, digest, version, owned, unlinked=True,
                                     revoked=[(account.email or entry.connector_id, True)])

    def _unlink_user_accounts(self, org, caller, entry: DirectoryEntry, body, idempotency_key,
                              digest) -> dict[str, Any]:
        """Thu hồi + xóa token của **mọi** user đã link ở server (Spec 032 Q8), không ghi Template version (Spec 092
        §1). Kiểm version trước để request sẽ bị 409 không thu hồi token; không user nào link → 409."""
        connection = self._connection_org(org)
        version, owned = self._owned_at(org, entry, body.expected_template_version)
        try:
            subjects = linked_subjects(entry, connection)
        except McpCallError as error:
            raise _api_error(error) from None
        if not subjects:
            raise Conflict(f"Connector '{entry.connector_id}' chưa có tài khoản cá nhân nào được liên kết.")
        outcomes = self._revoke_subjects(entry, connection, subjects)
        return self._account_receipt(org, caller, entry, idempotency_key, digest, version, owned,
                                     unlinked=_all_revoked(outcomes),
                                     revoked=[(item.email or item.subject, done) for item, done in outcomes])

    def _owned_at(self, org: str, entry: DirectoryEntry, expected: int) -> tuple[int, list[str]]:
        with self.engine.connect() as conn:
            version = self._check_version(conn, org, expected)
            return version, owned_tool_ids(load_template(conn, org, version), entry)

    def _account_receipt(self, org, caller, entry: DirectoryEntry, idempotency_key, digest, version: int,
                         owned: list[str], *, unlinked: bool | None,
                         revoked: list[tuple[str, bool]]) -> dict[str, Any]:
        """Receipt của lần ngắt tài khoản (version hiện hành, binding giữ) + audit `connector.account_unlinked` mỗi
        tài khoản (email, không token)."""
        with self.engine.begin() as conn:
            lock_org(conn, org)
            replay = self._replay(org, caller, "connector.disable", idempotency_key, digest, conn=conn)
            if replay is not None:
                return replay
            response = _receipt(entry.connector_id, version, enabled=bool(owned), tool_ids=[], removed_from_agents=[],
                                account_unlinked=unlinked)
            self._remember(conn, org, caller, "connector.disable", idempotency_key, digest, response)
            for resource_id, done in revoked:
                append_audit(conn, org_id=org, actor_id=caller, event="connector.account_unlinked",
                             resource_type="connector_account", resource_id=resource_id, decision="allow",
                             reason_code="revoked" if done else "unlink_failed", payload_digest=digest,
                             connector="mcp", target_origin=entry.origin)
        return response

    def _revoke_subjects(self, entry: DirectoryEntry, org: str,
                         subjects: list[SubjectAccount]) -> list[tuple[SubjectAccount, bool]]:
        outcomes: list[tuple[SubjectAccount, bool]] = []
        for item in subjects:
            try:
                result = unlink(entry, org, subject=item.subject)
                outcomes.append((item, result.applicable and result.revoked))
            except McpCallError:
                outcomes.append((item, False))  # server lỗi: báo chưa thu hồi được (`account_unlinked: false`)
        return outcomes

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


@dataclass(frozen=True)
class OtherDefinition:
    """Bản dựng thử của một định nghĩa org sở hữu (không phải Template org đang chạy), Spec 092 §1."""

    template_id: str
    name: str
    version: int
    template: Template
    spaces: tuple[str, ...]


def connector_usage(definition: OtherDefinition, entry: DirectoryEntry) -> dict[str, Any] | None:
    """Mục `used_elsewhere` của connector cho một định nghĩa; None khi định nghĩa không có binding của connector."""
    template = definition.template
    bound = owned_tool_ids(template, entry)
    if not bound:
        return None
    users = {agent for tool_id in bound for agent in tool_users(template, tool_id)}
    names = {agent.member_id: agent.display_name for agent in template.agents}
    agents = sorted(({"agent_id": agent, "name": names.get(agent, agent)} for agent in users),
                    key=lambda item: (item["name"], item["agent_id"]))
    return {"template_id": definition.template_id, "name": definition.name, "version": definition.version,
            "agents": agents,
            "spaces": list(definition.spaces)}


def tool_users(template: Template, tool_id: str) -> list[str]:
    """Agent dùng tool: bind trực tiếp trong `tools` hoặc qua effect `kind: tool` trong `effects` (Spec 022)."""
    via_effect = {e.effect_type for e in template.effects if e.kind == "tool" and e.tool == tool_id}
    return sorted(a.member_id for a in template.agents if tool_id in a.tools or via_effect & set(a.effects))


def agent_scopes(template: Template, connector_id: str) -> list[dict[str, Any]]:
    """Phạm vi tài nguyên từng agent khai cho connector (Spec 039), theo thứ tự agent_id."""
    return [{"agent_id": agent.member_id, "read": list(agent.connector_scopes[connector_id].read),
             "write": list(agent.connector_scopes[connector_id].write),
             "unrestricted": agent.connector_scopes[connector_id].unrestricted}
            for agent in sorted(template.agents, key=lambda a: a.member_id) if connector_id in agent.connector_scopes]


def _binding_scope(template: Template, tool_id: str) -> list[str]:
    binding = next((t for t in template.tools if t.tool_id == tool_id), None)
    return [str(ref) for ref in (binding.params.get("allowed_folders") or [])] if binding is not None else []


def _binding_tier(template: Template, tool_id: str) -> str | None:
    binding = next((t for t in template.tools if t.tool_id == tool_id), None)
    tier = binding.params.get("risk_tier") if binding is not None else None
    return str(tier) if tier in {"R", "RX", "W", "X"} else None


def _remote_tool(template: Template, tool_id: str) -> str | None:
    binding = next((t for t in template.tools if t.tool_id == tool_id), None)
    return str(binding.params.get("remote_tool")) if binding is not None else None


def _is_personal(tool_name: str) -> bool:
    return tool_name.startswith("personal_")


def _personal_family(entry: DirectoryEntry) -> bool:
    """Mục chỉ có tài khoản cá nhân (Spec 032, như `google-personal` cũ): bind họ `personal_*` kèm `account: user`."""
    return entry.user_oauth and not entry.org_oauth


def _in_family(entry: DirectoryEntry, tool_name: str) -> bool:
    """Spec 032: tool `personal_*` thuộc mục chỉ có tài khoản cá nhân, tool khác thuộc mục còn lại (Spec 175: mục hai chế
    độ dùng tool tên thường; `personal_*` là bí danh cho Template cũ). Spec 132 §1: mục khai `tool_prefixes` (một server
    nhiều product) chỉ gồm tool có tên bắt đầu bằng một trong các tiền tố đó."""
    if entry.tool_prefixes and not tool_name.startswith(entry.tool_prefixes):
        return False
    return _is_personal(tool_name) == _personal_family(entry)


def _unbindable_reason(tool: Any, template: Template, allow_write: bool, owned: set[str] = frozenset()) -> str | None:
    """Lý do (mã ổn định) một tool của server không bind được; None = bind được.

    Spec 091 §4: tool ghi (tier suy ra W/X, kể cả tool không khai annotation) chỉ bật được trên mục danh mục
    `allow_write: true`; không thì `write_tool`. Spec 163 §3: tool đã bind cho chính connector này → `already_enabled`.
    """
    tool_id = tool_id_for(tool.name)
    if tool_id in owned:
        return "already_enabled"
    if default_tier(tool_annotations(tool)) in WRITE_TIERS and not allow_write:
        return "write_tool"
    if not isinstance(tool.input_schema, dict) or schema_issues(tool.input_schema):
        return "unsupported_schema"
    if not TOOL_ID_RE.match(tool_id):
        return "tool_id_invalid"
    if tool_id in BUILTIN_TOOLS or tool_id in {t.tool_id for t in template.tools}:
        return "tool_id_conflict"
    return None


def _preview_item(tool: Any, template: Template, entry: DirectoryEntry, owned: set[str]) -> dict[str, Any]:
    reason = _unbindable_reason(tool, template, entry.allow_write, owned)
    annotations = tool_annotations(tool)
    tier = default_tier(annotations, entry.risk_tier)
    # Spec 091 §4: đường duyệt suy ra của tool ghi (ra ngoài hoặc không khai openWorldHint → người duyệt); Spec 132 §5:
    # mục `human_approval` luôn người duyệt.
    approval = ("human" if entry.human_approval or outward(annotations) else "auto") if tier in WRITE_TIERS else None
    return {"remote_tool": tool.name, "tool_id": tool_id_for(tool.name), "description": tool.description or "",
            "read_only_hint": annotations.get("readOnlyHint"), "risk_tier": tier, "approval": approval,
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


def _receipt(connector_id, version, *, enabled, tool_ids, removed_from_agents, account_unlinked=None,
             removed_effects=()):
    return {"connector_id": connector_id, "template_version": version, "enabled": enabled,
            "tool_ids": list(tool_ids), "removed_from_agents": list(removed_from_agents),
            "account_unlinked": account_unlinked, "removed_effects": list(removed_effects)}


def _link_error(error: McpCallError, connector_id: str, account_id: str | None) -> Exception:
    """Lỗi khi xin authorization URL: kết nối lại một tài khoản server không còn → 404."""
    if error.code == "not_found" and account_id is not None:
        return NotFound(f"{connector_id}:{account_id}")
    return _api_error(error)


def _api_error(error: McpCallError) -> ApiError:
    if error.code in _BLOCKED:
        return ApiError(422, "connector_not_allowed", error.message)
    if error.code in _MISCONFIGURED:
        return ApiError(422, "connector_misconfigured", error.message)
    return ApiError(503, "connector_unreachable", error.message)


def _account_view(entry: DirectoryEntry, org_id: str, mode: str | None) -> dict[str, Any] | None:
    """Spec 175: `kind` theo chế độ hiệu lực; số người đã kết nối khi mục có chế độ Cá nhân, tài khoản của tổ chức khi
    mục có chế độ Dùng chung (ở chế độ Của từng người vẫn hiện để admin ngắt)."""
    if mode is None:
        return None
    view: dict[str, Any] = {"kind": "user" if mode == PERSONAL else "org"}
    if entry.user_oauth:
        # Spec 032: admin chỉ thấy số account cá nhân đã link (từng user tự xem trạng thái của mình).
        try:
            view["linked_accounts"] = len(linked_subjects(entry, org_id))
        except McpCallError:
            view["linked_accounts"] = None
    if entry.org_oauth:
        view |= _accounts_summary(entry, org_id, None)
    return view


def _my_account_view(entry: DirectoryEntry, org_id: str, subject: str) -> dict[str, Any]:
    return {"kind": "user", **_accounts_summary(entry, org_id, subject)}


def _accounts_summary(entry: DirectoryEntry, org_id: str, subject: str | None) -> dict[str, Any]:
    """Trạng thái kiểu Spec 018 (của tài khoản mặc định) + danh sách tài khoản và sức khỏe gộp (Spec 130 §9.2).
    Không raise: server không hỏi được → `unavailable`."""
    try:
        items = list_accounts(entry, org_id, subject=subject)
    except McpCallError as error:
        return {"status": "unavailable", "email": None, "error_code": error.code, "write_access": None,
                "accounts": [], "health": None}
    default = next((item for item in items if item.default), items[0] if items else None)
    if default is None:
        status = "not_connected"
    elif any(item.status == "connected" for item in items):
        status = "connected"
    else:
        status = "reauth_required"
    email = default.label if default is not None and EMAIL_LABEL_RE.match(default.label or "") else None
    return {"status": status, "email": email, "error_code": None,
            "write_access": default.write_access if default is not None else False,
            "accounts": [_account_item(item) for item in items], "health": worst_health(items)}


def _account_item(item: ConnectedAccount) -> dict[str, Any]:
    return {"account_id": item.account_id, "label": item.label, "default": item.default, "status": item.status,
            "health": item.health, "problems": list(item.problems), "action": item.action,
            "write_access": item.write_access, "missing_scopes": list(item.missing_scopes),
            "connected_at": _when(item.connected_at), "last_ok_at": _when(item.last_ok_at),
            "last_error_code": item.last_error_code, "last_error_at": _when(item.last_error_at),
            "expires_at": _when(item.expires_at), "rate_limited_until": _when(item.rate_limited_until),
            "assets_count": item.assets_count, "legacy": item.legacy}


def _accounts_view(connector_id: str, items: list[ConnectedAccount]) -> dict[str, Any]:
    return {"connector_id": connector_id, "accounts": [_account_item(item) for item in items],
            "health": worst_health(items)}


def _when(epoch: float | None) -> datetime | None:
    return datetime.fromtimestamp(epoch, tz=UTC) if epoch is not None else None


def _all_revoked(outcomes: list[tuple[SubjectAccount, bool]]) -> bool | None:
    """True = mọi subject đã thu hồi; False = có subject chưa thu hồi được; None = không có subject nào link."""
    if not outcomes:
        return None
    return all(revoked for _, revoked in outcomes)

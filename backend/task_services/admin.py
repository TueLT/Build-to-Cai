"""Dashboard quản trị chỉ đọc của một org (Spec 013).

- **Quyền:** mọi method kiểm `admin.view` trên `org:<org_id>` của chính viewer trước khi đọc gì
  (fail closed, có audit như mọi decision). Org lấy từ record principal, không nhận từ client, nên
  admin org này không đọc được dữ liệu org khác.
- **Chỉ metadata:** ID, trạng thái, thời điểm, người/agent, mã lý do/lỗi, digest. Không trả objective,
  message, output, payload proposal, comment của decision, nội dung evidence/kết quả tool, giá trị
  field Template hay secret. `admin.view` không cấp quyền đọc nội dung; nội dung vẫn theo quyền thường.
- **Thứ tự:** mới nhất trước theo `created_seq` (migration 0020) hoặc `version` của Template, không
  theo `created_at`. Phân trang theo quy ước chung (mặc định 50, tối đa 100), cursor gắn với loại list
  và org.
- **Trace:** `trace_id` của run là id của run trong hệ tracing, suy tất định từ `run_id` (Spec 038:
  `observability.ids.trace_id_for`; run gốc = trace id); `trace_url` theo `CAI_TRACE_URL_TEMPLATE` (rỗng = không link).
"""

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Select, and_, func, or_, select

from domain.canonical import content_digest
from governance.auth.actions import Action, ResourceType
from governance.auth.context import ExecutionContext
from integrations.mcp_client import McpCallError, allowed_origins, directory_entry, entry_limits
from integrations.mcp_probe import ConnectorProbe, ProbeResult
from persistence.audit import TOOL_CALL_EVENT
from persistence.schema import audit_events, decisions, proposals, runs, template_current, template_versions, turn_requests
from observability.ids import trace_id_for
from runtime_config import ConfigurationError, trace_url, trace_url_template, tracing_enabled
from task_services.pagination import InvalidCursor, Page, decode_cursor, encode_cursor, resolve_limit
from task_services.connectors import tool_users
from task_services.platform import NotFound, PlatformServices
from template.connectors import McpParams
from template.errors import TemplateNotConfigured
from template.loader import SECTION_FILES, TEMPLATE_FILE, template_from_content
from template.model import Template, TemplateMeta
from template.repository import current_pin
from template.validate import destructive_hint

# Cửa sổ của tab Tổng quan (Spec 013 §2), chỉ cho số liệu dạng sự kiện (run lỗi, dead letter, phê duyệt
# hết hạn, lỗi tool call) tính theo thời điểm xảy ra. Run đang chạy/chờ và phê duyệt đang chờ đếm theo
# trạng thái hiện tại, không lọc thời gian (quyết định Project Lead, platform-core §15).
OVERVIEW_WINDOW = timedelta(hours=24)
WAITING_RUN_STATUSES = ("queued", "waiting_children", "waiting_human", "waiting_parent")
# Action của proposal không phải effect của Template (cùng quy ước với `api.mappers`).
STEP_ACTION = "step.approval"
ASSIGNMENT_ACTION = "assignment.human_task"
# Khóa định danh phần tử list trong nội dung Template: diff theo ID thay vì theo vị trí.
_ITEM_ID_KEYS = ("role_id", "member_id", "corpus_id", "tool_id", "trigger_id", "effect_type", "rule_id", "skill_id")
TOOL_MANIFESTS_FILE = "(tool_manifests)"

# Dùng chung cho mọi request của process: kết quả kiểm tra connector chỉ cache ngắn.
DEFAULT_PROBE = ConnectorProbe()


def approval_kind(action: str) -> str:
    return {STEP_ACTION: "step", ASSIGNMENT_ACTION: "assignment"}.get(action, "effect")


@dataclass(frozen=True)
class TimeRange:
    since: datetime | None = None
    until: datetime | None = None

    def apply(self, query: Select, column) -> Select:
        if self.since is not None:
            query = query.where(column >= self.since)
        if self.until is not None:
            query = query.where(column < self.until)
        return query


class AdminServices:
    def __init__(self, services: PlatformServices, *, probe: ConnectorProbe | None = None) -> None:
        self._services = services
        self._engine = services.engine
        self._probe = probe or DEFAULT_PROBE

    # --- Quyền ---

    def _admin(self, verified_user_id: str) -> ExecutionContext:
        context = self._services.viewer(verified_user_id)
        self._services.authorize(context, Action.ADMIN_VIEW, ResourceType.ADMIN, context.org_id)
        return context

    # --- Tổng quan ---

    def overview(self, verified_user_id: str) -> dict[str, Any]:
        context = self._admin(verified_user_id)
        org_id = context.org_id
        tracing = _tracing_view()
        with self._engine.connect() as conn:
            now = conn.execute(select(func.now())).scalar_one()
            since = now - OVERVIEW_WINDOW
            # Trạng thái hiện tại, bất kể lúc tạo: run chờ/chạy lâu hơn 24 giờ vẫn được đếm.
            running, waiting = conn.execute(
                select(func.count().filter(runs.c.status == "running"),
                       func.count().filter(runs.c.status.in_(WAITING_RUN_STATUSES)))
                .where(runs.c.org_id == org_id)).one()
            pending = conn.execute(select(func.count()).where(
                proposals.c.org_id == org_id, proposals.c.status == "pending",
                proposals.c.expires_at > now)).scalar_one()
            # Sự kiện trong 24 giờ, theo thời điểm xảy ra: run lỗi theo lần cập nhật cuối (failed là trạng
            # thái kết thúc), phê duyệt hết hạn theo `expires_at`, dead letter theo lần cập nhật cuối.
            failed = conn.execute(select(func.count()).where(
                runs.c.org_id == org_id, runs.c.status == "failed", runs.c.updated_at >= since)).scalar_one()
            expired = conn.execute(select(func.count()).where(
                proposals.c.org_id == org_id, proposals.c.status == "pending",
                proposals.c.expires_at <= now, proposals.c.expires_at > since)).scalar_one()
            dead_letters = conn.execute(select(func.count()).where(
                turn_requests.c.org_id == org_id, turn_requests.c.status == "failed",
                turn_requests.c.updated_at >= since)).scalar_one()
            tool_errors = conn.execute(select(func.count()).where(
                audit_events.c.org_id == org_id, audit_events.c.event == TOOL_CALL_EVENT,
                audit_events.c.reason_code != "ok", audit_events.c.created_at >= since)).scalar_one()
        return {
            "org_id": org_id, "window_start": since, "generated_at": now,
            "runs_running": running, "runs_waiting": waiting, "runs_failed": failed,
            "approvals_pending": pending, "approvals_expired": expired,
            "dead_letters": dead_letters, "tool_call_errors": tool_errors,
            **tracing,
        }

    # --- Runs & hàng đợi ---

    def runs(self, verified_user_id: str, *, status: str | None = None, agent_id: str | None = None,
             time_range: TimeRange = TimeRange(), cursor: str | None = None, limit: int | None = None) -> Page:
        context = self._admin(verified_user_id)
        template = trace_url_template()
        query = select(runs.c.run_id, runs.c.status, runs.c.wait_reason, runs.c.agent_id, runs.c.initiator_id,
                       runs.c.parent_run_id, runs.c.request_id, runs.c.conversation_id, runs.c.failure,
                       runs.c.created_at, runs.c.updated_at, runs.c.created_seq).where(runs.c.org_id == context.org_id)
        if status is not None:
            query = query.where(runs.c.status == status)
        if agent_id is not None:
            query = query.where(runs.c.agent_id == agent_id)
        query = time_range.apply(query, runs.c.created_at)

        def view(row) -> dict[str, Any]:
            failure = row.failure if isinstance(row.failure, dict) else {}
            return {
                "run_id": row.run_id, "status": row.status, "wait_reason": row.wait_reason, "agent_id": row.agent_id,
                "initiator_id": row.initiator_id, "parent_run_id": row.parent_run_id, "request_id": row.request_id,
                "conversation_id": row.conversation_id,
                # Chỉ mã lỗi: message của failure có thể mang chữ do model sinh.
                "failure_code": failure.get("code") if isinstance(failure.get("code"), str) else None,
                "created_at": row.created_at, "updated_at": row.updated_at, "sequence": row.created_seq,
                "trace_id": trace_id_for(row.run_id),
                "trace_url": trace_url(trace_id_for(row.run_id)) if template else None,
            }

        return self._page(query, runs.c.created_seq, f"admin-runs:{context.org_id}", cursor, limit, view)

    def requests(self, verified_user_id: str, *, status: str | None = None, agent_id: str | None = None,
                 time_range: TimeRange = TimeRange(), cursor: str | None = None, limit: int | None = None) -> Page:
        context = self._admin(verified_user_id)
        t = turn_requests.c
        query = select(t.request_id, t.conversation_id, t.requester_id, t.target_agent_id, t.status, t.run_id,
                       t.enqueue_sequence, t.attempts, t.lease_expires_at, t.next_attempt_at, t.failure_code,
                       t.claimed_at, t.created_at, t.updated_at, t.created_seq).where(t.org_id == context.org_id)
        if status is not None:
            query = query.where(t.status == status)
        if agent_id is not None:
            query = query.where(t.target_agent_id == agent_id)
        query = time_range.apply(query, t.created_at)

        def view(row) -> dict[str, Any]:
            return {
                "request_id": row.request_id, "conversation_id": row.conversation_id, "requester_id": row.requester_id,
                "target_agent_id": row.target_agent_id, "status": row.status, "run_id": row.run_id,
                "enqueue_sequence": row.enqueue_sequence, "attempts": row.attempts,
                "lease_expires_at": row.lease_expires_at, "next_attempt_at": row.next_attempt_at,
                "failure_code": row.failure_code, "claimed_at": row.claimed_at, "created_at": row.created_at,
                "updated_at": row.updated_at, "sequence": row.created_seq,
            }

        return self._page(query, t.created_seq, f"admin-requests:{context.org_id}", cursor, limit, view)

    # --- Phê duyệt ---

    def approvals(self, verified_user_id: str, *, kind: str | None = None, state: str | None = None,
                  time_range: TimeRange = TimeRange(), cursor: str | None = None, limit: int | None = None) -> Page:
        context = self._admin(verified_user_id)
        p = proposals.c
        with self._engine.connect() as conn:
            now = conn.execute(select(func.now())).scalar_one()
        query = select(p.proposal_id, p.revision, p.action, p.status, p.run_id, p.approver_ref, p.recipient_ref,
                       p.expires_at, p.created_at, p.created_seq).where(p.org_id == context.org_id)
        if kind == "step":
            query = query.where(p.action == STEP_ACTION)
        elif kind == "assignment":
            query = query.where(p.action == ASSIGNMENT_ACTION)
        elif kind == "effect":
            query = query.where(p.action.not_in([STEP_ACTION, ASSIGNMENT_ACTION]))
        if state == "pending":
            query = query.where(p.status == "pending", p.expires_at > now)
        elif state == "expired":
            query = query.where(p.status == "pending", p.expires_at <= now)
        elif state is not None:
            query = query.where(p.status == state)
        query = time_range.apply(query, p.created_at)
        page = self._page(query, p.created_seq, f"admin-approvals:{context.org_id}", cursor, limit, lambda row: row)
        decided = self._decisions(context.org_id, [(row.proposal_id, row.revision) for row in page.items])
        items = []
        for row in page.items:
            decision = decided.get((row.proposal_id, row.revision))
            expired = row.status == "pending" and row.expires_at <= now
            items.append({
                "proposal_id": row.proposal_id, "revision": row.revision, "kind": approval_kind(row.action),
                "action": row.action, "status": row.status, "state": "expired" if expired else row.status,
                "run_id": row.run_id, "approver_ref": row.approver_ref, "recipient_ref": row.recipient_ref,
                "created_at": row.created_at, "expires_at": row.expires_at, "sequence": row.created_seq,
                # Không trả comment của decision: là nội dung người duyệt viết.
                "decision": None if decision is None else {
                    "decision_id": decision.decision_id, "actor_id": decision.actor_id, "choice": decision.choice,
                    "decided_at": decision.created_at},
            })
        return Page(items=items, next_cursor=page.next_cursor)

    def _decisions(self, org_id: str, keys: list[tuple[str, int]]) -> dict[tuple[str, int], Any]:
        if not keys:
            return {}
        d = decisions.c
        condition = or_(*(and_(d.proposal_id == proposal_id, d.revision == revision) for proposal_id, revision in keys))
        with self._engine.connect() as conn:
            rows = conn.execute(select(d.decision_id, d.proposal_id, d.revision, d.actor_id, d.choice, d.created_at)
                                .where(d.org_id == org_id, condition).order_by(d.created_seq)).all()
        return {(row.proposal_id, row.revision): row for row in rows}  # decision cuối của revision thắng

    # --- Kết nối (MCP) ---

    def connectors(self, verified_user_id: str) -> dict[str, Any]:
        context = self._admin(verified_user_id)
        org_id = context.org_id
        template = self._current_template(org_id)
        try:
            allowlist = allowed_origins()
        except McpCallError as error:
            raise ConfigurationError(error.message) from None
        manifests = {manifest.tool_id: manifest for manifest in template.tool_manifests}
        bindings = [binding for binding in template.tools if binding.connector == "mcp"]

        probes: dict[tuple[str, str | None], ProbeResult] = {}
        tools = []
        for binding in bindings:
            params = McpParams.model_validate(binding.params)
            key = (params.server_ref, params.auth_ref)
            if key not in probes:
                probes[key] = self._probe.check(org_id, params)
            result = probes[key]
            manifest = manifests.get(binding.tool_id)
            drift, reason = _drift(manifest, params, result)
            try:
                entry = directory_entry(params)
            except McpCallError as error:
                raise ConfigurationError(error.message) from None
            tools.append({
                "tool_id": binding.tool_id, "connector": "mcp", "remote_tool": params.remote_tool,
                "risk_tier": params.risk_tier, "server_ref": params.server_ref,
                "server_origin": manifest.server_origin if manifest else None,
                "input_schema_digest": manifest.input_schema_digest if manifest else None,
                "drift": drift, "drift_reason": reason,
                "bound_agents": tool_users(template, binding.tool_id),
                # Spec 022: trần ghi của mục danh mục và giới hạn đang áp (env chung nếu binding `env:`).
                "allow_write": bool(entry and entry.allow_write), "limits": entry_limits(entry),
            })

        servers = []
        seen_origins: set[str] = set()
        for (server_ref, _), result in probes.items():
            origin = result.origin or next((manifests[t["tool_id"]].server_origin for t in tools
                                            if t["server_ref"] == server_ref and t["tool_id"] in manifests), None)
            if origin:
                seen_origins.add(origin)
            servers.append({
                "origin": origin, "server_ref": server_ref, "allowlisted": origin in allowlist if origin else False,
                "reachability": result.reachability, "error_code": result.error_code, "latency_ms": result.latency_ms,
                "checked_at": result.checked_at, "cached": result.cached,
                "tool_ids": [t["tool_id"] for t in tools if t["server_ref"] == server_ref],
            })
        # Origin có trong allowlist mà Template không bind: không biết đường dẫn MCP nên không kiểm tra.
        for origin in sorted(allowlist - seen_origins):
            servers.append({"origin": origin, "server_ref": None, "allowlisted": True, "reachability": "not_checked",
                            "error_code": None, "latency_ms": None, "checked_at": None, "cached": False,
                            "tool_ids": []})

        a = audit_events.c
        with self._engine.connect() as conn:
            calls = conn.execute(
                select(a.created_seq, a.created_at, a.actor_id, a.agent_id, a.run_id, a.resource_id, a.decision,
                       a.reason_code, a.duration_ms, a.target_origin, a.call_id)
                .where(a.org_id == org_id, a.event == TOOL_CALL_EVENT)
                .order_by(a.created_seq.desc()).limit(resolve_limit(None))).all()
        return {
            "template_version": self._current_version(org_id),
            "servers": servers,
            "tools": tools,
            "recent_calls": [{
                "sequence": row.created_seq, "created_at": row.created_at, "requester_id": row.actor_id,
                "agent_id": row.agent_id, "run_id": row.run_id, "tool_id": row.resource_id, "decision": row.decision,
                "result": row.reason_code, "duration_ms": row.duration_ms, "target_origin": row.target_origin,
                "call_id": row.call_id,
            } for row in calls],
        }

    # --- Audit ---

    def audit(self, verified_user_id: str, *, action: str | None = None, actor_id: str | None = None,
              decision: str | None = None, time_range: TimeRange = TimeRange(), cursor: str | None = None,
              limit: int | None = None) -> Page:
        context = self._admin(verified_user_id)
        a = audit_events.c
        query = select(a.event_id, a.created_seq, a.created_at, a.event, a.actor_id, a.agent_id, a.run_id,
                       a.resource_type, a.resource_id, a.decision, a.reason_code, a.policy_version, a.call_id,
                       a.connector, a.target_origin, a.duration_ms).where(a.org_id == context.org_id)
        if action is not None:
            # `agent.execute` khớp cả `authorization:agent.execute`; tên event đầy đủ khớp chính xác.
            query = query.where(or_(a.event == action, a.event.endswith(":" + action, autoescape=True)))
        if actor_id is not None:
            query = query.where(a.actor_id == actor_id)
        if decision is not None:
            query = query.where(a.decision == decision)
        query = time_range.apply(query, a.created_at)

        def view(row) -> dict[str, Any]:
            return {
                "event_id": row.event_id, "sequence": row.created_seq, "created_at": row.created_at, "event": row.event,
                "actor_id": row.actor_id, "agent_id": row.agent_id, "run_id": row.run_id,
                "resource_type": row.resource_type, "resource_id": row.resource_id, "decision": row.decision,
                "reason_code": row.reason_code, "policy_version": row.policy_version, "call_id": row.call_id,
                "connector": row.connector, "target_origin": row.target_origin, "duration_ms": row.duration_ms,
            }

        return self._page(query, a.created_seq, f"admin-audit:{context.org_id}", cursor, limit, view)

    # --- Template ---

    def template_versions(self, verified_user_id: str, *, cursor: str | None = None, limit: int | None = None) -> Page:
        context = self._admin(verified_user_id)
        v = template_versions.c
        current = self._current_version(context.org_id)
        query = select(v.version, v.template_id, v.digest, v.created_by, v.created_at, v.change_note).where(
            v.org_id == context.org_id)
        return self._page(query, v.version, f"admin-template-versions:{context.org_id}", cursor, limit,
                          lambda row: {"version": row.version, "template_id": row.template_id, "digest": row.digest,
                                       "created_by": row.created_by, "created_at": row.created_at,
                                       "current": row.version == current, "note": row.change_note})

    def template_diff(self, verified_user_id: str, *, from_version: int, to_version: int) -> dict[str, Any]:
        context = self._admin(verified_user_id)
        v = template_versions.c
        with self._engine.connect() as conn:
            rows = {row.version: row for row in conn.execute(
                select(v.version, v.digest, v.content).where(v.org_id == context.org_id,
                                                              v.version.in_([from_version, to_version]))).all()}
        if from_version not in rows or to_version not in rows:
            raise NotFound("template_version")
        before = template_files(template_from_content(rows[from_version].content))
        after = template_files(template_from_content(rows[to_version].content))
        files = []
        for name in sorted(before.keys() | after.keys()):
            if name not in after:
                files.append({"file": name, "change": "removed", "fields": []})
            elif name not in before:
                files.append({"file": name, "change": "added", "fields": []})
            elif before[name] != after[name]:
                files.append({"file": name, "change": "changed", "fields": diff_fields(before[name], after[name])})
        return {"from_version": from_version, "to_version": to_version, "from_digest": rows[from_version].digest,
                "to_digest": rows[to_version].digest, "files": files}

    # --- Nội bộ ---

    def _page(self, query: Select, sequence, kind: str, cursor: str | None, limit: int | None, to_view) -> Page:
        """Mới nhất trước theo cột sequence; đọc dư một dòng để biết còn trang sau."""
        limit = resolve_limit(limit)
        key = decode_cursor(kind, cursor)
        if key:
            boundary = key.get("sequence")
            if set(key) != {"sequence"} or not isinstance(boundary, int) or isinstance(boundary, bool):
                raise InvalidCursor(kind)
            query = query.where(sequence < boundary)
        with self._engine.connect() as conn:
            rows = conn.execute(query.order_by(sequence.desc()).limit(limit + 1)).all()
        next_cursor = None
        if len(rows) > limit:
            rows = rows[:limit]
            next_cursor = encode_cursor(kind, {"sequence": getattr(rows[-1], sequence.name)})
        return Page(items=[to_view(row) for row in rows], next_cursor=next_cursor)

    def _current_version(self, org_id: str) -> int | None:
        with self._engine.connect() as conn:
            return conn.execute(select(template_current.c.version).where(
                template_current.c.org_id == org_id)).scalar_one_or_none()

    def _current_template(self, org_id: str) -> Template:
        with self._engine.connect() as conn:
            pin = current_pin(conn, org_id)
            if pin is None:
                raise TemplateNotConfigured(org_id)
            content = conn.execute(select(template_versions.c.content).where(
                template_versions.c.org_id == org_id, template_versions.c.version == pin.version)).scalar_one()
        return template_from_content(content)


def _tracing_view() -> dict[str, bool]:
    return {"tracing_enabled": tracing_enabled(), "trace_links_enabled": trace_url_template() is not None}


def _drift(manifest, params: McpParams, result: ProbeResult) -> tuple[str, str | None]:
    """So manifest đã pin với `tools/list` hiện tại, cùng luật với kiểm drift của gate (Spec 012 §4.3)."""
    if manifest is None:
        return "unknown", "not_pinned"
    if result.tools is None:
        return "unknown", None
    if result.origin != manifest.server_origin:
        return "drift", "origin_changed"
    live = result.tools.get(manifest.remote_tool)
    if live is None:
        return "drift", "tool_missing"
    schema, annotations = live
    if not isinstance(schema, dict) or content_digest(schema) != manifest.input_schema_digest:
        return "drift", "schema_changed"
    if destructive_hint(annotations) and not params.writes:
        return "drift", "destructive_hint"  # tool ghi (W/X, Spec 022) được phép khai destructiveHint
    return "in_sync", None


# --- Diff Template theo file/trường (chỉ đường dẫn, không giá trị) ---


def template_files(template: Template) -> dict[str, Any]:
    """Nội dung version theo layout file của Template (như export); file dữ liệu so bằng hash."""
    files: dict[str, Any] = {
        TEMPLATE_FILE: {field: getattr(template, field) for field in TemplateMeta.model_fields},
    }
    for name, (_, field) in SECTION_FILES.items():
        value = getattr(template, field)
        files[name] = value.model_dump(mode="json") if field == "rules" else {
            field: [item.model_dump(mode="json") for item in value]}
    for agent in template.agents:
        files[f"agents/{agent.member_id}.yaml"] = agent.model_dump(mode="json")
    for skill in template.skills:
        files[f"skills/{skill.skill_id}.md"] = skill.model_dump(mode="json")
    for relative, text in template.files.items():
        files[relative] = {"sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}
    if template.tool_manifests:
        files[TOOL_MANIFESTS_FILE] = {manifest.tool_id: manifest.model_dump(mode="json")
                                      for manifest in template.tool_manifests}
    return files


def _item_id(item: Any) -> str | None:
    if isinstance(item, dict):
        for key in _ITEM_ID_KEYS:
            if isinstance(item.get(key), str):
                return item[key]
    return None


def _flatten(value: Any, path: str, out: dict[str, Any]) -> None:
    if isinstance(value, dict) and value:
        for key, inner in value.items():
            _flatten(inner, f"{path}.{key}" if path else str(key), out)
    elif isinstance(value, list) and value:
        ids = [_item_id(item) for item in value]
        keyed = all(ids) and len(set(ids)) == len(ids)
        for index, item in enumerate(value):
            _flatten(item, f"{path}[{ids[index] if keyed else index}]", out)
    else:
        # Lá (hoặc dict/list rỗng): giữ giá trị để so; không bao giờ trả ra ngoài.
        out[path] = content_digest({"v": value})


def diff_fields(before: Any, after: Any) -> list[dict[str, str]]:
    left: dict[str, Any] = {}
    right: dict[str, Any] = {}
    _flatten(before, "", left)
    _flatten(after, "", right)
    changes = []
    for path in sorted(left.keys() | right.keys()):
        if path not in right:
            changes.append({"path": path, "change": "removed"})
        elif path not in left:
            changes.append({"path": path, "change": "added"})
        elif left[path] != right[path]:
            changes.append({"path": path, "change": "changed"})
    return changes


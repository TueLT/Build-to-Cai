"""Làm mới số liệu của artifact (Spec 068 §7.3): platform gọi lại tool đọc đã lưu (tool + args) theo quyền của người xem.

Thẻ không bao giờ tự gọi tool: HTML do model viết nên prompt injection (kết quả tool, tài liệu) có thể khiến thẻ gọi mọi
tool đọc dưới quyền người xem. Ở đây platform lưu "công thức" (agent, tool, args — đã kiểm lúc dựng/ghim thẻ) và chạy lại
khi người xem bấm, như Grafana chạy lại truy vấn đã lưu với quyền datasource của người xem. Không gọi model.

Mỗi nguồn chạy tuần tự, qua đúng gate của một lời gọi tool trong run (`McpToolGateway.call_tool` dựng trên **Template hiện
hành**, không memo): binding, inputSchema đã pin, `tool.execute` + `source.read`, phạm vi tài nguyên (Spec 039), egress,
credential. Quyền:

1. `agent.execute` của người xem trên agent dựng thẻ (thẻ cá nhân) và trên agent nguồn, qua `PlatformServices.authorize`
   (có audit) — thiếu thì nguồn đó lỗi `denied`, nguồn khác vẫn chạy;
2. scope = người xem ∩ agent dựng thẻ ∩ agent nguồn (`prepare_execution_scope` rồi `narrow_child_scope` như delegation);
   thẻ Template: người xem ∩ agent nguồn;
3. một **run neo** không model cho mỗi agent nguồn trong một lần làm mới (`runs`: `initiator_id` = người xem, `agent_id` =
   agent nguồn, không hội thoại, không bao giờ `queued` nên worker không nhận; kết thúc `succeeded` hoặc `failed`). Run neo là
   chủ thể của audit `tool_call` và của binding `account: user`.

Lỗi từng nguồn là `{key, code, message}` với `code` ∈ `denied`, `source_unavailable`, `tool_error`, `not_json`,
`too_large`, `truncated`.
"""

import logging
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from sqlalchemy import func, insert, select, update

from governance.auth.actions import Action, ResourceType
from governance.auth.context import ExecutionContext
from harness.runtime.ports import ToolDrift
from harness.runtime.types import ARTIFACT_DATA_MAX_CHARS, ToolCallOutcome, ToolCallResult
from harness.runtime.artifact_data import json_text_problem, serialized_chars
from integrations.mcp_gateway import McpToolGateway
from persistence.audit import PgToolCallAudit
from persistence.connector_modes import mode_reader
from persistence.orgs import root_org
from persistence.schema import runs
from task_services.platform import Denied
from template.model import Template, ArtifactSource
from template.validate import artifact_source_problem

logger = logging.getLogger("cai.artifact_refresh")

# Mã lỗi của gate tool → mã lỗi của nguồn (còn lại là `tool_error`).
_DENIED_CODES = frozenset({"scope_denied", "scope_required", "subject_missing", "not_allowed"})
_UNAVAILABLE_CODES = frozenset({"tool_not_bound"})
_MESSAGES = {
    "denied": "Bạn không có quyền đọc nguồn số liệu này.",
    "source_unavailable": "Nguồn số liệu không còn dùng được (tool hoặc agent đã đổi).",
    "tool_error": "Tool không trả được số liệu.",
    "not_json": "Kết quả của tool không phải JSON.",
    "too_large": "Kết quả của tool quá lớn.",
    "truncated": "Kết quả của tool bị cắt.",
}


@dataclass
class _Anchor:
    run_id: str
    scope_ref: str
    context: ExecutionContext
    calls: int = 0
    ok: int = 0
    failure: dict[str, str] | None = None


@dataclass
class _Refresh:
    """Trạng thái một lần làm mới: scope của agent dựng thẻ, run neo theo agent nguồn, quyền đã kiểm."""

    viewer: ExecutionContext
    title: str
    card_scope: str | None = None
    card_allowed: bool | None = None
    anchors: dict[str, _Anchor] = field(default_factory=dict)
    refused: dict[str, str] = field(default_factory=dict)  # agent nguồn → mã lỗi của mọi nguồn thuộc agent đó
    total_chars: int = 0


class ArtifactRefresher:
    """Chạy các nguồn của một thẻ cho một người xem (xem docstring module)."""

    def __init__(self, services: Any, *, gateway: Callable[[Template, Callable[..., bool]], Any] | None = None) -> None:
        self.services = services
        self.engine = services.engine
        self._gateway = gateway or self._default_gateway

    def _default_gateway(self, template: Template, permits: Callable[..., bool]) -> McpToolGateway:
        def subject_of(run_id: str) -> str | None:
            with self.engine.connect() as conn:
                return conn.execute(select(runs.c.initiator_id).where(runs.c.run_id == run_id)).scalar()

        with self.engine.connect() as conn:
            connection = root_org(conn, template.org_id)  # Spec 087 §8
        # Không memo (Spec 052): mỗi lần làm mới gọi tool thật.
        return McpToolGateway(template, permits=permits, audit=PgToolCallAudit(self.engine), subject_of=subject_of,
                              connection_org=connection, mode_of=mode_reader(self.engine, template.org_id))

    def refresh(self, viewer: ExecutionContext, *, title: str, card_agent: str | None, sources: Sequence[ArtifactSource],
                template: Template) -> tuple[dict[str, Any], list[dict[str, str]]]:
        """(số liệu mới theo `key`, lỗi từng nguồn). Nguồn lỗi không có trong số liệu mới — caller giữ giá trị cũ."""
        state = _Refresh(viewer=viewer, title=title)
        contexts: dict[str, ExecutionContext] = {}

        def permits(scope_ref: str, action: str, resource_type: str, resource_id: str) -> bool:
            context = contexts.get(scope_ref)
            if context is None:
                return False
            try:
                self.services.authorize(context, Action(action), ResourceType(resource_type), resource_id)
            except Denied:
                return False
            return True

        gateway = self._gateway(template, permits)
        data: dict[str, Any] = {}
        errors: list[dict[str, str]] = []
        try:
            for source in sources:
                try:
                    value, code, message = self._fetch(state, source, card_agent, template, gateway, contexts)
                except Exception:  # noqa: BLE001 — một nguồn hỏng (DB, audit…) không làm hỏng cả lần làm mới
                    logger.exception("làm mới thẻ: nguồn %s lỗi ngoài dự kiến", source.key)
                    value, code, message = None, "tool_error", _MESSAGES["tool_error"]
                if code is None:
                    data[source.key] = value
                else:
                    errors.append({"key": source.key, "code": code, "message": message or _MESSAGES[code]})
        finally:
            for anchor in state.anchors.values():
                self._close(anchor)
        return data, errors

    # --- Từng nguồn ---

    def _fetch(self, state: _Refresh, source: ArtifactSource, card_agent: str | None, template: Template, gateway: Any,
               contexts: dict[str, ExecutionContext]) -> tuple[Any, str | None, str | None]:
        agent_id = source.agent_id
        if agent_id in state.refused:
            return None, state.refused[agent_id], None
        anchor = state.anchors.get(agent_id)
        if anchor is None:
            refused = self._open(state, agent_id, card_agent, template, contexts)
            if isinstance(refused, str):
                state.refused[agent_id] = refused
                return None, refused, None
            anchor = state.anchors[agent_id] = refused
        problem = artifact_source_problem(template, agent_id, source.tool_id)
        if problem:
            return self._failed(anchor, "source_unavailable", problem)
        request = ToolCallOutcome(tool_id=source.tool_id, args=dict(source.args))
        first = anchor.calls == 0
        anchor.calls += 1
        try:
            result: ToolCallResult = gateway.call_tool(request, run_id=anchor.run_id, agent_id=agent_id,
                                                       scope_ref=anchor.scope_ref, verify_manifest=first)
        except ToolDrift:
            return self._failed(anchor, "source_unavailable", "Tool đã đổi so với manifest đã pin của connector.")
        if result.status == "denied":
            return self._failed(anchor, "denied")
        if result.status == "error":
            error = result.error
            code = "denied" if error and error.code in _DENIED_CODES else (
                "source_unavailable" if error and error.code in _UNAVAILABLE_CODES else "tool_error")
            return self._failed(anchor, code, error.message if error and code != "denied" else None)
        if result.truncated:
            return self._failed(anchor, "truncated")
        text = next((item.excerpt for item in result.evidence if item.source_ref.source_id.startswith("mcp:")), None)
        value, code = json_text_problem(text)
        if code is not None:
            return self._failed(anchor, code)
        state.total_chars += serialized_chars(value)
        if state.total_chars > ARTIFACT_DATA_MAX_CHARS:
            return self._failed(anchor, "too_large", f"Tổng số liệu của thẻ vượt {ARTIFACT_DATA_MAX_CHARS} ký tự.")
        anchor.ok += 1
        return value, None, None

    @staticmethod
    def _failed(anchor: _Anchor, code: str, message: str | None = None) -> tuple[None, str, str]:
        anchor.failure = {"code": code, "message": message or _MESSAGES[code]}
        return None, code, message or _MESSAGES[code]

    # --- Quyền, scope, run neo ---

    def _allowed(self, viewer: ExecutionContext, agent_id: str) -> bool:
        try:
            self.services.authorize(viewer, Action.AGENT_EXECUTE, ResourceType.AGENT, agent_id)
        except Denied:
            return False
        return True

    def _open(self, state: _Refresh, agent_id: str, card_agent: str | None, template: Template,
              contexts: dict[str, ExecutionContext]) -> _Anchor | str:
        """Run neo cho `agent_id` hoặc mã lỗi (`denied` / `source_unavailable`) cho mọi nguồn của agent đó."""
        viewer = state.viewer
        org, me = viewer.org_id, viewer.initiator_user_id
        if card_agent is not None and state.card_allowed is None:
            state.card_allowed = self._allowed(viewer, card_agent)
        if state.card_allowed is False or not self._allowed(viewer, agent_id):
            return "denied"
        agent = next((item for item in template.agents if item.member_id == agent_id), None)
        if agent is None or agent.disabled:  # agent bị tắt không nhận việc mới (Spec 014 §3)
            return "source_unavailable"
        # scope = người xem ∩ agent dựng thẻ ∩ agent nguồn (như delegation); thẻ Template: người xem ∩ agent nguồn.
        if card_agent is None or card_agent == agent_id:
            scope = self.services.prepare_execution_scope(org_id=org, requester_id=me, agent_id=agent_id)
        else:
            if state.card_scope is None:
                state.card_scope = self.services.prepare_execution_scope(org_id=org, requester_id=me, agent_id=card_agent)
            try:
                scope = self.services.narrow_child_scope(SimpleNamespace(org_id=org, scope_ref=state.card_scope),
                                                         target_agent_id=agent_id)
            except Denied:
                return "denied"
        run_id = f"run_wr_{uuid.uuid4().hex}"
        with self.engine.begin() as conn:
            conn.execute(insert(runs).values(
                run_id=run_id, org_id=org, initiator_id=me, agent_id=agent_id, execution_scope_ref=scope,
                objective=f"Làm mới thẻ {state.title}"[:500], status="running"))
        context = self.services.resolver.resolve_run_context(org, run_id)
        if context is None:
            return "source_unavailable"
        contexts[scope] = context
        return _Anchor(run_id=run_id, scope_ref=scope, context=context)

    def _close(self, anchor: _Anchor) -> None:
        """Run neo kết thúc `succeeded` (có ít nhất một lời gọi ok) hoặc `failed` — không bao giờ để `running`."""
        ok = anchor.ok > 0
        try:
            with self.engine.begin() as conn:
                conn.execute(update(runs).where(runs.c.run_id == anchor.run_id).values(
                    status="succeeded" if ok else "failed", version=runs.c.version + 1, updated_at=func.now(),
                    failure=None if ok else (anchor.failure or {"code": "refresh_failed", "message": _MESSAGES["tool_error"]})))
        except Exception:  # noqa: BLE001 — không đóng được run neo không được làm mất kết quả đã lấy
            logger.exception("làm mới thẻ: không đóng được run neo %s", anchor.run_id)

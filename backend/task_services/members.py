"""Danh bạ member và tóm tắt Template cho FE (Spec 009 §2, §10).

- Trường danh bạ (tên, vị trí, trách nhiệm, role, tuyến báo cáo, khả dụng, agent bị tắt) đọc được bởi
  mọi member của org: chỉ cần viewer là principal active của org.
- Spec 057 §2: `google_email` (email Google admin đã nhập) + `google_linked` (đã đăng nhập bằng Google ít nhất một lần)
  cũng là trường danh bạ: đồng nghiệp cần email để mời họp. Sửa/gỡ ở `task_services.google_identity` (`role.manage`).
- Instructions/model/tools/corpus của agent chỉ trả khi viewer có `agent.read` trên agent đó
  (người giám sát tự có, role khác theo grant của Template).
- `GET /templates/current`: role và agent (phần danh bạ) cho mọi member; corpus chỉ khi viewer
  được `knowledge.retrieve` hoặc `source.read` trên corpus; effect chỉ khi viewer được chạy
  (`agent.execute`) hoặc đọc (`agent.read`) một agent được bind effect đó, hoặc giữ role nhận.

Org chưa có Template hiện hành: `TemplateNotConfigured` (API 409 `template_not_configured`).
Dữ liệu theo Template version hiện hành của org, không theo version run đã pin.
"""

from typing import Any

from sqlalchemy import select

from governance.auth.actions import Action, ResourceType
from integrations.mcp_directory import DirectoryError, load_directory
from persistence.google_identities import GoogleIdentity, identities_of
from persistence.schema import member_profiles
from task_services.pagination import paginate_authorized
from task_services.platform import Denied, NotFound, PlatformServices
from template.effects import agent_effect_types, implicit_effect
from template.errors import TemplateNotConfigured
from template.model import AgentMember, Template
from template.repository import DirectoryEntry, current_pin, load_directory_entries, load_template
from template.runtime import tool_views


def _with_connector_names(views: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Tên + mô tả connector (danh mục deployment, Spec 016) cho tool MCP để UI gộp tool theo connector.

    Chỉ tên và mô tả, không URL, không tài khoản; danh mục lỗi hoặc không có mục thì để None."""
    try:
        directory = load_directory()
    except DirectoryError:
        directory = None
    for view in views:
        entry = directory.get(view["connector_id"]) if directory is not None and view.get("connector_id") else None
        view["connector_name"] = entry.name if entry else None
        view["connector_description"] = entry.description if entry else None
    return views


class MemberServices:
    def __init__(self, services: PlatformServices) -> None:
        self._services = services
        self._engine = services.engine

    def list(self, verified_user_id: str, *, kind: str | None = None, role: str | None = None,
             cursor: str | None = None, limit: int | None = None):
        context = self._services.viewer(verified_user_id)
        template, entries, supervisors = self._load(context.org_id)
        selected = [entry for entry in entries.values()
                    if (kind is None or entry.kind == kind) and (role is None or role in entry.role_ids)]
        google = self._google(context.org_id)
        rows = [self._view(context, template, entry, supervisors, google)
                for entry in sorted(selected, key=lambda e: e.principal_id)]
        return paginate_authorized(rows, limit=limit, kind=f"members:{context.org_id}", cursor=cursor,
                                   key_of=lambda row: {"member_id": row["member_id"]})

    def get(self, verified_user_id: str, member_id: str) -> dict[str, Any]:
        context = self._services.viewer(verified_user_id)
        template, entries, supervisors = self._load(context.org_id)
        if member_id not in entries:
            raise NotFound(member_id)
        return self._view(context, template, entries[member_id], supervisors, self._google(context.org_id))

    def template_summary(self, verified_user_id: str) -> dict[str, Any]:
        context = self._services.viewer(verified_user_id)
        with self._engine.connect() as conn:
            pin = current_pin(conn, context.org_id)
            if pin is None:
                raise TemplateNotConfigured(context.org_id)
            template = load_template(conn, context.org_id, pin.version)
            role_ids = set(load_directory_entries(conn, context.org_id, pin.version, {verified_user_id})
                           .get(verified_user_id, _NO_ENTRY).role_ids)
        allowed = self._allowed_checker(context)
        corpora = [
            {"corpus_id": corpus.corpus_id, "description": corpus.description, "strategy": corpus.strategy,
             "requires_approval": corpus.requires_approval}
            for corpus in template.corpora
            if allowed(Action.KNOWLEDGE_RETRIEVE, ResourceType.KNOWLEDGE, corpus.corpus_id)
            or allowed(Action.SOURCE_READ, ResourceType.SOURCE, corpus.corpus_id)
        ]
        visible_agents = {
            agent.member_id for agent in template.agents
            if allowed(Action.AGENT_EXECUTE, ResourceType.AGENT, agent.member_id)
            or allowed(Action.AGENT_READ, ResourceType.AGENT, agent.member_id)
        }
        # Spec 091 §2: effect khai báo và effect ngầm của tool ghi gắn cho agent thấy được.
        bound = {effect_type for agent in template.agents if agent.member_id in visible_agents
                 for effect_type in agent_effect_types(template, agent)}
        declared = {effect.effect_type for effect in template.effects}
        listed = [*template.effects, *(effect for effect_type in sorted(bound - declared)
                                       if (effect := implicit_effect(template, effect_type)) is not None)]
        effects = [
            {"effect_type": effect.effect_type, "description": effect.description,
             "recipient_role": effect.recipient_role, "requires_approval": effect.requires_approval,
             "kind": effect.kind, "tool_id": effect.tool}
            for effect in listed
            if effect.recipient_role in role_ids or effect.effect_type in bound
        ]
        return {
            "template_id": template.template_id, "org_id": template.org_id, "name": template.name,
            "description": template.description, "version": pin.version, "digest": pin.digest,
            "investigate_gate": template.rules.investigate_gate,
            "roles": [{"role_id": role.role_id, "title": role.title, "responsibilities": role.responsibilities,
                       "reports_to": role.reports_to} for role in template.roles],
            "agents": [{"member_id": agent.member_id, "display_name": agent.display_name, "position": agent.position,
                        "supervisor_role": agent.supervisor_role,
                        "delegate_ids": list(agent.delegates),
                        "details": self._details(agent) if allowed(Action.AGENT_READ, ResourceType.AGENT, agent.member_id)
                        else None}
                       for agent in template.agents],
            "corpora": corpora,
            "effects": effects,
            # Tool bind cho agent viewer thấy, hoặc viewer tự có quyền gọi/đọc (Spec 012 §7).
            "tools": _with_connector_names([
                view for view in tool_views(template)
                if any(view["tool_id"] in agent.tools for agent in template.agents if agent.member_id in visible_agents)
                or (not view["builtin"] and allowed(Action.TOOL_EXECUTE, ResourceType.TOOL, view["tool_id"]))]),
        }

    # --- Nội bộ ---

    def _load(self, org_id: str) -> tuple[Template, dict[str, DirectoryEntry], dict[str, str | None]]:
        with self._engine.connect() as conn:
            pin = current_pin(conn, org_id)
            if pin is None:
                raise TemplateNotConfigured(org_id)
            template = load_template(conn, org_id, pin.version)
            profiles = conn.execute(select(member_profiles.c.principal_id, member_profiles.c.supervisor_principal_id)
                                    .where(member_profiles.c.org_id == org_id,
                                           member_profiles.c.template_version == pin.version)).all()
            entries = load_directory_entries(conn, org_id, pin.version, {row.principal_id for row in profiles})
        return template, entries, {row.principal_id: row.supervisor_principal_id for row in profiles}

    def _google(self, org_id: str) -> dict[str, GoogleIdentity]:
        with self._engine.connect() as conn:
            return identities_of(conn, org_id)

    def _allowed_checker(self, context):
        def allowed(action: Action, resource_type: ResourceType, resource_id: str) -> bool:
            try:
                self._services.authorize(context, action, resource_type, resource_id)
            except Denied:
                return False
            return True
        return allowed

    def _view(self, context, template: Template, entry: DirectoryEntry, supervisors: dict[str, str | None],
              google: dict[str, GoogleIdentity]) -> dict[str, Any]:
        details = None
        agent = next((item for item in template.agents if item.member_id == entry.principal_id), None)
        if entry.kind == "agent" and agent is not None:
            if self._allowed_checker(context)(Action.AGENT_READ, ResourceType.AGENT, entry.principal_id):
                details = self._details(agent)
        return {
            "member_id": entry.principal_id, "kind": entry.kind, "display_name": entry.display_name,
            "position": entry.position, "responsibilities": entry.responsibilities, "role_ids": list(entry.role_ids),
            "reports_to": entry.reports_to, "supervisor_ref": supervisors.get(entry.principal_id),
            "availability": entry.availability, "disabled": bool(agent is not None and agent.disabled),
            "agent": details,
            "google_email": google[entry.principal_id].email if entry.principal_id in google else None,
            "google_linked": entry.principal_id in google and google[entry.principal_id].linked,
        }

    @staticmethod
    def _details(agent: AgentMember) -> dict[str, Any]:
        return {"instructions": agent.instructions, "model_ref": agent.model_ref, "tools": list(agent.tools),
                "corpora": list(agent.corpora), "effects": list(agent.effects),
                "delegate_ids": list(agent.delegates)}


_NO_ENTRY = DirectoryEntry(principal_id="", kind="user", display_name="", position="", responsibilities="",
                           role_ids=(), reports_to=None, availability="unavailable")

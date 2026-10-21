"""Tạo agent mới và tắt/bật agent qua platform (Spec 014).

Mọi thay đổi đi qua validator Template, tạo Template version mới (member/role giữ như version gốc),
đặt hiện hành và ghi audit; idempotency + kiểm tranh chấp version như config editor
(`agent_configuration.py`). Chỉ chạy ở `local`/`test`/`demo`; `production` → `demo_configuration_only`.

**Không tăng quyền (Q4, Q5'; tool theo Spec 016 Q9e''):** người tạo chỉ gắn được thứ mình đang có — tool
T khi người tạo có `agent.execute` trên ít nhất một agent đang bật có T trong `tools` (áp cho `metrics_query`
và tool connector; chỉ `connector.manage` đưa tool mới vào org); `knowledge_search` chỉ gắn được cùng ít
nhất một corpus `indexed`, `knowledge_read` cùng ít nhất một corpus `outline` mà người tạo có `knowledge.retrieve`;
corpus (`knowledge.retrieve`), delegate X
(`agent.execute` trên X), effect E (`task.create` + `notification.create` tới mọi member đang giữ role nhận
của E, và role đó có ít nhất một member), agent cha qua `reports_to` (`agent.configure` trên cha; agent
mới được thêm vào `delegates` của cha).

**Người giám sát (Q3a):** `supervisor_role` phải là role của người tạo; version mới thêm
`agent.execute` trên agent mới vào role đó (ngoại lệ có chủ ý, chỉ cho agent vừa tạo và role của chính
người tạo). Principal giám sát là người tạo; `agent.read`/`agent.configure` có sẵn theo luật người giám sát.

**Tắt/bật (Q8):** cần `agent.configure` trên agent; field `disabled` trong file agent. Agent tắt vẫn nằm
trong `delegates` của cha nhưng bị ẩn khỏi danh sách delegate lúc chạy; không lan xuống agent nó delegate.
"""

import hashlib
import json

from pydantic import ValidationError
from sqlalchemy import insert, select

from api.errors import ApiError
from domain.canonical import canonical_json, proposal_content_digest
from governance.auth.actions import Action, ResourceType
from persistence.audit import append_audit
from persistence.schema import agent_config_revisions, principals, role_memberships
from task_services.agent_configuration import agent_models, config_directory
from task_services.platform import Conflict, Denied, NotFound
from task_services.provider_keys import catalog_unavailable
from runtime_config import demo_features_allowed
from template.errors import TemplateError, TemplateNotConfigured
from template.loader import check_template
from template.model import AgentMember, Permission, Template
from template.repository import agent_revisions, current_pin, load_directory_entries, load_template
from template.runtime import tool_views
from template.store import TemplateStore, lock_org

DEFAULT_MODEL_REF = "model-specialist"


# Spec 053 / Spec 063 §2: chiến lược corpus mà tool knowledge cần (`knowledge_search` tìm corpus indexed,
# `knowledge_read` đọc section corpus outline).
_KNOWLEDGE_STRATEGY = {"knowledge_search": "indexed", "knowledge_read": "outline"}


class AgentLifecycleServices:
    def __init__(self, services, config_dir=None):
        self.services = services
        self.engine = services.engine
        self.config_dir = config_dir or config_directory()

    # --- Quyền ---

    def _context(self, caller):
        context = self.services.viewer(caller)
        if not demo_features_allowed():
            raise Denied("demo_configuration_only")
        return context

    def _allowed(self, context, action, resource_type, resource_id, digest=None) -> bool:
        """Người tạo có grant hay không. Approval rule (ví dụ `assign_to_role`) không phải thiếu quyền:
        nó vẫn áp lúc agent mới giao việc thật, nên ở đây chỉ xét grant (`approval_handled`)."""
        try:
            self.services.authorize(context, action, resource_type, resource_id, payload_digest=digest,
                                    approval_handled=True)
        except Denied:
            return False
        return True

    def _authorize_create(self, context, digest):
        self.services.authorize(context, Action.AGENT_CREATE, ResourceType.AGENT, context.org_id, payload_digest=digest)

    def _current(self, org_id):
        with self.engine.connect() as conn:
            pin = current_pin(conn, org_id)
            if pin is None:
                raise TemplateNotConfigured(org_id)
            return pin, load_template(conn, org_id, pin.version)

    def _roles_of(self, conn, org_id, version, principal_id) -> list[str]:
        entries = load_directory_entries(conn, org_id, version, {principal_id})
        entry = entries.get(principal_id)
        return list(entry.role_ids) if entry else []

    def _role_holders(self, conn, org_id, version, role_id) -> list[str]:
        return sorted(conn.execute(select(role_memberships.c.principal_id).where(
            role_memberships.c.org_id == org_id, role_memberships.c.template_version == version,
            role_memberships.c.role_id == role_id)).scalars())

    def _grantable(self, context, template: Template, version: int):
        """Những thứ người tạo được gắn cho agent mới (mỗi lần kiểm có audit như mọi decision)."""
        # Action loại effect (task.create, notification.create) bắt buộc digest: dùng digest của chính
        # phép kiểm (không tạo gì), để evaluator xét grant như mọi lần kiểm khác.
        probe = proposal_content_digest(action="agent.create.grant_check", recipient_ref=context.org_id,
                                        canonical_payload={})
        allowed = lambda action, rtype, rid: self._allowed(context, action, rtype, rid, probe)  # noqa: E731
        corpora = {c.corpus_id: c for c in template.corpora
                   if allowed(Action.KNOWLEDGE_RETRIEVE, ResourceType.KNOWLEDGE, c.corpus_id)}
        delegates = {a.member_id for a in template.agents
                     if allowed(Action.AGENT_EXECUTE, ResourceType.AGENT, a.member_id)}
        # Spec 016 Q9e'': tool T gắn được khi người tạo chạy được ít nhất một agent đang bật có T.
        usable = {tool for a in template.agents if a.member_id in delegates and not a.disabled for tool in a.tools}
        tools = set()
        for binding in template.tools:
            if binding.tool_id in _KNOWLEDGE_STRATEGY:
                # knowledge_search tìm corpus `indexed`, knowledge_read đọc section corpus `outline` (Spec 053, 063).
                ok = any(c.strategy == _KNOWLEDGE_STRATEGY[binding.tool_id] for c in corpora.values())
            else:
                ok = binding.tool_id in usable
            if ok and binding.tool_id == "template_request_change":
                # Spec 058 §8: agent mới gửi yêu cầu sửa Template thay requester → người tạo phải tự có
                # `template.propose` (grant của agent không lan sang người chạy agent).
                ok = allowed(Action.TEMPLATE_PROPOSE, ResourceType.TEMPLATE, template.org_id)
            if ok:
                tools.add(binding.tool_id)
        parents = {a.member_id for a in template.agents
                   if allowed(Action.AGENT_CONFIGURE, ResourceType.AGENT, a.member_id)}
        effects = set()
        with self.engine.connect() as conn:
            for effect in template.effects:
                if effect.kind != "task":
                    continue  # effect tool (Spec 022) không gắn qua form tạo agent
                holders = self._role_holders(conn, template.org_id, version, effect.recipient_role)
                if holders and all(allowed(Action.TASK_CREATE, ResourceType.TASK, h)
                                   and allowed(Action.NOTIFICATION_CREATE, ResourceType.NOTIFICATION, h)
                                   for h in holders):
                    effects.add(effect.effect_type)
            roles = self._roles_of(conn, template.org_id, version, context.initiator_user_id)
        return {"tools": tools, "corpora": corpora, "delegates": delegates, "parents": parents,
                "effects": effects, "roles": roles}

    # --- Options ---

    def options(self, caller):
        context = self._context(caller)
        pin, template = self._current(context.org_id)
        self._authorize_create(context, _options_digest(context.org_id))
        grant = self._grantable(context, template, pin.version)
        models = agent_models(json.loads((self.config_dir / "models.json").read_text(encoding="utf-8"))["models"])
        agents = {a.member_id: a for a in template.agents}
        ref = lambda ids: [{"agent_id": i, "name": agents[i].display_name, "description": agents[i].responsibilities}  # noqa: E731
                           for i in sorted(ids)]
        return {
            "template_version": pin.version,
            "supervisor_roles": grant["roles"],
            "model_catalog": sorted(models),
            "model_labels": {key: value["model"] for key, value in models.items()},
            "model_unavailable": catalog_unavailable(self.engine, context.org_id, self.config_dir, models),
            "default_model_ref": DEFAULT_MODEL_REF,
            "tool_options": [{k: v[k] for k in ("tool_id", "description", "connector", "risk_tier")}
                             for v in tool_views(template) if v["tool_id"] in grant["tools"]],
            "corpus_options": [{"corpus_id": c.corpus_id, "description": c.description, "strategy": c.strategy}
                               for c in grant["corpora"].values()],
            "skill_options": [{"skill_id": s.skill_id, "name": s.name, "description": s.description}
                              for s in template.skills],
            "delegate_options": ref(grant["delegates"]),
            "effect_options": [{"effect_type": e.effect_type, "description": e.description,
                                "recipient_role": e.recipient_role}
                               for e in template.effects if e.effect_type in grant["effects"] and e.kind == "task"],
            "parent_options": ref(grant["parents"]),
            # Spec 048: quy ước chung của Template, agent mới cũng nhận (chỉ đọc).
            "shared_instructions": template.shared_instructions,
        }

    # --- Tạo ---

    def create(self, caller, body, idempotency_key):
        context = self._context(caller)
        digest = _digest({"operation": "agent.create", **body.model_dump(mode="json")})
        self._authorize_create(context, digest)
        org = context.org_id
        replay = self._replay(org, caller, idempotency_key, digest)
        if replay is not None:
            return replay
        pin, template = self._current(org)
        grant = self._grantable(context, template, pin.version)
        self._check_no_escalation(body, template, grant)
        member = agent_member_from(body)
        with self.engine.begin() as conn:
            lock_org(conn, org)
            replay = self._replay(org, caller, idempotency_key, digest, conn=conn)
            if replay is not None:
                return replay
            current = self._check_version(conn, org, body.expected_template_version)
            if current.version != pin.version:
                raise Conflict("Template đã đổi. Tải lại trước khi tạo agent.")
            if conn.execute(select(principals.c.principal_id).where(
                    principals.c.org_id == org, principals.c.principal_id == body.member_id)).first() is not None:
                raise Conflict(f"member_id '{body.member_id}' đã tồn tại.")
            updated = _with_new_agent(template, member)
            _validate(updated)
            conn.execute(insert(principals).values(principal_id=member.member_id, org_id=org, kind="agent",
                                                   display_name=member.display_name))
            new_pin = TemplateStore.append_edited_version(conn, updated, base_version=pin.version,
                                                          created_by=caller, added_agents={member.member_id: caller})
            response = _receipt(member.member_id, new_pin.version, disabled=False, revision=0)
            self._remember(conn, org, member.member_id, 0, caller, idempotency_key, digest, response)
            append_audit(conn, org_id=org, actor_id=caller, event="agent.created", resource_type="agent",
                         resource_id=member.member_id, decision="allow", agent_id=member.member_id,
                         reason_code=f"template_version_{new_pin.version}", payload_digest=digest)
        return response

    def _check_no_escalation(self, body, template: Template, grant) -> None:
        """403 với lý do rõ khi gắn thứ người tạo không có (Spec 014 §2, acceptance 2)."""
        if body.supervisor_role not in grant["roles"]:
            raise Denied(f"supervisor_role_not_held:{body.supervisor_role}")
        known_tools = {t.tool_id for t in template.tools}
        for tool in body.tools:
            if tool in known_tools and tool not in grant["tools"]:
                raise Denied(f"tool_not_held:{tool}")
        corpus_ids = {c.corpus_id for c in template.corpora}
        for corpus in body.corpora:
            if corpus in corpus_ids and corpus not in grant["corpora"]:
                raise Denied(f"corpus_not_held:{corpus}")
        for tool, strategy in _KNOWLEDGE_STRATEGY.items():
            if tool in body.tools and not any(
                    grant["corpora"].get(c) is not None and grant["corpora"][c].strategy == strategy
                    for c in body.corpora):
                raise Denied(f"tool_not_held:{tool}")
        agent_ids = {a.member_id for a in template.agents}
        for target in body.delegates:
            if target in agent_ids and target not in grant["delegates"]:
                raise Denied(f"delegate_not_held:{target}")
        effect_types = {e.effect_type for e in template.effects}
        for effect in body.effects:
            if effect in effect_types and effect not in grant["effects"]:
                raise Denied(f"effect_not_held:{effect}")
        if body.reports_to is not None and body.reports_to in agent_ids and body.reports_to not in grant["parents"]:
            raise Denied(f"parent_not_configurable:{body.reports_to}")
        # ID lạ (không có trong Template) để validator báo 422 có đường dẫn trường.

    # --- Tắt / bật ---

    def set_status(self, caller, agent_id, body, idempotency_key):
        context = self._context(caller)
        org = context.org_id
        digest = _digest({"operation": "agent.status", "agent_id": agent_id, **body.model_dump(mode="json")})
        pin, template = self._current(org)
        if agent_id not in {a.member_id for a in template.agents}:
            raise NotFound(agent_id)
        self.services.authorize(context, Action.AGENT_CONFIGURE, ResourceType.AGENT, agent_id, payload_digest=digest)
        with self.engine.begin() as conn:
            lock_org(conn, org)
            replay = self._replay(org, caller, idempotency_key, digest, conn=conn)
            if replay is not None:
                return replay
            current = self._check_version(conn, org, body.expected_template_version)
            template = load_template(conn, org, current.version)
            agents = {a.member_id: a for a in template.agents}
            if agent_id not in agents:
                raise NotFound(agent_id)
            edited = agents[agent_id].model_copy(update={"disabled": body.disabled})
            updated = Template.model_validate(template.model_dump() | {"agents": [
                (edited if a.member_id == agent_id else a).model_dump() for a in template.agents]})
            _validate(updated)
            new_pin = TemplateStore.append_edited_version(conn, updated, base_version=current.version, created_by=caller)
            revision = agent_revisions(conn, org).get(agent_id, 0) + 1
            response = _receipt(agent_id, new_pin.version, disabled=body.disabled, revision=revision)
            self._remember(conn, org, agent_id, revision, caller, idempotency_key, digest, response)
            append_audit(conn, org_id=org, actor_id=caller, event="agent.disabled" if body.disabled else "agent.enabled",
                         resource_type="agent", resource_id=agent_id, decision="allow", agent_id=agent_id,
                         reason_code=f"template_version_{new_pin.version}", payload_digest=digest)
        return response

    # --- Nội bộ ---

    @staticmethod
    def _check_version(conn, org, expected):
        current = current_pin(conn, org)
        if current is None:
            raise Conflict("Org không còn Template hiện hành. Tải lại trước khi lưu.")
        if expected != current.version:
            raise Conflict("Template đã có version mới. Tải lại trước khi lưu để tránh ghi đè.")
        return current

    def _replay(self, org, caller, key, digest, *, conn=None):
        statement = select(agent_config_revisions).where(
            agent_config_revisions.c.org_id == org, agent_config_revisions.c.actor_id == caller,
            agent_config_revisions.c.idempotency_key == key)
        if conn is None:
            with self.engine.connect() as own:
                previous = own.execute(statement).one_or_none()
        else:
            previous = conn.execute(statement).one_or_none()
        if previous is None:
            return None
        if previous.request_digest != digest:
            raise Conflict("Idempotency-Key đã được dùng cho thao tác khác.")
        return previous.response

    @staticmethod
    def _remember(conn, org, agent_id, revision, caller, key, digest, response):
        conn.execute(insert(agent_config_revisions).values(org_id=org, agent_id=agent_id, revision=revision,
            actor_id=caller, idempotency_key=key, request_digest=digest, response=response))


def agent_member_from(body) -> AgentMember:
    """`AgentMember` từ lệnh tạo agent (422 `invalid_configuration` khi field không hợp lệ). Dùng chung với `template_update`."""
    try:
        return AgentMember(
            member_id=body.member_id, display_name=body.display_name, position=body.position,
            responsibilities=body.responsibilities, supervisor_role=body.supervisor_role,
            reports_to=body.reports_to, model_ref=body.model_ref or DEFAULT_MODEL_REF,
            delegates=tuple(body.delegates), tools=tuple(body.tools), corpora=tuple(body.corpora),
            effects=tuple(body.effects), skills=tuple(body.skills), instructions=body.instructions,
            mascot_color=body.mascot_color)
    except ValidationError as exc:
        raise ApiError(422, "invalid_configuration", str(exc)) from exc


def _digest(payload) -> str:
    return hashlib.sha256(canonical_json(payload).encode()).hexdigest()


def _options_digest(org_id: str) -> str:
    # `agent.create` là action effect nên bind digest; xem options không tạo gì, digest cố định theo org.
    return proposal_content_digest(action="agent.create.options", recipient_ref=org_id, canonical_payload={})


def _receipt(agent_id, version, *, disabled, revision):
    return {"agent_id": agent_id, "template_version": version, "disabled": disabled, "revision": revision}


def _with_new_agent(template: Template, member: AgentMember) -> Template:
    """Template + agent mới, cùng phần platform tự thêm (`with_agent_links`)."""
    added = Template.model_validate(template.model_dump() | {
        "agents": [*(agent.model_dump() for agent in template.agents), member.model_dump()]})
    return with_agent_links(added, member)


def with_agent_links(template: Template, member: AgentMember) -> Template:
    """Phần platform tự thêm cho agent mới `member` (đã nằm trong `template`): `agent.execute` cho supervisor_role, gắn dưới
    cha (`delegates` của `reports_to`). Dùng chung với `template_update` (Spec 090 §4); đã có thì không thêm lại.

    Role quản trị (giữ `role.manage` trên org) được thêm `agent.read` + `agent.configure` trên agent mới: người giám sát không
    tự lưu cấu hình (Spec 058 §12) nên phải có người duyệt yêu cầu sửa agent này."""
    resource = f"agent:{member.member_id}"
    roles = []
    for role in template.roles:
        wanted = []
        if role.role_id == member.supervisor_role:
            wanted.append(Permission(action=Action.AGENT_EXECUTE, resource=resource))
        if any(item.action is Action.ROLE_MANAGE for item in role.permissions):
            wanted += [Permission(action=action, resource=resource) for action in (Action.AGENT_READ, Action.AGENT_CONFIGURE)]
        added = [item for item in wanted if item not in role.permissions]
        if added:
            role = role.model_copy(update={"permissions": (*role.permissions, *added)})
        roles.append(role.model_dump())
    agents = []
    for agent in template.agents:
        if (member.reports_to is not None and agent.member_id == member.reports_to
                and member.member_id not in agent.delegates):
            agent = agent.model_copy(update={"delegates": (*agent.delegates, member.member_id)})
        agents.append(agent.model_dump())
    return Template.model_validate(template.model_dump() | {"roles": roles, "agents": agents})


def _validate(template: Template) -> None:
    try:
        check_template(template)
    except TemplateError as exc:
        raise ApiError(422, "invalid_configuration", str(exc)) from exc

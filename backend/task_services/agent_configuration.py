"""Config editor demo: lưu trực tiếp, không approval.

Org legacy: active human trong cùng org được sửa; bundle lưu ở `agent_config_bundles`.
Org dùng Template (Spec 009 §1, §4): đọc đầy đủ cần `agent.read`, lưu cần `agent.configure` trên
agent (người giám sát tự có); mỗi lần lưu tạo Template version mới bất biến, validate bằng
validator của Template rồi đặt làm version hiện hành. Run đang chạy giữ version đã pin.

Không dùng quyền sửa config để cấp agent.execute/source/tool grant. Scope exception này chỉ
cho môi trường local/test hiện tại; production cần policy riêng trước khi bật.
"""
import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from pydantic import ValidationError

from agents.catalog import TOOL_IDS, effective_tools, skill_catalog
from agents.effective import effective_registry
from agents.registry import AgentConfig
from api.errors import ApiError
from domain.canonical import canonical_json
from governance.auth.actions import Action, ResourceType
from persistence.audit import append_audit
from persistence.schema import agent_config_bundles, agent_config_revisions, principals
from task_services.pagination import paginate_authorized
from task_services.platform import Conflict, Denied, NotFound
from template.errors import TemplateError
from template.loader import check_template
from template.model import AgentMember, Delegation, Template
from template.repository import agent_revisions, current_pin, load_template
from template.runtime import TemplateAgentRegistry, agent_config
from template.store import TemplateStore, lock_org


def config_directory():
    return Path(os.environ.get("CAI_CONFIG_DIR", Path(__file__).resolve().parents[2] / "configs"))


def validate_topology(agents):
    for agent in agents.values():
        targets = agent.delegate_agent_ids
        if len(set(targets)) != len(targets) or agent.agent_id in targets:
            raise ValueError("Delegation không được trùng hoặc gọi chính agent.")
        if any(key not in agents for key in targets):
            raise ValueError("Agent nhận delegation không còn trong catalog.")
        if agent.delegation_role == "specialist" and targets:
            if len(targets) != 1 or agents[targets[0]].delegation_role != "coordinator":
                raise ValueError("Specialist chỉ được chuyển việc tới một coordinator.")
        # Leaf specialists có thể trả support request về parent, không tạo edge dispatch.
        if agent.delegation_role == "coordinator" and agent.supervisor_agent_id:
            raise ValueError("Coordinator không có supervisor edge của specialist.")
    def walk(key, path):
        if key in path:
            raise ValueError("Delegation tạo vòng lặp. Hãy bỏ một quan hệ trước khi lưu.")
        for target in agents[key].delegate_agent_ids:
            walk(target, path | {key})
    for key in agents:
        walk(key, set())


class AgentConfigurationServices:
    def __init__(self, services, config_dir=None):
        self.services = services
        self.engine = services.engine
        self.config_dir = config_dir or config_directory()

    def _context(self, caller):
        context = self.services.viewer(caller)
        if os.environ.get("CAI_ENV", "local") not in {"local", "test"}:
            raise Denied("demo_configuration_only")
        return context

    def _registry(self, org):
        return effective_registry(self.engine, self.config_dir, org)

    @staticmethod
    def _fields(agent):
        return dict(agent_id=agent.agent_id, name=agent.display_name, description=agent.description,
            role=agent.role, instructions=agent.instructions, model_ref=agent.model_ref,
            skill_ids=list(agent.skill_ids), tool_ids=list(effective_tools(agent)),
            delegation_role=agent.delegation_role, delegate_agent_ids=list(agent.delegate_agent_ids))

    def list(self, caller, *, cursor=None, limit=None):
        context = self._context(caller)
        agents = self._registry(context.org_id).agents()
        rows = [dict(agent_id=a.agent_id, name=a.display_name, description=a.description, role=a.role,
            delegation_role=a.delegation_role, applied_revision=a.config_revision, pending_revision=None)
            for a in sorted(agents.values(), key=lambda a: a.agent_id)]
        return paginate_authorized(rows, limit=limit, kind=f"agents:{context.org_id}", cursor=cursor,
            key_of=lambda row: {"agent_id": row["agent_id"]})

    def get(self, caller, agent_id):
        context = self._context(caller)
        registry = self._registry(context.org_id)
        agent = registry.agents().get(agent_id)
        if agent is None:
            raise NotFound(agent_id)
        template = isinstance(registry, TemplateAgentRegistry)
        if template:
            # Instructions/model/tools của agent cần agent.read; danh bạ đọc qua GET /agents.
            self.services.authorize(context, Action.AGENT_READ, ResourceType.AGENT, agent_id)
        models = json.loads((self.config_dir / "models.json").read_text(encoding="utf-8"))["models"]
        return self._fields(agent) | dict(model_catalog=sorted(models), model_labels={key: value["model"] for key, value in models.items()},
            skill_catalog=[] if template else sorted(skill_catalog(self.config_dir)),
            tool_catalog=registry.tool_catalog if template else list(TOOL_IDS),
            applied_revision=agent.config_revision, pending_revision=None, version=agent.config_revision)

    def save(self, caller, agent_id, body, idempotency_key):
        context = self._context(caller)
        # Check identity/agent boundary even on idempotency replay.
        registry = self._registry(context.org_id)
        if agent_id not in registry.agents():
            raise NotFound(agent_id)
        digest = hashlib.sha256(canonical_json({"agent_id":agent_id, **body.model_dump(mode="json")}).encode()).hexdigest()
        if isinstance(registry, TemplateAgentRegistry):
            return self._save_template_version(context, caller, agent_id, body, idempotency_key, digest)
        with self.engine.begin() as conn:
            conn.execute(pg_insert(agent_config_bundles).values(org_id=context.org_id,
                agents={k:a.model_dump(mode="json") for k,a in registry.agents().items()})
                .on_conflict_do_nothing(index_elements=["org_id"]))
            bundle = conn.execute(select(agent_config_bundles).where(
                agent_config_bundles.c.org_id == context.org_id).with_for_update()).one()
            previous = conn.execute(select(agent_config_revisions).where(
                agent_config_revisions.c.org_id == context.org_id,
                agent_config_revisions.c.actor_id == caller,
                agent_config_revisions.c.idempotency_key == idempotency_key)).one_or_none()
            if previous:
                if previous.request_digest != digest:
                    raise Conflict("Idempotency-Key đã được dùng cho cấu hình khác.")
                return previous.response
            agents = {k:AgentConfig.model_validate(v) for k,v in bundle.agents.items()}
            current = agents[agent_id]
            if body.expected_version != current.config_revision:
                raise Conflict("Cấu hình đã được sửa. Tải lại trước khi lưu để tránh ghi đè.")
            try:
                registry.model_binding(body.model_ref)
                if not set(body.skill_ids) <= skill_catalog(self.config_dir).keys():
                    raise ValueError("Skill không có trong catalog.")
                if not set(body.tool_ids) <= set(TOOL_IDS):
                    raise ValueError("Tool chưa được runtime hỗ trợ.")
                if len(set(body.tool_ids)) != len(body.tool_ids) or len(set(body.skill_ids)) != len(body.skill_ids):
                    raise ValueError("Skill/tool không được chọn trùng.")
                # Runtime coordinator/relay chưa có đường tool loop riêng.
                if body.tool_ids and (body.delegation_role == "coordinator" or body.delegate_agent_ids):
                    raise ValueError("Tool trực tiếp hiện chỉ hỗ trợ specialist không có delegation; hãy giao việc cho specialist tool.")
                new = AgentConfig(agent_id=agent_id, display_name=body.name, description=body.description,
                    role=body.role, instructions=body.instructions, model_ref=body.model_ref,
                    skill_ids=tuple(body.skill_ids), tool_ids=tuple(body.tool_ids),
                    delegation_role=body.delegation_role, delegate_agent_ids=tuple(body.delegate_agent_ids),
                    supervisor_agent_id=(body.delegate_agent_ids[0] if body.delegation_role == "specialist" and body.delegate_agent_ids else None),
                    config_revision=current.config_revision + 1)
                agents[agent_id] = new
                active_ids = set(conn.execute(select(principals.c.principal_id).where(
                    principals.c.org_id == context.org_id, principals.c.kind == "agent",
                    principals.c.status == "active")).scalars())
                if any(set(a.delegate_agent_ids) - active_ids for a in agents.values()):
                    raise ValueError("Delegation tham chiếu agent không hoạt động.")
                validate_topology(agents)
            except (ValueError, LookupError) as exc:
                raise ApiError(422, "invalid_configuration", str(exc)) from exc
            response = self._fields(new) | dict(revision=new.config_revision, status="applied",
                created_at=datetime.now(UTC).isoformat(), version=new.config_revision)
            conn.execute(update(agent_config_bundles).where(agent_config_bundles.c.org_id == context.org_id)
                .values(agents={k:a.model_dump(mode="json") for k,a in agents.items()}, version=bundle.version+1,
                        updated_at=datetime.now(UTC)))
            conn.execute(insert(agent_config_revisions).values(org_id=context.org_id, agent_id=agent_id,
                revision=new.config_revision, actor_id=caller, idempotency_key=idempotency_key,
                request_digest=digest, response=response))
            append_audit(conn, org_id=context.org_id, actor_id=caller, event="agent.configuration.applied",
                resource_type="agent", resource_id=agent_id, decision="allow", agent_id=agent_id,
                reason_code="demo_direct_edit", payload_digest=digest)
            return response

    def _save_template_version(self, context, caller, agent_id, body, idempotency_key, digest):
        """Org Template: agent đã sửa → Template version mới (bất biến), đặt làm hiện hành."""
        self.services.authorize(context, Action.AGENT_CONFIGURE, ResourceType.AGENT, agent_id, payload_digest=digest)
        org = context.org_id
        with self.engine.begin() as conn:
            lock_org(conn, org)
            previous = conn.execute(select(agent_config_revisions).where(
                agent_config_revisions.c.org_id == org,
                agent_config_revisions.c.actor_id == caller,
                agent_config_revisions.c.idempotency_key == idempotency_key)).one_or_none()
            if previous:
                if previous.request_digest != digest:
                    raise Conflict("Idempotency-Key đã được dùng cho cấu hình khác.")
                return previous.response
            pin = current_pin(conn, org)
            if pin is None:
                raise Conflict("Org không còn Template hiện hành. Tải lại trước khi lưu.")
            template = load_template(conn, org, pin.version)
            members = {member.member_id: member for member in template.agents}
            if agent_id not in members:
                raise NotFound(agent_id)
            revision = agent_revisions(conn, org).get(agent_id, 0)
            if body.expected_version != revision:
                raise Conflict("Cấu hình đã được sửa. Tải lại trước khi lưu để tránh ghi đè.")
            try:
                if body.skill_ids:
                    raise ValueError("Template chưa hỗ trợ skill; bỏ chọn skill trước khi lưu.")
                if len(set(body.tool_ids)) != len(body.tool_ids):
                    raise ValueError("Tool không được chọn trùng.")
                # Runtime coordinator/relay chưa có đường tool loop riêng (giống org legacy).
                if body.tool_ids and (body.delegation_role == "coordinator" or body.delegate_agent_ids):
                    raise ValueError("Tool trực tiếp hiện chỉ hỗ trợ specialist không có delegation; hãy giao việc cho specialist tool.")
                edited = AgentMember.model_validate(members[agent_id].model_dump() | dict(
                    display_name=body.name, position=body.role, responsibilities=body.description,
                    instructions=body.instructions, model_ref=body.model_ref, tools=tuple(body.tool_ids),
                    delegation=Delegation(role=body.delegation_role, delegates=tuple(body.delegate_agent_ids)).model_dump(),
                ))
                updated = Template.model_validate(template.model_dump() | {"agents": [
                    (edited if member.member_id == agent_id else member).model_dump() for member in template.agents]})
                check_template(updated)
            except TemplateError as exc:
                raise ApiError(422, "invalid_configuration", str(exc)) from exc
            except (ValueError, ValidationError) as exc:
                raise ApiError(422, "invalid_configuration", str(exc)) from exc
            new_pin = TemplateStore.append_edited_version(conn, updated, base_version=pin.version, created_by=caller)
            new = agent_config(edited, revision=revision + 1)
            response = self._fields(new) | dict(revision=new.config_revision, status="applied",
                created_at=datetime.now(UTC).isoformat(), version=new.config_revision)
            conn.execute(insert(agent_config_revisions).values(org_id=org, agent_id=agent_id,
                revision=new.config_revision, actor_id=caller, idempotency_key=idempotency_key,
                request_digest=digest, response=response))
            append_audit(conn, org_id=org, actor_id=caller, event="agent.configuration.applied",
                resource_type="agent", resource_id=agent_id, decision="allow", agent_id=agent_id,
                reason_code=f"template_version_{new_pin.version}", payload_digest=digest)
            return response

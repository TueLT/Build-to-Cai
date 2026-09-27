"""Config editor demo: lưu trực tiếp, không approval.

Agent lấy từ Template version hiện hành (Spec 009 §1, §4): đọc đầy đủ cần `agent.read`, lưu cần
`agent.configure` trên agent (người giám sát tự có); mỗi lần lưu tạo Template version mới bất
biến, validate bằng validator của Template rồi đặt làm version hiện hành. Run đang chạy giữ
version đã pin. Skill chọn trong catalog `skills/` của Template, kiểm bằng cùng luật validate
(tồn tại, không trùng, agent có đủ tool skill cần, trong cap). Org chưa có Template →
`TemplateNotConfigured` (API 409). Bảng
`agent_config_bundles` của editor cũ không còn được đọc/ghi.

Không dùng quyền sửa config để cấp agent.execute/source/tool grant cho role. Lưu ý Spec 016 §4: quyền dùng
tool sinh từ `agent.execute` trên agent bind tool, nên gắn thêm tool (trong `tools.yaml` của Template, do
`connector.manage` hoặc Template author đưa vào) cho agent qua editor là cho mọi người chạy được agent đó dùng
tool này; người giám sát agent quyết định việc đó. Scope exception này chỉ
cho môi trường `local`/`test`/`demo` (demo sau access gate); `production` cần policy riêng trước khi bật.
"""
import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import insert, select

from pydantic import ValidationError

from agents.catalog import effective_tools
from agents.effective import effective_registry
from api.errors import ApiError
from domain.canonical import canonical_json
from governance.auth.actions import Action, ResourceType
from persistence.audit import append_audit
from persistence.schema import agent_config_revisions
from runtime_config import demo_features_allowed
from task_services.pagination import paginate_authorized
from task_services.platform import Conflict, Denied, NotFound
from template.errors import TemplateError
from template.loader import check_template
from template.model import AgentMember, Template
from template.repository import agent_revisions, current_pin, load_template
from template.runtime import agent_config
from template.store import TemplateStore, lock_org


def config_directory():
    return Path(os.environ.get("CAI_CONFIG_DIR", Path(__file__).resolve().parents[2] / "configs"))


class AgentConfigurationServices:
    def __init__(self, services, config_dir=None):
        self.services = services
        self.engine = services.engine
        self.config_dir = config_dir or config_directory()

    def _context(self, caller):
        context = self.services.viewer(caller)
        if not demo_features_allowed():
            raise Denied("demo_configuration_only")
        return context

    def _registry(self, org):
        return effective_registry(self.engine, self.config_dir, org)

    @staticmethod
    def _fields(agent):
        return dict(agent_id=agent.agent_id, name=agent.display_name, description=agent.description,
            role=agent.role, instructions=agent.instructions, model_ref=agent.model_ref,
            skill_ids=list(agent.skill_ids), tool_ids=list(effective_tools(agent)),
            delegate_agent_ids=list(agent.delegate_agent_ids), disabled=agent.disabled)

    def list(self, caller, *, cursor=None, limit=None):
        context = self._context(caller)
        agents = self._registry(context.org_id).agents()
        rows = [dict(agent_id=a.agent_id, name=a.display_name, description=a.description, role=a.role,
            applied_revision=a.config_revision, pending_revision=None, disabled=a.disabled)
            for a in sorted(agents.values(), key=lambda a: a.agent_id)]
        return paginate_authorized(rows, limit=limit, kind=f"agents:{context.org_id}", cursor=cursor,
            key_of=lambda row: {"agent_id": row["agent_id"]})

    def get(self, caller, agent_id):
        context = self._context(caller)
        registry = self._registry(context.org_id)
        agent = registry.agents().get(agent_id)
        if agent is None:
            raise NotFound(agent_id)
        # Instructions/model/tools của agent cần agent.read; danh bạ đọc qua GET /agents.
        self.services.authorize(context, Action.AGENT_READ, ResourceType.AGENT, agent_id)
        models = json.loads((self.config_dir / "models.json").read_text(encoding="utf-8"))["models"]
        # Skill catalog = skill trong `skills/` của Template hiện hành (id, tên, khi nào dùng); thân skill
        # không trả ở đây.
        skills = registry.skill_catalog
        return self._fields(agent) | dict(model_catalog=sorted(models), model_labels={key: value["model"] for key, value in models.items()},
            skill_catalog=[item["skill_id"] for item in skills], skill_options=skills, tool_catalog=registry.tool_catalog,
            tool_options=registry.tool_options,
            applied_revision=agent.config_revision, pending_revision=None, version=agent.config_revision,
            template_version=registry.template_pin.version)

    def save(self, caller, agent_id, body, idempotency_key):
        context = self._context(caller)
        # Check identity/agent boundary even on idempotency replay.
        registry = self._registry(context.org_id)
        if agent_id not in registry.agents():
            raise NotFound(agent_id)
        digest = hashlib.sha256(canonical_json({"agent_id":agent_id, **body.model_dump(mode="json")}).encode()).hexdigest()
        return self._save_template_version(context, caller, agent_id, body, idempotency_key, digest)

    def _save_template_version(self, context, caller, agent_id, body, idempotency_key, digest):
        """Agent đã sửa → Template version mới (bất biến), đặt làm hiện hành."""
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
                if len(set(body.tool_ids)) != len(body.tool_ids):
                    raise ValueError("Tool không được chọn trùng.")
                # Graph hợp nhất (Spec 015): agent vừa có tool vừa giao việc được; validator Template
                # kiểm tham chiếu, vòng và độ sâu delegate.
                edited = AgentMember.model_validate(members[agent_id].model_dump() | dict(
                    display_name=body.name, position=body.role, responsibilities=body.description,
                    instructions=body.instructions, model_ref=body.model_ref, tools=tuple(body.tool_ids),
                    skills=tuple(body.skill_ids), delegates=tuple(body.delegate_agent_ids),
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

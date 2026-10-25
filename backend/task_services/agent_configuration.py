"""Config editor: lưu trực tiếp, không approval; quyền theo role và audit ở mọi môi trường (Spec 112 §3.8).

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
tool này; người giám sát agent quyết định việc đó (người giữ `agent.configure`, có audit).

Spec 039: editor sửa được `connector_scopes` của agent nhưng không mở rộng quyền ngoài những gì Template đã khai — đọc
chỉ chọn trong các tham chiếu Template đã dùng cho connector (như chọn tool trong `tools.yaml` trước đây), ghi chỉ thu
hẹp được phạm vi ghi hiện có (editor không sửa effect); tham chiếu mới chỉ qua Template author (seed). Spec 047: phạm vi
mặc định của Template (`default_scopes`) cũng chọn được; bỏ mục riêng của connector = agent dùng lại mặc định.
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
from harness.coordination.approval_classifier import APPROVAL_CLASSIFIER_MODEL_REF
from harness.coordination.history_summarizer import HISTORY_SUMMARIZER_MODEL_REF
from persistence.audit import append_audit
from persistence.schema import agent_config_revisions
from task_services.pagination import paginate_authorized
from task_services.platform import Conflict, Denied, NotFound
from task_services.provider_keys import catalog_unavailable
from template.errors import TemplateError
from template.loader import check_template
from integrations.tool_scopes import scoped_connectors
from template.model import AgentMember, Template
from template.repository import agent_mascot_colors, agent_revisions, current_pin, load_template
from template.runtime import agent_config
from template.store import TemplateStore, lock_org
from template.validate import agent_connectors


# Mục catalog riêng của platform (bộ duyệt tự động, bộ tóm tắt hội thoại): không phải model để chọn cho agent.
PLATFORM_MODEL_REFS = frozenset({APPROVAL_CLASSIFIER_MODEL_REF, HISTORY_SUMMARIZER_MODEL_REF})


def agent_models(models: dict, keep: str | None = None) -> dict:
    """Catalog model hiện cho form agent: bỏ mục của platform; `keep` (model agent đang dùng) luôn còn để form hiện đúng."""
    return {ref: value for ref, value in models.items() if ref not in PLATFORM_MODEL_REFS or ref == keep}


def scope_views(member: AgentMember) -> dict:
    return {connector: {"read": list(scope.read), "write": list(scope.write), "unrestricted": scope.unrestricted}
            for connector, scope in member.connector_scopes.items()}


def _unique(items) -> list[str]:
    return list(dict.fromkeys(items))


def scope_options(template: Template, member: AgentMember) -> list[dict]:
    """Connector agent dùng mà Template đã khai phạm vi (Spec 039): tham chiếu đọc chọn được và phạm vi ghi hiện có.

    Spec 047: phạm vi mặc định của Template (`default_scopes`) thêm vào lựa chọn đọc và ghi; `uses_default` khi agent
    chưa có mục riêng cho connector."""
    from integrations.mcp_directory import DirectoryError, load_directory
    from template.validate import binding_connector

    try:
        directory = load_directory()
    except DirectoryError:
        directory = None
    connectors = sorted((agent_connectors(template, member) | set(member.connector_scopes))
                        & scoped_connectors(template))
    options = []
    for connector in connectors:
        reads = [ref for agent in template.agents if connector in agent.connector_scopes
                 for ref in agent.connector_scopes[connector].read]
        reads += [ref for binding in template.tools if binding_connector(binding) == connector
                  and binding.params.get("risk_tier") in ("R", "RX") for ref in binding.params.get("allowed_folders") or ()]
        own = member.connector_scopes.get(connector)
        default = template.default_scopes.get(connector)
        writes = list(own.write) if own else []
        if default is not None:
            reads += default.read
            writes += default.write
        entry = directory.get(connector) if directory is not None else None
        kind = entry.resource_scope.kind if entry is not None and entry.resource_scope is not None else None
        options.append({"connector_id": connector, "kind": kind, "read_refs": _unique(reads),
                        "write_refs": _unique(writes),
                        "default": {"read": list(default.read), "write": list(default.write)} if default else None,
                        "uses_default": own is None and default is not None,
                        "unrestricted": own is not None and own.unrestricted})
    return options


def check_scope_edit(template: Template, member: AgentMember, requested: dict) -> None:
    """Phạm vi mới phải nằm trong lựa chọn của editor; vượt → ValueError (422 invalid_configuration)."""
    options = {option["connector_id"]: option for option in scope_options(template, member)}
    for connector, scope in requested.items():
        current = member.connector_scopes.get(connector)
        if current is not None and (tuple(scope.read), tuple(scope.write), scope.unrestricted) == (
                current.read, current.write, current.unrestricted):
            continue  # giữ nguyên mục hiện có (kể cả `unrestricted` khi connector chưa có phạm vi nào) không mở rộng gì
        option = options.get(connector)
        if option is None:
            raise ValueError(f"connector '{connector}' chưa có phạm vi nào trong Template; khai trong Template (seed)")
        if scope.unrestricted and not option["unrestricted"]:
            # Spec 163 §2: bỏ giới hạn thư mục là mở rộng quyền; chỉ Template author khai được.
            raise ValueError(f"editor không bỏ được giới hạn thư mục của connector '{connector}' (unrestricted chỉ khai "
                             "trong Template)")
        extra_read = [ref for ref in scope.read if ref not in option["read_refs"]]
        extra_write = [ref for ref in scope.write if ref not in option["write_refs"]]
        if extra_read:
            raise ValueError(f"phạm vi đọc {', '.join(extra_read)} không có trong Template cho connector '{connector}'")
        if extra_write:
            raise ValueError(f"editor chỉ thu hẹp phạm vi ghi; {', '.join(extra_write)} chưa thuộc phạm vi ghi của agent "
                             "hay phạm vi mặc định của Template")


def config_directory():
    return Path(os.environ.get("CAI_CONFIG_DIR", Path(__file__).resolve().parents[2] / "configs"))


class AgentConfigurationServices:
    def __init__(self, services, config_dir=None):
        self.services = services
        self.engine = services.engine
        self.config_dir = config_dir or config_directory()

    def _context(self, caller):
        return self.services.viewer(caller)

    def _registry(self, org):
        return effective_registry(self.engine, self.config_dir, org)

    @staticmethod
    def _fields(agent):
        return dict(agent_id=agent.agent_id, name=agent.display_name, description=agent.description,
            role=agent.role, instructions=agent.instructions, model_ref=agent.model_ref,
            skill_ids=list(agent.skill_ids), tool_ids=list(effective_tools(agent)),
            delegate_agent_ids=list(agent.delegate_agent_ids), disabled=agent.disabled,
            reasoning_effort=agent.reasoning_effort, budget=agent.budget.model_dump() if agent.budget else None)

    def _budget_ceilings(self, org, agent):
        """Giới hạn của thanh trượt budget trong editor (Spec 170 §13): trần platform và trần một run mặc định của agent
        (trần chung hiệu lực env ∩ thiết lập org; agent có tool máy tính dùng trần máy tính)."""
        from agents.run_limits import default_run_limits
        from persistence.model_settings import EnvDefaults, current_model_settings
        from runtime_config import (
            agent_limit_ceilings_from_env,
            run_budgets_from_env,
            token_time_budgets_from_env,
        )

        per_run, per_tree = run_budgets_from_env()
        run_tokens, tree_tokens, tree_seconds = token_time_budgets_from_env()
        # Chỉ lấy hai trần budget: `max_output_tokens` và tóm tắt suy nghĩ không liên quan nên không đòi env của chúng.
        env = EnvDefaults(max_output_tokens=1, max_model_steps=per_run, tree_max_model_steps=per_tree,
                          reasoning_summary="off", max_tokens=run_tokens, tree_max_tokens=tree_tokens,
                          tree_max_seconds=tree_seconds)
        with self.engine.connect() as conn:
            effective = current_model_settings(conn, org).effective(env)
        ceilings = agent_limit_ceilings_from_env()
        steps, tokens = default_run_limits(agent, effective.max_model_steps, effective.max_tokens, ceilings)
        return dict(max_model_steps=ceilings.steps, max_tokens=ceilings.tokens, default_max_model_steps=steps,
                    default_max_tokens=tokens)

    def _can_execute(self, context, agent_id: str) -> bool:
        """Viewer chạy được agent không (`agent.execute`, như ghim agent — Spec 040): web chỉ hiện agent này ở thanh bên và
        chọn mặc định ô "Giao cho" trong số đó (sửa đổi 12/10/2026, F9). Chỉ để hiển thị; mở hội thoại vẫn kiểm lại."""
        try:
            self.services.authorize(context, Action.AGENT_EXECUTE, ResourceType.AGENT, agent_id, approval_handled=True)
        except Denied:
            return False
        return True

    def list(self, caller, *, cursor=None, limit=None):
        context = self._context(caller)
        registry = self._registry(context.org_id)
        agents = registry.agents()
        with self.engine.connect() as conn:
            colors = agent_mascot_colors(conn, context.org_id)
        # Spec 140 §1: gợi ý bắt đầu từ Template (không gọi model); skill bind theo thứ tự khai của agent.
        starters = {member.member_id: list(member.starters) for member in registry.template.agents}
        skills = {skill["skill_id"]: skill for skill in registry.skill_catalog}
        rows = [dict(agent_id=a.agent_id, name=a.display_name, description=a.description, role=a.role,
            applied_revision=a.config_revision, pending_revision=None, disabled=a.disabled,
            mascot_color=colors.get(a.agent_id), can_execute=self._can_execute(context, a.agent_id),
            administers_template="template_update" in effective_tools(a),
            starters=starters.get(a.agent_id, []),
            skills=[skills[skill_id] for skill_id in a.skill_ids if skill_id in skills])
            for a in sorted(agents.values(), key=lambda a: a.agent_id)]
        return paginate_authorized(rows, limit=limit, kind=f"agents:{context.org_id}", cursor=cursor,
            key_of=lambda row: {"agent_id": row["agent_id"]})

    def get(self, caller, agent_id):
        context = self._context(caller)
        # Route đọc (Spec 059): agent.read và hai probe quyền sửa dùng chung một policy và một transaction audit.
        with self.services.authorization_batch(context):
            return self._view(context, agent_id)

    def _view(self, context, agent_id):
        registry = self._registry(context.org_id)
        agent = registry.agents().get(agent_id)
        if agent is None:
            raise NotFound(agent_id)
        # Instructions/model/tools của agent cần agent.read; danh bạ đọc qua GET /agents.
        self.services.authorize(context, Action.AGENT_READ, ResourceType.AGENT, agent_id)
        models = agent_models(json.loads((self.config_dir / "models.json").read_text(encoding="utf-8"))["models"],
                              keep=agent.model_ref)
        # Skill catalog = skill trong `skills/` của Template hiện hành (id, tên, khi nào dùng); thân skill
        # không trả ở đây.
        skills = registry.skill_catalog
        member = next(m for m in registry.template.agents if m.member_id == agent_id)
        return self._fields(agent) | dict(connector_scopes=scope_views(member),
            scope_options=scope_options(registry.template, member),
            model_catalog=sorted(models), model_labels={key: value["model"] for key, value in models.items()},
            model_unavailable=catalog_unavailable(self.engine, context.org_id, self.config_dir, models),
            model_reasoning_efforts={key: value["reasoning_effort"] for key, value in models.items()
                                     if value.get("reasoning_effort")},
            skill_catalog=[item["skill_id"] for item in skills], skill_options=skills, tool_catalog=registry.tool_catalog,
            tool_options=registry.tool_options,
            applied_revision=agent.config_revision, pending_revision=None, version=agent.config_revision,
            template_version=registry.template_pin.version, shared_instructions=registry.shared_instructions,
            budget_ceilings=self._budget_ceilings(context.org_id, agent), **self._edit_modes(context, agent_id))

    def _edit_modes(self, context, agent_id):
        """Spec 058: probe `agent.configure` (có audit, digest probe); không có thì xét `template.propose`."""
        from task_services.template_changes import Gate, TemplateChangeServices

        changes = TemplateChangeServices(self.services)
        can_configure = changes.holds_gate(context, Gate(action=Action.AGENT_CONFIGURE,
                                                         resource_type=ResourceType.AGENT, resource_id=agent_id))
        return dict(can_configure=can_configure, can_propose=not can_configure and changes.can_propose_in(context))

    def save(self, caller, agent_id, body, idempotency_key):
        context = self._context(caller)
        # Check identity/agent boundary even on idempotency replay.
        registry = self._registry(context.org_id)
        if agent_id not in registry.agents():
            raise NotFound(agent_id)
        # Spec 039: không gửi `connector_scopes` thì digest như trước; Spec 054 §8 / Spec 058 §11: cũng vậy với
        # `reasoning_effort` và `budget`.
        excluded = ({"connector_scopes"} if body.connector_scopes is None else set()) | (
            set() if "reasoning_effort" in body.model_fields_set else {"reasoning_effort"}) | (
            set() if "budget" in body.model_fields_set else {"budget"})
        dumped = body.model_dump(mode="json", exclude=excluded or None)
        digest = hashlib.sha256(canonical_json({"agent_id":agent_id, **dumped}).encode()).hexdigest()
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
                scopes = {}
                if body.connector_scopes is not None:
                    check_scope_edit(template, members[agent_id], body.connector_scopes)
                    scopes = {"connector_scopes": {connector: scope.model_dump(mode="json")
                                                   for connector, scope in body.connector_scopes.items()}}
                # Spec 054 §8: không gửi `reasoning_effort` = giữ giá trị hiện có; null = theo catalog.
                tuning = ({"reasoning_effort": body.reasoning_effort}
                          if "reasoning_effort" in body.model_fields_set else {})
                # Spec 058 §11: không gửi `budget` = giữ trần hiện có; null hoặc object rỗng = bỏ trần riêng. Trần không vượt
                # trần platform (Spec 170 §13): validator Template báo 422 rõ thay vì để min() âm thầm hạ.
                if "budget" in body.model_fields_set:
                    budget = body.budget.model_dump(exclude_none=True) if body.budget else {}
                    tuning |= {"budget": budget or None}
                edited = AgentMember.model_validate(members[agent_id].model_dump() | dict(
                    display_name=body.name, position=body.role, responsibilities=body.description,
                    instructions=body.instructions, model_ref=body.model_ref, tools=tuple(body.tool_ids),
                    skills=tuple(body.skill_ids), delegates=tuple(body.delegate_agent_ids), **scopes, **tuning,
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
            response = self._fields(new) | dict(connector_scopes=scope_views(edited),
                revision=new.config_revision, status="applied",
                created_at=datetime.now(UTC).isoformat(), version=new.config_revision)
            conn.execute(insert(agent_config_revisions).values(org_id=org, agent_id=agent_id,
                revision=new.config_revision, actor_id=caller, idempotency_key=idempotency_key,
                request_digest=digest, response=response))
            append_audit(conn, org_id=org, actor_id=caller, event="agent.configuration.applied",
                resource_type="agent", resource_id=agent_id, decision="allow", agent_id=agent_id,
                reason_code=f"template_version_{new_pin.version}", payload_digest=digest)
            return response

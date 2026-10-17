"""Catalog effect và routing theo role (Spec 009 §4, §5; ADR 009 §3).

- Định nghĩa effect (effect_type, recipient_role, payload_schema) lấy từ Template version mà
  run đã pin: run không đổi luật giữa chừng khi Template có version mới.
- Ứng viên người nhận lấy theo member **hiện hành** của org (version Template hiện hành): chỉ
  member khả dụng, principal active, đang giữ role. Người không khả dụng bị loại.
- Chỉ agent khai effect trong `effects` của mình mới được đề xuất effect đó.

Run không pin Template (snapshot thiếu hoặc tạo trước khi có Template) fail closed: catalog rỗng,
gate recipient từ chối.

Effect `kind: tool` (Spec 022): spec lấy `input_schema` của manifest đã pin làm `payload_schema`, tier từ binding;
không có ứng viên người nhận. `tool_permits(run_id, tool_id)` (nếu có) là quyền dùng tool hiện hành của run
(`tool.execute` + `source.read`); không được thì effect nằm trong `denied` (model không thấy, không đề xuất được).
"""

from collections.abc import Callable

from sqlalchemy import Connection, Engine, select

from harness.runtime.effects import Candidate, EffectCatalogView, EffectSpec
from harness.runtime.routine_effects import routine_effect_spec
from harness.runtime.template_update_effect import DESCRIPTION as TEMPLATE_UPDATE_DESCRIPTION
from harness.runtime.template_update_effect import template_update_effect_spec
from harness.runtime.types import PLATFORM_EFFECT_TOOL_IDS, ROUTINE_WRITE_TOOL_IDS, TEMPLATE_UPDATE_TOOL_ID
from harness.runtime.evidence_rules import EvidenceRuleSpec, Requirement
from persistence.google_identities import invitees as org_invitees
from persistence.run_configs import MissingRunConfiguration, load_snapshot
from persistence.schema import member_profiles, principals, role_memberships, runs
from template.connectors import McpParams
from template.model import Effect, Template
from template.repository import current_pin, load_template

_TEMPLATES: dict[tuple[str, int], Template] = {}


def template_version(conn: Connection, org_id: str, version: int) -> Template:
    """Template version đã parse; version bất biến nên cache theo (org, version) là an toàn."""
    key = (org_id, version)
    if key not in _TEMPLATES:
        _TEMPLATES[key] = load_template(conn, org_id, version)
    return _TEMPLATES[key]


def pinned_template(conn: Connection, run_id: str) -> Template:
    """Template version run đã pin.

    Run thiếu snapshot hoặc snapshot không pin Template raise MissingRunConfiguration để caller
    fail closed; không đoán theo Template hiện hành.
    """
    pin = load_snapshot(conn, run_id).template
    if pin is None:
        raise MissingRunConfiguration(f"run {run_id} không pin Template version")
    return template_version(conn, pin.org_id, pin.version)


def resolve_candidates(conn: Connection, org_id: str, role_id: str) -> list[Candidate]:
    """Member khả dụng giữ role theo version Template hiện hành của org, sắp theo principal_id."""
    pin = current_pin(conn, org_id)
    if pin is None:
        return []
    rows = conn.execute(
        select(principals.c.principal_id, principals.c.display_name)
        .join(member_profiles, (member_profiles.c.principal_id == principals.c.principal_id)
              & (member_profiles.c.org_id == principals.c.org_id))
        .join(role_memberships, (role_memberships.c.principal_id == member_profiles.c.principal_id)
              & (role_memberships.c.org_id == member_profiles.c.org_id)
              & (role_memberships.c.template_version == member_profiles.c.template_version))
        .where(principals.c.org_id == org_id, principals.c.status == "active",
               member_profiles.c.template_version == pin.version, member_profiles.c.availability == "available",
               role_memberships.c.role_id == role_id)
        .order_by(principals.c.principal_id)
    ).all()
    return [Candidate(principal_id=row.principal_id, display_name=row.display_name) for row in rows]


def effect_spec(effect: Effect, template: Template | None = None) -> EffectSpec | None:
    """Spec harness của effect; effect tool cần Template (manifest đã pin), thiếu manifest/binding → None."""
    if effect.kind == "task":
        return EffectSpec(effect_type=effect.effect_type, recipient_role=effect.recipient_role or "",
                          payload_schema=effect.payload_schema or {}, description=effect.description)
    tool = tool_of(template, effect) if template is not None else None
    if tool is None:
        return None
    params, manifest = tool
    return EffectSpec(effect_type=effect.effect_type, recipient_role="", payload_schema=manifest.input_schema,
                      description=effect.description, kind="tool", tool_id=effect.tool, risk_tier=params.risk_tier,
                      attendee_field=effect.attendee_field)


def tool_of(template: Template, effect: Effect):
    """(tham số binding, manifest đã pin) của tool ghi mà effect `kind: tool` trỏ tới; None nếu thiếu/không hợp lệ."""
    binding = next((tool for tool in template.tools if tool.tool_id == effect.tool and tool.connector == "mcp"), None)
    manifest = next((item for item in template.tool_manifests if item.tool_id == effect.tool), None)
    if binding is None or manifest is None:
        return None
    try:
        params = McpParams.model_validate(binding.params)
    except ValueError:
        return None
    return (params, manifest) if params.writes else None


def builtin_effect(template: Template, effect_type: str) -> Effect | None:
    """Spec 063 §3 (C4): effect của platform cho built-in `routine_create`/`routine_update`/`routine_delete` khi Template
    bind tool đó (không khai trong `effects.yaml`): `kind: tool`, cần duyệt (người hoặc bộ duyệt tự động theo chế độ).
    Spec 065 §6: `template_update` cũng vậy nhưng `always_ask_human` — luôn người duyệt, kể cả chế độ Tự động."""
    if effect_type not in PLATFORM_EFFECT_TOOL_IDS or not any(tool.tool_id == effect_type for tool in template.tools):
        return None
    if effect_type == TEMPLATE_UPDATE_TOOL_ID:
        return Effect(effect_type=effect_type, kind="tool", tool=effect_type, requires_approval=True,
                      always_ask_human=True, description=TEMPLATE_UPDATE_DESCRIPTION)
    return Effect(effect_type=effect_type, kind="tool", tool=effect_type, requires_approval=True,
                  description=routine_effect_spec(effect_type).description)


def pinned_effect(conn: Connection, run_id: str, effect_type: str) -> tuple[Template, Effect] | None:
    """(Template đã pin, định nghĩa effect) của run; None khi run không pin Template hoặc effect không có."""
    try:
        template = pinned_template(conn, run_id)
    except MissingRunConfiguration:
        return None
    effect = (next((item for item in template.effects if item.effect_type == effect_type), None)
              or builtin_effect(template, effect_type))
    return (template, effect) if effect is not None else None


ToolPermits = Callable[[str, str], bool]


def catalog_view(conn: Connection, run_id: str, agent_id: str,
                 tool_permits: ToolPermits | None = None, engine: Engine | None = None) -> EffectCatalogView:
    try:
        template = pinned_template(conn, run_id)
    except MissingRunConfiguration:
        # Không biết Template version: catalog rỗng nên mọi proposal bị từ chối (fail closed).
        return EffectCatalogView(requester_id="", known_effect_types=frozenset(), effects={})
    requester_id = conn.execute(select(runs.c.initiator_id).where(runs.c.run_id == run_id)).scalar_one()
    agent = next((member for member in template.agents if member.member_id == agent_id), None)
    bound = set(agent.effects) if agent is not None else set()
    effects = {effect.effect_type: spec for effect in template.effects
               if effect.effect_type in bound and (spec := effect_spec(effect, template)) is not None}
    # Spec 063 §3 (C4): routine do agent đề xuất — có khi agent bind built-in; quyền kiểm lúc thực thi (service routine).
    routine_tools = sorted(PLATFORM_EFFECT_TOOL_IDS.intersection(agent.tools)) if agent is not None else []
    effects |= {tool_id: routine_effect_spec(tool_id) for tool_id in routine_tools if tool_id in ROUTINE_WRITE_TOOL_IDS}
    if TEMPLATE_UPDATE_TOOL_ID in routine_tools:
        # Spec 065 §6: dựng nội dung mới + `check_template` trên Template hiện hành của org lúc đề xuất (lỗi → model sửa).
        org = template.org_id

        def validate(fields, engine=engine):
            if engine is None:
                return None
            from task_services.template_update import problem_of

            # Spec 090 §4: requester = người giám sát của agent tạo mới (người tạo, Spec 014).
            return problem_of(engine, org, fields, requester_id)

        effects[TEMPLATE_UPDATE_TOOL_ID] = template_update_effect_spec(validate)
    # Effect tool: quyền dùng tool hiện hành của run (requester ∩ agent ∩ scope); không có port → fail closed.
    denied = frozenset(
        effect_type for effect_type, spec in effects.items()
        if spec.kind == "tool" and effect_type not in PLATFORM_EFFECT_TOOL_IDS
        and not (tool_permits is not None and tool_permits(run_id, spec.tool_id or ""))
    )
    # Spec 057 §5: email Google của người trong org (mời được), chỉ đọc khi agent có effect mời người.
    invitees = (frozenset(org_invitees(conn, template.org_id))
                if any(spec.attendee_field for spec in effects.values()) else None)
    return EffectCatalogView(
        requester_id=requester_id,
        known_effect_types=frozenset(effect.effect_type for effect in template.effects) | frozenset(routine_tools),
        effects=effects,
        invitees=invitees,
        candidates={
            effect_type: tuple(resolve_candidates(conn, template.org_id, spec.recipient_role))
            for effect_type, spec in effects.items() if spec.kind == "task"
        },
        denied=denied,
    )


class PgEffectCatalog:
    """EffectCatalogPort đọc Template đã pin của run + member hiện hành."""

    def __init__(self, engine: Engine, *, tool_permits: ToolPermits | None = None) -> None:
        self._engine = engine
        self._tool_permits = tool_permits

    def view(self, run_id: str, agent_id: str) -> EffectCatalogView:
        with self._engine.connect() as conn:
            return catalog_view(conn, run_id, agent_id, self._tool_permits, engine=self._engine)


def recipient_eligible(conn: Connection, run_id: str, effect_type: str, recipient_ref: str) -> bool:
    """Gate recipient lúc thực thi: người nhận còn giữ recipient_role và còn khả dụng.

    False khi run không pin Template, effect không còn trong Template đã pin hoặc người nhận
    không còn là ứng viên.
    """
    try:
        template = pinned_template(conn, run_id)
    except MissingRunConfiguration:
        return False
    effect = next((item for item in template.effects if item.effect_type == effect_type), None)
    if effect is None or effect.kind != "task":
        return False
    return any(c.principal_id == recipient_ref for c in resolve_candidates(conn, template.org_id, effect.recipient_role))


def evidence_rules_for(template: Template) -> tuple[EvidenceRuleSpec, ...]:
    """Evidence rule của Template version run đã pin (Spec 009 §7); rỗng = không có luật typed.

    Chỉ luật khai trong `rules.yaml` được áp dụng; core không có luật evidence theo kịch bản.
    """
    return tuple(
        EvidenceRuleSpec(
            rule_id=rule.rule_id, claim_type=rule.claim_type, on_missing=rule.on_missing, message=rule.message,
            require=tuple(Requirement(tool=req.tool, status=req.status) for req in rule.require),
        )
        for rule in template.rules.evidence
    )

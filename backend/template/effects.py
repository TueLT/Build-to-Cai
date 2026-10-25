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

Spec 091 §2: tool ghi (W/X) bind trong `tools` của agent là effect `kind: tool` ngầm (`effect_type` = `tool_id`,
`implicit_effect`); mục khai trong `effects.yaml` (Template cũ) thắng effect ngầm cùng `effect_type`. §3: đường duyệt
(`approval_route`) suy ra từ annotation của tool / người nhận, Template ghi đè bằng `approval`.

Spec 111 §3 (plan B3, north-star AV-5): `human_floor` là danh sách duy nhất các hành động luôn chờ người duyệt, không
setting nào hạ được; `rule_block` là ranh giới cho luật duyệt của người dùng/tổ chức (Spec 167).
"""

from collections.abc import Callable
from typing import Literal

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
from template.connectors import McpParams, outward
from template.model import ApprovalRoute, Effect, Template, ToolBinding, ToolManifest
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
    tool = write_tool(template, effect.tool or "") if template is not None else None
    if tool is None:
        return None
    binding, params, manifest = tool
    return EffectSpec(effect_type=effect.effect_type, recipient_role="", payload_schema=manifest.input_schema,
                      description=effect.description, kind="tool", tool_id=effect.tool, risk_tier=params.risk_tier,
                      attendee_field=effect.attendee_field or binding.attendee_field)


def write_tool(template: Template, tool_id: str) -> tuple[ToolBinding, McpParams, ToolManifest] | None:
    """(binding, tham số, manifest đã pin) của tool ghi `mcp`; None nếu thiếu, không hợp lệ hoặc là tool đọc."""
    binding = next((tool for tool in template.tools if tool.tool_id == tool_id and tool.connector == "mcp"), None)
    manifest = next((item for item in template.tool_manifests if item.tool_id == tool_id), None)
    if binding is None or manifest is None:
        return None
    try:
        params = McpParams.model_validate(binding.params)
    except ValueError:
        return None
    return (binding, params, manifest) if params.writes else None


def tool_of(template: Template, effect: Effect):
    """(tham số binding, manifest đã pin) của tool ghi mà effect `kind: tool` trỏ tới; None nếu thiếu/không hợp lệ."""
    tool = write_tool(template, effect.tool or "")
    return (tool[1], tool[2]) if tool is not None else None


def implicit_effect(template: Template, tool_id: str) -> Effect | None:
    """Spec 091 §2: effect `kind: tool` ngầm của tool ghi `tool_id` (mô tả, `approval`, `attendee_field` lấy từ binding)."""
    tool = write_tool(template, tool_id)
    if tool is None:
        return None
    binding, _, manifest = tool
    return Effect(effect_type=tool_id, kind="tool", tool=tool_id, description=binding.description or manifest.description,
                  approval=binding.approval, attendee_field=binding.attendee_field)


def template_effect(template: Template, effect_type: str) -> Effect | None:
    """Effect khai trong `effects.yaml`, không có thì effect ngầm của tool ghi cùng tên."""
    declared = next((item for item in template.effects if item.effect_type == effect_type), None)
    return declared or implicit_effect(template, effect_type)


def agent_effect_types(template: Template, agent) -> list[str]:
    """Effect agent đề xuất được: `effects` của agent rồi tool ghi trong `tools` của agent (Spec 091 §2)."""
    types = list(agent.effects)
    types += [tool for tool in agent.tools if tool not in types and write_tool(template, tool) is not None]
    return types


def approval_route(template: Template | None, effect: Effect, *, recipient_ref: str | None,
                   requester_id: str | None) -> ApprovalRoute:
    """Đường duyệt của effect (Spec 091 §3, ADR 017): `human` luôn chờ người; `auto` qua bộ duyệt tự động ở chế độ Tự
    động. Thứ tự: `always_ask_human` (cũ) → sàn `human_approval` của mục danh mục (Spec 132 §5) → `approval` của effect →
    `approval` của binding tool ghi → effect tool theo `openWorldHint` (ra ngoài hoặc không khai → `human`) → effect
    task: người nhận là requester → `auto`, khác → `human`."""
    if human_floor(template, effect) is not None:
        return "human"
    if effect.approval is not None:
        return effect.approval
    if effect.kind == "tool":
        tool = write_tool(template, effect.tool or "") if template is not None else None
        if tool is None:
            return "human"
        binding, _, manifest = tool
        if binding.approval is not None:
            return binding.approval
        return "human" if outward(manifest.annotations) else "auto"
    return "auto" if recipient_ref and recipient_ref == requester_id else "human"


HumanFloor = Literal["permission_change", "connector_floor", "template_always_human"]


def human_floor(template: Template | None, effect: Effect) -> HumanFloor | None:
    """Sàn duyệt của platform (Spec 111 §3, plan B3, north-star AV-5): lý do effect luôn chờ người duyệt; None = ngoài
    sàn. Không setting nào hạ được: `approval: auto` của effect/binding, chế độ Tự động (bộ duyệt tự động không bao giờ
    được gọi) và luật duyệt (Spec 167). Danh sách duy nhất:

    - `permission_change`: built-in `template_update` (role, người, quyền tool, agent của Template; Spec 065 §6).
    - `connector_floor`: tool ghi của mục danh mục khai `human_approval: true` — đăng bài, trả lời khách hàng, chi tiền
      quảng cáo (Meta Pages/Instagram, Meta Ads; connector đăng bài/quảng cáo/nhắn khách mới phải khai cờ này). Danh mục
      không đọc được → coi như có (fail closed).
    - `template_always_human`: effect Template khai `always_ask_human` (ADR 014, kiểu cũ).
    """
    if effect.kind == "tool" and effect.tool == TEMPLATE_UPDATE_TOOL_ID:
        return "permission_change"
    if effect.kind == "tool" and template is not None and human_only(template, effect.tool or ""):
        return "connector_floor"
    if effect.always_ask_human:
        return "template_always_human"
    return None


RuleBlock = Literal["permission_change", "connector_floor", "template_always_human", "deletion", "outside_org",
                    "unknown_tool"]


def rule_block(template: Template | None, effect: Effect) -> RuleBlock | None:
    """Lý do luật duyệt của người dùng/tổ chức ("luôn cho phép", luật bằng lời: Spec 167, AV-2, AV-3) không được tự duyệt
    effect; None = luật áp được. Ngoài ba lý do của `human_floor`: `deletion` (tool tier X hoặc `destructiveHint`,
    `routine_delete`), `outside_org` (`openWorldHint` true hoặc không khai: email mời, tin gửi người ngoài),
    `unknown_tool` (không đọc được binding tool ghi; fail closed). Luật "hỏi trước" vẫn nâng được mọi effect. Bộ duyệt tự
    động của chế độ Tự động không dùng hàm này mà theo `approval_route` (ADR 017 §3)."""
    floor = human_floor(template, effect)
    if floor is not None:
        return floor
    if effect.kind == "task":
        return None
    if effect.tool in PLATFORM_EFFECT_TOOL_IDS:
        return "deletion" if effect.tool == "routine_delete" else None
    tool = write_tool(template, effect.tool or "") if template is not None else None
    if tool is None:
        return "unknown_tool"
    _, params, manifest = tool
    if params.risk_tier == "X" or manifest.annotations.get("destructiveHint") is True:
        return "deletion"
    return "outside_org" if outward(manifest.annotations) else None


def human_only(template: Template, tool_id: str) -> bool:
    """Spec 132 §5 (plan B3): tool ghi trên mục danh mục khai `human_approval: true` (đăng bài, chi tiền, nhắn khách
    hàng) luôn chờ người duyệt. Danh mục không đọc được → coi như có (fail closed)."""
    from integrations.mcp_client import McpCallError, directory_entry

    tool = write_tool(template, tool_id)
    if tool is None:
        return False
    try:
        entry = directory_entry(tool[1])
    except McpCallError:
        return True
    return entry is not None and entry.human_approval


def builtin_effect(template: Template, effect_type: str) -> Effect | None:
    """Spec 063 §3 (C4): effect của platform cho built-in `routine_create`/`routine_update`/`routine_delete` khi Template
    bind tool đó (không khai trong `effects.yaml`): `kind: tool`, cần duyệt (người hoặc bộ duyệt tự động theo chế độ).
    Spec 065 §6: `template_update` cũng vậy nhưng `always_ask_human` — luôn người duyệt, kể cả chế độ Tự động."""
    if effect_type not in PLATFORM_EFFECT_TOOL_IDS or not any(tool.tool_id == effect_type for tool in template.tools):
        return None
    if effect_type == TEMPLATE_UPDATE_TOOL_ID:
        return Effect(effect_type=effect_type, kind="tool", tool=effect_type, requires_approval=True,
                      always_ask_human=True, description=TEMPLATE_UPDATE_DESCRIPTION)
    return Effect(effect_type=effect_type, kind="tool", tool=effect_type, requires_approval=True, approval="auto",
                  description=routine_effect_spec(effect_type).description)


def pinned_effect(conn: Connection, run_id: str, effect_type: str) -> tuple[Template, Effect] | None:
    """(Template đã pin, định nghĩa effect) của run; None khi run không pin Template hoặc effect không có."""
    try:
        template = pinned_template(conn, run_id)
    except MissingRunConfiguration:
        return None
    effect = template_effect(template, effect_type) or builtin_effect(template, effect_type)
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
    bound = agent_effect_types(template, agent) if agent is not None else []
    # Spec 091 §2: effect khai báo hoặc effect ngầm của tool ghi trong `tools` của agent.
    effects = {effect.effect_type: spec for effect_type in bound
               if (effect := template_effect(template, effect_type)) is not None
               and (spec := effect_spec(effect, template)) is not None}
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
        known_effect_types=(frozenset(effect.effect_type for effect in template.effects) | frozenset(routine_tools)
                            | frozenset(t.tool_id for t in template.tools if write_tool(template, t.tool_id))),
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

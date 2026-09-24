"""Catalog effect và routing theo role của org dùng Template (Spec 009 §4, §5; ADR 009 §3).

- Định nghĩa effect (effect_type, recipient_role, payload_schema) lấy từ Template version mà
  run đã pin: run không đổi luật giữa chừng khi Template có version mới.
- Ứng viên người nhận lấy theo member **hiện hành** của org (version Template hiện hành): chỉ
  member khả dụng, principal active, đang giữ role. Người không khả dụng bị loại.
- Chỉ agent khai effect trong `effects` của mình mới được đề xuất effect đó.

Run của org legacy (snapshot không pin Template) trả None: harness dùng alias legacy.
"""

from sqlalchemy import Connection, Engine, select

from harness.coordination.graphs import EvidenceGates
from harness.runtime.effects import Candidate, EffectCatalogView, EffectSpec
from persistence.run_configs import MissingRunConfiguration, load_snapshot
from persistence.schema import member_profiles, principals, role_memberships, runs
from template.model import Effect, Template
from template.repository import current_pin, load_template

_TEMPLATES: dict[tuple[str, int], Template] = {}


def template_version(conn: Connection, org_id: str, version: int) -> Template:
    """Template version đã parse; version bất biến nên cache theo (org, version) là an toàn."""
    key = (org_id, version)
    if key not in _TEMPLATES:
        _TEMPLATES[key] = load_template(conn, org_id, version)
    return _TEMPLATES[key]


def pinned_template(conn: Connection, run_id: str) -> Template | None:
    """Template version run đã pin; None với run của org legacy.

    Run thiếu snapshot chỉ được coi là legacy khi org của run không có Template; run của org
    Template mà thiếu snapshot raise MissingRunConfiguration để caller fail closed.
    """
    try:
        pin = load_snapshot(conn, run_id).template
    except MissingRunConfiguration:
        org_id = conn.execute(select(runs.c.org_id).where(runs.c.run_id == run_id)).scalar_one_or_none()
        if org_id is not None and current_pin(conn, org_id) is not None:
            raise
        return None
    return None if pin is None else template_version(conn, pin.org_id, pin.version)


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


def effect_spec(effect: Effect) -> EffectSpec:
    return EffectSpec(effect_type=effect.effect_type, recipient_role=effect.recipient_role,
                      payload_schema=effect.payload_schema, description=effect.description)


def catalog_view(conn: Connection, run_id: str, agent_id: str) -> EffectCatalogView | None:
    try:
        template = pinned_template(conn, run_id)
    except MissingRunConfiguration:
        # Không biết Template version: catalog rỗng nên mọi proposal bị từ chối (fail closed).
        return EffectCatalogView(requester_id="", known_effect_types=frozenset(), effects={})
    if template is None:
        return None
    requester_id = conn.execute(select(runs.c.initiator_id).where(runs.c.run_id == run_id)).scalar_one()
    agent = next((member for member in template.agents if member.member_id == agent_id), None)
    bound = set(agent.effects) if agent is not None else set()
    effects = {effect.effect_type: effect_spec(effect) for effect in template.effects if effect.effect_type in bound}
    return EffectCatalogView(
        requester_id=requester_id,
        known_effect_types=frozenset(effect.effect_type for effect in template.effects),
        effects=effects,
        candidates={
            effect_type: tuple(resolve_candidates(conn, template.org_id, spec.recipient_role))
            for effect_type, spec in effects.items()
        },
    )


class PgEffectCatalog:
    """EffectCatalogPort đọc Template đã pin của run + member hiện hành."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def view(self, run_id: str, agent_id: str) -> EffectCatalogView | None:
        with self._engine.connect() as conn:
            return catalog_view(conn, run_id, agent_id)


def recipient_eligible(conn: Connection, run_id: str, effect_type: str, recipient_ref: str) -> bool | None:
    """Gate recipient lúc thực thi: người nhận còn giữ recipient_role và còn khả dụng.

    None với run của org legacy (không có catalog để kiểm); False khi effect không còn trong
    Template đã pin hoặc người nhận không còn là ứng viên.
    """
    try:
        template = pinned_template(conn, run_id)
    except MissingRunConfiguration:
        return False
    if template is None:
        return None
    effect = next((item for item in template.effects if item.effect_type == effect_type), None)
    if effect is None:
        return False
    return any(c.principal_id == recipient_ref for c in resolve_candidates(conn, template.org_id, effect.recipient_role))


def evidence_gates_for(template: Template) -> EvidenceGates:
    """Cầu nối tới Phase D: bật luật T10 tương ứng với evidence rule Template đã khai.

    - Rule yêu cầu `read_metrics` status `ok` với `on_missing: block` → chặn effect khi không có
      số liệu hợp lệ, văn bản là `message` của rule.
    - Rule yêu cầu `retrieve_evidence` với `on_missing: add_limitation` → thêm limitation khi
      không có evidence, văn bản là `message` của rule.

    Luật khác (vd giả thuyết bắt buộc cite corpus với `block`) chờ rule engine của Phase D.
    """
    metrics = next((rule for rule in template.rules.evidence if rule.on_missing == "block"
                    and any(req.tool == "read_metrics" and req.status == "ok" for req in rule.require)), None)
    knowledge = next((rule for rule in template.rules.evidence if rule.on_missing == "add_limitation"
                      and any(req.tool == "retrieve_evidence" for req in rule.require)), None)
    return EvidenceGates(
        require_metrics=metrics is not None,
        missing_metrics_message=metrics.message if metrics else None,
        knowledge_limitation=knowledge is not None,
        knowledge_limitation_message=knowledge.message if knowledge else None,
    )

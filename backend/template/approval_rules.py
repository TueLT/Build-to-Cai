"""Quy tắc duyệt (Spec 167 §1–§3): khớp phạm vi và đường duyệt có quy tắc.

Phần thuần (không DB). Dữ liệu quy tắc đọc ở `persistence.approval_rules`; bộ duyệt tự động (`PgAutoApprover`) gọi
`rule_route` sau đường gốc của ADR 017 (`template.effects.approval_route`), chỉ khi request ở chế độ Tự động.

- Quy tắc có phạm vi (`agent_id`/`action`/`connector_id`, khai trường nào thì trường đó phải bằng) **khớp** effect; quy tắc
  không phạm vi chỉ có câu chữ, bộ duyệt tự động đọc.
- `ask_first` có phạm vi khớp → người duyệt ngay (không gọi model).
- Đường gốc `auto` → bộ duyệt tự động kèm quy tắc liên quan.
- Đường gốc `human`: quy tắc chỉ hạ xuống bộ duyệt tự động ("chỉ theo quy tắc") khi effect không bị chặn hạ
  (`rule_limit`: `rule_block` của bước 3 hoặc Template khai `approval: human`) và có quy tắc `allow_auto` áp được.
"""

from dataclasses import dataclass
from typing import Literal

from template.effects import rule_block, write_tool
from template.model import Effect, Template

Behavior = Literal["ask_first", "allow_auto"]
RuleOwner = Literal["org", "requester"]
RuleRoute = Literal["human", "auto", "rules_only"]
# Lý do quy tắc không hạ được đường duyệt: mã của `rule_block` (bước 3) hoặc Template khai rõ `approval: human`.
TEMPLATE_HUMAN = "template_human"


@dataclass(frozen=True)
class Rule:
    rule_id: str
    behavior: Behavior
    text: str
    owner: RuleOwner
    agent_id: str | None = None
    action: str | None = None
    connector_id: str | None = None

    @property
    def scoped(self) -> bool:
        return any((self.agent_id, self.action, self.connector_id))

    def matches(self, key: "EffectKey") -> bool:
        """Quy tắc có phạm vi khớp effect: mọi trường đã khai bằng trường của effect."""
        pairs = ((self.agent_id, key.agent_id), (self.action, key.action), (self.connector_id, key.connector_id))
        return self.scoped and all(mine is None or mine == theirs for mine, theirs in pairs)


@dataclass(frozen=True)
class EffectKey:
    """Effect đang xét theo các trường phạm vi của quy tắc."""

    agent_id: str
    action: str
    connector_id: str | None = None


@dataclass(frozen=True)
class RuleDecision:
    """`route`: `human` (thẻ duyệt), `auto` (bộ duyệt tự động như trước, kèm quy tắc), `rules_only` (bộ duyệt tự động chỉ
    duyệt khi một quy tắc Tự cho phép bao hành động). `rules`: quy tắc đưa vào đầu vào bộ duyệt. `ask_rule`: quy tắc Hỏi
    trước có phạm vi khớp đã đưa effect về người."""

    route: RuleRoute
    rules: tuple[Rule, ...] = ()
    ask_rule: Rule | None = None


def rule_route(base: Literal["human", "auto"], *, limited: bool, rules: tuple[Rule, ...] | list[Rule],
               key: EffectKey) -> RuleDecision:
    """Spec 167 §2 (sau khi đã biết request ở chế độ Tự động). `limited`: quy tắc không được hạ đường (`rule_limit`).
    `rules`: quy tắc áp được của tổ chức + requester (đã bỏ Tự cho phép của thành viên khi tổ chức không cho)."""
    ask = next((rule for rule in rules if rule.behavior == "ask_first" and rule.matches(key)), None)
    if ask is not None:
        return RuleDecision("human", ask_rule=ask)
    relevant = tuple(rule for rule in rules if not rule.scoped or rule.matches(key))
    if base == "auto":
        return RuleDecision("auto", relevant)
    if limited or not any(rule.behavior == "allow_auto" for rule in relevant):
        return RuleDecision("human")
    return RuleDecision("rules_only", relevant)


def template_says_human(template: Template | None, effect: Effect) -> bool:
    """Template (người quản trị) khai rõ effect/binding tool ghi `approval: human`: sàn của tổ chức, quy tắc không hạ."""
    if effect.approval == "human":
        return True
    if effect.kind == "tool" and template is not None:
        tool = write_tool(template, effect.tool or "")
        return tool is not None and tool[0].approval == "human"
    return False


def rule_limit(template: Template | None, effect: Effect) -> str | None:
    """Lý do quy tắc ("Luôn cho phép", Tự cho phép, mức ứng dụng) không hạ được đường của effect; None = hạ được."""
    block = rule_block(template, effect)
    if block is not None:
        return block
    return TEMPLATE_HUMAN if template_says_human(template, effect) else None


def effect_connector(template: Template | None, effect: Effect) -> str | None:
    """Ứng dụng (mục danh mục connector) của effect tool ghi; None với effect giao việc / tool ngoài danh mục."""
    if effect.kind != "tool" or template is None:
        return None
    tool = write_tool(template, effect.tool or "")
    return tool[1].directory_id if tool is not None else None


def effect_key(template: Template | None, effect: Effect, agent_id: str) -> EffectKey:
    return EffectKey(agent_id=agent_id, action=effect.effect_type, connector_id=effect_connector(template, effect))

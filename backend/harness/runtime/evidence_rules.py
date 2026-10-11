"""Evidence rule engine (ADR 010 §6, Spec 009 §7).

Template khai trong `rules.yaml` loại claim bắt buộc có evidence, ví dụ "mọi số liệu phải đến từ
`metrics_query` status ok trong run này" hay "mọi giả thuyết phải cite passage KB". Core không có
luật evidence theo kịch bản: chỉ luật đã khai được áp dụng. Bất biến platform (observation phải
cite nguồn trả về thật, `harness.runtime.checks`) vẫn áp cho mọi run.

- Claim thỏa một requirement khi **ít nhất một** source mà claim cite nằm trong tập source do
  tool đó trả về với đúng status **trong chính run** (kết quả con + context nạp đầu run). Claim
  phải thỏa mọi requirement của rule.
- `on_missing: block` → chặn trước phê duyệt; `add_limitation` → thêm `message` vào limitations
  để người duyệt thấy.
- Kết quả knowledge của mọi chiến lược (`indexed`/`outline` qua tool, `full_context` nạp đầu run) tính là
  kết quả của cả `knowledge_search` và `knowledge_read` (Spec 063 §2): agent không biết chiến lược nằm sau corpus
  (ADR 010 §2).
- Kết quả tool connector (Spec 012) tính theo đúng `tool_id` của nó (`tool: <tool_id>`, status
  `ok`/`error`).
- Loại claim: `observation` = mọi observation; `hypothesis` = mọi giả thuyết + observation model
  khai `claim_type = hypothesis`; `metric` = observation model khai `claim_type = metric`, có
  `metric_id`/`formula_ref`, **hoặc** có giá trị số trong câu mà không cite nguồn số liệu nào
  (`metrics_query`) trả về trong run — số không có nguồn số liệu không được né luật bằng cách khai
  loại khác.
- Áp dụng cho mọi output: proposal (block chặn trước phê duyệt) và report cuối/routine alert
  (không có gì để chặn: sau một lần sửa, `block` hạ thành `add_limitation`, xem `degrade_block`).

Bất biến "claim chỉ cite source có thật trong run" (`checks.py`) vẫn chạy trước, cho mọi org.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Literal

from harness.runtime.types import (
    ChildResult, ClaimType, Hypothesis, KnowledgeResult, MetricsResult, Observation, ToolCallResult,
)

# Giá trị số trong câu claim (số nguyên/thập phân, kể cả phần trăm).
_NUMBER = re.compile(r"\d")


@dataclass(frozen=True)
class Requirement:
    tool: str
    status: str


@dataclass(frozen=True)
class EvidenceRuleSpec:
    rule_id: str
    claim_type: ClaimType
    require: tuple[Requirement, ...]
    on_missing: Literal["block", "add_limitation"]
    message: str


@dataclass(frozen=True)
class RuleOutcome:
    blocked: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)


def _metrics_sources(result: MetricsResult) -> set[str]:
    if result.status == "ok" and (result.value is None or not result.row_refs):
        return set()  # "ok" mà không có giá trị/dòng thì không phải evidence số liệu
    return {ref.source_id for ref in result.source_refs}


def _knowledge_sources(result: KnowledgeResult) -> set[str]:
    return {item.source_ref.source_id for item in result.evidence}


def returned_sources(
    children: Iterable[ChildResult], own_knowledge: Iterable[KnowledgeResult] = ()
) -> dict[tuple[str, str], set[str]]:
    """(tool, status) → source ID do tool trả về trong run này."""
    returned: dict[tuple[str, str], set[str]] = {}
    metrics: list[MetricsResult] = []
    knowledge: list[KnowledgeResult] = list(own_knowledge)
    tools: list[ToolCallResult] = []
    for child in children:
        metrics += child.metrics_results
        knowledge += child.knowledge_results
        tools += child.tool_results
    for result in metrics:
        returned.setdefault(("metrics_query", result.status), set()).update(_metrics_sources(result))
    for result in knowledge:
        for tool in ("knowledge_search", "knowledge_read"):
            returned.setdefault((tool, result.status), set()).update(_knowledge_sources(result))
    for result in tools:
        returned.setdefault((result.tool_id, result.status), set()).update(
            item.source_ref.source_id for item in result.evidence)
    return returned


def _metric_sources(returned: dict[tuple[str, str], set[str]]) -> set[str]:
    return set().union(*(ids for (tool, _), ids in returned.items() if tool == "metrics_query"))


def is_metric_claim(item: Observation, metric_sources: set[str]) -> bool:
    if item.claim_type == "metric" or item.metric_id is not None or item.formula_ref is not None:
        return True
    return bool(_NUMBER.search(item.statement)) and not set(item.source_refs) & metric_sources


def _claims(claim_type: ClaimType, observations: Sequence[Observation], hypotheses: Sequence[Hypothesis],
            returned: dict[tuple[str, str], set[str]]) -> list[tuple[str, list[str]]]:
    if claim_type == "hypothesis":
        return [
            *((f"hypotheses[{i}]", item.source_refs) for i, item in enumerate(hypotheses)),
            *((f"observations[{i}]", item.source_refs) for i, item in enumerate(observations)
              if item.claim_type == "hypothesis"),
        ]
    metric_sources = _metric_sources(returned)
    return [
        (f"observations[{i}]", item.source_refs)
        for i, item in enumerate(observations)
        if claim_type == "observation" or is_metric_claim(item, metric_sources)
    ]


def evaluate_rules(
    rules: Sequence[EvidenceRuleSpec],
    *,
    observations: Sequence[Observation],
    hypotheses: Sequence[Hypothesis],
    returned: dict[tuple[str, str], set[str]],
    degrade_block: bool = False,
) -> RuleOutcome:
    """`degrade_block`: output không có bước duyệt để chặn (report cuối, routine alert) nên rule
    `block` được xử lý như `add_limitation` (sau khi đã dùng lượt sửa)."""
    outcome = RuleOutcome()
    for rule in rules:
        missing = [
            label for label, refs in _claims(rule.claim_type, observations, hypotheses, returned)
            if not all(set(refs) & returned.get((req.tool, req.status), set()) for req in rule.require)
        ]
        if not missing:
            continue
        if rule.on_missing == "block" and not degrade_block:
            outcome.blocked.append(f"{rule.message} (rule {rule.rule_id}: {', '.join(missing)})")
        elif rule.message not in outcome.limitations:
            outcome.limitations.append(rule.message)
    return outcome

"""Evidence rule engine của org dùng Template (ADR 010 §6, Spec 009 §7).

Template khai trong `rules.yaml` loại claim bắt buộc có evidence, ví dụ "mọi số liệu phải đến từ
`read_metrics` status ok trong run này" hay "mọi giả thuyết phải cite passage KB". Engine thay
luật T10 hardcode cho org Template; org legacy giữ T10 (`graphs.EvidenceGates`).

- Claim thỏa một requirement khi **ít nhất một** source mà claim cite nằm trong tập source do
  tool đó trả về với đúng status **trong chính run** (kết quả con + context nạp đầu run). Claim
  phải thỏa mọi requirement của rule.
- `on_missing: block` → chặn trước phê duyệt; `add_limitation` → thêm `message` vào limitations
  để người duyệt thấy.
- Kết quả knowledge của mọi chiến lược (`indexed` qua tool, `full_context` nạp đầu run) tính là
  kết quả của `retrieve_evidence`: agent không biết chiến lược nằm sau corpus (ADR 010 §2).
- Loại claim: `observation` = mọi observation; `metric` = observation có `metric_id` hoặc
  `formula_ref`; `hypothesis` = mọi giả thuyết.

Bất biến "claim chỉ cite source có thật trong run" (`checks.py`) vẫn chạy trước, cho mọi org.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Literal

from harness.runtime.types import ChildResult, Hypothesis, KnowledgeResult, MetricsResult, Observation

ClaimType = Literal["metric", "observation", "hypothesis"]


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
    for child in children:
        metrics += child.metrics_results
        knowledge += child.knowledge_results
    for result in metrics:
        returned.setdefault(("read_metrics", result.status), set()).update(_metrics_sources(result))
    for result in knowledge:
        returned.setdefault(("retrieve_evidence", result.status), set()).update(_knowledge_sources(result))
    return returned


def _claims(claim_type: ClaimType, observations: Sequence[Observation],
            hypotheses: Sequence[Hypothesis]) -> list[tuple[str, list[str]]]:
    if claim_type == "hypothesis":
        return [(f"hypotheses[{i}]", item.source_refs) for i, item in enumerate(hypotheses)]
    return [
        (f"observations[{i}]", item.source_refs)
        for i, item in enumerate(observations)
        if claim_type == "observation" or item.metric_id is not None or item.formula_ref is not None
    ]


def evaluate_rules(
    rules: Sequence[EvidenceRuleSpec],
    *,
    observations: Sequence[Observation],
    hypotheses: Sequence[Hypothesis],
    returned: dict[tuple[str, str], set[str]],
) -> RuleOutcome:
    outcome = RuleOutcome()
    for rule in rules:
        missing = [
            label for label, refs in _claims(rule.claim_type, observations, hypotheses)
            if not all(set(refs) & returned.get((req.tool, req.status), set()) for req in rule.require)
        ]
        if not missing:
            continue
        if rule.on_missing == "block":
            outcome.blocked.append(f"{rule.message} (rule {rule.rule_id}: {', '.join(missing)})")
        elif rule.message not in outcome.limitations:
            outcome.limitations.append(rule.message)
    return outcome

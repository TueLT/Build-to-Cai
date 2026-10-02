"""Check output trước khi record: observation phải có source thật từ nhánh con.

Bí danh citation (AB-05, review 01/10/2026): model hay cite `evidence_id` (`<call_id>:<n>`) hoặc ghép `source_id` với
hậu tố `:<n>` của evidence thay cho `source_id`. `normalize_claims` quy đổi các dạng đó về `source_id` thật **trước**
khi kiểm, chỉ khi id model viết không có trong kết quả và quy đổi không mơ hồ; id không quy đổi được vẫn bị chặn như cũ.
"""

import re
from collections.abc import Iterable, Mapping
from typing import TypeVar

from pydantic import BaseModel

from harness.runtime.types import ChildResult, Hypothesis, Observation, Report

_INDEX_SUFFIX = re.compile(r"^(?P<base>.+):(?P<index>\d+)$")
_Claims = TypeVar("_Claims", bound=BaseModel)


def collect_source_ids(results: Iterable[ChildResult]) -> set[str]:
    ids: set[str] = set()
    for result in results:
        for metrics in result.metrics_results:
            ids.update(ref.source_id for ref in metrics.source_refs)
        for knowledge in result.knowledge_results:
            ids.update(item.source_ref.source_id for item in knowledge.evidence)
        for tool in result.tool_results:
            ids.update(item.source_ref.source_id for item in tool.evidence)
    return ids


def find_evidence_violations(
    *,
    observations: Iterable[Observation],
    hypotheses: Iterable[Hypothesis],
    source_refs: Iterable[str],
    known_source_ids: set[str],
) -> list[str]:
    """Trả danh sách vi phạm; rỗng nghĩa là hợp lệ.

    Không tự chuyển observation thiếu evidence sang hypothesis: sửa nội dung là
    việc của model/human, harness chỉ chặn.
    """
    violations: list[str] = []
    for index, item in enumerate(observations):
        if not item.source_refs:
            violations.append(f"observations[{index}] thiếu source_refs")
        unknown = set(item.source_refs) - known_source_ids
        if unknown:
            violations.append(f"observations[{index}] trỏ source không có: {sorted(unknown)}")
    for index, item in enumerate(hypotheses):
        unknown = set(item.source_refs) - known_source_ids
        if unknown:
            violations.append(f"hypotheses[{index}] trỏ source không có: {sorted(unknown)}")
    unknown = set(source_refs) - known_source_ids
    if unknown:
        violations.append(f"source_refs không có: {sorted(unknown)}")
    return violations


def report_violations(report: Report, known_source_ids: set[str]) -> list[str]:
    return find_evidence_violations(
        observations=report.observations,
        hypotheses=report.hypotheses,
        source_refs=report.source_refs,
        known_source_ids=known_source_ids,
    )


def citation_aliases(results: Iterable[ChildResult]) -> dict[str, str]:
    """Bí danh → source_id: `evidence_id` của mọi evidence, và `call_id` của kết quả tool chỉ có một source.

    Bí danh trỏ tới hai source khác nhau là mơ hồ nên bị bỏ (id đó vẫn bị chặn như id không có)."""
    aliases: dict[str, str] = {}
    ambiguous: set[str] = set()

    def add(alias: str, source_id: str) -> None:
        if not alias or alias == source_id:
            return
        if aliases.get(alias, source_id) != source_id:
            ambiguous.add(alias)
        aliases.setdefault(alias, source_id)

    for result in results:
        for knowledge in result.knowledge_results:
            for item in knowledge.evidence:
                add(item.evidence_id, item.source_ref.source_id)
        for tool in result.tool_results:
            sources = {item.source_ref.source_id for item in tool.evidence}
            for item in tool.evidence:
                add(item.evidence_id, item.source_ref.source_id)
            if len(sources) == 1:
                add(tool.call_id, next(iter(sources)))
    return {alias: source_id for alias, source_id in aliases.items() if alias not in ambiguous}


def resolve_ref(ref: str, known_source_ids: set[str], aliases: Mapping[str, str]) -> str:
    """source_id thật cho một id model cite; không quy đổi được thì trả nguyên id (để check báo vi phạm)."""
    if ref in known_source_ids:
        return ref
    if ref in aliases:
        return aliases[ref]
    match = _INDEX_SUFFIX.match(ref)
    if match is not None:
        base = match["base"]
        if base in known_source_ids:
            return base  # `<source_id>:<n>`
        if base in aliases:
            return aliases[base]  # `<call_id>:<n>` của evidence không có trong bí danh trực tiếp
    return ref


def normalize_claims(claims: _Claims, known_source_ids: set[str], aliases: Mapping[str, str]) -> _Claims:
    """Quy đổi bí danh trong `source_refs` của observation/giả thuyết/claims (Report hoặc EffectPayload)."""

    def refs(items: Iterable[str]) -> list[str]:
        return list(dict.fromkeys(resolve_ref(item, known_source_ids, aliases) for item in items))

    return claims.model_copy(update={
        "observations": [item.model_copy(update={"source_refs": refs(item.source_refs)})
                         for item in claims.observations],
        "hypotheses": [item.model_copy(update={"source_refs": refs(item.source_refs)}) for item in claims.hypotheses],
        "source_refs": refs(claims.source_refs),
    })

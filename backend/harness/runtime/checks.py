"""Check output trước khi record: observation phải có source thật từ nhánh con."""

from collections.abc import Iterable

from harness.runtime.types import ChildResult, Hypothesis, Observation, Report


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

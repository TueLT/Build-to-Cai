"""Tính chỉ số xác định trên bảng dòng tổng quát (Spec 009 §6: port dữ liệu tổng quát).

Dòng có dạng `{row_id, date (YYYY-MM-DD), dimensions: {tên chiều: giá trị}, metric_id, value}`.
Tên chiều do nguồn khai (Template), không cố định theo một kịch bản. Giá trị trả về là tổng
`value` các dòng khớp window + chiều lọc; model không tự tính. Dùng chung cho file source của
Template và Google Sheets.
"""

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from harness.runtime.types import MetricQuery, MetricsResult, MetricWindow, SourceRef


def definition_fields(definition: Mapping[str, Any]) -> tuple[str, str]:
    """unit + formula_ref của định nghĩa chỉ số; công thức mặc định là tổng cột value trong window."""
    return str(definition.get("unit", "unknown")), str(definition.get("formula_ref", "sum(value)"))


def matched_dimensions(rows: Iterable[Mapping[str, Any]], names: Iterable[str]) -> dict[str, list[str]]:
    rows = list(rows)
    return {name: sorted({str(row["dimensions"].get(name)) for row in rows}) for name in names}


def check_rows(rows: Sequence[Mapping[str, Any]], dimension_names: Sequence[str]) -> None:
    """Trùng `(date, <chiều...>, metric_id)` hoặc thiếu field là lỗi dữ liệu; raise ValueError."""
    seen: set[tuple[str, ...]] = set()
    for index, row in enumerate(rows):
        missing = [key for key in ("row_id", "date", "metric_id", "value") if key not in row]
        if missing or not isinstance(row.get("dimensions", {}), Mapping):
            raise ValueError(f"dòng {index}: thiếu {missing or ['dimensions']}")
        key = (str(row["date"]), *(str(row.get("dimensions", {}).get(name)) for name in dimension_names),
               str(row["metric_id"]))
        if key in seen:
            raise ValueError(f"dòng {index}: trùng (date, {', '.join(dimension_names)}, metric_id) = {key}")
        seen.add(key)


def compute_metrics(
    query: MetricQuery,
    *,
    rows: Sequence[Mapping[str, Any]],
    definitions: Mapping[str, Any],
    dimension_names: Sequence[str],
    source_ref: SourceRef,
    limitations: Sequence[str] = (),
) -> MetricsResult:
    window = MetricWindow(start=query.window_start, end=query.window_end)

    def result(status: str, unit: str, formula_ref: str, notes: list[str], **extra: Any) -> MetricsResult:
        return MetricsResult(status=status, metric_id=query.metric_id, window=window,
                             dimensions=extra.pop("dimensions", query.dimensions), unit=unit,
                             formula_ref=formula_ref, limitations=notes, **extra)

    definition = definitions.get(query.metric_id)
    if definition is None:
        return result("error", "unknown", "unknown", [
            f"Chưa định nghĩa metric {query.metric_id}; metric hợp lệ: {sorted(definitions)}"])
    unit, formula_ref = definition_fields(definition)
    unknown = sorted(set(query.dimensions) - set(dimension_names))
    if unknown:
        return result("error", unit, formula_ref, [
            f"Nguồn không có chiều {unknown}; chiều hợp lệ: {list(dimension_names)}"])
    matched = [
        row for row in rows
        if row["metric_id"] == query.metric_id and query.matches(row.get("dimensions", {}))
        and str(query.window_start) <= str(row["date"]) <= str(query.window_end)
    ]
    if not matched:
        metric_rows = [row for row in rows if row["metric_id"] == query.metric_id]
        hints = ["Không có dòng dữ liệu nào trong khoảng đã hỏi."]
        if metric_rows:
            dates = sorted(str(row["date"]) for row in metric_rows)
            hints.append(f"Dữ liệu hiện có cho metric này: chiều {matched_dimensions(metric_rows, dimension_names)}, "
                         f"ngày {dates[0]}..{dates[-1]} — kiểm lại chiều lọc và window của truy vấn.")
        else:
            hints.append("Nguồn không có dòng nào cho metric này; kiểm lại metric_id.")
        return result("no_data", unit, formula_ref, hints, source_refs=[source_ref])
    value = float(sum(float(row["value"]) for row in matched))
    baseline = definition.get("baseline_value")
    return result(
        "ok", unit, formula_ref, list(limitations),
        dimensions=matched_dimensions(matched, dimension_names),
        value=value,
        baseline_value=None if baseline is None else float(baseline),
        delta=None if baseline is None else value - float(baseline),
        source_refs=[source_ref],
        row_refs=[str(row["row_id"]) for row in matched],
    )

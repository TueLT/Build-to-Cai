"""Adapter triển khai MetricsPort đọc dữ liệu chỉ số từ SharePoint (F22).

Tuân thủ:
- Spec 005 §3: kiểm tra access_check theo scope_ref trước khi truy xuất dữ liệu.
- Spec 006 §4: tính toán chỉ số dựa trên row_refs cụ thể và đính kèm source_refs có hash.
"""

from __future__ import annotations

import csv
import io
from typing import Any, Callable

from harness.runtime.types import LEGACY_REGION_DIMENSION, MetricQuery, MetricsResult, MetricWindow, SourceRef
from integrations.sharepoint.client import SharePointClient

AccessCheck = Callable[[str, str, str, str], bool]


class SharePointMetricsPort:
    """Đọc dữ liệu metric từ SharePoint files qua Graph API Client."""

    def __init__(
        self,
        client: SharePointClient,
        site_id: str,
        drive_id: str,
        file_path_map: dict[str, str],  # metric_id -> item_id
        definitions: dict[str, dict[str, Any]],  # metric_id -> {unit, formula_ref, baseline_value, ...}
        access_check: AccessCheck | None = None,
    ) -> None:
        self._client = client
        self.site_id = site_id
        self.drive_id = drive_id
        self.file_path_map = file_path_map
        self.definitions = definitions
        self._access_check = access_check

    def read_metrics(self, query: MetricQuery, *, scope_ref: str) -> MetricsResult:
        window = MetricWindow(start=query.window_start, end=query.window_end)

        # 1. Kiểm tra quyền truy cập theo scope_ref (Spec 005 §3)
        if self._access_check is not None and not self._access_check(
            scope_ref, "source.read", "source", f"sharepoint:{self.file_path_map.get(query.metric_id, query.metric_id)}"
        ):
            return MetricsResult(
                status="denied",
                metric_id=query.metric_id,
                window=window,
                dimensions=query.dimensions,
                unit="unknown",
                formula_ref="unknown",
                limitations=["Execution scope không cho phép đọc metric này từ SharePoint"],
            )

        definition = self.definitions.get(query.metric_id)
        if not definition:
            return MetricsResult(
                status="error",
                metric_id=query.metric_id,
                window=window,
                dimensions=query.dimensions,
                unit="unknown",
                formula_ref="unknown",
                limitations=[f"Chưa định nghĩa metric {query.metric_id} trong cấu hình SharePoint adapter"],
            )

        item_id = self.file_path_map.get(query.metric_id)
        if not item_id:
            return MetricsResult(
                status="no_data",
                metric_id=query.metric_id,
                window=window,
                dimensions=query.dimensions,
                unit=definition["unit"],
                formula_ref=definition["formula_ref"],
                limitations=[f"Không tìm thấy file nguồn cho metric {query.metric_id} trên SharePoint"],
            )

        try:
            drive_item = self._client.fetch_drive_item(self.site_id, self.drive_id, item_id)
        except Exception as err:
            return MetricsResult(
                status="error",
                metric_id=query.metric_id,
                window=window,
                dimensions=query.dimensions,
                unit=definition["unit"],
                formula_ref=definition["formula_ref"],
                limitations=[f"Lỗi truy xuất file SharePoint: {err}"],
            )

        # 2. Parse nội dung CSV
        text_content = drive_item.content.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text_content))
        matching_rows = []
        for row in reader:
            row_metric = row.get("metric_id")
            row_date = row.get("date")
            row_region = row.get("region_id")
            if row_metric == query.metric_id:
                if query.matches({LEGACY_REGION_DIMENSION: row_region}):
                    if row_date and str(query.window_start) <= row_date <= str(query.window_end):
                        matching_rows.append(row)

        if not matching_rows:
            return MetricsResult(
                status="no_data",
                metric_id=query.metric_id,
                window=window,
                dimensions=query.dimensions,
                unit=definition["unit"],
                formula_ref=definition["formula_ref"],
                source_refs=[
                    SourceRef(
                        source_id=f"sharepoint:{item_id}",
                        connection_ref=f"sharepoint:{self.site_id}:{self.drive_id}",
                        provider="sharepoint",
                        locator=drive_item.metadata.web_url,
                        source_version=drive_item.version,
                        citation_ref=f"sharepoint:{item_id}",
                        access_ref=f"sharepoint:{item_id}",
                        synthetic=True,
                        content_hash=drive_item.sha256,
                    )
                ],
                limitations=["Không có dòng dữ liệu nào trong khoảng thời gian đã yêu cầu"],
            )

        value = float(sum(float(row.get("value", 0)) for row in matching_rows))
        baseline = definition.get("baseline_value")
        baseline_float = float(baseline) if baseline is not None else None
        delta = None if baseline_float is None else value - baseline_float

        return MetricsResult(
            status="ok",
            metric_id=query.metric_id,
            window=window,
            dimensions={LEGACY_REGION_DIMENSION: sorted({row["region_id"] for row in matching_rows if "region_id" in row})},
            value=value,
            baseline_value=baseline_float,
            delta=delta,
            unit=definition["unit"],
            formula_ref=definition["formula_ref"],
            source_refs=[
                SourceRef(
                    source_id=f"sharepoint:{item_id}",
                    connection_ref=f"sharepoint:{self.site_id}:{self.drive_id}",
                    provider="sharepoint",
                    locator=drive_item.metadata.web_url,
                    source_version=drive_item.version,
                    citation_ref=f"sharepoint:{item_id}",
                    access_ref=f"sharepoint:{item_id}",
                    synthetic=True,
                    content_hash=drive_item.sha256,
                )
            ],
            row_refs=[row.get("row_id", f"row_{idx}") for idx, row in enumerate(matching_rows)],
            limitations=[
                "Dữ liệu được trích xuất từ nguồn SharePoint qua Microsoft Graph API.",
                "T05 (SharePoint tenant/site/auth) còn ở trạng thái chuẩn bị (scaffold).",
            ],
        )

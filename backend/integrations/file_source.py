"""File source: bảng số liệu tổng hợp nằm trong `fixtures/` của chính Template (Spec 009 §6).

Định dạng file (JSON):

```
{"version": "...", "note": "...",
 "definitions": {"<metric_id>": {"unit": "...", "formula_ref": "...", "baseline_value": ..., "note": "..."}},
 "rows": [{"row_id": "...", "date": "YYYY-MM-DD", "dimensions": {"<chiều>": "..."}, "metric_id": "...", "value": 1}]}
```

Tên chiều lấy từ chính các dòng, không cố định theo một kịch bản. `source_id` là ID resource của
binding (`metrics_query`, khớp policy `tool:metrics_query`), không lấy từ nội dung file. Hash nội
dung là SHA-256 của file nên source viewer so được đúng phiên bản đã dẫn.
"""

import hashlib
import json
from collections.abc import Callable
from typing import Any

from harness.runtime.types import MetricQuery, MetricsResult, MetricWindow, SourceRef
from integrations.metric_table import check_rows, compute_metrics

AccessCheck = Callable[[str, str, str, str], bool]
MAX_VIEW_ROWS = 2_000


class FileSourceError(ValueError):
    pass


class SourceChanged(Exception):
    """Nội dung hiện tại khác phiên bản đã dẫn; không trình bày bản mới như citation cũ."""


def file_source_ref(source_id: str, text: str, *, version: str) -> SourceRef:
    return SourceRef(
        source_id=source_id,
        connection_ref="fixture_file",
        provider="fixture",
        # `fixture://<source_id>` để FE mở source viewer như nguồn fixture hiện có.
        locator=f"fixture://{source_id}",
        source_version=version,
        content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        citation_ref=source_id,
        synthetic=True,
        access_ref=source_id,
    )


class MetricsFile:
    """Nội dung file số liệu đã parse và kiểm; lỗi dữ liệu raise FileSourceError."""

    def __init__(self, source_id: str, text: str) -> None:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as error:
            raise FileSourceError(f"File số liệu không phải JSON: {error}") from None
        if not isinstance(data, dict) or not isinstance(data.get("definitions"), dict) or not isinstance(data.get("rows"), list):
            raise FileSourceError("File số liệu phải có definitions (object) và rows (list)")
        self.rows: list[dict[str, Any]] = data["rows"]
        self.definitions: dict[str, Any] = data["definitions"]
        self.dimension_names = tuple(sorted({name for row in self.rows for name in (row.get("dimensions") or {})}))
        try:
            check_rows(self.rows, self.dimension_names)
        except ValueError as error:
            raise FileSourceError(str(error)) from None
        self.note = str(data.get("note", ""))
        self.source_ref = file_source_ref(source_id, text, version=str(data.get("version", "unversioned")))


class TemplateFileMetricsPort:
    """MetricsPort đọc file số liệu của Template version run đã pin."""

    def __init__(self, source_id: str, text: str, *, title: str = "", access_check: AccessCheck | None = None) -> None:
        self._source_id = source_id
        self._text = text
        self._title = title or source_id
        self._access_check = access_check
        self._parsed: MetricsFile | None = None

    def _file(self) -> MetricsFile:
        if self._parsed is None:
            self._parsed = MetricsFile(self._source_id, self._text)
        return self._parsed

    def read_metrics(self, query: MetricQuery, *, scope_ref: str) -> MetricsResult:
        window = MetricWindow(start=query.window_start, end=query.window_end)
        if self._access_check is not None and not self._access_check(scope_ref, "source.read", "source", self._source_id):
            return MetricsResult(status="denied", metric_id=query.metric_id, window=window, dimensions=query.dimensions,
                                 unit="unknown", formula_ref="unknown",
                                 limitations=["Execution scope không cho phép đọc nguồn số liệu này"])
        try:
            data = self._file()
        except FileSourceError as error:
            return MetricsResult(status="error", metric_id=query.metric_id, window=window, dimensions=query.dimensions,
                                 unit="unknown", formula_ref="unknown", limitations=[f"File số liệu lỗi: {error}"])
        return compute_metrics(query, rows=data.rows, definitions=data.definitions, dimension_names=data.dimension_names,
                               source_ref=data.source_ref,
                               limitations=["Dữ liệu tổng hợp trong Template, không phải số liệu vận hành thật."])

    def read_source(self, expected_hash: str) -> dict[str, Any]:
        """Nội dung cho source viewer; hash lệch → SourceChanged."""
        data = self._file()
        if data.source_ref.content_hash != expected_hash:
            raise SourceChanged()
        if len(data.rows) > MAX_VIEW_ROWS:
            raise FileSourceError("Nguồn vượt giới hạn số dòng xem trước")
        return {"source_ref": data.source_ref.model_dump(mode="json"), "kind": "metrics", "title": self._title,
                "body": "Dữ liệu tổng hợp. Đây là bảng nguồn; không phải kết luận hoặc chỉ số đã được phê duyệt.",
                "rows": data.rows, "passage_locator": None}

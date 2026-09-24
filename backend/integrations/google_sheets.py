"""GoogleSheetsMetricsPort — đọc bảng số liệu từ Google Sheets (ADR 008, Spec 009 §6).

Cùng contract `MetricsPort`: fetch thật qua `spreadsheets.values.get`
(`valueRenderOption=UNFORMATTED_VALUE`), parse/validate rồi **tính toán xác định** — giá trị
trả về là tổng các dòng trong window, không do model tự tính.

Schema bảng do nguồn khai, không cố định theo một kịch bản: header là
`row_id, date, <các cột chiều>, metric_id, value`. Org dùng Template khai cột chiều và file định
nghĩa chỉ số trong tham số connector `google_sheets`; org legacy dùng chiều `region_id` và
manifest local (`integrations.legacy_sources`).

- Sheet không có cột version; `source_version` lấy từ version của manifest định nghĩa chỉ số.
- Cột `date` chấp nhận text `YYYY-MM-DD` hoặc số serial của Sheets (epoch 1899-12-30); chuyển
  đổi là parse xác định, không tự sửa dữ liệu.
- Trùng `(date, <chiều...>, metric_id)`, header sai hoặc giá trị không parse được là **lỗi dữ
  liệu**: trả `status="error"`, không bỏ qua dòng để vẫn có số (Spec 006 §2).
"""

import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from harness.runtime.types import (
    MetricQuery,
    MetricsResult,
    MetricWindow,
    SourceRef,
)
from integrations.google_auth import GoogleCredentials
from integrations.metric_table import compute_metrics, definition_fields

_SHEETS_VALUES_URL = "https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}/values/{range}"
_HTTP_TIMEOUT_SECONDS = 30
_SERIAL_EPOCH = date(1899, 12, 30)

AccessCheck = Callable[[str, str, str, str], bool]


def sheet_header(dimension_columns: tuple[str, ...]) -> list[str]:
    return ["row_id", "date", *dimension_columns, "metric_id", "value"]


def _parse_date(raw: object, row_number: int) -> date:
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return _SERIAL_EPOCH + timedelta(days=int(raw))
    if isinstance(raw, str):
        try:
            return date.fromisoformat(raw)
        except ValueError:
            pass
    raise ValueError(f"dòng {row_number}: cột date không parse được ({raw!r})")


def _parse_value(raw: object, row_number: int) -> float:
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw)
    if isinstance(raw, str):
        try:
            return float(raw)
        except ValueError:
            pass
    raise ValueError(f"dòng {row_number}: cột value không phải số ({raw!r})")


def parse_grid(values: list[list[object]], dimension_columns: tuple[str, ...]) -> list[dict[str, Any]]:
    """Lưới giá trị Sheet → dòng `{row_id, date, dimensions, metric_id, value}`; lỗi dữ liệu thì raise."""
    expected = sheet_header(dimension_columns)
    if not values:
        raise ValueError("Sheet rỗng, thiếu dòng header")
    header = [str(cell) for cell in values[0]]
    if header != expected:
        raise ValueError(f"Header Sheet phải là {expected}, nhận {header}")
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, ...]] = set()
    for index, raw_row in enumerate(values[1:], start=2):
        if not raw_row:
            continue
        if len(raw_row) != len(expected):
            raise ValueError(f"dòng {index}: sai số cột ({len(raw_row)}/{len(expected)})")
        row_id, raw_date, *middle, metric_id, raw_value = raw_row
        dimensions = {name: str(value) for name, value in zip(dimension_columns, middle)}
        row_date = _parse_date(raw_date, index)
        key = (row_date.isoformat(), *dimensions.values(), str(metric_id))
        if key in seen:
            raise ValueError(f"dòng {index}: trùng (date, {', '.join(dimension_columns)}, metric_id) = {key}")
        seen.add(key)
        rows.append({
            "row_id": str(row_id),
            "date": row_date.isoformat(),
            "dimensions": dimensions,
            "metric_id": str(metric_id),
            "value": _parse_value(raw_value, index),
        })
    return rows


class GoogleSheetsMetricsPort:
    """Đọc dòng từ Google Sheet và tính tổng theo window/chiều lọc như file source."""

    def __init__(
        self,
        credentials: GoogleCredentials,
        *,
        sheet_id: str,
        range_name: str,
        source_id: str,
        version: str,
        definitions: dict[str, Any],
        dimension_columns: tuple[str, ...],
        connection_ref: str = "google-sheets-ingestion",
        access_check: AccessCheck | None = None,
        limitations: tuple[str, ...] = (),
    ) -> None:
        self._credentials = credentials
        self._sheet_id = sheet_id
        self._range_name = range_name
        self._source_id = source_id
        self._version = version
        self._definitions = definitions
        self._dimensions = dimension_columns
        self._connection_ref = connection_ref
        self._access_check = access_check
        self._limitations = limitations

    @property
    def source_id(self) -> str:
        return self._source_id

    def _fetch_rows(self) -> tuple[list[list[object]], str]:
        url = _SHEETS_VALUES_URL.format(
            sheet_id=self._sheet_id, range=urllib.parse.quote(self._range_name, safe="")
        ) + "?valueRenderOption=UNFORMATTED_VALUE&majorDimension=ROWS"
        request = urllib.request.Request(
            url, headers={"Authorization": "Bearer " + self._credentials.access_token()}
        )
        try:
            with urllib.request.urlopen(request, timeout=_HTTP_TIMEOUT_SECONDS) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"Google Sheets API trả HTTP {error.code}") from None
        except urllib.error.URLError as error:
            raise RuntimeError(f"Không gọi được Google Sheets API: {error.reason}") from None
        values = payload.get("values", [])
        digest = hashlib.sha256(
            json.dumps(values, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        return values, digest

    def source_ref(self, content_hash: str) -> SourceRef:
        return SourceRef(
            source_id=self._source_id,
            connection_ref=self._connection_ref,
            provider="google",
            # Contract API view chỉ nhận locator string/SharePoint; giữ opaque string.
            locator=f"google-sheets://{self._sheet_id}/{self._range_name}",
            source_version=str(self._version),
            content_hash=content_hash,
            citation_ref=self._source_id,
            synthetic=True,
            access_ref=self._source_id,
        )

    def read_rows(self) -> tuple[list[dict[str, Any]], SourceRef]:
        """Toàn bộ dòng đã parse + SourceRef theo nội dung hiện tại (dùng cho source viewer)."""
        values, content_hash = self._fetch_rows()
        return parse_grid(values, self._dimensions), self.source_ref(content_hash)

    def read_metrics(self, query: MetricQuery, *, scope_ref: str) -> MetricsResult:
        window = MetricWindow(start=query.window_start, end=query.window_end)

        def failure(status: str, unit: str, formula_ref: str, note: str) -> MetricsResult:
            return MetricsResult(status=status, metric_id=query.metric_id, window=window, dimensions=query.dimensions,
                                 unit=unit, formula_ref=formula_ref, limitations=[note])

        if self._access_check is not None and not self._access_check(
            scope_ref, "source.read", "source", self._source_id
        ):
            return failure("denied", "unknown", "unknown", "Execution scope không cho phép đọc nguồn số liệu này")
        definition = self._definitions.get(query.metric_id)
        unit, formula_ref = definition_fields(definition) if definition else ("unknown", "unknown")
        try:
            rows, source_ref = self.read_rows()
        except (RuntimeError, ValueError) as error:
            return failure("error", unit, formula_ref, f"Đọc/parse Google Sheet lỗi: {error}")
        return compute_metrics(
            query, rows=rows, definitions=self._definitions, dimension_names=self._dimensions,
            source_ref=source_ref,
            limitations=["Nguồn là bảng Google Sheets với dữ liệu tổng hợp, không phải số liệu vận hành thật.",
                         *self._limitations],
        )

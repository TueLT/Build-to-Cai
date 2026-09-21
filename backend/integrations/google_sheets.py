"""GoogleSheetsMetricsPort — đọc bảng số liệu demo từ Google Sheets (ADR 008 giai đoạn 1).

Thay `FixtureMetricsPort` cùng contract `MetricsPort`: fetch thật qua
`spreadsheets.values.get` (`valueRenderOption=UNFORMATTED_VALUE` theo runbook §7.4),
parse/validate rồi **tính toán xác định** — giá trị trả về là tổng các dòng trong
window, không do model tự tính.

Lưu ý contract:
- Sheet không có cột version; `source_version` lấy từ version của manifest định nghĩa
  chỉ số (file `metrics.json`). Nơi đặt `MetricDefinition` sau khi chuyển sang Google
  **chưa được quyết định** (runbook §5.2) — đang đọc từ file config local và ghi rõ
  trong limitations.
- Cột `date` chấp nhận text `YYYY-MM-DD` hoặc số serial của Sheets (epoch
  1899-12-30) vì ô nhập tay có thể bị Sheets hiểu thành kiểu date; chuyển đổi là
  parse xác định, không tự sửa dữ liệu.
- Trùng `(date, region_id, metric_id)`, header sai hoặc giá trị không parse được là
  **lỗi dữ liệu**: trả `status="error"`, không bỏ qua dòng để vẫn có số (Spec 006 §2).
"""

import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

from harness.runtime.types import (
    MetricQuery,
    MetricsResult,
    MetricWindow,
    SourceRef,
)
from integrations.google_auth import GoogleCredentials

_SHEETS_VALUES_URL = "https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}/values/{range}"
_HTTP_TIMEOUT_SECONDS = 30
_SERIAL_EPOCH = date(1899, 12, 30)

AccessCheck = Callable[[str, str, str, str], bool]

_EXPECTED_HEADER = ["row_id", "date", "region_id", "metric_id", "value"]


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


class GoogleSheetsMetricsPort:
    """Đọc `rows` từ Google Sheet và tính tổng theo window/region như fixture."""

    def __init__(
        self,
        credentials: GoogleCredentials,
        *,
        sheet_id: str,
        range_name: str,
        definitions_path: Path,
        connection_ref: str = "google-sheets-ingestion",
        access_check: AccessCheck | None = None,
    ) -> None:
        self._credentials = credentials
        self._sheet_id = sheet_id
        self._range_name = range_name
        self._definitions_path = definitions_path
        self._connection_ref = connection_ref
        self._access_check = access_check
        self._definitions: dict[str, object] | None = None

    def _load_definitions(self) -> dict[str, object]:
        if self._definitions is None:
            data = json.loads(self._definitions_path.read_text(encoding="utf-8"))
            self._definitions = {
                "version": data["version"],
                "source_id": data["source_id"],
                "definitions": data["definitions"],
            }
        return self._definitions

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

    def read_metrics(self, query: MetricQuery, *, scope_ref: str) -> MetricsResult:
        manifest = self._load_definitions()
        window = MetricWindow(start=query.window_start, end=query.window_end)
        if self._access_check is not None and not self._access_check(
            scope_ref, "source.read", "source", manifest["source_id"]
        ):
            return MetricsResult(
                status="denied",
                metric_id=query.metric_id,
                window=window,
                region_ids=query.region_ids,
                unit="unknown",
                formula_ref="unknown",
                limitations=["Execution scope không cho phép đọc nguồn số liệu này"],
            )
        definition = manifest["definitions"].get(query.metric_id)
        if definition is None:
            return MetricsResult(
                status="error",
                metric_id=query.metric_id,
                window=window,
                region_ids=query.region_ids,
                unit="unknown",
                formula_ref="unknown",
                limitations=[f"Chưa định nghĩa metric {query.metric_id} trong manifest"],
            )
        try:
            values, content_hash = self._fetch_rows()
            rows = self._parse_grid(values)
        except (RuntimeError, ValueError) as error:
            return MetricsResult(
                status="error",
                metric_id=query.metric_id,
                window=window,
                region_ids=query.region_ids,
                unit=definition["unit"],
                formula_ref=definition["formula_ref"],
                limitations=[f"Đọc/parse Google Sheet lỗi: {error}"],
            )
        matched = [
            row
            for row in rows
            if row["metric_id"] == query.metric_id
            and (not query.region_ids or row["region_id"] in query.region_ids)
            and str(query.window_start) <= row["date"] <= str(query.window_end)
        ]
        source_ref = SourceRef(
            source_id=manifest["source_id"],
            connection_ref=self._connection_ref,
            provider="google",
            # Contract API view chỉ nhận locator string/SharePoint; giữ opaque string.
            locator=f"google-sheets://{self._sheet_id}/{self._range_name}",
            source_version=str(manifest["version"]),
            content_hash=content_hash,
            citation_ref=str(manifest["source_id"]),
            synthetic=False,
            access_ref=str(manifest["source_id"]),
        )
        if not matched:
            metric_rows = [row for row in rows if row["metric_id"] == query.metric_id]
            hints: list[str] = ["Không có dòng dữ liệu nào trong khoảng đã hỏi."]
            if metric_rows:
                regions_present = sorted({row["region_id"] for row in metric_rows})
                dates_present = sorted({row["date"] for row in metric_rows})
                hints.append(
                    "Dữ liệu hiện có cho metric này: "
                    f"region_ids={regions_present}, ngày {dates_present[0]}..{dates_present[-1]}"
                    " — kiểm lại region_ids và window của truy vấn."
                )
            else:
                hints.append("Sheet không có dòng nào cho metric này; kiểm lại metric_id.")
            return MetricsResult(
                status="no_data",
                metric_id=query.metric_id,
                window=window,
                region_ids=query.region_ids,
                unit=definition["unit"],
                formula_ref=definition["formula_ref"],
                source_refs=[source_ref],
                limitations=hints,
            )
        value = float(sum(row["value"] for row in matched))
        baseline = definition.get("baseline_value")
        return MetricsResult(
            status="ok",
            metric_id=query.metric_id,
            window=window,
            region_ids=sorted({row["region_id"] for row in matched}),
            value=value,
            baseline_value=None if baseline is None else float(baseline),
            delta=None if baseline is None else value - float(baseline),
            unit=definition["unit"],
            formula_ref=definition["formula_ref"],
            source_refs=[source_ref],
            row_refs=[row["row_id"] for row in matched],
            limitations=[
                "Nguồn là bảng Google Sheets demo với dữ liệu tổng hợp, không phải số liệu vận hành thật.",
                "Định nghĩa chỉ số đọc từ manifest local; nơi đặt MetricDefinition cho nguồn Google chưa chốt (runbook §5.2).",
                "Định nghĩa chỉ số và ngưỡng bất thường chưa được duyệt (T01).",
            ],
        )

    @staticmethod
    def _parse_grid(values: list[list[object]]) -> list[dict[str, object]]:
        if not values:
            raise ValueError("Sheet rỗng, thiếu dòng header")
        header = [str(cell) for cell in values[0]]
        if header != _EXPECTED_HEADER:
            raise ValueError(f"Header Sheet phải là {_EXPECTED_HEADER}, nhận {header}")
        rows: list[dict[str, object]] = []
        seen: set[tuple[str, str, str]] = set()
        for index, raw_row in enumerate(values[1:], start=2):
            if not raw_row:
                continue
            if len(raw_row) != len(_EXPECTED_HEADER):
                raise ValueError(f"dòng {index}: sai số cột ({len(raw_row)}/{len(_EXPECTED_HEADER)})")
            row_id, raw_date, region_id, metric_id, raw_value = raw_row
            row_date = _parse_date(raw_date, index)
            key = (row_date.isoformat(), str(region_id), str(metric_id))
            if key in seen:
                raise ValueError(f"dòng {index}: trùng (date, region_id, metric_id) = {key}")
            seen.add(key)
            rows.append(
                {
                    "row_id": str(row_id),
                    "date": row_date.isoformat(),
                    "region_id": str(region_id),
                    "metric_id": str(metric_id),
                    "value": _parse_value(raw_value, index),
                }
            )
        return rows

"""Nguồn của org legacy (chưa có Template) — quy tắc chuyển tiếp tới Phase F (Spec 009 §6, §11).

Org legacy giữ hành vi cũ theo `CAI_SOURCE_PROVIDER`:

- `fixture` (mặc định): số liệu/tài liệu mô phỏng trong `configs/fixtures` (`metrics.json`,
  `knowledge.json`);
- `google`: số liệu từ Google Sheets với header cũ (chiều `region_id`) và manifest định nghĩa
  local. KB Drive legacy (corpus toàn cục) đã bị gỡ ở migration 0014 vì index giờ theo
  (org_id, corpus_id) của Template: retrieval legacy trên Google trả lỗi có cấu trúc, không
  fallback ngầm sang fixture.

Org dùng Template đi qua `integrations.source_registry`.
"""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from harness.runtime.types import LEGACY_REGION_DIMENSION, KnowledgeQuery, KnowledgeResult
from integrations.fixtures import FixtureKnowledgePort, FixtureMetricsPort, _source_ref

LEGACY_METRICS_FILE = "metrics.json"
LEGACY_KNOWLEDGE_FILE = "knowledge.json"
MAX_FIXTURE_BYTES = 2_000_000
MAX_SOURCE_ROWS = 2_000

AccessCheck = Callable[[str, str, str, str], bool]


class LegacySourceError(Exception):
    """kind: `not_found` | `changed` | `too_large`; caller map sang lỗi API."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


class _LegacyDriveUnavailable:
    def retrieve_evidence(self, query: KnowledgeQuery, *, scope_ref: str) -> KnowledgeResult:
        return KnowledgeResult(
            status="error", query_id=hashlib.sha256(query.query.encode("utf-8")).hexdigest()[:16],
            limitations=["KB Google Drive của org legacy đã gỡ (migration 0014): index theo corpus của Template."],
        )


def build_legacy_source_ports(provider: str, fixtures: Path, access_check: AccessCheck, *,
                              sheet_id: str | None = None, sheet_range: str | None = None):
    """(metrics, knowledge) cho org legacy theo CAI_SOURCE_PROVIDER."""
    if provider == "fixture":
        return (
            FixtureMetricsPort(fixtures / LEGACY_METRICS_FILE, access_check),
            FixtureKnowledgePort(fixtures / LEGACY_KNOWLEDGE_FILE, access_check),
        )
    from integrations.google_auth import GoogleCredentials
    from integrations.google_sheets import GoogleSheetsMetricsPort

    manifest = json.loads((fixtures / LEGACY_METRICS_FILE).read_text(encoding="utf-8"))
    metrics = GoogleSheetsMetricsPort(
        GoogleCredentials.from_env(),
        sheet_id=str(sheet_id),
        range_name=sheet_range or "Sheet1",
        source_id=manifest["source_id"],
        version=str(manifest["version"]),
        definitions=manifest["definitions"],
        dimension_columns=(LEGACY_REGION_DIMENSION,),
        access_check=access_check,
        limitations=(
            "Định nghĩa chỉ số đọc từ manifest local; nơi đặt MetricDefinition cho nguồn Google chưa chốt (runbook §5.2).",
            "Định nghĩa chỉ số và ngưỡng bất thường chưa được duyệt (T01).",
        ),
    )
    return metrics, _LegacyDriveUnavailable()


def _read_known_file(directory: Path, filename: str) -> dict[str, Any]:
    path = directory / filename  # filename chỉ từ hằng ở trên, không từ API.
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_FIXTURE_BYTES + 1)
        if len(raw) > MAX_FIXTURE_BYTES:
            raise LegacySourceError("too_large", "Nguồn fixture vượt giới hạn xem trước.")
        return json.loads(raw.decode("utf-8-sig"))
    except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise LegacySourceError("not_found", "Nguồn fixture chưa sẵn sàng.") from exc


def read_legacy_source(directory: Path, source_id: str, expected_hash: str) -> dict[str, Any]:
    """Source viewer của org legacy: source_id chỉ lookup trong hai file fixture cố định."""
    metrics = _read_known_file(directory, LEGACY_METRICS_FILE)
    if metrics["source_id"] == source_id:
        ref = _source_ref(source_id, metrics["rows"], version=metrics["version"])
        if ref.content_hash != expected_hash:
            raise LegacySourceError("changed", "Nguồn đã đổi phiên bản; không trình bày dữ liệu mới như citation cũ.")
        if len(metrics["rows"]) > MAX_SOURCE_ROWS:
            raise LegacySourceError("too_large", "Nguồn vượt giới hạn số dòng xem trước của bản demo.")
        return {"source_ref": ref.model_dump(mode="json"), "kind": "metrics", "title": source_id,
                "body": "Dữ liệu mô phỏng. Đây là bảng nguồn; không phải kết luận hoặc chỉ số đã được phê duyệt.",
                "rows": metrics["rows"], "passage_locator": None}
    knowledge = _read_known_file(directory, LEGACY_KNOWLEDGE_FILE)
    for document in knowledge["documents"]:
        if document["document_id"] != source_id:
            continue
        ref = _source_ref(source_id, document, version=knowledge["version"])
        if ref.content_hash != expected_hash:
            raise LegacySourceError("changed", "Nguồn đã đổi phiên bản; không trình bày dữ liệu mới như citation cũ.")
        return {"source_ref": ref.model_dump(mode="json"), "kind": "knowledge", "title": document["title"],
                "body": document["text"], "rows": [], "passage_locator": document.get("locator", "toàn văn")}
    raise LegacySourceError("not_found", "Không có source fixture này trong danh mục được phục vụ.")

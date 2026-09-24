"""Adapter dữ liệu mô phỏng legacy cho specialist (org chưa có Template, CAI_SOURCE_PROVIDER=fixture).

Org dùng Template đọc file của chính Template qua `integrations.file_source` (Spec 009 §6).

Mọi SourceRef sinh ra ở đây có `provider="fixture"` và `synthetic=True`: báo cáo không được
trình bày nội dung này như dữ liệu thật. Nguồn thật là Google Drive/Sheets theo ADR 008
(SharePoint đã superseded): xem `google_sheets.py` và `google_drive.py`; acceptance A03
cần ingest/embed/retrieve thật, không dùng adapter này thay.
Metric được tính xác định từ bảng fixture, không phải do model tự tính.
"""

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harness.runtime.types import (
    LEGACY_REGION_DIMENSION,
    Evidence,
    KnowledgeQuery,
    KnowledgeResult,
    MetricQuery,
    MetricsResult,
    MetricWindow,
    SourceRef,
)


def _source_ref(source_id: str, payload: Any, *, version: str) -> SourceRef:
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    return SourceRef(
        source_id=source_id,
        connection_ref="connection-fixture-local",
        provider="fixture",
        locator=f"fixture://{source_id}",
        source_version=version,
        content_hash=digest,
        citation_ref=source_id,
        synthetic=True,
        access_ref=source_id,
    )


# (scope_ref, action, resource_type, resource_id) -> được phép hay không.
AccessCheck = Callable[[str, str, str, str], bool]


class FixtureMetricsPort:
    """Đọc bảng số liệu mô phỏng từ `configs/fixtures/metrics.json`."""

    def __init__(self, path: Path, access_check: AccessCheck | None = None) -> None:
        self._path = path
        self._access_check = access_check
        self._data: dict[str, Any] | None = None

    def _load(self) -> dict[str, Any]:
        if self._data is None:
            self._data = json.loads(self._path.read_text(encoding="utf-8"))
        return self._data

    def read_metrics(self, query: MetricQuery, *, scope_ref: str) -> MetricsResult:
        data = self._load()
        window_denied = MetricWindow(start=query.window_start, end=query.window_end)
        if self._access_check is not None and not self._access_check(
            scope_ref, "source.read", "source", data["source_id"]
        ):
            # Scope không cho đọc nguồn này: trả denied, không lộ nội dung.
            return MetricsResult(
                status="denied",
                metric_id=query.metric_id,
                window=window_denied,
                dimensions=query.dimensions,
                unit="unknown",
                formula_ref="unknown",
                limitations=["Execution scope không cho phép đọc nguồn số liệu này"],
            )
        definition = data["definitions"].get(query.metric_id)
        window = MetricWindow(start=query.window_start, end=query.window_end)
        if definition is None:
            return MetricsResult(
                status="error",
                metric_id=query.metric_id,
                window=window,
                dimensions=query.dimensions,
                unit="unknown",
                formula_ref="unknown",
                limitations=[f"Chưa định nghĩa metric {query.metric_id} trong fixture"],
            )
        rows = [
            row
            for row in data["rows"]
            if row["metric_id"] == query.metric_id
            and query.matches({LEGACY_REGION_DIMENSION: row["region_id"]})
            and str(query.window_start) <= row["date"] <= str(query.window_end)
        ]
        if not rows:
            return MetricsResult(
                status="no_data",
                metric_id=query.metric_id,
                window=window,
                dimensions=query.dimensions,
                unit=definition["unit"],
                formula_ref=definition["formula_ref"],
                source_refs=[_source_ref(data["source_id"], data["rows"], version=data["version"])],
                limitations=["Không có dòng dữ liệu nào trong khoảng đã hỏi"],
            )
        value = float(sum(row["value"] for row in rows))
        baseline = definition.get("baseline_value")
        return MetricsResult(
            status="ok",
            metric_id=query.metric_id,
            window=window,
            dimensions={LEGACY_REGION_DIMENSION: sorted({row["region_id"] for row in rows})},
            value=value,
            baseline_value=baseline,
            delta=None if baseline is None else value - float(baseline),
            unit=definition["unit"],
            formula_ref=definition["formula_ref"],
            source_refs=[_source_ref(data["source_id"], data["rows"], version=data["version"])],
            row_refs=[row["row_id"] for row in rows],
            limitations=[
                "Dữ liệu mô phỏng (fixture), không phải số liệu vận hành thật.",
                "Định nghĩa chỉ số và ngưỡng bất thường chưa được duyệt (T01).",
            ],
        )


class FixtureKnowledgePort:
    """Truy xuất tài liệu mô phỏng từ `configs/fixtures/knowledge.json` bằng khớp từ khóa.

    Đây KHÔNG phải RAG: chưa có chunking, embedding hay index. Thay bằng pipeline thật ở task RAG.
    """

    def __init__(self, path: Path, access_check: AccessCheck | None = None) -> None:
        self._path = path
        self._access_check = access_check
        self._data: dict[str, Any] | None = None

    def _load(self) -> dict[str, Any]:
        if self._data is None:
            self._data = json.loads(self._path.read_text(encoding="utf-8"))
        return self._data

    def retrieve_evidence(self, query: KnowledgeQuery, *, scope_ref: str) -> KnowledgeResult:
        data = self._load()
        if not query.corpus_refs or (self._access_check is not None and not all(
            self._access_check(scope_ref, "knowledge.retrieve", "knowledge", corpus_ref)
            for corpus_ref in query.corpus_refs
        )):
            return KnowledgeResult(
                status="denied",
                query_id=hashlib.sha256(query.query.encode("utf-8")).hexdigest()[:16],
                limitations=["Execution scope không cho phép truy xuất corpus này"],
            )
        if data["corpus_id"] not in query.corpus_refs:
            return KnowledgeResult(status="no_evidence", query_id="unknown-corpus",
                limitations=["Không có corpus được yêu cầu trong adapter này"])
        terms = [term for term in query.query.lower().split() if len(term) > 2]
        matches = [
            document
            for document in data["documents"]
            if data["corpus_id"] in query.corpus_refs
            and any(term in (document["title"] + " " + document["text"]).lower() for term in terms)
        ]
        if not matches:
            return KnowledgeResult(
                status="no_evidence",
                query_id=hashlib.sha256(query.query.encode("utf-8")).hexdigest()[:16],
                limitations=["Không tìm thấy tài liệu mô phỏng nào khớp truy vấn"],
            )
        # Kiểm source.read cho từng document (Spec 006 §4): evidence từ denied source
        # không có excerpt hoặc metadata nhạy cảm trong response.
        if self._access_check is not None:
            permitted = [
                document
                for document in matches
                if self._access_check(scope_ref, "source.read", "source", document["document_id"])
            ]
            denied_count = len(matches) - len(permitted)
        else:
            permitted = matches
            denied_count = 0
        if not permitted and denied_count > 0:
            return KnowledgeResult(
                status="denied",
                query_id=hashlib.sha256(query.query.encode("utf-8")).hexdigest()[:16],
                limitations=["Execution scope không cho phép đọc nguồn tài liệu khớp truy vấn"],
            )
        if not permitted:
            return KnowledgeResult(
                status="no_evidence",
                query_id=hashlib.sha256(query.query.encode("utf-8")).hexdigest()[:16],
                limitations=["Không tìm thấy tài liệu mô phỏng nào khớp truy vấn"],
            )
        now = datetime.now(UTC)
        limitations = [
            "Tài liệu mô phỏng (fixture); chưa qua ingest/embed/retrieval thật.",
            "Khớp từ khóa, không phải semantic search.",
        ]
        if denied_count > 0:
            limitations.append(f"{denied_count} tài liệu khớp truy vấn bị loại do thiếu quyền source.read")
        return KnowledgeResult(
            status="ok",
            query_id=hashlib.sha256(query.query.encode("utf-8")).hexdigest()[:16],
            index_generation=f"fixture-{data['version']}",
            corpus_refs=[data["corpus_id"]],
            evidence=[
                Evidence(
                    evidence_id=f"{document['document_id']}#1",
                    source_ref=_source_ref(document["document_id"], document, version=data["version"]),
                    passage_locator=document.get("locator", "toàn văn"),
                    excerpt=document["text"],
                    retrieved_at=now,
                )
                for document in permitted
            ],
            limitations=limitations,
        )

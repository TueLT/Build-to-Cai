"""Source registry dựng từ binding của một Template version (Spec 009 §6, §7).

Mọi nguồn dữ liệu của run (số liệu, corpus, source viewer) đi qua đây, không đọc cứng file nào.

| Resource policy       | Source ID     | Binding                                   | Adapter                     |
| --------------------- | ------------- | ----------------------------------------- | --------------------------- |
| `tool:metrics_query`  | `metrics_query`| `tools.yaml` (fixture_file/google_sheets) | file source / Google Sheets |
| `corpus:<corpus_id>`  | `<corpus_id>` | `corpora.yaml` (fixture_file/workspace_drive/google_drive) | router theo chiến lược |

Corpus `workspace_drive` (Spec 032) đọc snapshot trong DB (`knowledge.drive_corpus`): trong run là snapshot run đã
ghim, ở source viewer là snapshot có đúng hash đã trích dẫn.

`read_source(id, hash)` phục vụ source viewer (`GET /sources/{id}`): chỉ tra ID có trong binding,
không nhận đường dẫn; hash lệch nội dung hiện tại thì báo đổi phiên bản.
"""

import json
from collections.abc import Callable
from typing import Any

from sqlalchemy.engine import Engine

from harness.runtime.types import CorpusOption, MetricQuery, MetricsResult, MetricWindow, SourceRef
from integrations.file_source import FileSourceError, SourceChanged, TemplateFileMetricsPort
from knowledge.chunking import corpus_content_hash
from knowledge.documents import DriveLoader, SourceUnavailable, corpus_source_ref, load_documents, resolve_param
from knowledge.drive_corpus import WORKSPACE_DRIVE, CorpusSnapshotStore, pinned_documents
from knowledge.embedding import Embedder
from knowledge.indexed import PgCorpusIndex
from knowledge.retrieval import RetrievalPipeline
from knowledge.router import AccessCheck, FullContextLoader, KnowledgeRouter, bound_corpora, corpus_permitted
from template.connectors import GoogleSheetsParams
from template.model import Corpus, Template, ToolBinding
from template.validate import full_context_max_tokens

METRICS_TOOL = "metrics_query"


class UnknownSource(LookupError):
    pass


class _UnavailableMetrics:
    """Nguồn số liệu chưa dựng được (thiếu env/credentials): trả lỗi có cấu trúc, không fallback."""

    def __init__(self, reason: str) -> None:
        self._reason = reason

    def read_metrics(self, query: MetricQuery, *, scope_ref: str) -> MetricsResult:
        return MetricsResult(status="error", metric_id=query.metric_id,
                             window=MetricWindow(start=query.window_start, end=query.window_end),
                             dimensions=query.dimensions, unit="unknown", formula_ref="unknown",
                             limitations=[f"Nguồn số liệu chưa sẵn sàng: {self._reason}"])


class TemplateSources:
    def __init__(
        self,
        template: Template,
        *,
        engine: Engine | None = None,
        access_check: AccessCheck | None = None,
        embedder: Callable[[], Embedder] | None = None,
        drive_loader: DriveLoader | None = None,
        sheets_credentials: Callable[[], Any] | None = None,
        corpus_pins: dict[str, str] | None = None,
        retrieval: RetrievalPipeline | None = None,
    ) -> None:
        """`corpus_pins` (Spec 032 §1): snapshot corpus Drive mà run đã ghim; None = ngoài run (source viewer) → snapshot
        hiện hành. Corpus `workspace_drive` cần `engine` (snapshot nằm trong DB). `retrieval`: thông số/reranker/trace của
        truy xuất corpus `indexed` (None = hybrid RRF, không rerank)."""
        self.template = template
        self._engine = engine
        self._access_check = access_check
        self._embedder = embedder
        self._drive_loader = drive_loader
        self._sheets_credentials = sheets_credentials
        self._corpus_pins = corpus_pins
        self._retrieval = retrieval
        self._corpora = {corpus.corpus_id: corpus for corpus in template.corpora}
        self._tools = {tool.tool_id: tool for tool in template.tools}

    # --- Tool metrics_query ---

    def metrics_port(self, access_check: AccessCheck | None = None):
        binding = self._tools.get(METRICS_TOOL)
        if binding is None:
            return None
        check = access_check if access_check is not None else self._access_check
        try:
            return self._metrics_adapter(binding, check)
        except Exception as error:  # thiếu env/credentials/manifest → lỗi có cấu trúc, không làm chết run
            return _UnavailableMetrics(f"{type(error).__name__}: {error}")

    def _metrics_adapter(self, binding: ToolBinding, check: AccessCheck | None):
        if binding.connector == "fixture_file":
            return TemplateFileMetricsPort(METRICS_TOOL, self.template.files[str(binding.params["path"])],
                                           title=binding.description, access_check=check)
        if binding.connector == "google_sheets":
            from integrations.google_auth import GoogleCredentials
            from integrations.google_sheets import GoogleSheetsMetricsPort

            params = GoogleSheetsParams.model_validate(binding.params)
            manifest = json.loads(self.template.files[params.definitions])
            credentials = (self._sheets_credentials or GoogleCredentials.from_env)()
            return GoogleSheetsMetricsPort(
                credentials, sheet_id=str(resolve_param(params.spreadsheet_ref)), range_name=params.range or "Sheet1",
                source_id=METRICS_TOOL, version=str(manifest.get("version", "unversioned")),
                definitions=manifest["definitions"], dimension_columns=params.dimension_columns, access_check=check)
        raise SourceUnavailable(f"connector '{binding.connector}' không dùng được cho metrics_query")

    # --- Knowledge ---

    def _snapshots(self) -> CorpusSnapshotStore:
        if self._engine is None:
            raise SourceUnavailable("Corpus nguồn Drive cần database (snapshot)")
        return CorpusSnapshotStore(self._engine)

    def documents_for(self, corpus: Corpus):
        if corpus.source.connector == WORKSPACE_DRIVE:
            return pinned_documents(self._snapshots(), self.template, corpus, self._corpus_pins)
        return load_documents(corpus.source.model_dump(mode="json"), self.template.files, drive_loader=self._drive_loader)

    def knowledge_port(self, agent_id: str) -> KnowledgeRouter:
        if self._engine is None or self._embedder is None:
            raise RuntimeError("Router corpus indexed cần engine và embedder")
        return KnowledgeRouter(
            org_id=self.template.org_id,
            corpora=bound_corpora(self.template, agent_id, "indexed"),
            index=PgCorpusIndex(self._engine),
            embedder=self._embedder,
            access_check=self._access_check,
            full_context_ids=[c.corpus_id for c in bound_corpora(self.template, agent_id, "full_context")],
            retrieval=self._retrieval,
            # Spec 053: đọc section corpus `outline` từ cùng nguồn và cùng cap với thẻ mục lục.
            outline_corpora=bound_corpora(self.template, agent_id, "outline"),
            documents_for=self.documents_for,
            platform_max_tokens=full_context_max_tokens(),
        )

    def context_loader(self) -> FullContextLoader:
        return FullContextLoader(self.template, documents_for=self.documents_for,
                                 platform_max_tokens=full_context_max_tokens(), access_check=self._access_check)

    def corpus_options(self, agent_id: str, scope_ref: str) -> list[CorpusOption]:
        """Phần tool definition của knowledge_search: corpus indexed được bind và được phép."""
        agent = next((member for member in self.template.agents if member.member_id == agent_id), None)
        if agent is None or "knowledge_search" not in agent.tools:
            return []
        return [CorpusOption(corpus_id=corpus.corpus_id, description=corpus.description,
                             requires_approval=corpus.requires_approval)
                for corpus in bound_corpora(self.template, agent_id, "indexed")
                if corpus_permitted(self._access_check, scope_ref, corpus.corpus_id)]

    def context_refs(self, agent_id: str) -> list[SourceRef]:
        """SourceRef của corpus full_context / outline (Spec 053) `fixture_file` / `workspace_drive` mà agent được nạp đầu
        run (section outline mà agent đọc mang cùng SourceRef cấp corpus).

        Nội dung nằm trong Template version run đã pin (fixture) hoặc snapshot run đã ghim (Drive qua kết nối của org,
        Spec 032) nên tái lập được đúng SourceRef; dùng làm lineage cho citation của chính agent đề xuất (không có
        assignment con mang kết quả này). Corpus `google_drive` cũ đọc live nên không tái lập được: citation đó thiếu
        lineage (fail closed).
        """
        refs = []
        for corpus in [*bound_corpora(self.template, agent_id, "full_context"),
                       *bound_corpora(self.template, agent_id, "outline")]:
            if corpus.source.connector not in {"fixture_file", WORKSPACE_DRIVE}:
                continue
            try:
                refs.append(corpus_source_ref(corpus.corpus_id, corpus.source.connector, self.documents_for(corpus)))
            except SourceUnavailable:
                continue
        return refs

    # --- Source viewer ---

    def read_source(self, source_id: str, expected_hash: str) -> dict[str, Any]:
        """Raise UnknownSource / SourceChanged / SourceUnavailable / FileSourceError."""
        if source_id == METRICS_TOOL and METRICS_TOOL in self._tools:
            port = self.metrics_port(access_check=None)
            if isinstance(port, TemplateFileMetricsPort):
                return port.read_source(expected_hash)
            if isinstance(port, _UnavailableMetrics):
                raise SourceUnavailable("Nguồn số liệu chưa sẵn sàng")
            try:
                rows, ref = port.read_rows()
            except (RuntimeError, ValueError) as error:
                raise SourceUnavailable(str(error)) from None
            if ref.content_hash != expected_hash:
                raise SourceChanged()
            return {"source_ref": ref.model_dump(mode="json"), "kind": "metrics",
                    "title": self._tools[METRICS_TOOL].description or METRICS_TOOL,
                    "body": "Bảng nguồn; không phải kết luận hoặc chỉ số đã được phê duyệt.",
                    "rows": rows, "passage_locator": None}
        corpus = self._corpora.get(source_id)
        if corpus is None:
            raise UnknownSource(source_id)
        if corpus.source.connector == WORKSPACE_DRIVE:
            # Snapshot bất biến: citation của run cũ xem đúng bản đã trích dù corpus đã làm mới (Spec 032 §1).
            found = self._snapshots().snapshot_by_hash(self.template.org_id, corpus.corpus_id, expected_hash)
            if found is None:
                raise SourceChanged()
            documents = found.documents
        else:
            documents = self.documents_for(corpus)
        if corpus_content_hash(documents) != expected_hash:
            raise SourceChanged()
        ref = corpus_source_ref(corpus.corpus_id, corpus.source.connector, documents)
        return {"source_ref": ref.model_dump(mode="json"), "kind": "knowledge", "title": corpus.description,
                "body": "\n\n".join(document.text for document in documents), "rows": [],
                "passage_locator": None}


__all__ = ["TemplateSources", "UnknownSource", "SourceChanged", "SourceUnavailable", "FileSourceError", "METRICS_TOOL"]

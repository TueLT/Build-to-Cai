"""Truy xuất knowledge theo chiến lược của corpus cho org dùng Template (ADR 010 §1, §8, §12).

- `KnowledgeRouter` là KnowledgePort của **một agent**: `retrieve_evidence` phân theo `corpus_refs`
  trong các corpus `indexed` được bind cho agent. Bỏ trống `corpus_refs` = tìm mọi corpus được
  bind và được phép cho run; corpus không được phép bị bỏ qua, không bao giờ được liệt kê. Mỗi corpus lấy ứng viên
  vector + từ khóa, gộp RRF, rồi rerank LLM chung và cắt `top_k` theo corpus (`knowledge.retrieval`).
- `FullContextLoader` nạp corpus `full_context` được bind và được phép vào context **đầu run**,
  không qua tool; tài liệu tách theo section heading để citation trỏ tới section; vượt cap
  (min của `max_tokens` corpus và mức tối đa platform) là lỗi, không tự cắt hay chuyển `indexed`.
- Phần "tool definition" (corpus được bind và được phép, kèm mô tả) do source registry dựng
  bằng cùng `corpus_permitted`.

"Được phép" = execution scope của run có `knowledge.retrieve` + `source.read` trên corpus
(requester ∩ agent, Spec 005 §2); kiểm lại mỗi lần truy xuất, không tin danh sách model gửi lên.

Corpus `requires_approval` (Phase H, approval rule của Template version đã pin): `approval_targets`
cho graph biết truy vấn sẽ chạm corpus cần duyệt nào để dừng chờ requester trước khi truy xuất;
`retrieve_evidence` không truy xuất corpus cần duyệt nằm ngoài `approved_corpora` (fail closed).
Duyệt không thay kiểm quyền: corpus được duyệt vẫn phải được phép trong scope.
"""

import hashlib
import logging
from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from harness.runtime.types import Evidence, KnowledgeQuery, KnowledgeResult
from knowledge.chunking import Document, chunk_prefix, split_sections
from knowledge.documents import SourceUnavailable, corpus_source_ref
from knowledge.embedding import Embedder, EmbeddingError
from knowledge.indexed import IndexNotReady, PgCorpusIndex
from knowledge.retrieval import RetrievalPipeline, rank, rrf_fuse
from template.model import Corpus, Template
from template.validate import estimate_tokens

# (scope_ref, action, resource_type, resource_id) → được phép hay không.
AccessCheck = Callable[[str, str, str, str], bool]
DocumentsFor = Callable[[Corpus], list[Document]]
logger = logging.getLogger(__name__)


def corpus_permitted(access_check: AccessCheck | None, scope_ref: str, corpus_id: str) -> bool:
    if access_check is None:
        return True
    return (access_check(scope_ref, "knowledge.retrieve", "knowledge", corpus_id)
            and access_check(scope_ref, "source.read", "source", corpus_id))


def bound_corpora(template: Template, agent_id: str, strategy: str) -> list[Corpus]:
    agent = next((member for member in template.agents if member.member_id == agent_id), None)
    if agent is None:
        return []
    corpora = {corpus.corpus_id: corpus for corpus in template.corpora}
    return [corpora[key] for key in agent.corpora if key in corpora and corpora[key].strategy == strategy]


def _query_id(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


class KnowledgeRouter:
    def __init__(
        self,
        *,
        org_id: str,
        corpora: Sequence[Corpus],
        index: PgCorpusIndex,
        embedder: Callable[[], Embedder],
        access_check: AccessCheck | None = None,
        full_context_ids: Sequence[str] = (),
        retrieval: RetrievalPipeline | None = None,
    ) -> None:
        self._org_id = org_id
        self._retrieval = retrieval or RetrievalPipeline()
        self._corpora = {corpus.corpus_id: corpus for corpus in corpora if corpus.strategy == "indexed"}
        self._index = index
        self._embedder = embedder
        self._access_check = access_check
        self._full_context_ids = set(full_context_ids)
        self._approval_required = {key for key, corpus in self._corpora.items() if corpus.requires_approval}

    def approval_targets(self, query: KnowledgeQuery, *, scope_ref: str) -> list[str]:
        """Corpus cần duyệt mà `retrieve_evidence(query)` sẽ truy xuất (cùng cách chọn corpus đích)."""
        if not self._approval_required:
            return []
        targets, _, stop = self._targets(query, scope_ref)
        if stop is not None:
            return []  # truy vấn bị từ chối vì quyền hoặc không có corpus: không có gì để duyệt
        return [key for key in targets if key in self._approval_required]

    def _targets(self, query: KnowledgeQuery, scope_ref: str) -> tuple[list[str], list[str], KnowledgeResult | None]:
        """(corpus đích, limitation, kết quả dừng sớm nếu truy vấn không chạy được)."""
        query_id = _query_id(query.query)
        limitations: list[str] = []
        if query.corpus_refs:
            requested = list(dict.fromkeys(query.corpus_refs))
            targets = [key for key in requested if key in self._corpora]
            unknown = [key for key in requested if key not in self._corpora]
            if unknown:
                in_context = [key for key in unknown if key in self._full_context_ids]
                if in_context:
                    limitations.append(f"Corpus {in_context} đã có nguyên văn trong context (full_context), không tìm qua tool.")
                if len(in_context) != len(unknown):
                    limitations.append("Có corpus được yêu cầu không có trong danh sách corpus của agent.")
            if any(not corpus_permitted(self._access_check, scope_ref, key) for key in targets):
                # Fail closed như adapter cũ: yêu cầu tường minh corpus không được phép → chờ quyền.
                return targets, limitations, KnowledgeResult(
                    status="denied", query_id=query_id, strategy="indexed",
                    limitations=["Execution scope không cho phép truy xuất corpus này"])
        else:
            targets = [key for key in self._corpora if corpus_permitted(self._access_check, scope_ref, key)]
            if self._corpora and not targets:
                return targets, limitations, KnowledgeResult(
                    status="denied", query_id=query_id, strategy="indexed",
                    limitations=["Execution scope không cho phép truy xuất corpus nào của agent"])
        if not targets:
            return targets, limitations, KnowledgeResult(
                status="no_evidence", query_id=query_id, strategy="indexed",
                limitations=limitations or ["Agent không có corpus indexed để tìm"])
        return targets, limitations, None

    def retrieve_evidence(self, query: KnowledgeQuery, *, scope_ref: str,
                          approved_corpora: frozenset[str] = frozenset()) -> KnowledgeResult:
        query_id = _query_id(query.query)
        targets, limitations, stop = self._targets(query, scope_ref)
        if stop is not None:
            return stop
        unapproved = [key for key in targets if key in self._approval_required and key not in approved_corpora]
        if unapproved:
            # Graph phải dừng chờ duyệt trước khi gọi tool; tới đây là lỗi luồng → không truy xuất.
            return KnowledgeResult(status="error", query_id=query_id, strategy="indexed", corpus_refs=unapproved,
                                   limitations=[f"Corpus {unapproved} cần con người duyệt trước khi truy xuất"])
        try:
            embedder = self._embedder()
            vector = embedder.embed([query.query])[0]
        except (EmbeddingError, RuntimeError, ValueError) as error:
            return KnowledgeResult(status="error", query_id=query_id, strategy="indexed", corpus_refs=targets,
                                   limitations=[f"Không embed được câu hỏi: {error}"])

        settings = self._retrieval.settings
        lexemes: list[str] = []
        keyword_failed = False
        if settings.mode == "hybrid":
            try:
                lexemes = self._index.query_lexemes(query.query)
            except Exception as error:  # noqa: BLE001 — ví dụ DB chưa migrate 0035: vẫn tìm bằng vector
                logger.warning("không tách được từ khóa câu hỏi (%s); chỉ dùng vector", type(error).__name__)
                keyword_failed = True

        fused, generations, errors, denied = {}, {}, [], 0
        for corpus_id in targets:
            corpus = self._corpora[corpus_id]
            try:
                found = self._index.candidates(
                    self._org_id, corpus_id, vector=vector, lexemes=lexemes,
                    embedding_version=embedder.config.version, limit=settings.candidates,
                    min_similarity=corpus.min_similarity or 0.0)
            except IndexNotReady as error:
                errors.append(str(error))
                continue
            except Exception as error:  # port trả lỗi có cấu trúc cho graph, không làm chết run
                errors.append(f"Truy xuất corpus {corpus_id} lỗi: {type(error).__name__}")
                continue
            generations[corpus_id] = found.index_generation
            keyword_failed = keyword_failed or found.keyword_error is not None
            # Passage không thuộc đúng corpus hoặc corpus hết quyền: bỏ trước khi rerank (không gửi đi đâu).
            permitted = corpus_permitted(self._access_check, scope_ref, corpus_id)
            lists = []
            for passages in (found.vector, found.keyword):
                kept = [passage for passage in passages if permitted and passage.source_ref.source_id == corpus_id]
                denied += len(passages) - len(kept)
                lists.append(kept)
            fused[corpus_id] = rrf_fuse(corpus_id, lists, settings.rrf_k)
        limitations += errors
        generation = (next(iter(generations.values())) if len(generations) == 1
                      else ",".join(f"{key}@{value}" for key, value in generations.items()) or None)
        searched = list(generations)
        if not generations:
            return KnowledgeResult(status="error", query_id=query_id, strategy="indexed", corpus_refs=targets,
                                   limitations=limitations)
        if keyword_failed:
            limitations.append("Chưa tìm được theo từ khóa (index từ khóa chưa sẵn sàng); passage chỉ từ tìm vector.")
        try:
            reranker = self._retrieval.active_reranker()
        except Exception as error:  # noqa: BLE001 — dựng reranker lỗi: giữ thứ tự RRF
            logger.warning("không dựng được reranker (%s)", type(error).__name__)
            reranker = None
            limitations.append("Không rerank được (reranker chưa sẵn sàng); passage xếp theo hybrid RRF.")
        ranking = rank(query.query, fused, top_k={key: self._corpora[key].top_k or 1 for key in searched},
                       settings=settings, reranker=reranker)
        limitations += ranking.limitations
        self._retrieval.record("retrieval.rank", {
            "query": query.query, "lexemes": lexemes, "corpus_refs": searched, "mode": settings.mode,
            "candidates_per_list": settings.candidates, "rrf_k": settings.rrf_k,
            "rerank_model": settings.rerank_model if reranker is not None else None,
        }, {
            "method": ranking.method, "kept": [candidate.key for candidate in ranking.kept],
            "candidates": [candidate.trace() for candidate in sorted(
                ranking.candidates, key=lambda item: (item.corpus_id, item.rrf_rank or 0))],
            **({"rerank_usage": {"input_tokens": ranking.rerank.input_tokens,
                                 "output_tokens": ranking.rerank.output_tokens,
                                 "duration_ms": ranking.rerank.duration_ms}} if ranking.rerank else {}),
        })
        now = datetime.now(UTC)
        evidence = [Evidence(
            evidence_id=candidate.key, source_ref=candidate.passage.source_ref,
            passage_locator=candidate.passage.passage_locator, excerpt=candidate.passage.content, retrieved_at=now)
            for candidate in ranking.kept]
        if not evidence:
            return KnowledgeResult(
                status="denied" if denied else "no_evidence", query_id=query_id, strategy="indexed",
                corpus_refs=searched, index_generation=generation,
                limitations=[*limitations, "Không tìm thấy passage nào đủ gần câu hỏi trong corpus đã ingest"])
        return KnowledgeResult(
            status="ok", query_id=query_id, strategy="indexed", corpus_refs=searched, index_generation=generation,
            evidence=evidence,
            limitations=[*limitations, f"{_method_note(settings.mode, ranking.method)}; passage là trích đoạn, cần đọc "
                                       "trong ngữ cảnh."],
        )


def _method_note(mode: str, method: str) -> str:
    rerank = ", rerank LLM" if method == "rerank" else ""
    if mode == "vector":
        return f"Truy xuất vector (CAI_RETRIEVAL_MODE=vector){rerank}"
    return f"Truy xuất hybrid vector + từ khóa, gộp RRF{rerank} (baseline ADR 010, sửa đổi 01/10/2026)"


class FullContextLoader:
    """Nạp corpus full_context của agent đầu run; cùng một loader cho mọi agent của Template version."""

    def __init__(
        self,
        template: Template,
        *,
        documents_for: DocumentsFor,
        platform_max_tokens: int,
        access_check: AccessCheck | None = None,
    ) -> None:
        self._template = template
        self._documents_for = documents_for
        self._platform_max = platform_max_tokens
        self._access_check = access_check

    def has_context(self, agent_id: str) -> bool:
        return bool(bound_corpora(self._template, agent_id, "full_context"))

    def load(self, agent_id: str, scope_ref: str) -> list[KnowledgeResult]:
        results = []
        for corpus in bound_corpora(self._template, agent_id, "full_context"):
            if not corpus_permitted(self._access_check, scope_ref, corpus.corpus_id):
                continue  # không được phép thì không nạp, không lộ metadata
            results.append(self.corpus_result(corpus))
        return results

    def corpus_result(self, corpus: Corpus) -> KnowledgeResult:
        query_id = f"full_context:{corpus.corpus_id}"
        base = {"query_id": query_id, "strategy": "full_context", "corpus_refs": [corpus.corpus_id]}
        try:
            documents = self._documents_for(corpus)
        except SourceUnavailable as error:
            return KnowledgeResult(status="error", limitations=[f"Không đọc được corpus {corpus.corpus_id}: {error}"], **base)
        cap = min(corpus.max_tokens or self._platform_max, self._platform_max)
        size = sum(estimate_tokens(document.text) for document in documents)
        if size > cap:
            return KnowledgeResult(status="error", limitations=[
                f"Corpus {corpus.corpus_id} ước lượng {size} token, vượt cap full_context {cap}; không nạp vào context."], **base)
        source_ref = corpus_source_ref(corpus.corpus_id, corpus.source.connector, documents)
        now = datetime.now(UTC)
        evidence = [
            Evidence(
                evidence_id=f"{corpus.corpus_id}/{document.document_id}#{section.locator}",
                source_ref=source_ref,
                passage_locator=f"{document.title} > {section.locator}",
                excerpt=f"{chunk_prefix(document.title, section)}\n\n{section.body}",
                retrieved_at=now,
            )
            for document in documents
            for section in split_sections(document.text)
        ]
        if not evidence:
            return KnowledgeResult(status="no_evidence", limitations=[f"Corpus {corpus.corpus_id} không có nội dung"], **base)
        return KnowledgeResult(status="ok", evidence=evidence, index_generation=source_ref.source_version,
                               limitations=[f"Nguyên văn corpus {corpus.corpus_id} (full_context), tách theo section."],
                               **base)

"""Truy xuất knowledge theo chiến lược của corpus cho org dùng Template (ADR 010 §1, §8, §12).

- `KnowledgeRouter` là KnowledgePort của **một agent** (tool `knowledge_search` / `knowledge_read`, Spec 063; method
  `retrieve_evidence` là tên nội bộ của port): phân theo `corpus_refs`
  trong các corpus `indexed` được bind cho agent. Bỏ trống `corpus_refs` = tìm mọi corpus được
  bind và được phép cho run; corpus không được phép bị bỏ qua, không bao giờ được liệt kê. Mỗi corpus lấy ứng viên
  vector + từ khóa, gộp RRF, rồi rerank LLM chung và cắt `top_k` theo corpus (`knowledge.retrieval`).
- `FullContextLoader` nạp corpus `full_context` được bind và được phép vào context **đầu run**,
  không qua tool; tài liệu tách theo section heading để citation trỏ tới section; vượt cap
  (min của `max_tokens` corpus và mức tối đa platform) là lỗi, không tự cắt hay chuyển `indexed`.
- Corpus `outline` (Spec 053): cùng loader nạp đầu run một **thẻ mục lục** (`section_ref`, tài liệu, đường dẫn heading,
  số ký tự; không nội dung, không giá trị theo run) để prompt cache dùng được; model đọc nguyên văn section bằng
  `knowledge_read(section_refs=[...])` — không embed, không tìm, không rerank; kiểm quyền như `indexed`.
- Phần "tool definition" (corpus được bind và được phép, kèm mô tả) do source registry dựng
  bằng cùng `corpus_permitted`.

"Được phép" = execution scope của run có `knowledge.retrieve` + `source.read` trên corpus
(requester ∩ agent, Spec 005 §2); kiểm lại mỗi lần truy xuất, không tin danh sách model gửi lên.

Corpus `requires_approval` (Phase H, approval rule của Template version đã pin): `approval_targets`
cho graph biết truy vấn sẽ chạm corpus cần duyệt nào để dừng chờ requester trước khi truy xuất;
`knowledge_search` không truy xuất corpus cần duyệt nằm ngoài `approved_corpora` (fail closed).
Duyệt không thay kiểm quyền: corpus được duyệt vẫn phải được phép trong scope.
"""

import hashlib
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from openai import OpenAIError

from harness.runtime.types import Evidence, KnowledgeQuery, KnowledgeResult, OutlineEntry, SourceRef
from knowledge.chunking import Document, Section, chunk_prefix, split_sections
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


# --- Corpus `outline` (Spec 053) ---

SECTION_REF_SEPARATOR = "#"
# Câu hướng dẫn khi model tìm bằng `query` trên corpus outline (Spec 053 §3).
_EMPTY_QUERY_HINT = ("query rỗng: ghi câu hỏi cụ thể bằng tiếng Việt để tìm trong corpus indexed; đọc section của mục lục "
                     "thì dùng knowledge_read với section_refs.")
_OUTLINE_HINT = ("Corpus {corpora} là mục lục (outline), không tìm bằng query: gọi knowledge_read với section_refs "
                 "lấy từ mục lục trong knowledge_results.")


@dataclass(frozen=True)
class _OutlineSection:
    section_ref: str
    document: Document
    section: Section


def _outline_sections(corpus_id: str, documents: Sequence[Document]) -> list[_OutlineSection]:
    """Section theo thứ tự tài liệu rồi section; `section_ref` = `<corpus_id>#<n>` (n từ 1), ổn định trong một phiên
    bản tài liệu. Locator do `split_sections` (ADR 010 §10)."""
    sections = [(document, section) for document in documents for section in split_sections(document.text)]
    return [_OutlineSection(f"{corpus_id}{SECTION_REF_SEPARATOR}{index}", document, section)
            for index, (document, section) in enumerate(sections, start=1)]


def _corpus_cap(corpus: Corpus, platform_max: int) -> int:
    return min(corpus.max_tokens or platform_max, platform_max)


def _section_evidence(corpus_id: str, source_ref: SourceRef, document: Document, section: Section,
                      retrieved_at: datetime) -> Evidence:
    """Một section nguyên văn: cùng định dạng cho `full_context` và section đọc từ corpus `outline`."""
    return Evidence(
        evidence_id=f"{corpus_id}/{document.document_id}#{section.locator}",
        source_ref=source_ref,
        passage_locator=f"{document.title} > {section.locator}",
        excerpt=f"{chunk_prefix(document.title, section)}\n\n{section.body}",
        retrieved_at=retrieved_at,
    )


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
        outline_corpora: Sequence[Corpus] = (),
        documents_for: DocumentsFor | None = None,
        platform_max_tokens: int | None = None,
    ) -> None:
        self._org_id = org_id
        self._retrieval = retrieval or RetrievalPipeline()
        self._corpora = {corpus.corpus_id: corpus for corpus in corpora if corpus.strategy == "indexed"}
        self._index = index
        self._embedder = embedder
        self._access_check = access_check
        self._full_context_ids = set(full_context_ids)
        self._approval_required = {key for key, corpus in self._corpora.items() if corpus.requires_approval}
        # Spec 053: corpus `outline` bind cho agent; đọc section từ cùng nguồn với loader (không index).
        self._outline = {corpus.corpus_id: corpus for corpus in outline_corpora if corpus.strategy == "outline"}
        self._documents_for = documents_for
        self._platform_max = platform_max_tokens

    def approval_targets(self, query: KnowledgeQuery, *, scope_ref: str) -> list[str]:
        """Corpus cần duyệt mà `knowledge_search(query)` sẽ truy xuất (cùng cách chọn corpus đích)."""
        if not self._approval_required or query.section_refs:
            return []  # đọc section corpus `outline`: không có luật duyệt (Spec 053 §1)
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
                outlined = [key for key in unknown if key in self._outline]
                if in_context:
                    limitations.append(f"Corpus {in_context} đã có nguyên văn trong context (full_context), không tìm qua tool.")
                if outlined:
                    limitations.append(_OUTLINE_HINT.format(corpora=outlined))
                if len(in_context) + len(outlined) != len(unknown):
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
            if not limitations and self._outline:
                limitations = [_OUTLINE_HINT.format(corpora=list(self._outline))]
            return targets, limitations, KnowledgeResult(
                status="no_evidence", query_id=query_id, strategy="indexed",
                limitations=limitations or ["Agent không có corpus indexed để tìm"])
        return targets, limitations, None

    def retrieve_evidence(self, query: KnowledgeQuery, *, scope_ref: str,
                          approved_corpora: frozenset[str] = frozenset(),
                          outlines: Sequence[KnowledgeResult] = ()) -> KnowledgeResult:
        """`outlines`: thẻ mục lục đã nạp đầu run (graph truyền khi có `section_refs`) để đối chiếu phiên bản tài liệu."""
        if query.section_refs:
            return self._read_sections(query, scope_ref, outlines)
        query_id = _query_id(query.query)
        if not query.query.strip():
            # Spec 053 cho query rỗng chỉ khi đọc section_refs; query rỗng không embed được (provider trả 400) → lỗi tool
            # để model sửa đối số, không làm sập run.
            return KnowledgeResult(status="error", query_id=query_id, strategy="indexed", corpus_refs=list(query.corpus_refs),
                                   limitations=[_EMPTY_QUERY_HINT])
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
        except (EmbeddingError, RuntimeError, ValueError, OpenAIError) as error:
            # Lỗi provider khi embed (400, 429, 5xx, kết nối) là kết quả lỗi của tool, không phải exception làm sập run.
            return KnowledgeResult(status="error", query_id=query_id, strategy="indexed", corpus_refs=targets,
                                   limitations=[f"Không embed được câu hỏi: {type(error).__name__}"])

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


    def _read_sections(self, query: KnowledgeQuery, scope_ref: str,
                       outlines: Sequence[KnowledgeResult]) -> KnowledgeResult:
        """Nguyên văn đúng các section được hỏi (Spec 053 §3): không embed, không tìm, không rerank.

        Thứ tự kiểm: trần số section → ref thuộc corpus `outline` của agent → quyền (sai thì `denied`, không lộ nội
        dung hay tên section) → đọc tài liệu và đối chiếu thẻ. Ref sai/section không còn → `error` cho cả lời gọi,
        không đoán.
        """
        refs = list(dict.fromkeys(query.section_refs))
        query_id = _query_id("\n".join(refs))
        base = {"query_id": query_id, "strategy": "outline"}
        cap = self._retrieval.settings.outline_max_sections
        if len(refs) > cap:
            return KnowledgeResult(status="error", limitations=[
                f"Mỗi lời gọi đọc tối đa {cap} section (yêu cầu {len(refs)}); chia thành nhiều lời gọi, chỉ đọc section "
                "cần cho câu trả lời."], **base)
        by_corpus: dict[str, list[str]] = {}
        unknown = []
        for ref in refs:
            corpus_id, separator, number = ref.rpartition(SECTION_REF_SEPARATOR)
            if separator and corpus_id in self._outline and number.isdigit():
                by_corpus.setdefault(corpus_id, []).append(ref)
            else:
                unknown.append(ref)
        if unknown:
            return KnowledgeResult(status="error", corpus_refs=list(by_corpus), limitations=[
                f"section_refs không có trong mục lục corpus outline của agent: {unknown}. Chỉ dùng section_ref có "
                "trong knowledge_results strategy=outline."], **base)
        if any(not corpus_permitted(self._access_check, scope_ref, key) for key in by_corpus):
            return KnowledgeResult(status="denied", limitations=["Execution scope không cho phép đọc corpus này"],
                                   **base)
        if self._documents_for is None or self._platform_max is None:
            return KnowledgeResult(status="error", corpus_refs=list(by_corpus),
                                   limitations=["Chưa cấu hình nguồn đọc corpus outline"], **base)
        cards = {card.corpus_refs[0]: card for card in outlines
                 if card.strategy == "outline" and card.outline is not None and len(card.corpus_refs) == 1}
        now = datetime.now(UTC)
        evidence: list[Evidence] = []
        versions: dict[str, str] = {}
        limitations: list[str] = []
        missing: list[str] = []
        for corpus_id, corpus_refs in by_corpus.items():
            corpus = self._outline[corpus_id]
            try:
                documents = self._documents_for(corpus)
            except SourceUnavailable as error:
                return KnowledgeResult(status="error", corpus_refs=list(by_corpus), limitations=[
                    f"Không đọc được corpus {corpus_id}: {error}"], **base)
            cap_tokens = _corpus_cap(corpus, self._platform_max)
            size = sum(estimate_tokens(document.text) for document in documents)
            if size > cap_tokens:
                return KnowledgeResult(status="error", corpus_refs=list(by_corpus), limitations=[
                    f"Corpus {corpus_id} ước lượng {size} token, vượt cap outline {cap_tokens}; không đọc."], **base)
            source_ref = corpus_source_ref(corpus_id, corpus.source.connector, documents)
            versions[corpus_id] = source_ref.source_version
            current = _outline_sections(corpus_id, documents)
            card = cards.get(corpus_id)
            if card is None or card.index_generation == source_ref.source_version:
                # Cùng phiên bản với thẻ (hoặc không có thẻ để đối chiếu): ref = vị trí trong mục lục hiện tại.
                found = {item.section_ref: item for item in current}
                resolved = {ref: found.get(ref) for ref in corpus_refs}
            else:
                # Tài liệu đổi sau khi nạp thẻ: tìm lại theo locator của thẻ (tài liệu + đường dẫn heading).
                entries = {entry.section_ref: entry for entry in card.outline or []}
                located = {(item.document.title, item.section.locator): item for item in reversed(current)}
                resolved = {ref: located.get((entries[ref].document, entries[ref].path)) if ref in entries else None
                            for ref in corpus_refs}
                limitations.append(f"Tài liệu corpus {corpus_id} đã đổi so với mục lục đầu run "
                                   f"({card.index_generation} → {source_ref.source_version}); section lấy theo locator.")
            missing += [ref for ref, item in resolved.items() if item is None]
            evidence += [_section_evidence(corpus_id, source_ref, item.document, item.section, now)
                         for item in resolved.values() if item is not None]
        if missing:
            return KnowledgeResult(status="error", corpus_refs=list(by_corpus), limitations=[
                *limitations, f"section_refs {missing} không có trong mục lục/tài liệu hiện tại của corpus; không đoán "
                              "section thay thế."],
                **base)
        generation = (next(iter(versions.values())) if len(versions) == 1
                      else ",".join(f"{key}@{value}" for key, value in versions.items()))
        return KnowledgeResult(
            status="ok", corpus_refs=list(by_corpus), index_generation=generation, evidence=evidence,
            limitations=[*limitations, "Nguyên văn section theo mục lục (outline)."], **base)


def _method_note(mode: str, method: str) -> str:
    rerank = ", rerank LLM" if method == "rerank" else ""
    if mode == "vector":
        return f"Truy xuất vector (CAI_RETRIEVAL_MODE=vector){rerank}"
    return f"Truy xuất hybrid vector + từ khóa, gộp RRF{rerank} (baseline ADR 010, sửa đổi 01/10/2026)"


class FullContextLoader:
    """Nạp đầu run corpus `full_context` (nguyên văn) và thẻ mục lục corpus `outline` (Spec 053 §2) của agent, theo thứ
    tự corpus trong binding của agent; cùng một loader cho mọi agent của Template version."""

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

    def _preloaded(self, agent_id: str) -> list[Corpus]:
        agent = next((member for member in self._template.agents if member.member_id == agent_id), None)
        if agent is None:
            return []
        corpora = {corpus.corpus_id: corpus for corpus in self._template.corpora}
        return [corpora[key] for key in agent.corpora
                if key in corpora and corpora[key].strategy in ("full_context", "outline")]

    def has_context(self, agent_id: str) -> bool:
        return bool(self._preloaded(agent_id))

    def load(self, agent_id: str, scope_ref: str) -> list[KnowledgeResult]:
        results = []
        for corpus in self._preloaded(agent_id):
            if not corpus_permitted(self._access_check, scope_ref, corpus.corpus_id):
                continue  # không được phép thì không nạp, không lộ metadata
            results.append(self.outline_card(corpus) if corpus.strategy == "outline" else self.corpus_result(corpus))
        return results

    def outline_card(self, corpus: Corpus) -> KnowledgeResult:
        """Thẻ mục lục (Spec 053 §2): mục `{section_ref, document, path, chars}`, một `source_ref` cho cả corpus,
        `index_generation = source_version`. Không `excerpt`, không `retrieved_at`/id theo run: cùng phiên bản tài liệu
        → thẻ giống từng byte giữa các run (prompt cache, Spec 046). Thẻ lỗi có `outline` rỗng (vẫn là thẻ nạp đầu run)."""
        base = {"query_id": f"outline:{corpus.corpus_id}", "strategy": "outline", "corpus_refs": [corpus.corpus_id]}
        try:
            documents = self._documents_for(corpus)
        except SourceUnavailable as error:
            return KnowledgeResult(status="error", outline=[],
                                   limitations=[f"Không đọc được corpus {corpus.corpus_id}: {error}"], **base)
        cap = _corpus_cap(corpus, self._platform_max)
        size = sum(estimate_tokens(document.text) for document in documents)
        if size > cap:
            return KnowledgeResult(status="error", outline=[], limitations=[
                f"Corpus {corpus.corpus_id} ước lượng {size} token, vượt cap outline {cap}; không nạp mục lục."], **base)
        sections = _outline_sections(corpus.corpus_id, documents)
        if not sections:
            return KnowledgeResult(status="no_evidence", outline=[],
                                   limitations=[f"Corpus {corpus.corpus_id} không có nội dung"], **base)
        source_ref = corpus_source_ref(corpus.corpus_id, corpus.source.connector, documents)
        outline = [OutlineEntry(section_ref=item.section_ref, document=item.document.title, path=item.section.locator,
                                chars=len(item.section.body)) for item in sections]
        return KnowledgeResult(
            status="ok", outline=outline, source_ref=source_ref, index_generation=source_ref.source_version,
            limitations=[f"Mục lục corpus {corpus.corpus_id} (outline), chưa có nội dung: đọc section bằng "
                         "knowledge_read(section_refs)."], **base)

    def corpus_result(self, corpus: Corpus) -> KnowledgeResult:
        query_id = f"full_context:{corpus.corpus_id}"
        base = {"query_id": query_id, "strategy": "full_context", "corpus_refs": [corpus.corpus_id]}
        try:
            documents = self._documents_for(corpus)
        except SourceUnavailable as error:
            return KnowledgeResult(status="error", limitations=[f"Không đọc được corpus {corpus.corpus_id}: {error}"], **base)
        cap = _corpus_cap(corpus, self._platform_max)
        size = sum(estimate_tokens(document.text) for document in documents)
        if size > cap:
            return KnowledgeResult(status="error", limitations=[
                f"Corpus {corpus.corpus_id} ước lượng {size} token, vượt cap full_context {cap}; không nạp vào context."], **base)
        source_ref = corpus_source_ref(corpus.corpus_id, corpus.source.connector, documents)
        now = datetime.now(UTC)
        evidence = [_section_evidence(corpus.corpus_id, source_ref, document, section, now)
                    for document in documents for section in split_sections(document.text)]
        if not evidence:
            return KnowledgeResult(status="no_evidence", limitations=[f"Corpus {corpus.corpus_id} không có nội dung"], **base)
        return KnowledgeResult(status="ok", evidence=evidence, index_generation=source_ref.source_version,
                               limitations=[f"Nguyên văn corpus {corpus.corpus_id} (full_context), tách theo section."],
                               **base)

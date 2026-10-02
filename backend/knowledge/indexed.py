"""Tìm passage trong corpus `indexed` theo (org_id, corpus_id) (ADR 010 §1, §7; sửa đổi 01/10/2026).

Hai danh sách ứng viên cho truy xuất hybrid (`knowledge.retrieval` gộp bằng RRF rồi rerank):

- **vector**: cosine pgvector, chỉ lấy passage có similarity ≥ `min_similarity` của corpus;
- **từ khóa**: Postgres full-text trên `search_vector` (migration 0036: cấu hình `simple` + `unaccent`, tiêu đề/đường dẫn
  heading trọng số A, nội dung B), truy vấn OR các lexeme của câu hỏi, xếp theo `ts_rank_cd` (ưu tiên các từ đứng gần
  nhau). `min_similarity` không áp cho danh sách này: khớp từ khóa (mã, tên riêng) là bằng chứng riêng.

Chỉ đọc generation hiện hành của đúng corpus; index lệch `embedding_config_version` với cấu hình hiện tại thì từ chối,
phải reindex.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text as sql_text
from sqlalchemy.engine import Engine

from harness.runtime.types import SourceRef
from knowledge.embedding import vector_literal

logger = logging.getLogger(__name__)

# Trần số lexeme của một câu hỏi đưa vào truy vấn từ khóa (câu hỏi rất dài không làm truy vấn phình ra).
MAX_QUERY_LEXEMES = 32
# `ts_rank_cd` normalization 1: chia cho 1 + log(độ dài) để chunk dài không thắng chỉ vì dài.
_RANK = "ts_rank_cd(search_vector, cast(:tsquery as tsquery), 1)"


class IndexNotReady(RuntimeError):
    pass


@dataclass(frozen=True)
class Passage:
    chunk_id: str
    passage_locator: str
    content: str
    # Cosine similarity với câu hỏi; None khi tìm từ khóa không có vector câu hỏi (CLI chế độ `fts`).
    similarity: float | None
    source_ref: SourceRef
    # Điểm `ts_rank_cd` của danh sách từ khóa; None ở danh sách vector.
    keyword_score: float | None = None


@dataclass(frozen=True)
class SearchResult:
    index_generation: str
    passages: list[Passage]


@dataclass(frozen=True)
class CandidateLists:
    """Hai danh sách ứng viên đã xếp hạng của một corpus. `keyword_error`: tìm từ khóa lỗi (ví dụ chưa migrate 0036) —
    vẫn dùng được danh sách vector."""

    index_generation: str
    vector: list[Passage]
    keyword: list[Passage]
    keyword_error: str | None = None


def _source_ref(raw: Any) -> SourceRef:
    # psycopg trả JSONB về dict; chấp nhận cả string tùy driver.
    if isinstance(raw, (str, bytes, bytearray)):
        return SourceRef.model_validate_json(raw)
    return SourceRef.model_validate(raw)


def tsquery_literal(lexemes: Sequence[str]) -> str | None:
    """Truy vấn tsquery OR các lexeme (đã chuẩn hóa bởi Postgres), mỗi lexeme trích dẫn đúng cú pháp tsquery.

    Cast thẳng sang tsquery (không qua parser lần nữa) nên lexeme có ký tự đặc biệt (`a/b`, `-007`) giữ nguyên. Trùng lặp
    bị bỏ; tối đa `MAX_QUERY_LEXEMES`. None khi không có lexeme nào.
    """
    unique = [item for item in dict.fromkeys(lexeme.strip() for lexeme in lexemes) if item][:MAX_QUERY_LEXEMES]
    if not unique:
        return None
    return " | ".join("'" + item.replace("\\", "\\\\").replace("'", "''") + "'" for item in unique)


def _passage(row: Any) -> Passage:
    similarity = row["similarity"]
    keyword = row.get("keyword_score")
    return Passage(chunk_id=row["chunk_id"], passage_locator=row["passage_locator"], content=row["content"],
                   similarity=None if similarity is None else float(similarity), source_ref=_source_ref(row["source_ref_json"]),
                   keyword_score=None if keyword is None else float(keyword))


class PgCorpusIndex:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def current_generation(self, org_id: str, corpus_id: str, embedding_version: str) -> str:
        with self._engine.connect() as conn:
            current = conn.execute(
                sql_text("SELECT index_generation, embedding_config_version FROM knowledge_index_current"
                         " WHERE org_id = :org AND corpus_id = :corpus"),
                {"org": org_id, "corpus": corpus_id},
            ).first()
        if current is None:
            raise IndexNotReady(
                f"Corpus {corpus_id} chưa được ingest; chạy `npm run google:ingest -- --org {org_id} --corpus {corpus_id}`."
            )
        if current.embedding_config_version != embedding_version:
            raise IndexNotReady(f"Cấu hình embedding đã đổi so với index của corpus {corpus_id}; phải ingest lại.")
        return current.index_generation

    def query_lexemes(self, query: str) -> list[str]:
        """Lexeme của câu hỏi theo đúng cách index tài liệu (`simple` + `unaccent`), theo thứ tự xuất hiện."""
        with self._engine.connect() as conn:
            rows = conn.execute(
                sql_text("SELECT lexeme FROM unnest(to_tsvector('simple'::regconfig, cai_search_text(:query)))"
                         " AS t(lexeme, positions, weights) ORDER BY positions[1]"),
                {"query": query},
            ).all()
        return [row.lexeme for row in rows]

    def _vector(self, conn, org_id: str, corpus_id: str, generation: str, vector: list[float], *,
                limit: int, min_similarity: float) -> list[Passage]:
        rows = conn.execute(
            sql_text(
                """
                SELECT chunk_id, content, passage_locator, source_ref_json,
                       1 - (embedding <=> cast(:query_vector as vector)) AS similarity
                FROM knowledge_chunks
                WHERE org_id = :org AND corpus_id = :corpus AND index_generation = :generation
                  AND 1 - (embedding <=> cast(:query_vector as vector)) >= :min_similarity
                ORDER BY embedding <=> cast(:query_vector as vector), chunk_id
                LIMIT :limit
                """
            ),
            {"org": org_id, "corpus": corpus_id, "generation": generation,
             "query_vector": vector_literal(vector), "min_similarity": min_similarity, "limit": limit},
        ).mappings().all()
        return [_passage(row) for row in rows]

    def _keyword(self, conn, org_id: str, corpus_id: str, generation: str, tsquery: str,
                 vector: list[float] | None, *, limit: int) -> list[Passage]:
        similarity = "1 - (embedding <=> cast(:query_vector as vector))" if vector is not None else "NULL"
        rows = conn.execute(
            sql_text(
                f"""
                SELECT chunk_id, content, passage_locator, source_ref_json,
                       {similarity} AS similarity, {_RANK} AS keyword_score
                FROM knowledge_chunks
                WHERE org_id = :org AND corpus_id = :corpus AND index_generation = :generation
                  AND search_vector @@ cast(:tsquery as tsquery)
                ORDER BY keyword_score DESC, chunk_id
                LIMIT :limit
                """
            ),
            {"org": org_id, "corpus": corpus_id, "generation": generation, "tsquery": tsquery, "limit": limit,
             **({"query_vector": vector_literal(vector)} if vector is not None else {})},
        ).mappings().all()
        return [_passage(row) for row in rows]

    def candidates(
        self, org_id: str, corpus_id: str, *, vector: list[float] | None, lexemes: Sequence[str],
        embedding_version: str, limit: int, min_similarity: float,
    ) -> CandidateLists:
        """Danh sách vector (khi có `vector`) và từ khóa (khi có `lexemes`) của generation hiện hành, mỗi danh sách tối
        đa `limit`. Tìm từ khóa lỗi không làm hỏng danh sách vector (lỗi trả trong `keyword_error`)."""
        generation = self.current_generation(org_id, corpus_id, embedding_version)
        dense: list[Passage] = []
        if vector is not None:
            with self._engine.connect() as conn:
                dense = self._vector(conn, org_id, corpus_id, generation, vector, limit=limit,
                                     min_similarity=min_similarity)
        keyword: list[Passage] = []
        error = None
        tsquery = tsquery_literal(lexemes)
        if tsquery is not None:
            try:
                with self._engine.connect() as conn:
                    keyword = self._keyword(conn, org_id, corpus_id, generation, tsquery, vector, limit=limit)
            except Exception as exc:  # noqa: BLE001 — ví dụ DB chưa migrate 0036: vẫn trả danh sách vector
                logger.warning("tìm từ khóa corpus %s lỗi (%s); chỉ dùng vector", corpus_id, type(exc).__name__)
                error = type(exc).__name__
        return CandidateLists(generation, dense, keyword, error)

    def search(
        self, org_id: str, corpus_id: str, vector: list[float], *,
        embedding_version: str, top_k: int, min_similarity: float,
    ) -> SearchResult:
        """Chỉ vector (baseline cũ; dùng để so sánh)."""
        generation = self.current_generation(org_id, corpus_id, embedding_version)
        with self._engine.connect() as conn:
            passages = self._vector(conn, org_id, corpus_id, generation, vector, limit=top_k,
                                    min_similarity=min_similarity)
        return SearchResult(generation, passages)

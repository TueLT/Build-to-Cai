"""Tìm passage trong corpus `indexed` bằng pgvector, theo (org_id, corpus_id) (ADR 010 §1, §7).

Baseline hiện hành là vector cosine có ngưỡng `min_similarity` và `top_k` của corpus (ADR 010 §5:
hybrid/rerank chỉ thêm khi eval cho thấy có lợi). Chỉ đọc generation hiện hành của đúng corpus;
index lệch `embedding_config_version` với cấu hình hiện tại thì từ chối, phải reindex.
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import text as sql_text
from sqlalchemy.engine import Engine

from harness.runtime.types import SourceRef
from knowledge.embedding import vector_literal


class IndexNotReady(RuntimeError):
    pass


@dataclass(frozen=True)
class Passage:
    chunk_id: str
    passage_locator: str
    content: str
    similarity: float
    source_ref: SourceRef


@dataclass(frozen=True)
class SearchResult:
    index_generation: str
    passages: list[Passage]


def _source_ref(raw: Any) -> SourceRef:
    # psycopg trả JSONB về dict; chấp nhận cả string tùy driver.
    if isinstance(raw, (str, bytes, bytearray)):
        return SourceRef.model_validate_json(raw)
    return SourceRef.model_validate(raw)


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

    def search(
        self, org_id: str, corpus_id: str, vector: list[float], *,
        embedding_version: str, top_k: int, min_similarity: float,
    ) -> SearchResult:
        generation = self.current_generation(org_id, corpus_id, embedding_version)
        with self._engine.connect() as conn:
            rows = conn.execute(
                sql_text(
                    """
                    SELECT chunk_id, content, passage_locator, source_ref_json,
                           1 - (embedding <=> cast(:query_vector as vector)) AS similarity
                    FROM knowledge_chunks
                    WHERE org_id = :org AND corpus_id = :corpus AND index_generation = :generation
                      AND 1 - (embedding <=> cast(:query_vector as vector)) >= :min_similarity
                    ORDER BY embedding <=> cast(:query_vector as vector)
                    LIMIT :limit
                    """
                ),
                {"org": org_id, "corpus": corpus_id, "generation": generation,
                 "query_vector": vector_literal(vector), "min_similarity": min_similarity, "limit": top_k},
            ).mappings().all()
        return SearchResult(generation, [
            Passage(chunk_id=row["chunk_id"], passage_locator=row["passage_locator"], content=row["content"],
                    similarity=float(row["similarity"]), source_ref=_source_ref(row["source_ref_json"]))
            for row in rows
        ])

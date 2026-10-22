"""Ingest một corpus `indexed` vào pgvector theo (org_id, corpus_id) (ADR 010 §4, §10).

Chạy thủ công (`npm run google:ingest -- --org <org> --corpus <corpus>`): đọc cấu hình corpus từ DB
(bảng `corpora` của Template version hiện hành) → đọc tài liệu từ nguồn của corpus → chunk theo
heading (tiền tố tiêu đề + đường dẫn heading, locator duy nhất) → embed → ghi generation mới và
đổi con trỏ trong **một transaction**; ingest lỗi thì generation cũ giữ nguyên. Tài liệu bị xóa ở
nguồn biến mất sau lần ingest kế tiếp nhờ đổi generation.
"""

import hashlib
from typing import Any

from sqlalchemy import text as sql_text
from sqlalchemy.engine import Engine

from harness.runtime.metering import metering_scope
from knowledge.chunking import Document, chunk_document
from knowledge.corpora import current_corpus
from knowledge.documents import DriveLoader, corpus_source_ref, load_documents
from knowledge.embedding import Embedder, vector_literal
from template.repository import load_template

EMBED_BATCH = 64


class IngestError(RuntimeError):
    pass


def generation_id(embedding_version: str, org_id: str, corpus_id: str, chunk_hashes: list[str]) -> str:
    content = "\0".join([embedding_version, org_id, corpus_id, *chunk_hashes])
    return "g" + hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]


def chunk_id_for(document: Document, locator: str) -> str:
    return f"{document.document_id}#{locator}"


def passage_locator(document: Document, locator: str) -> str:
    return f"{document.title} > {locator}"


def ingest_documents(
    engine: Engine,
    *,
    org_id: str,
    corpus_id: str,
    connector: str,
    documents: list[Document],
    embedder: Embedder,
) -> dict[str, Any]:
    if not documents:
        raise IngestError(f"Corpus {corpus_id} không có tài liệu nào để ingest")
    ids = [document.document_id for document in documents]
    if len(ids) != len(set(ids)):
        raise IngestError(f"Corpus {corpus_id} có document_id trùng")
    rows: list[dict[str, Any]] = []
    for document in documents:
        for chunk in chunk_document(document):
            rows.append({
                "document": document,
                "chunk_id": chunk_id_for(document, chunk.locator),
                "passage_locator": passage_locator(document, chunk.locator),
                "content": chunk.text,
                "content_hash": hashlib.sha256(chunk.text.encode("utf-8")).hexdigest(),
            })
    if not rows:
        raise IngestError(f"Corpus {corpus_id} rỗng sau khi chunk")
    chunk_ids = [row["chunk_id"] for row in rows]
    if len(chunk_ids) != len(set(chunk_ids)):
        raise IngestError(f"chunk_id trùng trong corpus {corpus_id} (locator không duy nhất)")

    vectors: list[list[float]] = []
    # Spec 122 §1: chi phí embedding của ingest tính cho org của corpus.
    with metering_scope(org_id=org_id, purpose="embedding"):
        for start in range(0, len(rows), EMBED_BATCH):
            vectors += embedder.embed([row["content"] for row in rows[start:start + EMBED_BATCH]])
    version = embedder.config.version
    generation = generation_id(version, org_id, corpus_id, [row["content_hash"] for row in rows])
    source_ref_json = corpus_source_ref(corpus_id, connector, documents).model_dump_json()

    with engine.begin() as conn:
        conn.execute(sql_text("DELETE FROM knowledge_chunks WHERE org_id = :org AND corpus_id = :corpus"),
                     {"org": org_id, "corpus": corpus_id})
        conn.execute(
            sql_text(
                """
                INSERT INTO knowledge_chunks (
                    org_id, corpus_id, chunk_id, document_id, source_version, passage_locator,
                    content, content_hash, source_ref_json, embedding,
                    embedding_config_version, index_generation, ingested_at
                ) VALUES (
                    :org, :corpus, :chunk_id, :document_id, :source_version, :passage_locator,
                    :content, :content_hash, cast(:source_ref_json as jsonb), cast(:embedding as vector),
                    :embed_version, :generation, now()
                )
                """
            ),
            [
                {
                    "org": org_id, "corpus": corpus_id, "chunk_id": row["chunk_id"],
                    "document_id": row["document"].document_id,
                    "source_version": row["document"].version,
                    "passage_locator": row["passage_locator"],
                    "content": row["content"], "content_hash": row["content_hash"],
                    "source_ref_json": source_ref_json,
                    "embedding": vector_literal(vector), "embed_version": version, "generation": generation,
                }
                for row, vector in zip(rows, vectors)
            ],
        )
        conn.execute(
            sql_text(
                """
                INSERT INTO knowledge_index_current (
                    org_id, corpus_id, index_generation, embedding_config_version, dimension, updated_at
                ) VALUES (:org, :corpus, :generation, :embed_version, :dimension, now())
                ON CONFLICT (org_id, corpus_id) DO UPDATE SET
                    index_generation = EXCLUDED.index_generation,
                    embedding_config_version = EXCLUDED.embedding_config_version,
                    dimension = EXCLUDED.dimension,
                    updated_at = now()
                """
            ),
            {"org": org_id, "corpus": corpus_id, "generation": generation, "embed_version": version,
             "dimension": embedder.config.dimension},
        )
    return {
        "org_id": org_id,
        "corpus_id": corpus_id,
        "documents": len(documents),
        "chunks": len(rows),
        "index_generation": generation,
        "embedding_config_version": version,
    }


def ingest_corpus(
    engine: Engine,
    *,
    org_id: str,
    corpus_id: str,
    embedder: Embedder,
    drive_loader: DriveLoader | None = None,
) -> dict[str, Any]:
    """Ingest corpus theo cấu hình trong DB (Template version hiện hành của org)."""
    with engine.connect() as conn:
        config = current_corpus(conn, org_id, corpus_id)
        template = load_template(conn, org_id, config.template_version)
    if config.strategy != "indexed":
        raise IngestError(f"Corpus {corpus_id} dùng chiến lược {config.strategy}; chỉ ingest corpus indexed")
    if config.source.get("connector") == "workspace_drive":
        # Spec 032: nguồn Drive qua kết nối của org → ingest snapshot hiện hành (làm mới corpus để nạp bản mới).
        from knowledge.drive_corpus import CorpusSnapshotStore, pinned_documents

        corpus = next(item for item in template.corpora if item.corpus_id == corpus_id)
        documents = pinned_documents(CorpusSnapshotStore(engine), template, corpus, None)
    else:
        documents = load_documents(config.source, template.files, drive_loader=drive_loader)
    summary = ingest_documents(engine, org_id=org_id, corpus_id=corpus_id, connector=config.source["connector"],
                               documents=documents, embedder=embedder)
    return summary | {"template_version": config.template_version}

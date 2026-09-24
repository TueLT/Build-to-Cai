"""Registry corpus + ingest pgvector theo (org_id, corpus_id) trên PostgreSQL thật (Spec 009 §7, migration 0014).

Embedder giả tất định (không gọi OpenAI); tài liệu là file tổng hợp của Template `_sample_b`.
"""

import pytest
from sqlalchemy import func, select

from knowledge.corpora import CorpusNotFound, current_corpus
from knowledge.indexed import IndexNotReady, PgCorpusIndex
from knowledge.ingest import IngestError, ingest_corpus
from persistence.schema import corpora, knowledge_chunks, knowledge_index_current, template_current
from test_routine_followup_runner import FakeEmbedder, seed  # pytest thêm integration directory vào import path

ORG_B, HANDBOOK, GLOSSARY = "org-sample-b", "service-handbook", "service-glossary"


def test_seed_populates_corpus_registry_per_template_version(engine):
    seed(engine, "_sample_b")
    with engine.connect() as conn:
        version = conn.execute(select(template_current.c.version).where(template_current.c.org_id == ORG_B)).scalar_one()
        rows = conn.execute(select(corpora).where(corpora.c.org_id == ORG_B, corpora.c.template_version == version)
                            .order_by(corpora.c.corpus_id)).mappings().all()
        config = current_corpus(conn, ORG_B, HANDBOOK)
    assert [(r["corpus_id"], r["strategy"], r["top_k"], r["max_tokens"]) for r in rows] == [
        (GLOSSARY, "full_context", None, 2000), (HANDBOOK, "indexed", 5, None)]
    assert config.template_version == version and config.min_similarity == pytest.approx(0.3)
    assert config.source == {"connector": "fixture_file", "params": {"path": "fixtures/service-handbook.md"}}
    with engine.connect() as conn, pytest.raises(CorpusNotFound):
        current_corpus(conn, ORG_B, "khong-co")


def test_ingest_is_org_corpus_scoped_idempotent_and_refuses_full_context(engine):
    seed(engine, "_sample_b")
    embedder = FakeEmbedder()
    first = ingest_corpus(engine, org_id=ORG_B, corpus_id=HANDBOOK, embedder=embedder)
    again = ingest_corpus(engine, org_id=ORG_B, corpus_id=HANDBOOK, embedder=embedder)
    assert first["index_generation"] == again["index_generation"] and first["chunks"] == again["chunks"] >= 5
    with engine.connect() as conn:
        chunks = conn.execute(select(knowledge_chunks.c.chunk_id, knowledge_chunks.c.content).where(
            knowledge_chunks.c.org_id == ORG_B, knowledge_chunks.c.corpus_id == HANDBOOK)).all()
        pointer = conn.execute(select(knowledge_index_current).where(
            knowledge_index_current.c.org_id == ORG_B, knowledge_index_current.c.corpus_id == HANDBOOK)).mappings().one()
        total = conn.execute(select(func.count()).select_from(knowledge_chunks).where(
            knowledge_chunks.c.corpus_id == HANDBOOK)).scalar_one()
    assert len(chunks) == first["chunks"] == total  # ingest lại thay generation, không nhân đôi
    assert len({row.chunk_id for row in chunks}) == len(chunks)
    # Tiền tố tiêu đề + đường dẫn heading trước nội dung đem embed.
    assert any(row.content.startswith("Sổ tay xử lý sự cố thiết bị (tổng hợp)\n1. Máy in mạng") for row in chunks)
    assert pointer["index_generation"] == first["index_generation"] and pointer["embedding_config_version"] == "test-bow-1"

    with pytest.raises(IngestError):
        ingest_corpus(engine, org_id=ORG_B, corpus_id=GLOSSARY, embedder=embedder)
    with pytest.raises(CorpusNotFound):
        ingest_corpus(engine, org_id="org-sample", corpus_id=HANDBOOK, embedder=embedder)

    # Index theo (org, corpus): org khác cùng corpus_id không đọc được chunk của org này.
    index = PgCorpusIndex(engine)
    vector = embedder.embed(["máy in mạng mất kết nối"])[0]
    found = index.search(ORG_B, HANDBOOK, vector, embedding_version="test-bow-1", top_k=2, min_similarity=0.3)
    assert found.passages and found.passages[0].passage_locator.endswith("1. Máy in mạng mất kết nối lặp lại")
    assert all(p.source_ref.source_id == HANDBOOK for p in found.passages)
    with pytest.raises(IndexNotReady):
        index.search("org-sample", HANDBOOK, vector, embedding_version="test-bow-1", top_k=2, min_similarity=0.0)
    with pytest.raises(IndexNotReady):
        index.search(ORG_B, HANDBOOK, vector, embedding_version="embedding-khac", top_k=2, min_similarity=0.0)

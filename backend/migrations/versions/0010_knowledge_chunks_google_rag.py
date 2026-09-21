"""Bảng chunk KB thật từ Google Drive (ADR 008 giai đoạn 1, Spec 006 §2/§4).

`knowledge_chunks` giữ chunk + vector pgvector (dimension 1536 pin theo đề xuất T06 —
đổi model/dimension phải reindex và sửa migration này kèm). `knowledge_index_current`
ghi generation hiện hành theo corpus; ingestion thay generation trọn vẹn trong một
transaction nên ingest lỗi không thay dữ liệu đang phục vụ retrieval.
"""
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE knowledge_chunks (
            chunk_id TEXT PRIMARY KEY,
            corpus_ref TEXT NOT NULL,
            document_id TEXT NOT NULL,
            source_version TEXT NOT NULL,
            passage_locator TEXT NOT NULL,
            content TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            source_ref_json JSONB NOT NULL,
            access_ref TEXT NOT NULL,
            embedding vector(1536) NOT NULL,
            embedding_config_version TEXT NOT NULL,
            index_generation TEXT NOT NULL,
            ingested_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_knowledge_chunks_corpus_generation"
        " ON knowledge_chunks (corpus_ref, index_generation)"
    )
    op.execute(
        """
        CREATE TABLE knowledge_index_current (
            corpus_ref TEXT PRIMARY KEY,
            index_generation TEXT NOT NULL,
            embedding_config_version TEXT NOT NULL,
            dimension INTEGER NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )


def downgrade():
    op.execute("DROP TABLE knowledge_index_current")
    op.execute("DROP TABLE knowledge_chunks")

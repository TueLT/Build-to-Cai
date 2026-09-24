"""Knowledge theo corpus của Template (Spec 009 §7, §9; ADR 010 §7).

- `corpora`: registry corpus theo org + Template version (nguồn, chiến lược, mô tả, cap, top_k,
  min_similarity); seed/config editor ghi cùng version Template.
- `knowledge_chunks`, `knowledge_index_current` dựng lại theo `(org_id, corpus_id)` thay cho
  `corpus_ref` toàn cục. Chunk hiện có là dữ liệu tổng hợp nên bị xóa, không backfill: chạy lại
  `npm run google:ingest -- --org <org> --corpus <corpus>` sau migration.

Giữ `vector(1536)` (pin của platform). SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE corpora (
            org_id TEXT NOT NULL,
            template_version INTEGER NOT NULL,
            corpus_id TEXT NOT NULL,
            source JSONB NOT NULL,
            strategy TEXT NOT NULL,
            description TEXT NOT NULL,
            max_tokens INTEGER,
            top_k INTEGER,
            min_similarity DOUBLE PRECISION,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT pk_corpora PRIMARY KEY (org_id, template_version, corpus_id),
            CONSTRAINT ck_corpora_strategy CHECK (strategy IN ('full_context', 'indexed')),
            CONSTRAINT fk_corpora_org_id_template_version_template_versions
                FOREIGN KEY (org_id, template_version) REFERENCES template_versions (org_id, version)
        )
        """
    )
    op.execute("DROP TABLE knowledge_index_current")
    op.execute("DROP TABLE knowledge_chunks")
    op.execute(
        """
        CREATE TABLE knowledge_chunks (
            org_id TEXT NOT NULL,
            corpus_id TEXT NOT NULL,
            chunk_id TEXT NOT NULL,
            document_id TEXT NOT NULL,
            source_version TEXT NOT NULL,
            passage_locator TEXT NOT NULL,
            content TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            source_ref_json JSONB NOT NULL,
            embedding vector(1536) NOT NULL,
            embedding_config_version TEXT NOT NULL,
            index_generation TEXT NOT NULL,
            ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT pk_knowledge_chunks PRIMARY KEY (org_id, corpus_id, chunk_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_knowledge_chunks_org_id_corpus_id_index_generation"
        " ON knowledge_chunks (org_id, corpus_id, index_generation)"
    )
    op.execute(
        """
        CREATE TABLE knowledge_index_current (
            org_id TEXT NOT NULL,
            corpus_id TEXT NOT NULL,
            index_generation TEXT NOT NULL,
            embedding_config_version TEXT NOT NULL,
            dimension INTEGER NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT pk_knowledge_index_current PRIMARY KEY (org_id, corpus_id)
        )
        """
    )


def downgrade():
    # Không khôi phục chunk: dữ liệu tổng hợp, ingest lại theo corpus_ref cũ nếu cần.
    op.execute("DROP TABLE knowledge_index_current")
    op.execute("DROP TABLE knowledge_chunks")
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
    op.execute("DROP TABLE corpora")

"""Tìm theo từ khóa cho corpus `indexed` (ADR 010, sửa đổi 01/10/2026: hybrid vector + full-text + RRF + rerank).

- Extension `unaccent` + hàm `cai_search_text(text)` IMMUTABLE (bọc `unaccent` vốn chỉ STABLE) để dùng trong cột
  generated: câu hỏi gõ không dấu khớp tài liệu có dấu (`khoa phap ly` ↔ `khóa pháp lý`, `đ` → `d`).
- `knowledge_chunks.search_vector`: tsvector cấu hình `simple` (không stemming, không stopword — hợp tiếng Việt và mã như
  `MP007`, `ST05`; `KHOA_PHAP_LY` tách thành `khoa`/`phap`/`ly` như câu hỏi), trọng số A cho `passage_locator` (tiêu đề +
  đường dẫn heading), B cho `content`. Cột GENERATED ... STORED nên chunk cũ được tính ngay khi migrate (không cần
  ingest lại) và ingest không phải đổi.
- GIN index trên `search_vector`.

Số 0035: nối sau 0034 theo thứ tự merge; ghi chú cũ "0035 dành cho Spec 043" của 0034 không còn giữ được (Spec 043 dùng
số kế tiếp). SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS unaccent")
    op.execute(
        """
        CREATE OR REPLACE FUNCTION cai_search_text(input TEXT) RETURNS TEXT
        LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
        AS $$ SELECT public.unaccent('public.unaccent'::regdictionary, input) $$
        """
    )
    op.execute(
        """
        ALTER TABLE knowledge_chunks ADD COLUMN search_vector TSVECTOR GENERATED ALWAYS AS (
            setweight(to_tsvector('simple'::regconfig, cai_search_text(passage_locator)), 'A')
            || setweight(to_tsvector('simple'::regconfig, cai_search_text(content)), 'B')
        ) STORED
        """
    )
    op.execute("CREATE INDEX ix_knowledge_chunks_search_vector ON knowledge_chunks USING gin (search_vector)")


def downgrade():
    op.execute("DROP INDEX ix_knowledge_chunks_search_vector")
    op.execute("ALTER TABLE knowledge_chunks DROP COLUMN search_vector")
    op.execute("DROP FUNCTION cai_search_text(TEXT)")
    op.execute("DROP EXTENSION IF EXISTS unaccent")

"""Byte của file rời PostgreSQL sang kho blob (Spec 064).

- `run_files.content` và `conversation_files.content` (đã nullable) chỉ còn cho dòng cũ: ghi mới để NULL, byte nằm trong
  kho blob theo (org, digest). Bỏ `ck_run_files_content_or_reused` (migration 0042): dòng mới không có `content` cũng
  không phải dòng `reused`.
- Khóa blob là cột digest sẵn có (`run_files.digest`, `conversation_files.sha256`, sha256 hex). Index (org, digest) cho
  GC blob mồ côi và `npm run storage:migrate-blobs`.
- Không chuyển dữ liệu trong upgrade: byte cũ chuyển bằng `npm run storage:migrate-blobs` (idempotent); trước khi chạy,
  dòng cũ vẫn đọc từ `content`.

Downgrade chép byte từ kho blob (`CAI_DATA_DIR` hiện hành) trở lại `content` cho mọi dòng không có `content` (trừ dòng
`reused` của `run_files`), rồi dựng lại check constraint — code trước Spec 064 chỉ đọc `content`. Thiếu blob của một dòng
→ dừng với lỗi (không hạ schema khi dữ liệu không về được). Kho blob không bị xóa.

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op
from sqlalchemy import text

revision = "0059"
down_revision = "0058"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE run_files DROP CONSTRAINT ck_run_files_content_or_reused")
    op.execute("CREATE INDEX ix_run_files_org_id_digest ON run_files (org_id, digest)")
    op.execute("CREATE INDEX ix_conversation_files_org_id_sha256 ON conversation_files (org_id, sha256)")


def _restore(conn, store, table: str, digest: str, extra: str = "") -> None:
    rows = conn.execute(text(f"SELECT file_id, org_id, {digest} AS digest FROM {table} "
                             f"WHERE content IS NULL {extra}")).all()
    for row in rows:
        try:
            content = store.get(row.org_id, row.digest)
        except LookupError:
            raise RuntimeError(f"thiếu blob của {table} {row.file_id} trong CAI_DATA_DIR; không hạ được 0059") from None
        conn.execute(text(f"UPDATE {table} SET content = :content WHERE file_id = :file_id"),
                     {"content": content, "file_id": row.file_id})


def downgrade():
    from persistence.blobs import default_blob_store

    conn = op.get_bind()
    store = default_blob_store()
    _restore(conn, store, "run_files", "digest", "AND reused_from IS NULL")
    _restore(conn, store, "conversation_files", "sha256")
    op.execute("DROP INDEX ix_conversation_files_org_id_sha256")
    op.execute("DROP INDEX ix_run_files_org_id_digest")
    op.execute("ALTER TABLE run_files ADD CONSTRAINT ck_run_files_content_or_reused "
               "CHECK (content IS NOT NULL OR reused_from IS NOT NULL)")

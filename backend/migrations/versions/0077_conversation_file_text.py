"""Chữ đã rút của tài liệu PDF/DOCX tải lên hội thoại (Spec 169): `conversation_files.text_sha256`, `text_meta`.

`text_sha256` là digest blob (kho blob, Spec 064) chứa chữ UTF-8 rút từ file gốc; NULL khi file không phải tài liệu hoặc
tài liệu không có lớp chữ (bản scan). `text_meta` = {format, pages, chars, truncated}. Chỉ thêm cột nullable, không
backfill (trước migration này PDF/DOCX bị từ chối). Bảng đã có RLS theo org. SQL tường minh, không import
`persistence.schema`.
"""
from alembic import op

revision = "0077"
down_revision = "0076"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE conversation_files ADD COLUMN text_sha256 TEXT")
    op.execute("ALTER TABLE conversation_files ADD COLUMN text_meta JSONB")
    op.execute("ALTER TABLE conversation_files ADD CONSTRAINT ck_conversation_files_text_sha256 "
               "CHECK (text_sha256 IS NULL OR text_sha256 ~ '^[0-9a-f]{64}$')")


def downgrade():
    op.execute("ALTER TABLE conversation_files DROP CONSTRAINT ck_conversation_files_text_sha256")
    op.execute("ALTER TABLE conversation_files DROP COLUMN text_meta")
    op.execute("ALTER TABLE conversation_files DROP COLUMN text_sha256")

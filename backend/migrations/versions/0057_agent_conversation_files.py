"""File agent lưu vào hội thoại (Spec 031 §1, quyết định Project Lead 08/10/2026 — Q9, Q16–Q19).

- `conversation_files.origin`: `user` (người tải lên, Spec 026) | `agent` (agent chủ động lưu bằng `conversation_files`
  op `write`/`keep`). Dòng cũ: `user`.
- `agent_id`, `source_run_id`: agent đã lưu và run (yêu cầu) tạo ra file; NULL với file người tải lên.
- `sources`: source_id các nguồn run tạo ra file đã dùng lúc lưu (đã trải phẳng nguồn của file agent khác) — ghi gốc.
  Ai dùng được file do membership hội thoại và câu trả lời đã chia sẻ quyết định (Q20), không theo cột này.
- `kind` thêm `file`: file agent lưu không thuộc loại tải lên được (ví dụ `.docx` do code sinh ra).

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0057"
down_revision = "0056"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE conversation_files ADD COLUMN origin TEXT DEFAULT 'user' NOT NULL")
    op.execute("ALTER TABLE conversation_files ADD COLUMN agent_id TEXT")
    op.execute("ALTER TABLE conversation_files ADD COLUMN source_run_id TEXT")
    op.execute("ALTER TABLE conversation_files ADD COLUMN sources JSONB DEFAULT '[]'::jsonb NOT NULL")
    op.execute("ALTER TABLE conversation_files ADD CONSTRAINT ck_conversation_files_origin "
               "CHECK (origin IN ('user', 'agent'))")
    op.execute("ALTER TABLE conversation_files DROP CONSTRAINT ck_conversation_files_kind")
    op.execute("ALTER TABLE conversation_files ADD CONSTRAINT ck_conversation_files_kind "
               "CHECK (kind IN ('table', 'text', 'image', 'file'))")


def downgrade():
    op.execute("DELETE FROM conversation_files WHERE origin = 'agent'")
    op.execute("ALTER TABLE conversation_files DROP CONSTRAINT ck_conversation_files_kind")
    op.execute("ALTER TABLE conversation_files ADD CONSTRAINT ck_conversation_files_kind "
               "CHECK (kind IN ('table', 'text', 'image'))")
    op.execute("ALTER TABLE conversation_files DROP CONSTRAINT ck_conversation_files_origin")
    op.execute("ALTER TABLE conversation_files DROP COLUMN sources")
    op.execute("ALTER TABLE conversation_files DROP COLUMN source_run_id")
    op.execute("ALTER TABLE conversation_files DROP COLUMN agent_id")
    op.execute("ALTER TABLE conversation_files DROP COLUMN origin")

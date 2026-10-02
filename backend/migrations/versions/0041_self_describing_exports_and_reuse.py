"""Export tự mô tả và tái dùng kết quả tool đọc trong một request (Spec 052 B1, B2).

- `run_files`: `args` (args đã chuẩn hóa của lời gọi sinh ra file), `meta` (structuredContent đã cắt), `reused_from`
  (file gốc của dòng `reused`); `content` được NULL chỉ với dòng `reused`; `origin` thêm `meta` (`<tên>.meta.json`) và
  `reused`. Dòng cũ giữ NULL ở cột mới (không backfill).
- `tool_call_memos`: kết quả tool đọc tái dùng được trong một cây run của một org (khóa digest, `data_version` connector
  khai, `result` gốc, `file_id` gốc); dọn khi cây run kết thúc.

Đánh số 0041, `down_revision` 0039 (0040 dành cho nhánh khác); khi gộp, nối `down_revision` sau migration thực sự đứng
trước. SQL tường minh, không import `persistence.schema`. Downgrade xóa dòng `meta`/`reused` (chỉ có từ spec này).
"""
from alembic import op

revision = "0041"
down_revision = "0039"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE run_files ADD COLUMN args JSONB")
    op.execute("ALTER TABLE run_files ADD COLUMN meta JSONB")
    op.execute("ALTER TABLE run_files ADD COLUMN reused_from TEXT")
    op.execute("ALTER TABLE run_files ALTER COLUMN content DROP NOT NULL")
    op.execute("ALTER TABLE run_files DROP CONSTRAINT ck_run_files_origin")
    op.execute("ALTER TABLE run_files ADD CONSTRAINT ck_run_files_origin "
               "CHECK (origin IN ('tool_call', 'sandbox', 'attachment', 'meta', 'reused'))")
    op.execute("ALTER TABLE run_files ADD CONSTRAINT ck_run_files_content_or_reused "
               "CHECK (content IS NOT NULL OR reused_from IS NOT NULL)")
    op.execute(
        """
        CREATE TABLE tool_call_memos (
            org_id TEXT NOT NULL,
            root_run_id TEXT NOT NULL,
            memo_key TEXT NOT NULL,
            tool_id TEXT NOT NULL,
            call_id TEXT NOT NULL,
            data_version TEXT NOT NULL,
            result JSONB NOT NULL,
            file_id TEXT,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_tool_call_memos PRIMARY KEY (org_id, root_run_id, memo_key),
            CONSTRAINT fk_tool_call_memos_org_id_root_run_id_runs FOREIGN KEY (org_id, root_run_id)
                REFERENCES runs (org_id, run_id)
        )
        """
    )


def downgrade():
    op.execute("DROP TABLE tool_call_memos")
    op.execute("DELETE FROM run_files WHERE origin IN ('meta', 'reused')")
    op.execute("ALTER TABLE run_files DROP CONSTRAINT ck_run_files_content_or_reused")
    op.execute("ALTER TABLE run_files DROP CONSTRAINT ck_run_files_origin")
    op.execute("ALTER TABLE run_files ADD CONSTRAINT ck_run_files_origin "
               "CHECK (origin IN ('tool_call', 'sandbox', 'attachment'))")
    op.execute("ALTER TABLE run_files ALTER COLUMN content SET NOT NULL")
    op.execute("ALTER TABLE run_files DROP COLUMN reused_from")
    op.execute("ALTER TABLE run_files DROP COLUMN meta")
    op.execute("ALTER TABLE run_files DROP COLUMN args")

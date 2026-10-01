"""Corpus nguồn Drive qua kết nối Google của org + bản xem trước tool ghi (Spec 032 §1, §3).

- `corpus_snapshots`: nội dung corpus `workspace_drive` đã nạp (tài liệu + nguồn `gdrive:<file_id>@<modified_time>`),
  bất biến, theo (org_id, corpus_id, snapshot_id). Run ghim `snapshot_id` trong snapshot cấu hình (migration 0007) nên
  làm mới không đổi nội dung của run cũ.
- `corpus_states`: trạng thái nạp theo (org_id, corpus_id): `pending` (chưa có snapshot dùng được: org chưa kết nối
  Google, thiếu biến thư mục, thư mục trống…) hoặc `ready` (con trỏ `snapshot_id` hiện hành); lỗi lần làm mới gần nhất.
- `proposals.preview`: bản xem trước (dry-run) của effect `kind: tool` do server trả lúc đề xuất; ngoài digest (như
  `recipient_candidates`), chỉ để hiển thị trên thẻ duyệt.

Không backfill. SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE corpus_snapshots (
            org_id TEXT NOT NULL,
            corpus_id TEXT NOT NULL,
            snapshot_id TEXT NOT NULL,
            source JSONB NOT NULL,
            content_hash TEXT NOT NULL,
            documents JSONB NOT NULL,
            skipped JSONB NOT NULL DEFAULT '[]'::jsonb,
            created_by TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT pk_corpus_snapshots PRIMARY KEY (org_id, corpus_id, snapshot_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE corpus_states (
            org_id TEXT NOT NULL,
            corpus_id TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            snapshot_id TEXT,
            last_error_code TEXT,
            last_error_message TEXT,
            last_attempt_at TIMESTAMPTZ,
            refreshed_at TIMESTAMPTZ,
            version INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT pk_corpus_states PRIMARY KEY (org_id, corpus_id),
            CONSTRAINT ck_corpus_states_status CHECK (status IN ('pending', 'ready')),
            CONSTRAINT ck_corpus_states_snapshot CHECK ((status = 'ready') = (snapshot_id IS NOT NULL)),
            CONSTRAINT fk_corpus_states_org_id_corpus_id_snapshot_id_corpus_snapshots
                FOREIGN KEY (org_id, corpus_id, snapshot_id)
                REFERENCES corpus_snapshots (org_id, corpus_id, snapshot_id)
        )
        """
    )
    op.execute("ALTER TABLE proposals ADD COLUMN preview JSONB")


def downgrade():
    op.execute("ALTER TABLE proposals DROP COLUMN preview")
    op.execute("DROP TABLE corpus_states")
    op.execute("DROP TABLE corpus_snapshots")

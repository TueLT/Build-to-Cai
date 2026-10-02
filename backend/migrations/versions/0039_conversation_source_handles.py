"""Handle nguồn ngắn theo hội thoại (Spec 050): bảng `conversation_source_handles`.

Model chỉ thấy handle `S<n>` thay cho `SourceRef` đủ; bảng giữ `(source_id, source_version)` → `handle_no` của hội thoại
(một dãy cho run gốc, run con song song và request sau), gán theo lô trước mỗi lượt model (khóa dòng `conversations`).
Chỉ nối thêm, không route API. `messages.source_refs`/`runs.output` không đổi (vẫn `SourceRef` đủ).

Đánh số 0039 nối sau 0038 (0040 dành cho nhánh khác); khi gộp, nối `down_revision` sau migration thực sự đứng trước.
SQL tường minh, không import `persistence.schema`. Tên ràng buộc đặt tường minh (tên sinh tự động quá 63 ký tự).
"""
from alembic import op

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE conversation_source_handles (
            org_id TEXT NOT NULL,
            conversation_id TEXT NOT NULL,
            handle_no INTEGER NOT NULL,
            source_id TEXT NOT NULL,
            source_version TEXT NOT NULL,
            source_ref JSONB NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_conversation_source_handles PRIMARY KEY (org_id, conversation_id, handle_no),
            CONSTRAINT uq_conversation_source_handles_source
                UNIQUE (org_id, conversation_id, source_id, source_version),
            CONSTRAINT ck_conversation_source_handles_handle_no_positive CHECK (handle_no >= 1),
            CONSTRAINT fk_conversation_source_handles_conversation FOREIGN KEY (org_id, conversation_id)
                REFERENCES conversations (org_id, conversation_id)
        )
        """
    )


def downgrade():
    op.execute("DROP TABLE conversation_source_handles")

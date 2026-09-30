"""Thiết lập model của org (Spec 027): bảng `org_model_settings`.

Mỗi lần lưu là một revision mới (append-only, dòng revision lớn nhất là hiện hành): trần token đầu ra của một lượt model
(`max_output_tokens`), model áp cho mọi agent (`model_ref`), budget lượt model của một run và của cả cây run
(`max_model_steps`, `tree_max_model_steps`) và chế độ tóm tắt suy nghĩ (`reasoning_summary`). NULL = không ghi đè (dùng
env hoặc model riêng của agent). Run mới pin giá trị hiệu lực vào snapshot; run đang chạy không đổi. `(org_id, actor_id, idempotency_key)`
duy nhất để replay mutation.

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE org_model_settings (
            org_id TEXT NOT NULL,
            revision INTEGER NOT NULL,
            max_output_tokens INTEGER,
            model_ref TEXT,
            max_model_steps INTEGER,
            tree_max_model_steps INTEGER,
            reasoning_summary TEXT,
            actor_id TEXT NOT NULL,
            idempotency_key TEXT NOT NULL,
            request_digest TEXT NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_org_model_settings PRIMARY KEY (org_id, revision),
            CONSTRAINT uq_org_model_settings_org_id_actor_id_idempotency_key UNIQUE (org_id, actor_id, idempotency_key),
            CONSTRAINT ck_org_model_settings_revision_positive CHECK (revision >= 1),
            CONSTRAINT ck_org_model_settings_max_output_tokens_positive
                CHECK (max_output_tokens IS NULL OR max_output_tokens > 0),
            CONSTRAINT ck_org_model_settings_max_model_steps_positive CHECK (max_model_steps IS NULL OR max_model_steps > 0),
            CONSTRAINT ck_org_model_settings_tree_max_model_steps_positive
                CHECK (tree_max_model_steps IS NULL OR tree_max_model_steps > 0),
            CONSTRAINT ck_org_model_settings_reasoning_summary
                CHECK (reasoning_summary IS NULL OR reasoning_summary IN ('off', 'auto', 'detailed'))
        )
        """
    )


def downgrade():
    op.execute("DROP TABLE org_model_settings")

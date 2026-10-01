"""Ngân sách token/thời gian và usage theo run (Spec 036).

- `run_tree_budgets`: thêm token vào/ra của cả cây và thời gian chạy (`active_ms` đã đóng, `active_since` +
  `active_count` cho khoảng đang mở). Thời gian chạy là hợp các khoảng worker chạy graph của một run trong cây; lúc chờ
  người hay nằm trong hàng chờ không tính.
- `run_usage`: mỗi run một dòng — lượt model, token vào/ra, thời gian chạy; nguồn của `npm run usage:report`.
- `org_model_settings`: budget token một run / cả cây và thời gian chạy của cây mà org hạ dưới env (NULL = env).

Cây/run tạo trước migration có giá trị 0 (không có số liệu), không backfill. SQL tường minh, không import
`persistence.schema`.
"""
from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        ALTER TABLE run_tree_budgets
            ADD COLUMN input_tokens BIGINT DEFAULT 0 NOT NULL,
            ADD COLUMN output_tokens BIGINT DEFAULT 0 NOT NULL,
            ADD COLUMN active_ms BIGINT DEFAULT 0 NOT NULL,
            ADD COLUMN active_since TIMESTAMP WITH TIME ZONE,
            ADD COLUMN active_count INTEGER DEFAULT 0 NOT NULL
        """
    )
    op.execute(
        """
        CREATE TABLE run_usage (
            run_id TEXT NOT NULL,
            org_id TEXT NOT NULL,
            root_run_id TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            model_steps INTEGER DEFAULT 0 NOT NULL,
            input_tokens BIGINT DEFAULT 0 NOT NULL,
            output_tokens BIGINT DEFAULT 0 NOT NULL,
            active_ms BIGINT DEFAULT 0 NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_run_usage PRIMARY KEY (run_id),
            CONSTRAINT fk_run_usage_org_id_run_id_runs FOREIGN KEY (org_id, run_id) REFERENCES runs (org_id, run_id),
            CONSTRAINT fk_run_usage_org_id_root_run_id_runs FOREIGN KEY (org_id, root_run_id)
                REFERENCES runs (org_id, run_id)
        )
        """
    )
    op.execute("CREATE INDEX ix_run_usage_org_id_root_run_id ON run_usage (org_id, root_run_id)")
    op.execute(
        """
        ALTER TABLE org_model_settings
            ADD COLUMN max_tokens INTEGER,
            ADD COLUMN tree_max_tokens INTEGER,
            ADD COLUMN tree_max_seconds INTEGER,
            ADD CONSTRAINT ck_org_model_settings_max_tokens_positive CHECK (max_tokens IS NULL OR max_tokens > 0),
            ADD CONSTRAINT ck_org_model_settings_tree_max_tokens_positive
                CHECK (tree_max_tokens IS NULL OR tree_max_tokens > 0),
            ADD CONSTRAINT ck_org_model_settings_tree_max_seconds_positive
                CHECK (tree_max_seconds IS NULL OR tree_max_seconds > 0)
        """
    )


def downgrade():
    op.execute(
        """
        ALTER TABLE org_model_settings
            DROP CONSTRAINT ck_org_model_settings_tree_max_seconds_positive,
            DROP CONSTRAINT ck_org_model_settings_tree_max_tokens_positive,
            DROP CONSTRAINT ck_org_model_settings_max_tokens_positive,
            DROP COLUMN tree_max_seconds,
            DROP COLUMN tree_max_tokens,
            DROP COLUMN max_tokens
        """
    )
    op.execute("DROP TABLE run_usage")
    op.execute(
        """
        ALTER TABLE run_tree_budgets
            DROP COLUMN active_count,
            DROP COLUMN active_since,
            DROP COLUMN active_ms,
            DROP COLUMN output_tokens,
            DROP COLUMN input_tokens
        """
    )

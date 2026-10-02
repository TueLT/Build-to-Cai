"""Kế hoạch của run — plan & execute (Spec 042).

- `run_plans`: một dòng theo run lập kế hoạch; `plan` = PlanState của graph (bản đã duyệt, bản đang chờ duyệt, lần giao
  việc của từng bước). Orchestrator ghi đè sau mỗi lượt graph (nguồn sự thật là checkpoint); trạng thái từng bước suy
  ra lúc đọc. Lịch sử các bản đề xuất nằm ở `proposals` (`<run>:plan`, mỗi bản một revision) + `decisions`.
- `decisions.payload`: nội dung người duyệt gửi kèm quyết định — bản kế hoạch đã sửa khi duyệt `plan.approval`; NULL với
  mọi quyết định khác (dòng cũ giữ NULL, không backfill).

Đánh số 0035, nối sau 0034 (tool_call_subject, Spec 032) khi gộp main. SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE run_plans (
            run_id TEXT NOT NULL,
            org_id TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            status TEXT NOT NULL,
            plan JSONB NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_run_plans PRIMARY KEY (run_id),
            CONSTRAINT ck_run_plans_status CHECK (status IN ('proposed', 'revising', 'approved', 'rejected', 'not_approved')),
            CONSTRAINT fk_run_plans_org_id_run_id_runs FOREIGN KEY (org_id, run_id) REFERENCES runs (org_id, run_id)
        )
        """
    )
    op.execute("ALTER TABLE decisions ADD COLUMN payload JSONB")


def downgrade():
    op.execute("ALTER TABLE decisions DROP COLUMN payload")
    op.execute("DROP TABLE run_plans")

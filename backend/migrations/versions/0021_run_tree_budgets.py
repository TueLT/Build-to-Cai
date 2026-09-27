"""Budget lượt model của cả cây run (Spec 015 §2, Q15.13).

`CAI_RUN_MAX_MODEL_STEPS` giới hạn từng run; `CAI_RUN_TREE_MAX_MODEL_STEPS` giới hạn tổng lượt model
của run gốc và mọi run được giao việc bên dưới. Cây chạy qua nhiều lượt worker (resume sau
duyệt/trả lời) nên bộ đếm phải bền: một dòng theo run gốc, tăng nguyên tử
(`persistence.run_configs.PgTreeBudget`). Không backfill: run tạo trước migration pin phiên bản graph
cũ và bị kết thúc với `graph_version_retired` (Spec 015 §3).

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE run_tree_budgets (
            root_run_id TEXT NOT NULL,
            org_id TEXT NOT NULL,
            model_steps INTEGER DEFAULT 0 NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_run_tree_budgets PRIMARY KEY (root_run_id),
            CONSTRAINT fk_run_tree_budgets_org_id_root_run_id_runs FOREIGN KEY (org_id, root_run_id)
                REFERENCES runs (org_id, run_id)
        )
        """
    )


def downgrade():
    op.execute("DROP TABLE run_tree_budgets")

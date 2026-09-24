"""Assignment tới con người (Spec 009 §3, §9, §10; S4, S5).

- `assignments.assignee_kind` (`agent | user`): cùng một cơ chế assignment cho agent và người.
  Row cũ đều là delegation cho agent nên default `agent`.
- `assignments.child_run_id` bỏ NOT NULL: human task không có child run.
- `assignments.task_id`: task của người nhận (một assignment ↔ một task), FK cùng org.
- `assignments.status` thêm `pending_approval`: giao việc ngoài chuỗi requester hoặc theo
  interaction rule phải được duyệt trước khi tạo task (S5).
- `tasks.source_run_id` + index: run đã giao task (human task, effect). Không đặt FK tới `runs`
  vì `runs.task_id` đã trỏ ngược về `tasks` (tránh vòng khóa ngoại); org của run kiểm ở code.

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE assignments ADD COLUMN assignee_kind TEXT NOT NULL DEFAULT 'agent'")
    op.execute(
        "ALTER TABLE assignments ADD CONSTRAINT ck_assignments_assignee_kind "
        "CHECK (assignee_kind IN ('agent', 'user'))"
    )
    op.execute("ALTER TABLE assignments ALTER COLUMN child_run_id DROP NOT NULL")
    op.execute("ALTER TABLE assignments ADD COLUMN task_id TEXT")
    op.execute("ALTER TABLE assignments ADD CONSTRAINT uq_assignments_task_id UNIQUE (task_id)")
    op.execute(
        "ALTER TABLE assignments ADD CONSTRAINT fk_assignments_org_id_task_id_tasks "
        "FOREIGN KEY (org_id, task_id) REFERENCES tasks (org_id, task_id)"
    )
    op.execute("ALTER TABLE assignments DROP CONSTRAINT ck_assignments_status")
    op.execute(
        "ALTER TABLE assignments ADD CONSTRAINT ck_assignments_status "
        "CHECK (status IN ('pending_approval', 'pending_dispatch', 'dispatched', 'completed'))"
    )
    op.execute("ALTER TABLE tasks ADD COLUMN source_run_id TEXT")
    op.execute("CREATE INDEX ix_tasks_source_run_id ON tasks (source_run_id)")


def downgrade():
    op.execute("DROP INDEX ix_tasks_source_run_id")
    op.execute("ALTER TABLE tasks DROP COLUMN source_run_id")
    op.execute("DELETE FROM assignments WHERE assignee_kind = 'user'")
    op.execute("ALTER TABLE assignments DROP CONSTRAINT ck_assignments_status")
    op.execute(
        "ALTER TABLE assignments ADD CONSTRAINT ck_assignments_status "
        "CHECK (status IN ('pending_dispatch', 'dispatched', 'completed'))"
    )
    op.execute("ALTER TABLE assignments DROP CONSTRAINT fk_assignments_org_id_task_id_tasks")
    op.execute("ALTER TABLE assignments DROP CONSTRAINT uq_assignments_task_id")
    op.execute("ALTER TABLE assignments DROP COLUMN task_id")
    op.execute("ALTER TABLE assignments ALTER COLUMN child_run_id SET NOT NULL")
    op.execute("ALTER TABLE assignments DROP CONSTRAINT ck_assignments_assignee_kind")
    op.execute("ALTER TABLE assignments DROP COLUMN assignee_kind")

"""Trao đổi con ↔ cha và trí nhớ của con (Spec 055 §5, slice 3).

- `runs.status` thêm `waiting_parent` (run con đã hỏi agent cha bằng `ask_parent`, chờ câu trả lời) và `runs.wait_reason`
  thêm `parent` (wait `<run>:ask_parent:<n>`).
- `assignments.reference_assignment_ids` (JSONB, mặc định `[]`): việc trước của cùng agent đích trong hội thoại mà việc
  này tiếp nối (Q19); không backfill.

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None

_STATUSES = "'queued', 'running', 'waiting_children', 'waiting_human', 'succeeded', 'failed', 'cancelled'"
_WAIT_REASONS = "'approval', 'access', 'input', 'paused', 'provider_backoff'"


def upgrade():
    op.execute("ALTER TABLE runs DROP CONSTRAINT ck_runs_status")
    op.execute(f"ALTER TABLE runs ADD CONSTRAINT ck_runs_status CHECK (status IN ({_STATUSES}, 'waiting_parent'))")
    op.execute("ALTER TABLE runs DROP CONSTRAINT ck_runs_wait_reason")
    op.execute("ALTER TABLE runs ADD CONSTRAINT ck_runs_wait_reason CHECK "
               f"(wait_reason IS NULL OR wait_reason IN ({_WAIT_REASONS}, 'parent'))")
    op.execute("ALTER TABLE assignments ADD COLUMN reference_assignment_ids JSONB NOT NULL DEFAULT '[]'::jsonb")


def downgrade():
    op.execute("ALTER TABLE assignments DROP COLUMN reference_assignment_ids")
    # Run con đang hỏi cha không còn biểu diễn được: dừng `failed` để downgrade không vỡ constraint (môi trường dev).
    op.execute("UPDATE runs SET status = 'failed', wait_reason = NULL, wait_id = NULL, wait_revision = NULL, "
               "failure = '{\"code\": \"parent_ended\", \"message\": \"downgrade 0048\"}'::jsonb "
               "WHERE status = 'waiting_parent'")
    op.execute("ALTER TABLE runs DROP CONSTRAINT ck_runs_wait_reason")
    op.execute(f"ALTER TABLE runs ADD CONSTRAINT ck_runs_wait_reason CHECK (wait_reason IS NULL OR wait_reason IN "
               f"({_WAIT_REASONS}))")
    op.execute("ALTER TABLE runs DROP CONSTRAINT ck_runs_status")
    op.execute(f"ALTER TABLE runs ADD CONSTRAINT ck_runs_status CHECK (status IN ({_STATUSES}))")

"""Agent nhận lại kết quả việc đã giao qua effect (Spec 085).

- `tasks.wake_state`: task do effect bật `wake_agent_on_result` tạo — `pending` (chờ kết quả của người nhận), `enqueued`
  (đã mở lượt mới cho agent), `skipped` (kết quả không đánh thức: requester hủy…), `undeliverable` (không mở được lượt).
  NULL = không đánh thức. Index một phần trên `pending` cho bước worker. Task cũ giữ NULL (không backfill).
- `turn_requests.result_task_id`: task mà kết quả đã mở request này; unique một phần (org, task) khi khác NULL để một task
  mở tối đa một request.

Số 0070 (không phải 0067): các nhánh chưa merge đang dùng 0067–0069; nhánh merge sau phải nối lại `down_revision`.
SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0070"
down_revision = "0066"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE tasks ADD COLUMN wake_state TEXT")
    op.execute("ALTER TABLE tasks ADD CONSTRAINT ck_tasks_wake_state CHECK (wake_state IS NULL OR "
               "wake_state IN ('pending', 'enqueued', 'skipped', 'undeliverable'))")
    op.execute("CREATE INDEX ix_tasks_wake_pending ON tasks (created_seq) WHERE wake_state = 'pending'")
    op.execute("ALTER TABLE turn_requests ADD COLUMN result_task_id TEXT")
    op.execute("CREATE UNIQUE INDEX uq_turn_requests_org_id_result_task_id ON turn_requests (org_id, result_task_id) "
               "WHERE result_task_id IS NOT NULL")


def downgrade():
    op.execute("DROP INDEX uq_turn_requests_org_id_result_task_id")
    op.execute("ALTER TABLE turn_requests DROP COLUMN result_task_id")
    op.execute("DROP INDEX ix_tasks_wake_pending")
    op.execute("ALTER TABLE tasks DROP CONSTRAINT ck_tasks_wake_state")
    op.execute("ALTER TABLE tasks DROP COLUMN wake_state")

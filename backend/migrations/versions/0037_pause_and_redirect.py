"""Tạm dừng và đổi hướng việc agent đang làm (Spec 045).

- `turn_requests.pause_requested_at`: cờ tạm dừng của cả cây run của request (NULL = không dừng); worker dừng mỗi run ở
  điểm an toàn kế tiếp khi cờ đặt.
- `turn_requests.resume_message_id`: message chỉ dẫn của lần tiếp tục gần nhất (NULL = tiếp tục không chỉ dẫn).
- `runs.wait_reason` thêm `paused` (run dừng ở điểm an toàn, chờ requester tiếp tục).

Không backfill. SQL tường minh, không import `persistence.schema`.
Số 0037: nối sau 0036 (từ khóa knowledge).
"""
from alembic import op

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE turn_requests ADD COLUMN pause_requested_at TIMESTAMPTZ")
    op.execute("ALTER TABLE turn_requests ADD COLUMN resume_message_id TEXT")
    op.execute("ALTER TABLE runs DROP CONSTRAINT ck_runs_wait_reason")
    op.execute("ALTER TABLE runs ADD CONSTRAINT ck_runs_wait_reason CHECK "
               "(wait_reason IS NULL OR wait_reason IN ('approval', 'access', 'input', 'paused'))")


def downgrade():
    # Run đang dừng không còn biểu diễn được: đưa về chờ input để downgrade không vỡ constraint (môi trường dev).
    op.execute("UPDATE runs SET wait_reason = 'input' WHERE wait_reason = 'paused'")
    op.execute("ALTER TABLE runs DROP CONSTRAINT ck_runs_wait_reason")
    op.execute("ALTER TABLE runs ADD CONSTRAINT ck_runs_wait_reason CHECK "
               "(wait_reason IS NULL OR wait_reason IN ('approval', 'access', 'input'))")
    op.execute("ALTER TABLE turn_requests DROP COLUMN resume_message_id")
    op.execute("ALTER TABLE turn_requests DROP COLUMN pause_requested_at")

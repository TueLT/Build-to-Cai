"""Nhiều việc song song mỗi requester và số việc `#n` (Spec 062 §4).

- Bỏ `uq_turn_requests_one_active_per_requester` (migration 0047): một requester được tới
  `CAI_MAX_ACTIVE_REQUESTS_PER_REQUESTER` request `active` trong một hội thoại/phòng (mặc định 3). Trần kiểm ở claim
  (`TurnQueue.claim_next`) trong transaction giữ khóa advisory theo (org, conversation, requester); index thường
  `ix_turn_requests_active_per_requester` cho câu đếm.
- `turn_requests.task_number`: số việc tăng dần theo hội thoại, gán khi tạo request gốc từ tin người dùng (`#n`);
  request tiếp nối việc của agent con và request hệ thống (routine) không có số (NULL). Request cũ không backfill.

Downgrade dựng lại unique index cũ — lỗi nếu một requester đang có hơn một request active trong một hội thoại (chờ các
request đó kết thúc rồi downgrade).

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0058"
down_revision = "0057"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("DROP INDEX uq_turn_requests_one_active_per_requester")
    op.execute("CREATE INDEX ix_turn_requests_active_per_requester "
               "ON turn_requests (org_id, conversation_id, requester_id) WHERE status = 'active'")
    op.execute("ALTER TABLE turn_requests ADD COLUMN task_number INTEGER")
    op.execute("ALTER TABLE turn_requests ADD CONSTRAINT ck_turn_requests_task_number "
               "CHECK (task_number IS NULL OR task_number >= 1)")


def downgrade():
    op.execute("ALTER TABLE turn_requests DROP CONSTRAINT ck_turn_requests_task_number")
    op.execute("ALTER TABLE turn_requests DROP COLUMN task_number")
    op.execute("DROP INDEX ix_turn_requests_active_per_requester")
    op.execute("CREATE UNIQUE INDEX uq_turn_requests_one_active_per_requester "
               "ON turn_requests (org_id, conversation_id, requester_id) WHERE status = 'active'")

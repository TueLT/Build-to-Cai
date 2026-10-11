"""Routine theo ngày trong tuần và xóa routine (Spec 063 §3, C4).

- `routines.weekdays SMALLINT[]`: ngày chạy (ISO 1 = thứ Hai … 7 = Chủ nhật); NULL = mọi ngày (routine cũ giữ nguyên).
- `routines.deleted_at`: routine đã xóa bằng tool `routine_delete` — ẩn khỏi API/danh sách, không chạy; occurrence giữ
  nguyên làm lịch sử.

Downgrade: routine đã xóa chuyển thành tắt (không chạy lại), rồi bỏ hai cột (routine theo ngày trong tuần thành hằng ngày).
SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0061"
down_revision = "0060"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE routines ADD COLUMN weekdays SMALLINT[]")
    op.execute("ALTER TABLE routines ADD COLUMN deleted_at TIMESTAMP WITH TIME ZONE")


def downgrade():
    op.execute("UPDATE routines SET enabled = false, next_scheduled_at = NULL WHERE deleted_at IS NOT NULL")
    op.execute("ALTER TABLE routines DROP COLUMN deleted_at")
    op.execute("ALTER TABLE routines DROP COLUMN weekdays")

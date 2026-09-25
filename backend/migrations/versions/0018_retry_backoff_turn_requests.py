"""Backoff giữa các lượt xử lý của một turn request (Phase H, Project Lead 25/09/2026).

`turn_requests.next_attempt_at`: request bị xếp lại (hoặc lượt resume lỗi được thử lại) không được
worker nhận trước thời điểm này. NULL = nhận được ngay. Khoảng chờ theo lượt thử do worker đặt
(`CAI_WORKER_RETRY_BACKOFF_SECONDS`, mặc định 30, 120, 480 giây); FIFO trong conversation giữ nguyên
vì request đầu hàng đang chờ backoff vẫn chặn request sau của cùng conversation.

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE turn_requests ADD COLUMN next_attempt_at TIMESTAMP WITH TIME ZONE")


def downgrade():
    op.execute("ALTER TABLE turn_requests DROP COLUMN next_attempt_at")

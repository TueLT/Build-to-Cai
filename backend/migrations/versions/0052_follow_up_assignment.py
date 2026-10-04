"""Hỏi tiếp trong việc đã xong của agent (UI thread, sau Spec 055).

- `turn_requests.follow_up_assignment_id`: việc của agent (assignment) đã xong mà request này hỏi tiếp — request mới giao
  thẳng agent của việc đó, history của run gốc mở đầu bằng brief + kết quả của việc cũ, web hiện request trong cùng thread.
  NULL = tin thường.

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0052"
down_revision = "0051"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE turn_requests ADD COLUMN follow_up_assignment_id TEXT")


def downgrade():
    op.execute("ALTER TABLE turn_requests DROP COLUMN follow_up_assignment_id")

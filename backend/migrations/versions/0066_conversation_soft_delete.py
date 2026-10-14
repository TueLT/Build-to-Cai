"""Xóa mềm hội thoại riêng: `conversations.deleted_at` / `deleted_by`.

Hội thoại đã xóa không còn trong `GET /conversations`, mọi đường đọc/gửi tin theo ID trả 404; dữ liệu con (tin nhắn, run,
duyệt, effect, task) và audit giữ nguyên. Chỉ thêm cột nullable, không chuyển dữ liệu. SQL tường minh, không import
`persistence.schema`.
"""
from alembic import op

revision = "0066"
down_revision = "0065"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE conversations ADD COLUMN deleted_at TIMESTAMP WITH TIME ZONE")
    op.execute("ALTER TABLE conversations ADD COLUMN deleted_by TEXT")


def downgrade():
    op.execute("ALTER TABLE conversations DROP COLUMN deleted_by")
    op.execute("ALTER TABLE conversations DROP COLUMN deleted_at")

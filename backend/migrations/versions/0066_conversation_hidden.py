"""Ẩn hội thoại riêng (nút "..." ở thanh bên, "xóa đoạn hội thoại"): không xóa dữ liệu, chỉ bớt khỏi danh sách của
người tạo — giữ nguyên run, message, audit đã có (không khác gì cách `conversation_files` xóa mềm).

- `conversations.hidden_at`: NULL = đang hiện; có giá trị = đã ẩn. Chỉ áp dụng cho `kind = 'direct'` (hội thoại riêng
  với một agent); hội thoại phòng (`kind = 'room'`) dùng chung giữa nhiều người nên không cho ẩn qua đường này.

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0066"
down_revision = "0065"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE conversations ADD COLUMN hidden_at TIMESTAMPTZ")


def downgrade():
    op.execute("ALTER TABLE conversations DROP COLUMN hidden_at")

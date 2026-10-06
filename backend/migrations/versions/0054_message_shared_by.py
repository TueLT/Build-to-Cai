"""Người hỏi chia sẻ câu trả lời "xem riêng" cho cả phòng, kể cả người không đọc được nguồn (issue #109, Spec 055 Q10.4).

- `messages.shared_by` / `shared_at`: người (requester) đã bấm "Chia sẻ với nhóm" sau khi xác nhận có thành viên không đọc
  được nguồn. Có giá trị thì người xem thiếu quyền nguồn vẫn đọc được chữ của câu trả lời; nguồn, báo cáo, file vẫn ẩn theo
  quyền của từng người. Tin cũ và tin chưa chia sẻ: NULL (giữ nguyên cách che nội dung theo nguồn).

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0054"
down_revision = "0053"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE messages ADD COLUMN shared_by TEXT")
    op.execute("ALTER TABLE messages ADD COLUMN shared_at TIMESTAMP WITH TIME ZONE")


def downgrade():
    op.execute("ALTER TABLE messages DROP COLUMN shared_at")
    op.execute("ALTER TABLE messages DROP COLUMN shared_by")

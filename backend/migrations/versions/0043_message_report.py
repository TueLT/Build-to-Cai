"""Report có cấu trúc của tin kết quả/chờ duyệt (Spec 054 §4, slice 1).

- `messages.report`: observation, giả thuyết, giới hạn của câu trả lời (dữ liệu cấu trúc trả kèm message, web hiện trong
  "Chi tiết & nguồn"); `text` chỉ còn `summary`. NULL với tin không có report và tin cũ (không backfill: tin cũ giữ chữ
  đã ghép).

Câu tiến độ (`progress`) không cần cột riêng: loại message suy ra từ ID ổn định `msg:<run_id>:progress:<n>` như các loại
khác (Spec 037). SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE messages ADD COLUMN report JSONB")


def downgrade():
    op.execute("ALTER TABLE messages DROP COLUMN report")

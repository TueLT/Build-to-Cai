"""Tên hội thoại do người dùng đặt (Spec 140 D18): cột `conversations.title`.

NULL = tên tự động như trước (tin nhắn văn bản đầu tiên của người tạo, Spec 020); có giá trị thì thay tên tự động. Dài
1..80 ký tự như tên tự động. Chỉ thêm cột, không backfill. SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0077"
down_revision = "0076"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE conversations ADD COLUMN title TEXT")
    op.execute("ALTER TABLE conversations ADD CONSTRAINT ck_conversations_title "
               "CHECK (title IS NULL OR char_length(title) BETWEEN 1 AND 80)")


def downgrade():
    op.execute("ALTER TABLE conversations DROP CONSTRAINT ck_conversations_title")
    op.execute("ALTER TABLE conversations DROP COLUMN title")

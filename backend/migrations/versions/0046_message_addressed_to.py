"""Người nhận của tin nhắn (Spec 055 §2, nền chung của 5 slice).

- `messages.addressed_to`: danh sách ref được @ (`agent:<id>`, `user:<id>`); `[]` với tin không nhắc ai và tin cũ (không
  backfill). Tin giữa agent (giao việc, câu tiến độ của con, con hỏi cha, cha trả lời, điều hướng, kết quả của con) mang
  `thread_id` = assignment của việc và `addressed_to` = bên nhận.

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE messages ADD COLUMN addressed_to JSONB NOT NULL DEFAULT '[]'::jsonb")


def downgrade():
    op.execute("ALTER TABLE messages DROP COLUMN addressed_to")

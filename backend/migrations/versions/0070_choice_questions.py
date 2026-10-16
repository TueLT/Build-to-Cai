"""Câu hỏi trắc nghiệm trên thẻ câu hỏi của agent (Spec 086): `messages.choices`, `run_replies.choice_answers`.

`messages.choices`: phương án của tin câu hỏi (`wait:`); `run_replies.choice_answers`: lựa chọn người trả lời gửi. Chỉ
thêm cột jsonb nullable; tin và reply cũ giữ NULL (không backfill). SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0070"
down_revision = "0069"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE messages ADD COLUMN choices JSONB")
    op.execute("ALTER TABLE run_replies ADD COLUMN choice_answers JSONB")


def downgrade():
    op.execute("ALTER TABLE run_replies DROP COLUMN choice_answers")
    op.execute("ALTER TABLE messages DROP COLUMN choices")

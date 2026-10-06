"""Ghi chú thay đổi của từng Template version (Spec 060 §2).

- `template_versions.change_note`: lý do admin nhập khi lưu từ màn Template; NULL với version do seed/CLI hoặc các editor
  khác. Chỉ là văn bản hiển thị trong lịch sử; không nằm trong nội dung Template nên không đổi digest.

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0055"
down_revision = "0054"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE template_versions ADD COLUMN change_note TEXT")
    op.execute("ALTER TABLE template_versions ADD CONSTRAINT ck_template_versions_change_note_length "
               "CHECK (change_note IS NULL OR char_length(change_note) <= 500)")


def downgrade():
    op.execute("ALTER TABLE template_versions DROP CONSTRAINT ck_template_versions_change_note_length")
    op.execute("ALTER TABLE template_versions DROP COLUMN change_note")

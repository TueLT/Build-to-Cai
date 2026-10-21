"""Ngôn ngữ và preference thông báo của người dùng (Spec 140 §5): hai cột mới của `user_preferences`.

`locale` (`vi` | `en`, NULL = theo trình duyệt) để email/thông báo gửi đúng ngôn ngữ người nhận; `notification_preferences`
(JSONB, `{}` = mặc định của platform) lưu kênh × nhóm thông báo. Chỉ thêm cột, không backfill. SQL tường minh, không import
`persistence.schema`.
"""
from alembic import op

revision = "0075"
down_revision = "0074"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE user_preferences ADD COLUMN locale TEXT")
    op.execute("ALTER TABLE user_preferences ADD CONSTRAINT ck_user_preferences_locale "
               "CHECK (locale IS NULL OR locale IN ('vi', 'en'))")
    op.execute("ALTER TABLE user_preferences ADD COLUMN notification_preferences JSONB NOT NULL DEFAULT '{}'::jsonb")


def downgrade():
    op.execute("ALTER TABLE user_preferences DROP COLUMN notification_preferences")
    op.execute("ALTER TABLE user_preferences DROP CONSTRAINT ck_user_preferences_locale")
    op.execute("ALTER TABLE user_preferences DROP COLUMN locale")

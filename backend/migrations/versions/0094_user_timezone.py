"""Múi giờ riêng của người dùng (Spec 140 §8c, ST-3): cột `user_preferences.timezone`.

Tên IANA (vd `Asia/Ho_Chi_Minh`), NULL = theo trình duyệt (web) / múi giờ của org (agent). API kiểm tên có trong cơ sở dữ
liệu múi giờ; CHECK chỉ giữ cỡ. Chỉ thêm cột, không backfill. SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0094"
down_revision = "0091"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE user_preferences ADD COLUMN timezone TEXT")
    op.execute("ALTER TABLE user_preferences ADD CONSTRAINT ck_user_preferences_timezone "
               "CHECK (timezone IS NULL OR char_length(timezone) BETWEEN 1 AND 64)")


def downgrade():
    op.execute("ALTER TABLE user_preferences DROP CONSTRAINT ck_user_preferences_timezone")
    op.execute("ALTER TABLE user_preferences DROP COLUMN timezone")

"""Hoạt động của phiên đăng nhập (Spec 112 §1–§2): `user_sessions.last_seen_at`, `user_agent`, `ip_hint`.

`last_seen_at` cho hạn khi không dùng (`CAI_SESSION_IDLE_SECONDS`) và trang Phiên đăng nhập; dòng cũ lấy `created_at`.
`user_agent` cắt ở 256 ký tự; `ip_hint` là mạng rút gọn (IPv4 /24, IPv6 /48), không phải IP đầy đủ. Danh sách phiên dùng
index sẵn có theo (org, người). SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0083"
down_revision = "0082"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE user_sessions ADD COLUMN last_seen_at TIMESTAMPTZ")
    op.execute("UPDATE user_sessions SET last_seen_at = created_at")
    op.execute("ALTER TABLE user_sessions ALTER COLUMN last_seen_at SET DEFAULT now(), "
               "ALTER COLUMN last_seen_at SET NOT NULL")
    op.execute("ALTER TABLE user_sessions ADD COLUMN user_agent TEXT, ADD COLUMN ip_hint TEXT")
    op.execute("ALTER TABLE user_sessions ADD CONSTRAINT ck_user_sessions_user_agent "
               "CHECK (user_agent IS NULL OR char_length(user_agent) <= 256)")
    op.execute("ALTER TABLE user_sessions ADD CONSTRAINT ck_user_sessions_ip_hint "
               "CHECK (ip_hint IS NULL OR char_length(ip_hint) <= 64)")


def downgrade():
    op.execute("ALTER TABLE user_sessions DROP CONSTRAINT ck_user_sessions_ip_hint")
    op.execute("ALTER TABLE user_sessions DROP CONSTRAINT ck_user_sessions_user_agent")
    op.execute("ALTER TABLE user_sessions DROP COLUMN ip_hint, DROP COLUMN user_agent, DROP COLUMN last_seen_at")

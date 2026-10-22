"""Giới hạn tần suất (Spec 112 §7): bảng `rate_limit_windows` và index đếm request theo tenant.

`rate_limit_windows(bucket, window_start, hits)`: bộ đếm cửa sổ cố định dùng chung mọi instance API (bắt đầu đăng nhập
Google, tạo org theo IP rút gọn); `bucket` là HMAC của "<tên giới hạn>:<khóa>", không lưu IP thô. Không có cột org nên
không bật RLS (khai trong `RLS_EXEMPT_TABLES`); quyền DML của vai trò app đến từ default privileges của migration 0079.
`ix_turn_requests_org_id_created_at`: đếm request của tenant trong 60 phút gần nhất (B7). SQL tường minh, không import
`persistence.schema`.
"""
from alembic import op

revision = "0084"
down_revision = "0083"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE rate_limit_windows (
            bucket TEXT NOT NULL,
            window_start TIMESTAMPTZ NOT NULL,
            hits INTEGER NOT NULL,
            CONSTRAINT pk_rate_limit_windows PRIMARY KEY (bucket, window_start),
            CONSTRAINT ck_rate_limit_windows_hits_positive CHECK (hits > 0)
        )
        """
    )
    op.execute("CREATE INDEX ix_rate_limit_windows_window_start ON rate_limit_windows (window_start)")
    op.execute("CREATE INDEX ix_turn_requests_org_id_created_at ON turn_requests (org_id, created_at)")


def downgrade():
    op.execute("DROP INDEX ix_turn_requests_org_id_created_at")
    op.execute("DROP TABLE rate_limit_windows")

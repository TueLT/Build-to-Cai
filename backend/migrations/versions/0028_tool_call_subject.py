"""Audit `tool_call` ghi subject của account cá nhân (Spec 032).

Binding tool `account: user` chạy với token Google cá nhân của requester; audit cần biết chủ thể token của
lần gọi mà không lộ credential. Cột nullable: các dòng cũ và tool org không có subject.

Không backfill. SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade():
    # `IF NOT EXISTS`: 0006 tạo `audit_events` từ metadata hiện hành (đã có `subject_id`) trên DB mới.
    op.execute("ALTER TABLE audit_events ADD COLUMN IF NOT EXISTS subject_id TEXT")


def downgrade():
    op.execute("ALTER TABLE audit_events DROP COLUMN IF EXISTS subject_id")

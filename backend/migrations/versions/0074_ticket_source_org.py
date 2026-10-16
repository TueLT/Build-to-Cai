"""Ticket tạo trong space (Spec 087 §9): `tickets.source_org_id`.

Ticket tạo trong org con lưu ở hàng đợi của org cha (`tickets.org_id` = org cha) và ghi org con ở `source_org_id`; ticket
tạo ở org gốc giữ NULL. Chỉ thêm cột nullable, không backfill. SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0074"
down_revision = "0073"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE tickets ADD COLUMN source_org_id TEXT")
    op.execute("CREATE INDEX ix_tickets_org_id_source_org_id ON tickets (org_id, source_org_id)")


def downgrade():
    op.execute("DROP INDEX ix_tickets_org_id_source_org_id")
    op.execute("ALTER TABLE tickets DROP COLUMN source_org_id")

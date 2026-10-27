"""Chế độ tài khoản của connector (Spec 175 §2): `org_connector_modes` ở org gốc, cột `account_mode` cho audit và proposal.

- `org_connector_modes`: chế độ admin của org gốc chọn cho một connector có cả hai loại tài khoản (`personal` | `shared`);
  không có dòng = `default_account_mode` của danh mục. Bảng mới bật policy tenant (Spec 110).
- Org gốc đang có ghi `('google-workspace', 'shared')`: tool tên thường tiếp tục dùng tài khoản Google của tổ chức như
  trước. Org tạo sau migration không có dòng nên theo mặc định của danh mục (Của từng người).
- `audit_events.account_mode`: chế độ của lời gọi tool (`tool_call`, Spec 175 §3.4).
- `proposals.account_mode`: chế độ lúc đề xuất effect `kind: tool`; lúc thực thi khác thì effect `account_mode_changed`
  (Spec 175 §3.5). Ngoài digest; NULL = proposal cũ, không kiểm.

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

from persistence.rls import disable_org_rls, enable_org_rls

revision = "0101"
down_revision = "0100"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE org_connector_modes (
            org_id TEXT NOT NULL,
            connector_id TEXT NOT NULL,
            mode TEXT NOT NULL,
            version INTEGER DEFAULT 1 NOT NULL,
            updated_by TEXT NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_org_connector_modes PRIMARY KEY (org_id, connector_id),
            CONSTRAINT ck_org_connector_modes_mode CHECK (mode IN ('personal', 'shared'))
        )
        """
    )
    op.execute(
        """
        INSERT INTO org_connector_modes (org_id, connector_id, mode, updated_by)
        SELECT org_id, 'google-workspace', 'shared', 'system:migration-0101' FROM orgs WHERE parent_org_id IS NULL
        """
    )
    for statement in enable_org_rls("org_connector_modes"):
        op.execute(statement)
    # 0006 dựng `audit_events` từ metadata hiện tại (checkfirst) nên cột có thể đã có ở database mới, như 0034.
    op.execute("ALTER TABLE audit_events ADD COLUMN IF NOT EXISTS account_mode TEXT")
    op.execute("ALTER TABLE proposals ADD COLUMN IF NOT EXISTS account_mode TEXT")


def downgrade():
    op.execute("ALTER TABLE proposals DROP COLUMN IF EXISTS account_mode")
    op.execute("ALTER TABLE audit_events DROP COLUMN IF EXISTS account_mode")
    for statement in disable_org_rls("org_connector_modes"):
        op.execute(statement)
    op.execute("DROP TABLE org_connector_modes")

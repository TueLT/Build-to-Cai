"""Số liệu làm mới được của thẻ widget (Spec 068 §7).

- `workspace_widget_versions.data_sources` (JSONB, NULL khi thẻ không có nguồn): công thức lấy số của version thẻ —
  `[{key, agent_id, tool_id, args}]`, đọc từ dòng đầu file thẻ lúc ghim (đã kiểm với Template hiện hành). Bất biến như cả
  dòng (trigger của 0065 chặn UPDATE/DELETE); thêm cột nullable không kích hoạt trigger.
- `workspace_widget_data`: snapshot số liệu theo người xem (cùng thẻ, người khác quyền khác thì số khác), PK
  (org, người, `ref`); `widget_version` như `workspace_widget_states` (dựng lại thẻ thì snapshot cũ bỏ), `data` theo `key`,
  `errors` của lần làm mới gần nhất, `fetched_at`. Ghi đè mỗi lần, không giữ lịch sử, không foreign key về hội thoại.

Chỉ thêm cột và bảng, không chuyển dữ liệu. Hạ cấp xoá cả hai. SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0067"
down_revision = "0066"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE workspace_widget_versions ADD COLUMN data_sources JSONB")
    op.execute(
        """
        CREATE TABLE workspace_widget_data (
            org_id TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            ref TEXT NOT NULL,
            widget_version TEXT NOT NULL,
            data JSONB NOT NULL,
            errors JSONB NOT NULL,
            fetched_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_workspace_widget_data PRIMARY KEY (org_id, principal_id, ref),
            CONSTRAINT fk_workspace_widget_data_org_id_principal_id_principals FOREIGN KEY (org_id, principal_id)
                REFERENCES principals (org_id, principal_id)
        )
        """
    )


def downgrade():
    op.execute("DROP TABLE workspace_widget_data")
    op.execute("ALTER TABLE workspace_widget_versions DROP COLUMN data_sources")

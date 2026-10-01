"""Agent ghim của người dùng (Spec 040): bảng `agent_pins`.

Mỗi người dùng ghim tối đa 5 agent để chọn nhanh agent đích khi mở hội thoại mới; `position` 0..4 là thứ tự hiển thị.
Lưu đè cả danh sách mỗi lần lưu (không lịch sử). Agent người dùng không còn `agent.execute` bị bỏ khỏi danh sách khi đọc.
`(org_id, principal_id)` trỏ principal của người ghim; không FK tới agent vì agent sống trong Template version.

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE agent_pins (
            org_id TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            position INTEGER NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_agent_pins PRIMARY KEY (org_id, principal_id, agent_id),
            CONSTRAINT uq_agent_pins_org_id_principal_id_position UNIQUE (org_id, principal_id, position),
            CONSTRAINT ck_agent_pins_position_range CHECK (position >= 0 AND position < 5),
            CONSTRAINT fk_agent_pins_org_id_principal_id_principals FOREIGN KEY (org_id, principal_id)
                REFERENCES principals (org_id, principal_id)
        )
        """
    )


def downgrade():
    op.execute("DROP TABLE agent_pins")

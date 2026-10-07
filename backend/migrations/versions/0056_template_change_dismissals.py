"""Người gửi ẩn yêu cầu sửa Template đã xử lý khỏi danh sách "Yêu cầu của tôi" (Spec 058 §12).

- `template_change_dismissals`: một dòng cho mỗi (người gửi, proposal) đã ẩn. Chỉ là cờ hiển thị phía người gửi; proposal,
  decision và audit không đổi nên admin vẫn thấy đủ lịch sử. Xóa dòng = bỏ ẩn.

SQL tường minh, không import `persistence.schema`.
"""
from alembic import op

revision = "0056"
down_revision = "0055"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE template_change_dismissals (
            org_id TEXT NOT NULL,
            proposal_id TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_template_change_dismissals PRIMARY KEY (org_id, proposal_id, principal_id),
            CONSTRAINT fk_template_change_dismissals_org_id_principal_id_principals FOREIGN KEY (org_id, principal_id)
                REFERENCES principals (org_id, principal_id)
        )
        """
    )


def downgrade():
    op.execute("DROP TABLE template_change_dismissals")
